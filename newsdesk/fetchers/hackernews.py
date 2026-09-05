"""Hacker News 抓取器（用 Algolia 提供的官方公開搜尋 API，免金鑰）。

比起爬 news.ycombinator.com 的 HTML，這個端點是 HN 官方合作、
文件公開、明確歡迎程式化使用的，所以用它。

source.url 可以是：
  frontpage          最近 24 小時、100 分以上
  points:200         自訂分數門檻
  query:llm          關鍵字追蹤（例如一直盯著某個題目）
"""

from __future__ import annotations

import json

from .. import http
from ..sources import Source
from .base import FetchResult, RawItem, clean_text, to_utc_iso

API = "https://hn.algolia.com/api/v1/search_by_date"


def fetch(source: Source, limit: int = 30) -> FetchResult:
    spec = (source.url or "frontpage").strip()
    params = {"tags": "story", "hitsPerPage": str(limit)}

    if spec.startswith("query:"):
        params["query"] = spec[len("query:"):].strip()
        params["numericFilters"] = "points>20"
    elif spec.startswith("points:"):
        try:
            threshold = int(spec[len("points:"):])
        except ValueError:
            threshold = 100
        params["numericFilters"] = f"points>{threshold}"
    else:
        params["numericFilters"] = "points>100"

    url = API + "?" + "&".join(f"{k}={_q(v)}" for k, v in params.items())

    try:
        resp = http.get(url, headers={"Accept": "application/json"})
    except Exception as e:
        return FetchResult(ok=False, error=f"連不上：{type(e).__name__}: {e}")

    if resp.status_code >= 400:
        return FetchResult(ok=False, error=f"HTTP {resp.status_code}")

    try:
        payload = resp.json()
    except json.JSONDecodeError:
        return FetchResult(ok=False, error="回應不是 JSON")

    items = []
    for hit in payload.get("hits", []):
        object_id = hit.get("objectID")
        title = clean_text(hit.get("title"), 400)
        if not object_id or not title:
            continue
        hn_url = f"https://news.ycombinator.com/item?id={object_id}"
        story_url = hit.get("url") or hn_url

        story_text = hit.get("story_text")
        content_html = story_text if story_text else None

        items.append(RawItem(
            guid=f"hn:{object_id}",
            url=story_url,
            title=title,
            author=clean_text(hit.get("author"), 80),
            published_at=to_utc_iso(hit.get("created_at")),
            summary=clean_text(story_text, 800) if story_text else None,
            score=hit.get("points"),
            comments=hit.get("num_comments"),
            comments_url=hn_url,
            content_html=content_html,
        ))

    if not items:
        return FetchResult(ok=False, error="這個條件下沒有符合的貼文（分數門檻可能設太高）")

    return FetchResult(ok=True, items=items)


def _q(value: str) -> str:
    from urllib.parse import quote
    return quote(str(value), safe="")


__all__ = ["fetch"]
