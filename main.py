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
    _generate_free_tts_audio(speech_script=speech_script, lang_code=lang_code, audio_out_path=audio_path)

    audio_dur = _get_audio_duration_sec(audio_path, fallback_sec=max(35, VIDEO_DURATION_SEC))
    total_dur = round(audio_dur + 1.0, 2)
    fps = 25

    safe_header = _escape_ffmpeg_text(f"SMART CLASSROOM  |  {grade}  |  {language}")
    wrapped_title = textwrap.wrap(title, width=30)[:2]
    safe_title_1 = _escape_ffmpeg_text(wrapped_title[0] if len(wrapped_title) > 0 else title[:30])
    safe_title_2 = _escape_ffmpeg_text(wrapped_title[1] if len(wrapped_title) > 1 else "")

    p1 = _escape_ffmpeg_text(f"1. {board_points[0]}" if len(board_points) > 0 else "")
    p2 = _escape_ffmpeg_text(f"2. {board_points[1]}" if len(board_points) > 1 else "")
    p3 = _escape_ffmpeg_text(f"3. {board_points[2]}" if len(board_points) > 2 else "")
    safe_footer = _escape_ffmpeg_text("Daily Interactive Classroom Lesson  •  Learn Step by Step")

    # Stable 1280x720 classroom layout without fragile zoompan frame-drop issues
    filter_complex = (
        f"color=c=0x0B132B:s=1280x720:r={fps}[bg];"
        f"[bg]drawbox=x=0:y=0:w=1280:h=56:color=0x1D2D50@1.0:t=fill,"
        f"drawtext=text='{safe_header}':fontcolor=0xF8FAFC:fontsize=22:x=24:y=16,"
        f"[0:v]scale=520:520:force_original_aspect_ratio=decrease,pad=520:520:(ow-iw)/2:(oh-ih)/2:color=0x1C2541,format=rgba[teacher];"
        f"[bg][teacher]overlay=36:86[stage1];"
        f"[stage1]drawbox=x=34:y=84:w=524:h=524:color=0x38BDF8@0.95:t=3,"
        f"drawbox=x=588:y=84:w=656:h=524:color=0x132A13@0.96:t=fill,"
        f"drawbox=x=588:y=84:w=656:h=524:color=0x84CC16@0.8:t=3,"
        f"drawtext=text='CLASSROOM BOARD':fontcolor=0xBEF264:fontsize=22:x=616:y=108,"
        f"drawtext=text='{safe_title_1}':fontcolor=white:fontsize=28:x=616:y=154,"
        f"drawtext=text='{safe_title_2}':fontcolor=white:fontsize=28:x=616:y=190,"
        f"drawbox=x=616:y=234:w=600:h=2:color=0x84CC16@0.55:t=fill,"
        f"drawtext=text='{p1}':fontcolor=0xECFCCB:fontsize=22:x=616:y=260,"
        f"drawtext=text='{p2}':fontcolor=0xECFCCB:fontsize=22:x=616:y=335,"
        f"drawtext=text='{p3}':fontcolor=0xECFCCB:fontsize=22:x=616:y=410,"
        f"drawbox=x=0:y=656:w=1280:h=64:color=0x111827@1.0:t=fill,"
        f"drawtext=text='{safe_footer}':fontcolor=0x93C5FD:fontsize=20:x=24:y=678,format=yuv420p[outv]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-i", str(photo_file),
        "-i", audio_path,
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "1:a:0",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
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
    except Exception:
        pass

    print(f"[VIDEO] Rendered classroom video ({total_dur}s) at {output_path}")
    return output_path
