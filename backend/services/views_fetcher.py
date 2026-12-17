import logging
import re
from urllib.parse import parse_qs, urlparse
import httpx
from backend.config import APIFY_TOKEN, YOUTUBE_API_KEY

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
                "Could not fetch YouTube views. Please enter manually.",
            )
    except httpx.TimeoutException:
        return False, None, "YouTube fetch timed out. Please try again."
    except Exception as e:
        detail = str(e).strip() or type(e).__name__
        return False, None, f"YouTube fetch error: {detail}"

async def _run_apify_actor(actor_id: str, payload: dict, platform_label: str, source_label: str) -> tuple[bool, int | None, str]:
    if not APIFY_TOKEN:
        return False, None, "APIFY_TOKEN is not configured in environment variables."

    api_url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            resp = await client.post(api_url, params={"token": APIFY_TOKEN}, json=payload)
            if resp.status_code in (401, 403):
                return False, None, "Apify token invalid or unauthorized."
            if resp.status_code == 402:
                return False, None, "Apify free monthly credit limit reached."
            if resp.status_code not in (200, 201):
                return False, None, f"{platform_label} API returned HTTP {resp.status_code}"

            items = resp.json()
            if not isinstance(items, list) or not items:
                return False, None, f"Could not fetch {platform_label} views. Please enter manually."

            first_item = items[0]
            if isinstance(first_item, dict) and first_item.get("error"):
                err_msg = str(first_item.get("error"))
                if err_msg.lower() not in ("true", "false"):
                    return False, None, err_msg
                if first_item.get("message"):
                    return False, None, str(first_item["message"])

            views = _find_view_count_in_dict(first_item)
            if views is not None:
                return True, views, source_label

            return False, None, f"Could not fetch {platform_label} views. Please enter manually."
    except httpx.TimeoutException:
        return False, None, f"{platform_label} fetch timed out. Please try again."
    except Exception as e:
        detail = str(e).strip() or type(e).__name__
        return False, None, f"{platform_label} fetch error: {detail}"

async def fetch_tiktok_views(url: str) -> tuple[bool, int | None, str]:
    target_url = url.strip()
    if any(short in target_url.lower() for short in ("vm.tiktok.com", "vt.tiktok.com", "/t/")):
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                r = await client.get(target_url, headers={"User-Agent": "Mozilla/5.0"})
                resolved = str(r.url).split("?")[0]
                if "tiktok.com/" in resolved and "/video/" in resolved:
                    target_url = resolved
        except Exception:
            pass

    return await _run_apify_actor(
        "clockworks~tiktok-scraper",
        {"postURLs": [target_url], "resultsPerPage": 1},
        "TikTok",
        "Fetched via Apify TikTok Scraper",
    )

def _find_view_count_in_dict(obj) -> int | None:
    if isinstance(obj, dict):
        for key in (
            "videoPlayCount",
            "videoViewCount",
            "viewsCount",
            "play_count",
            "video_play_count",
            "ig_play_count",
            "video_view_count",
            "view_count",
            "views",
            "video_views",
            "playCount",
            "viewCount",
        ):
            val = obj.get(key)
            if val is not None and not isinstance(val, bool) and str(val).isdigit():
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
    clean_url = url.strip()

    # Resolve /share/v/, /share/r/, and fb.watch links to canonical Reel/Video URLs
    if any(s in clean_url.lower() for s in ("/share/", "fb.watch")):
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                r = await client.get(
                    clean_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                )
                resolved = str(r.url)
                if "facebook.com" in resolved:
                    clean_url = resolved
        except Exception:
            pass

    clean_url = clean_url.replace("://web.facebook.com", "://www.facebook.com").replace("://m.facebook.com", "://www.facebook.com")
    if "?" in clean_url and "v=" not in clean_url:
        clean_url = clean_url.split("?")[0]

    if "/reel/" in clean_url.lower() or "/reels/" in clean_url.lower():
        ok, views, msg = await _run_apify_actor(
            "apify~facebook-reels-scraper",
            {"startUrls": [{"url": clean_url}], "resultsLimit": 1},
            "Facebook",
            "Fetched via Apify Facebook Reels Scraper",
        )
        if ok:
            return ok, views, msg

    return await _run_apify_actor(
        "apify~facebook-posts-scraper",
        {"startUrls": [{"url": clean_url}], "resultsLimit": 1},
        "Facebook",
        "Fetched via Apify Facebook Scraper",
    )

async def fetch_instagram_views(url: str) -> tuple[bool, int | None, str]:
    clean_url = url.split("?")[0].strip()
    return await _run_apify_actor(
        "apify~instagram-scraper",
        {"directUrls": [clean_url], "resultsType": "posts", "resultsLimit": 1},
        "Instagram",
        "Fetched via Apify Instagram Scraper",
    )

async def fetch_twitter_views(url: str) -> tuple[bool, int | None, str]:
    clean_url = url.strip()
    m = re.search(r"https?://(?:www\.)?(?:twitter\.com|x\.com)/([^/]+/status/(\d+))", clean_url, re.IGNORECASE)
    if m:
        clean_url = f"https://x.com/{m.group(1)}"
        tweet_id = m.group(2)
        ok, views, msg = await _run_apify_actor(
            "kaitoeasyapi~twitter-x-data-tweet-scraper-pay-per-result-cheapest",
            {"tweetIDs": [tweet_id]},
            "Twitter / X",
            "Fetched via Apify Twitter Scraper",
        )
        if ok:
            return ok, views, msg

    return await _run_apify_actor(
        "apidojo~twitter-scraper-lite",
        {"startUrls": [clean_url], "maxItems": 1},
        "Twitter / X",
        "Fetched via Apify Twitter Scraper",
    )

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

    if "instagram" in p or p == "ig" or "instagram.com" in u:
        return await fetch_instagram_views(url)

    if "twitter" in p or p == "x" or "twitter.com" in u or "x.com" in u:
        return await fetch_twitter_views(url)

    plat_label = platform.title() if platform else "This platform"
    return (
        False,
        None,
        f"Auto-fetch is not configured for {plat_label} yet. Please enter views manually.",
    )
