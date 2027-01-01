import os
from pathlib import Path

CHANNEL_ID = "UCww7AvmFMDVL1sDM4dcsHbQ"
CHANNEL_URL = "https://www.youtube.com/@kennethhein5682/live"
TELEGRAM_DESTINATION = "@kenn_auto_clips"
RECORD_SECONDS = 5 * 60 * 60 + 30 * 60
TARGET_BATCH_BYTES = 2 * 1024 * 1024 * 1024
# Used only if yt-dlp cannot report a bitrate. Real segment sizes will vary.
FALLBACK_BITRATE_KBPS = 8000
MAX_JOB_SECONDS = 6 * 60 * 60
WORK_DIR = Path(os.getenv("WORK_DIR", "work"))
BATCH_DIR = WORK_DIR / "batches"
CLIP_DIR = WORK_DIR / "clips"
LOG_DIR = WORK_DIR / "logs"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
