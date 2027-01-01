
import os
import sys
import json
import asyncio
import subprocess
import tempfile
from pathlib import Path

from google import genai
from telethon import TelegramClient
from telethon.sessions import StringSession
from PIL import Image, ImageDraw


MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
MIN_CLIP = 120
MAX_CLIP = 240
DEFAULT_CLIP = 180


def run(cmd):
    subprocess.run(cmd, check=True)


def get_duration(video):
    result = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video)
    ], text=True)

    return float(result.strip())


def extract_audio(video, output):
    print("Extracting audio...")

    run([
        "ffmpeg", "-y",
        "-i", str(video),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-b:a", "32k",
        "-c:a", "libmp3lame",
        str(output)
    ])


def create_contact_sheet(video, output, duration, workdir):
    print("Extracting video frames...")

    frames_dir = workdir / "frames"
    frames_dir.mkdir()

    run([
        "ffmpeg", "-y",
        "-i", str(video),
        "-vf", "fps=1/30,scale=240:-1",
        "-frames:v", "180",
        str(frames_dir / "frame_%04d.jpg")
    ])

    files = sorted(frames_dir.glob("*.jpg"))

    if not files:
        raise RuntimeError("No video frames extracted")

    columns = 6
    cell_w = 240
    cell_h = 160
    rows = (len(files) + columns - 1) // columns

    sheet = Image.new(
        "RGB",
        (columns * cell_w, rows * cell_h),
        "black"
    )

    draw = ImageDraw.Draw(sheet)

    for index, file in enumerate(files):
        image = Image.open(file).convert("RGB")
        x = (index % columns) * cell_w
        y = (index // columns) * cell_h

        sheet.paste(image, (x, y))

        timestamp = index * 30
        label = f"{timestamp // 60:02d}:{timestamp % 60:02d}"

        draw.rectangle(
            (x, y + 135, x + 70, y + 159),
            fill="black"
        )
        draw.text((x + 5, y + 139), label, fill="white")

    sheet.save(output, quality=85)


def ask_gemini(audio_path, contact_sheet, duration):
    print("Uploading audio to Gemini...")

    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"]
    )

    audio_file = client.files.upload(
        file=str(audio_path)
    )

    prompt = f"""
You are an expert highlight editor for Kenn's gaming livestream.

Analyze the FULL audio and the timestamped video contact sheet.

Prioritize moments where Kenn:
- Shouts or raises his voice emotionally.
- Gets angry, frustrated, or swears.
- Has a strong reaction to something happening.
- Shows excitement, shock, surprise, or genuine laughter.
- Has an unusually expressive or entertaining reaction.

Do not choose ordinary gameplay just because it looks active.
Do not invent emotions or events.
Use the contact sheet timestamps as visual context.

The original video duration is {duration:.2f} seconds.
Choose exactly ONE strongest highlight.

The clip must be between {MIN_CLIP} and {MAX_CLIP} seconds.
Include enough surrounding context so viewers understand the moment.
Do not exceed the source video duration.

Return ONLY valid JSON:
{{
  "start_sec": 0,
  "duration_sec": 180,
  "reason": "Short explanation"
}}
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=[
            prompt,
            audio_file,
            Image.open(contact_sheet)
        ]
    )

    text = response.text.strip()
    text = text.replace("```json", "").replace("```", "").strip()

    result = json.loads(text)

    start = float(result["start_sec"])
    length = float(result["duration_sec"])

    length = max(MIN_CLIP, min(MAX_CLIP, length))

    start = max(0, min(start, duration - MIN_CLIP))
    length = min(length, duration - start)

    if length < MIN_CLIP:
        raise RuntimeError("Selected clip is too short")

    print("Gemini selection:", result)

    return start, length, result.get("reason", "")


def create_clip(video, output, start, length):
    print("Creating highlight clip...")

    run([
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", str(video),
        "-t", str(length),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(output)
    ])

    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError("Clip creation failed")


async def send_telegram(video):
    print("Sending clip to Telegram...")

    client = TelegramClient(
        StringSession(os.environ["TELEGRAM_SESSION"].strip()),
        int(os.environ["TELEGRAM_API_ID"]),
        os.environ["TELEGRAM_API_HASH"]
    )

    try:
        await client.connect()

        if not await client.is_user_authorized():
            raise RuntimeError("Telegram session is not authorized")

        channel = await client.get_entity("@kenn_auto_clips")

        result = await client.send_file(
            channel,
            str(video),
            caption="KENN AUTO CLIPS"
        )

        print("TELEGRAM DELIVERY SUCCESS")
        print("Message ID:", result.id)

        return True

    finally:
        await client.disconnect()


def process_batch(source):
    source = Path(source).resolve()

    if not source.is_file():
        raise FileNotFoundError(source)

    with tempfile.TemporaryDirectory(prefix="kenn_clip_") as temp:
        workdir = Path(temp)

        audio = workdir / "audio.mp3"
        contact = workdir / "contact.jpg"
        output = workdir / "kenn_highlight.mp4"

        duration = get_duration(source)

        if duration < MIN_CLIP:
            raise RuntimeError("Batch is shorter than 2 minutes")

        extract_audio(source, audio)

        create_contact_sheet(
            source, contact, duration, workdir
        )

        start, length, reason = ask_gemini(
            audio, contact, duration
        )

        create_clip(source, output, start, length)

        asyncio.run(send_telegram(output))

        # Delete original ONLY after successful Telegram delivery.
        source.unlink()

        print("SOURCE BATCH DELETED")
        print("PROCESSING COMPLETE")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python processor.py path/to/batch.mp4")
        sys.exit(1)

    process_batch(sys.argv[1])
