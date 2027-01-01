import asyncio
import os
import tempfile
import threading
from pathlib import Path

from config import CLIP_DIR, WORK_DIR
from highlight import choose_highlight
from telegram_delivery import send_clip


class BatchProcessor:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.pending = set()
        self.failed = []
        self.stop = False
        self.loop = None
        self.pending_lock = threading.Lock()

    def enqueue(self, path: Path):
        path = Path(path).resolve()
        if not path.exists():
            return
        with self.pending_lock:
            if path in self.pending:
                return
            self.pending.add(path)
        if self.loop is None:
            with self.pending_lock:
                self.pending.discard(path)
            raise RuntimeError("Processor event loop is not ready")
        self.loop.call_soon_threadsafe(self.queue.put_nowait, path)
        print(f"QUEUE: {path.name} ({path.stat().st_size / (1024**3):.2f} GiB)")

    async def worker(self):
        self.loop = asyncio.get_running_loop()
        while not self.stop or not self.queue.empty():
            try:
                batch = await asyncio.wait_for(self.queue.get(), timeout=2)
            except asyncio.TimeoutError:
                continue
            try:
                last_error = None
                for attempt in range(1, 4):
                    try:
                        await asyncio.to_thread(self.process_one, batch)
                        last_error = None
                        break
                    except Exception as exc:
                        last_error = exc
                        print(f"RETRY {attempt}/3 failed for {batch.name}: {exc}")
                        if attempt < 3:
                            await asyncio.sleep(20)
                if last_error is not None:
                    self.failed.append((str(batch), str(last_error)))
                    print(f"PROCESSING FAILED; source retained: {batch.name}: {last_error}")
            finally:
                with self.pending_lock:
                    self.pending.discard(batch)
                self.queue.task_done()

    def process_one(self, batch: Path):
        CLIP_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="kenn-clip-") as temp:
            work = Path(temp)
            start, duration, reason = choose_highlight(batch, work)
            clip = CLIP_DIR / f"{batch.stem}_highlight.mp4"
            subprocess_cmd = [
                "ffmpeg", "-y", "-ss", str(start), "-i", str(batch), "-t", str(duration),
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy", "-c:a", "aac",
                "-movflags", "+faststart", str(clip),
            ]
            import subprocess
            subprocess.run(subprocess_cmd, check=True, capture_output=True)
            if not clip.exists() or clip.stat().st_size < 100_000:
                raise RuntimeError("FFmpeg produced an empty or invalid clip")
            caption = (
                f"🔥 KENN HIGHLIGHT\n"
                f"{reason}\n\n"
                f"Source: {batch.stem}"
            )
            asyncio.run(send_clip(clip, caption))
            # Delete original only after Telegram send returns successfully.
            batch.unlink()
            clip.unlink(missing_ok=True)
            print(f"DELIVERED AND SOURCE DELETED: {batch.name}")
