"""Reddit 抓取器（用公開 JSON 端點，不需要帳號或 API key）。

注意：
- Reddit 對沒帶合理 User-Agent 的請求很兇，很容易吃 429。我們的 User-Agent
  在 config.py 裡寫得很明確。
- 即使如此，偶爾還是會被限流。被擋不是壞掉，下次抓就好，所以錯誤訊息
  會講清楚是限流而不是失效。
- 自貼文（self post）的內文 feed 就給了，直接封存；外連貼文才需要另外抓原站。
"""

from __future__ import annotations

import json

from .. import http
from ..sources import Source
from .base import FetchResult, RawItem, clean_text, to_utc_iso

LISTING = "top"
TIMEFRAME = "week"


def fetch(source: Source, limit: int = 25) -> FetchResult:
    subreddit = source.url.strip().lstrip("r/").strip("/")
    url = f"https://www.reddit.com/r/{subreddit}/{LISTING}.json"

    try:
        resp = http.get(url, headers={"Accept": "application/json"})
    except Exception as e:
        return FetchResult(ok=False, error=f"連不上：{type(e).__name__}: {e}")

    if resp.status_code == 429:
        return FetchResult(ok=False, error="Reddit 限流（429）。等一下再抓就好，來源沒壞。")
    if resp.status_code == 404:
        return FetchResult(ok=False, error=f"找不到 r/{subreddit}，名稱拼錯或版被關了")
    if resp.status_code == 403:
        return FetchResult(ok=False, error=f"r/{subreddit} 是私人版或已封鎖")
    if resp.status_code >= 400:
        return FetchResult(ok=False, error=f"HTTP {resp.status_code}")

    try:
        payload = resp.json()
    except json.JSONDecodeError:
        return FetchResult(ok=False, error="回應不是 JSON，通常代表被 Reddit 擋去看驗證頁了")

    children = payload.get("data", {}).get("children", [])
    if not children:
        return FetchResult(ok=False, error="這個版本週沒有貼文，或回應是空的")

    items = []
    for child in children[:limit]:
        d = child.get("data", {})
        if d.get("stickied"):          # 置頂公告通常不是我們要的
            continue
        item = _post_to_item(d)
        if item:
            items.append(item)

    return FetchResult(ok=True, items=items)


def _post_to_item(d: dict) -> RawItem | None:
    permalink = d.get("permalink")
    title = clean_text(d.get("title"), 400)
    if not permalink or not title:
        return None

    comments_url = f"https://www.reddit.com{permalink}"
    is_self = bool(d.get("is_self"))
    # 外連貼文：url 指向原文；自貼文：url 就是討論串本身
    target = comments_url if is_self else (d.get("url_overridden_by_dest") or d.get("url") or comments_url)

    selftext = d.get("selftext") or ""
    content_html = None
    if is_self and selftext.strip():
        paragraphs = [p.strip() for p in selftext.split("\n\n") if p.strip()]
        content_html = "".join(f"<p>{_escape(p)}</p>" for p in paragraphs)

    thumb = d.get("thumbnail")
    if thumb and not str(thumb).startswith("http"):
        thumb = None

    return RawItem(
        guid=str(d.get("name") or permalink),
        url=target,
        title=title,
        author=clean_text(d.get("author"), 80),
        published_at=to_utc_iso(d.get("created_utc")),
        summary=clean_text(selftext, 800) if selftext else None,
        image_url=thumb,
        score=d.get("score"),
        comments=d.get("num_comments"),
        comments_url=comments_url,
        content_html=content_html,
    )


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))


__all__ = ["fetch"]
