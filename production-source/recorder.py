import csv
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from config import (
    BATCH_DIR, CHANNEL_URL, FALLBACK_BITRATE_KBPS, RECORD_SECONDS,
    TARGET_BATCH_BYTES,
)


def _run_json(cmd):
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def _yt_dlp_base(cookies: Path):
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--js-runtimes", "node",
           "--extractor-args", "youtube:formats=duplicate,missing_pot;player-client=web,default"]
    if cookies.exists() and cookies.stat().st_size:
        cmd += ["--cookies", str(cookies)]
    return cmd


def _get_stream_url(cookies: Path):
    base = _yt_dlp_base(cookies)
    info = _run_json(base + ["-J", "-f", "best[height<=1080][protocol=m3u8]/best[height<=1080]/best", CHANNEL_URL])
    # Select the actual HLS URL when possible. The yt-dlp cookie-authenticated extraction
    # provides a short-lived signed URL for FFmpeg.
    formats = info.get("requested_formats") or [info]
    chosen = next((f for f in formats if f.get("protocol") == "m3u8_native" or f.get("protocol") == "m3u8"), None)
    if not chosen:
        chosen = next((f for f in formats if f.get("url")), None)
    if not chosen or not chosen.get("url"):
        raise RuntimeError("yt-dlp could not obtain a playable stream URL")
    bitrate = float(chosen.get("tbr") or info.get("tbr") or FALLBACK_BITRATE_KBPS)
    headers = chosen.get("http_headers") or info.get("http_headers") or {}
    # Preserve yt-dlp's authenticated request headers when FFmpeg fetches the
    # signed HLS playlist and its media segments.
    header_text = "".join(
        f"{str(key)}: {str(value)}\\r\\n"
        for key, value in headers.items()
        if "\\r" not in str(key) and "\\n" not in str(key)
        and "\\r" not in str(value) and "\\n" not in str(value)
    )
    return chosen["url"], bitrate, info.get("title", "Kenn Live"), header_text


def _segment_seconds(bitrate_kbps: float) -> int:
    # FFmpeg's segment muxer rotates by duration, not file size. Estimate duration from
    # the selected stream bitrate; variable bitrate means actual files may differ from 2GB.
    seconds = TARGET_BATCH_BYTES * 8 / (max(500.0, bitrate_kbps) * 1000)
    return max(300, int(seconds))


def _watch_closed_segments(csv_path: Path, stop_event: threading.Event, callback):
    sent = set()
    while not stop_event.is_set() or csv_path.exists():
        if csv_path.exists():
            try:
                with csv_path.open(newline="", encoding="utf-8") as f:
                    rows = list(csv.reader(f))
                # FFmpeg appends a row only after a segment is closed.
                for row in rows:
                    if not row:
                        continue
                    name = row[0]
                    candidate = Path(name)
                    if not candidate.is_absolute():
                        local_candidate = (csv_path.parent / candidate)
                        candidate = local_candidate if local_candidate.exists() else candidate
                    path = candidate.resolve()
                    if path.exists() and path not in sent:
                        sent.add(path)
                        callback(path)
            except (OSError, csv.Error):
                pass
        if stop_event.is_set():
            # After ffmpeg exits, one final CSV read is sufficient.
            break
        time.sleep(3)


def record_live(cookies: Path, enqueue_callback, stop_event: threading.Event):
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    stream_url, bitrate, title, request_headers = _get_stream_url(cookies)
    segment_seconds = _segment_seconds(bitrate)
    csv_path = BATCH_DIR / "segments.csv"
    output_pattern = str(BATCH_DIR / "batch_%04d.ts")
    ffmpeg = [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
        "-rw_timeout", "15000000",
        *(["-headers", request_headers] if request_headers else []),
        "-i", stream_url,
        "-t", str(RECORD_SECONDS), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
        "-f", "segment", "-segment_format", "mpegts",
        "-segment_time", str(segment_seconds), "-reset_timestamps", "1",
        "-segment_list", str(csv_path), "-segment_list_type", "csv",
        output_pattern,
    ]
    print(f"RECORDING: {title}")
    print(f"Selected bitrate: {bitrate:.0f} kbps; estimated batch duration: {segment_seconds}s")
    print("NOTE: 2GB is an estimated target; variable bitrate can make segment sizes differ.")
    proc = subprocess.Popen(ffmpeg)
    watcher_stop = threading.Event()
    watcher = threading.Thread(target=_watch_closed_segments,
                               args=(csv_path, watcher_stop, enqueue_callback), daemon=True)
    watcher.start()
    start = time.monotonic()
    try:
        while proc.poll() is None:
            if stop_event.wait(5):
                proc.terminate()
                break
            if time.monotonic() - start >= RECORD_SECONDS:
                break
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    finally:
        watcher_stop.set()
        watcher.join(timeout=10)
    # Final segment is not necessarily present in the CSV until the muxer closes.
    for path in sorted(BATCH_DIR.glob("batch_*.ts")):
        if path.is_file() and path.stat().st_size > 2_000_000:
            enqueue_callback(path)
    if proc.returncode not in (0, None):
        raise RuntimeError(f"FFmpeg recorder exited with code {proc.returncode}")
    print("RECORDING STOPPED; draining remaining local batches")
