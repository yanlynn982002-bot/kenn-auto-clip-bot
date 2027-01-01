import os
from telethon import TelegramClient
from telethon.sessions import StringSession

from config import TELEGRAM_DESTINATION


async def send_clip(path, caption):
    api_id = int(os.environ["TELEGRAM_API_ID"])
    api_hash = os.environ["TELEGRAM_API_HASH"]
    session = os.environ["TELEGRAM_SESSION"]
    client = TelegramClient(StringSession(session), api_id, api_hash)
    await client.start()
    try:
        result = await client.send_file(
            TELEGRAM_DESTINATION,
            str(path),
            caption=caption,
            supports_streaming=True,
            video_note=False,
            force_document=False,
        )
        if not result:
            raise RuntimeError("Telegram did not confirm clip delivery")
    finally:
        await client.disconnect()
