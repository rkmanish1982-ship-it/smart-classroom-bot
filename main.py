import os
import re
import json
import time
import asyncio
import textwrap
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path

import requests
from google import genai
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials


# ---------------- CONFIGURATION ----------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
FB_PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
FB_PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "").strip()

WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "").strip()
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
WHATSAPP_TO = os.environ.get("WHATSAPP_TO", "").strip()

YT_CLIENT_ID = os.environ.get("YT_CLIENT_ID", "").strip()
YT_CLIENT_SECRET = os.environ.get("YT_CLIENT_SECRET", "").strip()
YT_REFRESH_TOKEN = os.environ.get("YT_REFRESH_TOKEN", "").strip()

PHOTO_PATH = os.environ.get("PHOTO_PATH", "photo.jpg").strip()
VIDEO_OUTPUT_PATH = os.environ.get("VIDEO_OUTPUT_PATH", "classroom_video.mp4").strip()
TARGET_GRADE = os.environ.get("TARGET_GRADE", "Grade 1").strip()
TARGET_LANGUAGE = os.environ.get("TARGET_LANGUAGE", "Hindi").strip()
LANG_CODE = "hi"
VIDEO_DURATION_SEC = int(os.environ.get("VIDEO_DURATION_SEC", "50"))

STATE_FILE = Path("config/languages_state.json")

if STATE_FILE.exists():
    _state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    _langs = _state.get("languages", [])
    _idx = int(_state.get("current_index", 0)) % max(len(_langs), 1)
    _lang_obj = _langs[_idx] if _langs else {"name": TARGET_LANGUAGE, "native": TARGET_LANGUAGE, "code": "hi"}

    _lang_name = str(_lang_obj.get("name", TARGET_LANGUAGE)).strip()
    _lang_native = str(_lang_obj.get("native", "")).strip()
    LANG_CODE = str(_lang_obj.get("code", "hi")).strip().lower() or "hi"
    TARGET_LANGUAGE = f"{_lang_name} ({_lang_native})".strip() if _lang_native else _lang_name

    _raw_grade = _state.get("current_grade", TARGET_GRADE)
    if isinstance(_raw_grade, int):
        TARGET_GRADE = f"Grade {_raw_grade}"
    else:
        _grade_str = str(_raw_grade).strip()
        TARGET_GRADE = f"Grade {_grade_str}" if _grade_str.isdigit() else _grade_str


# ---------------- PRONUNCIATION & TITLE HELPERS ----------------
PRONUNCIATION_MAP = {
    r"\bAI\b": "ए आई",
    r"\bAPI\b": "ए पी आई",
    r"\bTTS\b": "टेक्स्ट टू स्पीच",
    r"\bMCQ\b": "एम सी क्यू",
    r"\bPYQ\b": "प्रीवियस ईयर क्वेश्चन",
    r"\bNCERT\b": "एन सी ई आर टी",
    r"\bCBSE\b": "सी बी एस ई",
    r"\bFB\b": "फेसबुक",
    r"\bYT\b": "यूट्यूब",
    r"\bURL\b": "यू आर एल",
    r"\bPDF\b": "पी डी एफ",
    r"\bGK\b": "जी के",
    r"\bGS\b": "जी एस",
}

GTTS_SAFE_LANG_MAP = {
    "hi": "hi",
    "en": "en",
    "bn": "bn",
    "mr": "mr",
    "ta": "ta",
    "te": "te",
    "gu": "gu",
    "kn": "kn",
    "ml": "ml",
    "pa": "pa",
    "or": "hi",  # gTTS does not support 'or'; safe fallback to Hindi
    "od": "hi",
}


