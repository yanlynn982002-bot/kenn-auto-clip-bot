import json
import re
import subprocess
import time
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageDraw

from config import GEMINI_MODEL


def _run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _duration(path: Path) -> float:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                       check=True, capture_output=True, text=True)
    return float(p.stdout.strip())


def _make_audio(video: Path, work: Path) -> Path:
    out = work / "audio.mp3"
    _run(["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
          "-b:a", "48k", str(out)])
    return out


def _make_contact_sheets(video: Path, work: Path, duration: float):
    frames = work / "frames"
    frames.mkdir(exist_ok=True)
    # One frame every 60 seconds; enough visual context without creating huge prompts.
    paths = []
    t = 0
    while t < duration:
        out = frames / f"frame_{t:06d}.jpg"
        _run(["ffmpeg", "-y", "-ss", str(t), "-i", str(video), "-frames:v", "1",
              "-vf", "scale=240:-1", "-q:v", "6", str(out)])
        if out.exists() and out.stat().st_size:
            paths.append((t, out))
        t += 60
    sheets = []
    for start in range(0, len(paths), 36):
        chunk = paths[start:start + 36]
        tile_w, tile_h, cols = 240, 150, 6
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), "black")
        draw = ImageDraw.Draw(sheet)
        for i, (sec, p) in enumerate(chunk):
            im = Image.open(p).convert("RGB")
            x, y = (i % cols) * tile_w, (i // cols) * tile_h
            sheet.paste(im, (x, y))
            draw.rectangle((x, y + 125, x + tile_w, y + tile_h), fill="black")
            draw.text((x + 5, y + 128), f"{sec//60:02d}:{sec%60:02d}", fill="white")
        dest = work / f"contact_{len(sheets):02d}.jpg"
        sheet.save(dest, quality=80)
        sheets.append(dest)
    return sheets


def _json_from_response(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    return json.loads(text)


def choose_highlight(video: Path, work: Path):
    api_key = __import__("os").environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing")
    duration = _duration(video)
    if duration < 120:
        raise RuntimeError("Batch is shorter than 2 minutes; cannot make a valid highlight")
    audio = _make_audio(video, work)
    sheets = _make_contact_sheets(video, work, duration)
    client = genai.Client(api_key=api_key)
    uploaded = client.files.upload(file=str(audio))
    # Wait until Gemini finishes processing the uploaded audio.
    for _ in range(60):
        state = str(getattr(uploaded, "state", "ACTIVE")).upper()
        if "PROCESSING" not in state:
            break
        time.sleep(5)
        uploaded = client.files.get(name=uploaded.name)
    prompt = f"""You are selecting one genuine highlight from Kenn's YouTube livestream.
The supplied audio covers the complete batch (duration {duration:.1f} seconds). Images are a sparse visual contact sheet; timestamps are printed on each tile.
Choose exactly ONE continuous clip, duration 120 to 240 seconds, with the strongest emotional moment.
Priority signals: Kenn shouting, swearing, anger/frustration, intense reaction, excitement, shock, laughter, or a clearly expressive response. Prefer these over ordinary gameplay. Include enough lead-in and aftermath to make the moment understandable. Do not invent or exaggerate events. Avoid dead air and ordinary uneventful play.
Return ONLY JSON: {{"start_sec": number, "duration_sec": number, "reason": "brief factual reason"}}.
The start_sec must be relative to the beginning of this batch. Keep the entire clip within the batch. If there is no clear emotional moment, choose the most engaging genuine reaction; never fabricate one."""
    contents = [prompt, uploaded]
    for sheet in sheets:
        contents.append(Image.open(sheet))
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2),
    )
    data = _json_from_response(response.text or "")
    start = max(0.0, float(data["start_sec"]))
    clip_duration = min(240.0, max(120.0, float(data["duration_sec"])))
    if start + clip_duration > duration:
        start = max(0.0, duration - clip_duration)
    if start + clip_duration > duration + 0.5:
        raise RuntimeError("Gemini selected an invalid time range")
    return start, clip_duration, str(data.get("reason", "Selected highlight"))[:400]
