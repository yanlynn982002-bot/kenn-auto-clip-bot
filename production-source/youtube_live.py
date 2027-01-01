import os
import re
import urllib.request
import xml.etree.ElementTree as ET

from config import CHANNEL_ID

RSS_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3/videos"


def _get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 KENN-AUTO-CLIP/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def current_live():
    """Return the current live video dict, or None. Uses RSS IDs + videos.list (1 quota unit)."""
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY is missing")
    root = ET.fromstring(_get(RSS_URL))
    ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    ids = []
    for entry in root.findall("atom:entry", ns):
        vid = entry.findtext("yt:videoId", default="", namespaces=ns)
        if vid:
            ids.append(vid)
    if not ids:
        return None
    import urllib.parse
    query = urllib.parse.urlencode({"part": "snippet,liveStreamingDetails", "id": ",".join(ids[:15]), "key": key})
    data = __import__("json").loads(_get(f"{YOUTUBE_API}?{query}"))
    for item in data.get("items", []):
        snippet = item.get("snippet", {})
        live = item.get("liveStreamingDetails", {})
        if snippet.get("channelId") == CHANNEL_ID and (
            snippet.get("liveBroadcastContent") == "live" or
            (live.get("actualStartTime") and not live.get("actualEndTime"))
        ):
            return {
                "video_id": item["id"],
                "title": snippet.get("title", "Kenn Live"),
                "url": f"https://www.youtube.com/watch?v={item['id']}",
            }
    return None


if __name__ == "__main__":
    print(current_live() or {"live": False})