def normalize_speech_text(text: str, lang_code: str = "hi") -> str:
    cleaned = re.sub(r"[#*_`~]+", " ", text or "")
    for pattern, replacement in PRONUNCIATION_MAP.items():
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)

    # Punctuation pacing for natural pauses
    cleaned = cleaned.replace(" - ", ", ").replace(" – ", ", ").replace(" | ", ". ")
    cleaned = cleaned.replace("=", " बराबर ").replace("&", " और ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        base = (lang_code or "hi").split("-")[0].lower()
        return "Hello students, welcome to today's smart classroom lesson." if base == "en" else (
            "नमस्ते बच्चों, आज हम एक आसान और महत्वपूर्ण पाठ सीखेंगे।"
        )
    return cleaned[:1400]


def build_attractive_title(raw_title: str, grade: str, language: str) -> str:
    base_title = re.sub(r"\s+", " ", (raw_title or f"{grade} Smart Lesson")).strip()
    lang_short = re.sub(r"\s*\(.*?\)", "", language).strip() or "Hindi"

    hooks = [
        f"🔥 {base_title} | {grade} ({lang_short}) - Alakh Pathshala",
        f"⚡ 1 Minute Concept: {base_title} | {grade} Smart Class",
        f"🎯 Exam Ready: {base_title} ({grade}) | Alakh Pathshala",
    ]
    idx = abs(hash(f"{base_title}:{grade}:{lang_short}")) % len(hooks)
    chosen = hooks[idx]
    if len(chosen) > 98:
        chosen = f"🔥 {base_title[:62]} | {grade}"[:98]
    return chosen


# ---------------- STEP 1: GENERATE LESSON CONTENT ----------------
def generate_lesson_content(grade: str, language: str) -> dict:
    if not GEMINI_API_KEY:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    client = genai.Client(api_key=GEMINI_API_KEY)

    approx_words = max(95, min(145, int(VIDEO_DURATION_SEC * 2.2)))
    approx_sec_min = max(35, min(45, VIDEO_DURATION_SEC - 10))
    approx_sec_max = max(45, VIDEO_DURATION_SEC + 5)

    prompt = (
        f"You are a warm, encouraging male smart classroom teacher teaching {grade} students in {language}. "
        f"Create a clear, natural spoken classroom lesson script (about {approx_words} words, "
        f"taking around {approx_sec_min}-{approx_sec_max} seconds to speak aloud at a comfortable classroom pace) "
        f"with a friendly greeting, simple step-by-step explanation, a real-life example, and a quick recap. "
        f"Also provide 3 short classroom board points (each max 7 words) in clean English/transliteration-safe text "
        f"for the classroom board display. "
        f"Return ONLY valid JSON with these exact keys:\n"
        f'{{"title": "short catchy classroom lesson title (max 65 chars)", '
        f'"speech_script": "natural spoken teacher explanation in {language} (no emojis, no hashtags)", '
        f'"board_points": ["point 1", "point 2", "point 3"], '
        f'"summary": "clear 3-4 line summary for video description", '
        f'"caption": "engaging social media post caption with 3-5 relevant hashtags"}}'
    )

    models_to_try = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
    response = None
    last_err = None

    for model_name in models_to_try:
        for attempt in range(1, 4):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                print(f"[CONTENT] Model succeeded: {model_name} (attempt {attempt})", flush=True)
                break
            except Exception as exc:
                last_err = exc
                msg = str(exc)
                retryable = any(k in msg for k in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "500"))
                print(f"[CONTENT] {model_name} attempt {attempt} failed: {msg[:180]}", flush=True)
                if retryable and attempt < 3:
                    time.sleep(4 * attempt)
                else:
                    break
        if response is not None:
            break

    if response is None:
        print(f"[CONTENT] All Gemini attempts failed ({last_err}). Using safe fallback lesson.", flush=True)
        fallback_raw = f"{grade} Daily Concept Booster"
        fallback_speech = (
            f"नमस्ते बच्चों, आज हम {grade} के लिए {language} में एक आसान पाठ सीखेंगे। "
            f"हर दिन थोड़ा-थोड़ा अभ्यास करने से पढ़ाई मज़ेदार और पक्की हो जाती है। "
            f"आइए आज के मुख्य बिंदुओं को दोहराते हैं और घर पर भी उनका अभ्यास करते हैं।"
        )
        title = build_attractive_title(fallback_raw, grade, language)
        return {
            "title": title,
            "speech_script": fallback_speech,
            "board_points": [
                f"Class: {grade}",
                f"Language: {language}",
                "Daily Practice & Recap",
            ],
            "summary": f"Daily smart classroom lesson for {grade} in {language} by Alakh Pathshala.",
            "caption": f"{title}\n\n#AlakhPathshala #SmartClassroom #Education #StudyTips",
        }

    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        lines = raw_text.splitlines()
        lines = [line for line in lines if not line.strip().startswith("```")]
        raw_text = "\n".join(lines).strip()

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        data = {}

    raw_title = str(data.get("title") or f"{grade} Smart Concept").strip()[:70]
    title = build_attractive_title(raw_title, grade, language)

    speech_script = str(
        data.get("speech_script")
        or data.get("summary")
        or f"नमस्ते बच्चों, आज हम {grade} का एक बहुत ही अच्छा पाठ सीखेंगे। आइए इसे आसान उदाहरण के साथ समझते हैं।"
    ).strip()
    speech_script = normalize_speech_text(speech_script, LANG_CODE)

    raw_points = data.get("board_points")
    if not isinstance(raw_points, list) or not raw_points:
        raw_points = [
            f"Topic: {raw_title[:34]}",
            f"Class: {grade} | {language}",
            "Key Concept & Daily Practice",
        ]
    board_points = [re.sub(r"\s+", " ", str(p)).strip()[:46] for p in raw_points[:3] if str(p).strip()]
    while len(board_points) < 3:
        board_points.append("Smart Classroom Lesson")

    summary = str(data.get("summary") or speech_script[:280]).strip()
    caption = str(data.get("caption") or f"{title}\n\n{summary}\n\n#AlakhPathshala #SmartClassroom #Education").strip()

    print(f"[CONTENT] Generated title: {title}", flush=True)
    print(f"[CONTENT] Board points: {board_points}", flush=True)
    print(f"[CONTENT] Speech script length: {len(speech_script)} chars", flush=True)
    return {
        "title": title,
        "speech_script": speech_script,
        "board_points": board_points,
        "summary": summary,
        "caption": caption,
    }


