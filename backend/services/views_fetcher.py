import logging
import re
from urllib.parse import parse_qs, urlparse
import httpx
from backend.config import RAPIDAPI_KEY, YOUTUBE_API_KEY

YOUTUBE_ID_PATTERNS = [
    re.compile(r"(?:v=|/shorts/|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})"),
]

def extract_youtube_video_id(url: str) -> str | None:
    if not url:
        return None
    for pat in YOUTUBE_ID_PATTERNS:
        m = pat.search(url)
        if m:
            return m.group(1)
    try:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return qs["v"][0][:11]
    except Exception:
        pass
    return None

async def fetch_youtube_views(url: str) -> tuple[bool, int | None, str]:
    video_id = extract_youtube_video_id(url)
    if not video_id:
        return False, None, "Could not extract YouTube video ID from URL."

    # 1. Use official YouTube Data API v3 if YOUTUBE_API_KEY is configured
    if YOUTUBE_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={"part": "statistics", "id": video_id, "key": YOUTUBE_API_KEY},
                )
                if resp.status_code == 200:
                    items = resp.json().get("items") or []
                    if items:
                        vc = items[0].get("statistics", {}).get("viewCount")
                        if vc is not None:
                            return True, int(vc), "Fetched via YouTube Data API"
        except Exception as e:
            logging.warning(f"YouTube Data API error for {video_id}: {e}")

    # 2. Free fallback: parse public YouTube page metadata (with consent cookie)
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "CONSENT=YES+cb.20210328-17-p0.en+FX+678; SOCS=CAI",
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.get(watch_url, headers=headers)
            if resp.status_code == 200:
                html_text = resp.text
                for pattern in (
                    r'"viewCount":"(\d+)"',
                    r'"interactionCount"\s+content="(\d+)"',
                    r'itemprop="interactionCount"\s+content="(\d+)"',
                ):
                    m = re.search(pattern, html_text)
                    if m:
                        return True, int(m.group(1)), "Fetched from YouTube"

            # 3. InnerTube player JSON fallback (bypasses HTML consent/layout differences)
            player_resp = await client.post(
                "https://www.youtube.com/youtubei/v1/player",
                headers={"Content-Type": "application/json", "User-Agent": headers["User-Agent"]},
                json={
                    "videoId": video_id,
                    "context": {
                        "client": {
                            "clientName": "WEB",
                            "clientVersion": "2.20240726.00.00",
                            "hl": "en",
                            "gl": "US",
                        }
                    },
                },
            )
            if player_resp.status_code == 200:
                vc = player_resp.json().get("videoDetails", {}).get("viewCount")
                if vc is not None and str(vc).isdigit():
                    return True, int(vc), "Fetched from YouTube"

            return (
                False,
                None,
                "Could not find view count on YouTube page (add YOUTUBE_API_KEY in Render for 100% reliability).",
            )
    except Exception as e:
        return False, None, f"YouTube fetch error: {e}"

async def fetch_tiktok_views(url: str) -> tuple[bool, int | None, str]:
    if not RAPIDAPI_KEY:
        return False, None, "RAPIDAPI_KEY is not configured in environment variables."

    api_url = "https://tiktok-scraper7.p.rapidapi.com/"
    headers = {
        "x-rapidapi-host": "tiktok-scraper7.p.rapidapi.com",
        "x-rapidapi-key": RAPIDAPI_KEY,
    }
    params = {"url": url, "hd": "1"}

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(api_url, headers=headers, params=params)
            if resp.status_code == 401 or resp.status_code == 403:
                return False, None, "RapidAPI key invalid or not subscribed to tiktok-scraper7."
            if resp.status_code == 429:
                return False, None, "RapidAPI rate/quota limit reached."
            if resp.status_code != 200:
                return False, None, f"TikTok API returned HTTP {resp.status_code}"

            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                msg = payload.get("msg") if isinstance(payload, dict) else None
                return False, None, msg or "TikTok video data not found in API response."

            for key in ("play_count", "views", "view_count"):
                val = data.get(key)
                if val is not None:
                    return True, int(val), "Fetched via TikTok Scraper7"

            stats = data.get("stats")
            if isinstance(stats, dict):
                for key in ("playCount", "play_count", "viewCount"):
                    val = stats.get(key)
                    if val is not None:
                        return True, int(val), "Fetched via TikTok Scraper7"

            return False, None, "View count field not found in TikTok API response."
    except Exception as e:
        return False, None, f"TikTok fetch error: {e}"

def _extract_facebook_post_id(url: str) -> str | None:
    if not url:
        return None
    for pat in (
        r"(pfbid[A-Za-z0-9]+)",
        r"/reel/(\d+)",
        r"/reels/(\d+)",
        r"/videos/(?:[^/]+/)?(\d+)",
        r"[?&]v=(\d+)",
        r"/posts/([^/?#]+)",
    ):
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None

def _find_view_count_in_dict(obj) -> int | None:
    if isinstance(obj, dict):
        for key in ("play_count", "video_view_count", "view_count", "views", "video_views", "playCount", "viewCount"):
            val = obj.get(key)
            if val is not None and str(val).isdigit():
                return int(val)
        for v in obj.values():
            found = _find_view_count_in_dict(v)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_view_count_in_dict(item)
            if found is not None:
                return found
    return None

async def fetch_facebook_views(url: str) -> tuple[bool, int | None, str]:
    if not RAPIDAPI_KEY:
        return False, None, "RAPIDAPI_KEY is not configured in environment variables."

    target_url = url
    post_id = _extract_facebook_post_id(target_url)

    # Resolve short links like fb.watch or /share/r/ if needed
    if not post_id:
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                r = await client.head(target_url)
                post_id = _extract_facebook_post_id(str(r.url))
        except Exception:
            pass

    if not post_id:
        return False, None, "Could not extract Facebook post/reel ID from URL."

    api_url = "https://facebook-scraper3.p.rapidapi.com/post"
    headers = {
        "x-rapidapi-host": "facebook-scraper3.p.rapidapi.com",
        "x-rapidapi-key": RAPIDAPI_KEY,
    }
    params = {"post_id": post_id}

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(api_url, headers=headers, params=params)
            if resp.status_code in (401, 403):
                return False, None, "RapidAPI key invalid or not subscribed to facebook-scraper3."
            if resp.status_code == 429:
                return False, None, "RapidAPI rate/quota limit reached."
            if resp.status_code != 200:
                return False, None, f"Facebook API returned HTTP {resp.status_code}"

            payload = resp.json()
            views = _find_view_count_in_dict(payload)
            if views is not None:
                return True, views, "Fetched via Facebook Scraper3"

            return False, None, "View count not returned for this Facebook post/reel (Facebook may not expose views on this post type)."
    except Exception as e:
        return False, None, f"Facebook fetch error: {e}"

async def fetch_video_views(url: str, platform: str | None = None) -> tuple[bool, int | None, str]:
    """
    Retrieves live view count for a submitted video URL.
    Returns (success, views_int_or_none, message).
    """
    p = (platform or "").lower().strip()
    u = (url or "").lower().strip()

    if "youtube" in p or "youtu.be" in u or "youtube.com" in u:
        return await fetch_youtube_views(url)

    if "tiktok" in p or "tiktok.com" in u:
        return await fetch_tiktok_views(url)

    if "facebook" in p or p == "fb" or "facebook.com" in u or "fb.watch" in u or "fb.com" in u:
        return await fetch_facebook_views(url)

    plat_label = platform.title() if platform else "This platform"
    return (
        False,
        None,
        f"Auto-fetch is not configured for {plat_label} yet. Please enter views manually.",
    )
