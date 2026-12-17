import os
import json
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path

from google import genai
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials


# ---------------- CONFIGURATION ----------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
FB_PAGE_ID = os.environ.get("FB_PAGE_ID", "").strip()
FB_PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "").strip()

YT_CLIENT_ID = os.environ.get("YT_CLIENT_ID", "").strip()
YT_CLIENT_SECRET = os.environ.get("YT_CLIENT_SECRET", "").strip()
YT_REFRESH_TOKEN = os.environ.get("YT_REFRESH_TOKEN", "").strip()

PHOTO_PATH = os.environ.get("PHOTO_PATH", "photo.jpg").strip()
VIDEO_OUTPUT_PATH = os.environ.get("VIDEO_OUTPUT_PATH", "classroom_video.mp4").strip()
TARGET_GRADE = os.environ.get("TARGET_GRADE", "Grade 6").strip()
TARGET_LANGUAGE = os.environ.get("TARGET_LANGUAGE", "Hindi").strip()
VIDEO_DURATION_SEC = int(os.environ.get("VIDEO_DURATION_SEC", "15"))

STATE_FILE = Path("config/languages_state.json")

if STATE_FILE.exists():
    _state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    _langs = _state.get("languages", [])
    _idx = int(_state.get("current_index", 0)) % max(len(_langs), 1)
    _lang_obj = _langs[_idx] if _langs else {"name": TARGET_LANGUAGE, "native": TARGET_LANGUAGE}

    _lang_name = str(_lang_obj.get("name", TARGET_LANGUAGE)).strip()
    _lang_native = str(_lang_obj.get("native", "")).strip()
    TARGET_LANGUAGE = f"{_lang_name} ({_lang_native})".strip() if _lang_native else _lang_name

    _raw_grade = _state.get("current_grade", TARGET_GRADE)
    if isinstance(_raw_grade, int):
        TARGET_GRADE = f"Grade {_raw_grade}"
    else:
        _grade_str = str(_raw_grade).strip()
        TARGET_GRADE = f"Grade {_grade_str}" if _grade_str.isdigit() else _grade_str


# ---------------- STEP 1: GENERATE LESSON CONTENT ----------------
def generate_lesson_content(grade: str, language: str) -> dict:
    if not GEMINI_API_KEY:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    client = genai.Client(api_key=GEMINI_API_KEY)

    prompt = (
        f"Create a short, engaging daily smart classroom lesson for {grade} students "
        f"in {language} language. Return ONLY valid JSON with these exact keys:\n"
        f'{{"title": "short catchy title (max 80 chars)", '
        f'"summary": "clear 3-4 line educational explanation", '
        f'"caption": "social media post caption with 3-5 relevant hashtags"}}'
    )

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )

    raw_text = (response.text or "").strip()
    if raw_text.startswith("```"):
        lines = raw_text.splitlines()
        lines = [line for line in lines if not line.strip().startswith("```")]
        raw_text = "\n".join(lines).strip()

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        data = {
            "title": f"ALAKH Pathshala - {grade} Smart Lesson",
            "summary": raw_text[:400] if raw_text else "Daily smart classroom lesson.",
            "caption": f"Daily Smart Classroom Lesson for {grade} | ALAKH Pathshala #AlakhPathshala #SmartClassroom #Education",
        }

    title = str(data.get("title") or f"ALAKH Pathshala - {grade}").strip()[:95]
    summary = str(data.get("summary") or "Daily classroom lesson.").strip()
    caption = str(data.get("caption") or f"{title}\n\n{summary}").strip()

    print(f"[CONTENT] Generated title: {title}")
    return {
        "title": title,
        "summary": summary,
        "caption": caption,
    }


# ---------------- STEP 2: RENDER VIDEO USING PHOTO ----------------
def escape_ffmpeg_text(text: str) -> str:
    cleaned = text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    cleaned = cleaned.replace("%", "\\%").replace("\r", " ").replace("\n", " ")
    return cleaned


def render_video_with_photo(photo_path: str, title: str, summary: str, output_path: str) -> str:
    photo_file = Path(photo_path)
    if not photo_file.exists():
        raise FileNotFoundError(f"Photo file not found: {photo_path}")

    safe_title = escape_ffmpeg_text(title[:70])
    safe_line = escape_ffmpeg_text(summary[:140])

    vf_filter = (
        "scale=1280:720:force_original_aspect_ratio=decrease,"
        "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=0x101828,"
        f"drawbox=x=0:y=540:w=1280:h=180:color=black@0.65:t=fill,"
        f"drawtext=text='{safe_title}':fontcolor=white:fontsize=30:x=40:y=560,"
        f"drawtext=text='{safe_line}':fontcolor=0xE2E8F0:fontsize=20:x=40:y=605:line_spacing=6"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-i", str(photo_file),
        "-f", "lavfi",
        "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-vf", vf_filter,
        "-t", str(VIDEO_DURATION_SEC),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        output_path,
    ]

    print(f"[VIDEO] Rendering video to {output_path}...")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg video render failed: {result.stderr}")

    if not Path(output_path).exists():
        raise RuntimeError(f"Rendered video missing at {output_path}")

    print("[VIDEO] Video rendered successfully.")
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
            "title": title,
            "description": description,
            "tags": ["ALAKH Pathshala", "Smart Classroom", TARGET_GRADE, TARGET_LANGUAGE, "Education"],
            "categoryId": "27",  # Education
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
    video_url = f"https://www.youtube.com/watch?v={video_id}" if video_id else ""
    print(f"[YOUTUBE] Uploaded successfully. Video ID: {video_id} | URL: {video_url}")
    return video_url


# ---------------- STEP 4: POST TO FACEBOOK PAGE ----------------
def post_to_facebook_page(message: str, youtube_url: str = "") -> dict:
    if not (FB_PAGE_ID and FB_PAGE_TOKEN):
        raise RuntimeError("Missing FB_PAGE_ID or FB_PAGE_TOKEN environment variable.")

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
        raise RuntimeError(f"Facebook API HTTP {e.code}: {error_body}")

    print(f"[FACEBOOK] Posted to page {FB_PAGE_ID}. Response: {result}")
    return result


# ---------------- MAIN PIPELINE ----------------
def main() -> None:
    print(f"[PIPELINE] Starting Smart Classroom automation pipeline for {TARGET_GRADE} | {TARGET_LANGUAGE}...")

    lesson = generate_lesson_content(grade=TARGET_GRADE, language=TARGET_LANGUAGE)
    video_file = render_video_with_photo(
        photo_path=PHOTO_PATH,
        title=lesson["title"],
        summary=lesson["summary"],
        output_path=VIDEO_OUTPUT_PATH,
    )

    description = f"{lesson['title']}\n\n{lesson['summary']}\n\n{lesson['caption']}"
    youtube_url = upload_to_youtube(
        video_path=video_file,
        title=lesson["title"],
        description=description,
    )

    fb_result = post_to_facebook_page(
        message=lesson["caption"],
        youtube_url=youtube_url,
    )

    print("[PIPELINE] Completed successfully.")
    print(f"[SUMMARY] YouTube URL: {youtube_url} | Facebook Post ID: {fb_result.get('id', 'N/A')}")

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
            print(f"[STATE] Updated current_index={_next_idx}, current_grade={_next_grade}")


if __name__ == "__main__":
    main()