# ---------------- STEP 2A: GENERATE FREE VOICEOVER AUDIO ----------------
def _edge_voice_for_lang(lang_code: str) -> str:
    voices = {
        "hi": "hi-IN-MadhurNeural",
        "bn": "bn-IN-BashkarNeural",
        "mr": "mr-IN-ManoharNeural",
        "te": "te-IN-MohanNeural",
        "ta": "ta-IN-ValluvarNeural",
        "gu": "gu-IN-NiranjanNeural",
        "kn": "kn-IN-GaganNeural",
        "ml": "ml-IN-MidhunNeural",
        "pa": "pa-IN-OjasNeural",
        "or": "or-IN-SubhasiniNeural",
        "od": "or-IN-SubhasiniNeural",
        "as": "as-IN-YashicaNeural",
        "en": "en-IN-PrabhatNeural",
    }
    return voices.get((lang_code or "hi").split("-")[0].lower(), "hi-IN-MadhurNeural")


def _generate_free_tts_audio(speech_script: str, lang_code: str, audio_out_path: str) -> str:
    base_lang = (lang_code or "hi").split("-")[0].lower()
    spoken_text = normalize_speech_text(speech_script, base_lang)
    out_file = Path(audio_out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    # 1. Primary: edge-tts (supports Odia/Hindi/Indian languages & better pronunciation)
    try:
        import edge_tts

        voice = _edge_voice_for_lang(base_lang)

        async def _run_edge():
            communicate = edge_tts.Communicate(text=spoken_text, voice=voice, rate="-4%")
            await communicate.save(str(out_file))

        asyncio.run(_run_edge())
        if out_file.exists() and out_file.stat().st_size > 500:
            print(f"[AUDIO] Generated voiceover via edge-tts ({voice}) -> {out_file}", flush=True)
            return str(out_file)
    except Exception as exc:
        print(f"[AUDIO] edge-tts fallback triggered: {exc}", flush=True)

    # 2. Fallback: gTTS with safe language mapping ('or' -> 'hi')
    gtts_candidates = []
    mapped = GTTS_SAFE_LANG_MAP.get(base_lang, "hi")
    for cand in (mapped, "hi", "en"):
        if cand not in gtts_candidates:
            gtts_candidates.append(cand)

    last_err = None
    for gtts_lang in gtts_candidates:
        try:
            from gtts import gTTS

            tts = gTTS(text=spoken_text, lang=gtts_lang, slow=False)
            tts.save(str(out_file))
            if out_file.exists() and out_file.stat().st_size > 500:
                print(f"[AUDIO] Generated voiceover via gTTS ({gtts_lang}) -> {out_file}", flush=True)
                return str(out_file)
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"Free TTS generation failed for language '{base_lang}': {last_err}")


