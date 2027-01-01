import asyncio
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from config import BATCH_DIR, CLIP_DIR, LOG_DIR, WORK_DIR
from processor import BatchProcessor
from recorder import record_live
from youtube_live import current_live


def main():
    for p in (WORK_DIR, BATCH_DIR, CLIP_DIR, LOG_DIR):
        p.mkdir(parents=True, exist_ok=True)
    live = current_live()
    if not live:
        print("KENN IS NOT LIVE. Exiting without recording.")
        return 0
    print(f"KENN IS LIVE: {live['title']} | {live['url']}")
    cookie_text = os.getenv("YOUTUBE_COOKIES", "")
    cookies = WORK_DIR / "youtube_cookies.txt"
    if cookie_text.strip():
        cookies.write_text(cookie_text, encoding="utf-8")
    else:
        raise RuntimeError("YOUTUBE_COOKIES secret is missing")

    processor = BatchProcessor()
    processor_thread = threading.Thread(target=lambda: asyncio.run(processor.worker()), daemon=True)
    processor_thread.start()
    # Wait until the processor event loop is ready before the recorder can enqueue segments.
    ready_deadline = time.monotonic() + 30
    while processor.loop is None and time.monotonic() < ready_deadline:
        time.sleep(0.1)
    if processor.loop is None:
        raise RuntimeError("Clip processor failed to start")
    stop_event = threading.Event()

    def enqueue(path):
        processor.enqueue(path)

    try:
        record_live(cookies, enqueue, stop_event)
    finally:
        processor.stop = True
        # Wait for the queue to drain. GitHub Actions still enforces its hard 6-hour job limit.
        processor_thread.join()
        cookies.unlink(missing_ok=True)

    if processor_thread.is_alive():
        print("ERROR: processor did not drain before the runner limit")
        return 2
    if processor.failed:
        print("ERROR: one or more batches failed; sources retained until runner ends")
        for batch, error in processor.failed:
            print(f"FAILED_BATCH={batch} ERROR={error}")
        return 3
    remaining = list(BATCH_DIR.glob("batch_*.ts"))
    if remaining:
        print(f"ERROR: {len(remaining)} source batches remain unprocessed")
        return 4
    print("ALL BATCHES DELIVERED. Job can close; Cloudflare will check live status again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