def _get_audio_duration_sec(audio_path: str, fallback_sec: int = 45) -> float:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        try:
            dur = float(res.stdout.strip())
            if dur > 3.0:
                return dur
        except ValueError:
            pass
    return float(fallback_sec)


# ---------------- STEP 2B: RENDER REALISTIC SMART CLASSROOM VIDEO ----------------
def _ascii_board_text(text: str) -> str:
    cleaned = (text or "").encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9 .,!?()-]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _escape_ffmpeg_text(text: str) -> str:
    cleaned = _ascii_board_text(text)
    cleaned = cleaned.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    cleaned = cleaned.replace("%", "\\%").replace(",", "\\,").replace(";", "\\;")
    return cleaned


def render_free_classroom_video(
    photo_path: str,
    title: str,
    speech_script: str,
    board_points: list[str],
    grade: str,
    language: str,
    lang_code: str,
    output_path: str,
) -> str:
    photo_file = Path(photo_path)
    if not photo_file.exists():
        raise FileNotFoundError(f"Photo file not found: {photo_path}")

    audio_path = f"{output_path}.voice.mp3"
    script_file_path = Path(f"{output_path}.filter.ffscript")
    _generate_free_tts_audio(speech_script=speech_script, lang_code=lang_code, audio_out_path=audio_path)

    audio_dur = _get_audio_duration_sec(audio_path, fallback_sec=max(35, VIDEO_DURATION_SEC))
    total_dur = round(audio_dur + 1.0, 2)
    fps = 25
    total_frames = max(int(total_dur * fps), 25)

    lang_ascii = _ascii_board_text(language) or lang_code.upper()
    grade_ascii = _ascii_board_text(grade) or "Grade"
    title_ascii = _ascii_board_text(title) or "Smart Classroom Lesson"

    safe_header = _escape_ffmpeg_text(f"ALAKH PATHSHALA  |  {grade_ascii}  |  {lang_ascii}")
    wrapped_title = textwrap.wrap(title_ascii, width=26)[:2]
    safe_title_1 = _escape_ffmpeg_text(wrapped_title[0] if len(wrapped_title) > 0 else title_ascii[:26])
    safe_title_2 = _escape_ffmpeg_text(wrapped_title[1] if len(wrapped_title) > 1 else "")

    pt0 = _ascii_board_text(board_points[0]) if len(board_points) > 0 else ""
    pt1 = _ascii_board_text(board_points[1]) if len(board_points) > 1 else ""
    pt2 = _ascii_board_text(board_points[2]) if len(board_points) > 2 else ""

    p1 = _escape_ffmpeg_text(f"1. {pt0}" if pt0 else "1. Key Concept")
    p2 = _escape_ffmpeg_text(f"2. {pt1}" if pt1 else "2. Example")
    p3 = _escape_ffmpeg_text(f"3. {pt2}" if pt2 else "3. Recap")
    safe_footer = _escape_ffmpeg_text("SMART CLASSROOM SESSION  -  TEACHER EXPLAINING STEP BY STEP")

    t1 = round(total_dur * 0.15, 2)
    t2 = round(total_dur * 0.40, 2)
    t3 = round(total_dur * 0.65, 2)

    filter_complex = (
        f"color=c=0x0F172A:s=1280x720:r={fps},setsar=1,format=rgba[wall];"
        f"[wall]drawbox=x=0:y=560:w=1280:h=160:color=0x1E293B@1.0:t=fill,"
        f"drawbox=x=0:y=556:w=1280:h=6:color=0x334155@1.0:t=fill,"
        f"drawbox=x=0:y=0:w=1280:h=56:color=0x090D16@0.95:t=fill,"
        f"drawbox=x=24:y=12:w=14:h=32:color=0xEF4444@1.0:t=fill,"
        f"drawtext=text='{safe_header}':fontcolor=0xF8FAFC:fontsize=21:x=50:y=17[bg];"
        f"[0:v]scale=1200:1200:force_original_aspect_ratio=increase,crop=1200:1200,"
        f"zoompan=z='1.0+0.08*on/{total_frames}':x='iw/2-(iw/zoom/2)+18*sin(on/35)':y='ih/2-(ih/zoom/2)':"
        f"d={total_frames}:s=560x620:fps={fps},eq=contrast=1.06:brightness=0.03:saturation=1.08,setsar=1,format=rgba[teacher];"
        f"[bg][teacher]overlay=32:74:shortest=1[stage1];"
        f"[stage1]drawbox=x=28:y=70:w=568:h=628:color=0x38BDF8@0.65:t=2,"
        f"drawbox=x=624:y=78:w=624:h=516:color=0x0B2B1B@0.97:t=fill,"
        f"drawbox=x=624:y=78:w=624:h=516:color=0xCBD5E1@0.85:t=6,"
        f"drawbox=x=624:y=586:w=624:h=12:color=0x475569@1.0:t=fill,"
        f"drawtext=text='SMART BOARD':fontcolor=0x86EFAC:fontsize=22:x=654:y=104,"
        f"drawtext=text='{safe_title_1}':fontcolor=white:fontsize=30:x=654:y=148,"
        f"drawtext=text='{safe_title_2}':fontcolor=white:fontsize=30:x=654:y=188,"
        f"drawbox=x=654:y=236:w=564:h=3:color=0x4ADE80@0.65:t=fill,"
        f"drawtext=text='{p1}':fontcolor=0xDCFCE7:fontsize=23:x=654:y=268:enable='gte(t,{t1})',"
        f"drawtext=text='{p2}':fontcolor=0xDCFCE7:fontsize=23:x=654:y=350:enable='gte(t,{t2})',"
        f"drawtext=text='{p3}':fontcolor=0xDCFCE7:fontsize=23:x=654:y=432:enable='gte(t,{t3})',"
        f"drawbox=x=624:y=616:w=624:h=78:color=0x0F172A@0.92:t=fill,"
        f"drawtext=text='{safe_footer}':fontcolor=0x93C5FD:fontsize=19:x=648:y=646,"
        f"vignette=PI/6,scale=1280:720:flags=lanczos,setsar=1,format=yuv420p[outv]"
    )

    script_file_path.write_text(filter_complex, encoding="utf-8")

    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-i", str(photo_file),
        "-i", audio_path,
        "-filter_complex_script", str(script_file_path),
        "-map", "[outv]",
        "-map", "1:a:0",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-t", str(total_dur),
        "-movflags", "+faststart",
        output_path,
    ]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not Path(output_path).exists():
        raise RuntimeError(f"FFmpeg classroom video rendering failed: {res.stderr}")

    try:
        Path(audio_path).unlink(missing_ok=True)
        script_file_path.unlink(missing_ok=True)
    except Exception:
        pass

    print(f"[VIDEO] Rendered classroom video ({total_dur}s) at {output_path}", flush=True)
    return output_path


# ---------------- STEP 3: UPLOAD VIDEO TO YOUTUBE ----------------
def upload_to_youtube(video_path: str, title: str, description: str) -> str:
    if not (YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN):
        raise RuntimeError("Missing YouTube credentials (YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN).")

    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )

    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": ["ALAKH PATHSHALA", "Smart Classroom", TARGET_GRADE, TARGET_LANGUAGE, "Education"],
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response.get("id", "")
    if not video_id:
        raise RuntimeError(f"YouTube upload did not return a video ID: {response}")

    video_url = f"https://www.youtube.com/watch?v={video_id}"
    print(f"[YOUTUBE] Uploaded successfully. Video ID: {video_id} | URL: {video_url}", flush=True)
    return video_url


# ---------------- STEP 4: POST TO FACEBOOK PAGE ----------------
def post_to_facebook_page(message: str, youtube_url: str = "") -> dict:
    if not (FB_PAGE_ID and FB_PAGE_TOKEN):
        print("[FACEBOOK] Skipped (missing FB_PAGE_ID or FB_PAGE_TOKEN).", flush=True)
        return {"skipped": True}

    full_message = message if not youtube_url else f"{message}\n\nWatch on YouTube: {youtube_url}"
    endpoint = f"https://graph.facebook.com/v22.0/{FB_PAGE_ID}/feed"

    payload = {
        "message": full_message,
        "access_token": FB_PAGE_TOKEN,
    }
    if youtube_url:
        payload["link"] = youtube_url

    encoded_data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=encoded_data, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8", errors="replace")
        print(f"[FACEBOOK] Failed HTTP {e.code} (token may be expired): {error_body}", flush=True)
        return {"error": error_body, "status": e.code}

    print(f"[FACEBOOK] Posted to page {FB_PAGE_ID}. Response: {result}", flush=True)
    return result


# ---------------- STEP 5: SEND TO WHATSAPP (CLOUD API) ----------------
def send_to_whatsapp(title: str, caption: str, youtube_url: str = "") -> list:
    if not (WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_TO):
        print("[WHATSAPP] Skipped (WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, or WHATSAPP_TO not set).", flush=True)
        return []

    recipients = [num.strip() for num in WHATSAPP_TO.split(",") if num.strip()]
    if not recipients:
        print("[WHATSAPP] Skipped (no valid recipient numbers in WHATSAPP_TO).", flush=True)
        return []

    body_text = f"*{title}*\n\n{caption}"
    if youtube_url:
        body_text += f"\n\nWatch Video: {youtube_url}"

    url = f"https://graph.facebook.com/v22.0/{WHATSAPP_PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }

    results = []
    for phone in recipients:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone,
            "type": "text",
            "text": {
                "preview_url": True,
                "body": body_text[:4000],
            },
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        if resp.status_code not in (200, 201):
            print(f"[WHATSAPP] Failed for {phone} ({resp.status_code}): {resp.text}", flush=True)
            continue
        data = resp.json()
        print(f"[WHATSAPP] Sent to {phone}. Response: {data}", flush=True)
        results.append(data)

    return results


# ---------------- MAIN PIPELINE ----------------
def main() -> None:
    print(f"[PIPELINE] Starting Free Smart Classroom pipeline for {TARGET_GRADE} | {TARGET_LANGUAGE}...", flush=True)

    lesson = generate_lesson_content(grade=TARGET_GRADE, language=TARGET_LANGUAGE)
    video_file = render_free_classroom_video(
        photo_path=PHOTO_PATH,
        title=lesson["title"],
        speech_script=lesson["speech_script"],
        board_points=lesson["board_points"],
        grade=TARGET_GRADE,
        language=TARGET_LANGUAGE,
        lang_code=LANG_CODE,
        output_path=VIDEO_OUTPUT_PATH,
    )

    points_text = "\n".join([f"- {pt}" for pt in lesson["board_points"]])
    description = (
        f"{lesson['title']}\n\n"
        f"Key Board Points:\n{points_text}\n\n"
        f"{lesson['summary']}\n\n"
        f"{lesson['caption']}"
    )
    youtube_url = upload_to_youtube(
        video_path=video_file,
        title=lesson["title"],
        description=description,
    )

    fb_result = post_to_facebook_page(
        message=lesson["caption"],
        youtube_url=youtube_url,
    )

    wa_results = send_to_whatsapp(
        title=lesson["title"],
        caption=lesson["caption"],
        youtube_url=youtube_url,
    )

    print("[PIPELINE] Completed successfully.", flush=True)
    print(
        f"[SUMMARY] YouTube URL: {youtube_url} | "
        f"Facebook Post ID: {fb_result.get('id', 'N/A')} | "
        f"WhatsApp Sent: {len(wa_results)}",
        flush=True,
    )

    if STATE_FILE.exists():
        _state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        _langs = _state.get("languages", [])
        if _langs:
            _next_idx = (int(_state.get("current_index", 0)) + 1) % len(_langs)
            _curr_grade = int(_state.get("current_grade", 1))
            _next_grade = (_curr_grade % 12) + 1 if _next_idx == 0 else _curr_grade
            _state["current_index"] = _next_idx
            _state["current_grade"] = _next_grade
            STATE_FILE.write_text(
                json.dumps(_state, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"[STATE] Updated current_index={_next_idx}, current_grade={_next_grade}", flush=True)


if __name__ == "__main__":
    main()
