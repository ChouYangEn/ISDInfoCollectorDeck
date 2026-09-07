"""RSS / Atom 抓取器。

用 requests 拿原始 bytes 再交給 feedparser 解析（而不是讓 feedparser 自己連網），
這樣才能套用我們的 User-Agent、限速、還有 ETag / If-Modified-Since 條件式請求。
條件式請求很重要：內容沒更新時對方回 304，我們什麼都不用下載。
"""

from __future__ import annotations

import feedparser

from .. import config, http
from ..sources import Source
from .base import FetchResult, RawItem, clean_text, to_utc_iso


def fetch(source: Source, limit: int = 40) -> FetchResult:
    headers = {"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8"}
    if source.etag:
        headers["If-None-Match"] = source.etag
    if source.last_modified:
        headers["If-Modified-Since"] = source.last_modified

    try:
        resp = http.get(source.url, headers=headers)
    except Exception as e:
        return FetchResult(ok=False, error=f"連不上：{type(e).__name__}: {e}")

    if resp.status_code == 304:
        return FetchResult(ok=True, not_modified=True, items=[])

    if resp.status_code >= 400:
        return FetchResult(
            ok=False,
            error=f"HTTP {resp.status_code}"
            + (" — 這個 feed 網址可能已經失效或搬家了" if resp.status_code == 404 else ""),
        )

    parsed = feedparser.parse(resp.content)

    # bozo=1 通常只是 XML 有小瑕疵，feedparser 還是解得出東西，不用管。
    #
    # 「沒有項目」要分兩種情況，以前混在一起當成失敗，是錯的：
    #
    #   a) parsed.version 有值 → 這確實是一份合法的 feed，只是現在是空的。
    #      arXiv 週末不出刊（feed 裡明寫 <skipDays>Saturday Sunday</skipDays>），
    #      低產量的部落格也可能好幾週沒東西。這不是壞掉，回 ok 就好，
    #      否則來源會被塗紅、doctor 也會謊報，害你去修一個沒壞的網址。
    #
    #   b) parsed.version 是空字串 → 根本沒解析成 feed。對方回的是 HTML
    #      （網站改版、feed 搬家、被丟到登入頁），這才是真的要修。
    if not parsed.entries:
        if parsed.version:
            return FetchResult(
                ok=True,
                items=[],
                etag=resp.headers.get("ETag"),
                last_modified=resp.headers.get("Last-Modified"),
            )
        reason = getattr(parsed, "bozo_exception", None)
        return FetchResult(
            ok=False,
            error=f"這不是一份 feed{f'（{reason}）' if reason else ''}，"
                  f"對方回的是 {resp.headers.get('Content-Type', '?')}，"
                  f"開頭：{resp.text[:100]!r}",
        )

    items = [_entry_to_item(e) for e in parsed.entries[:limit]]
    return FetchResult(
        ok=True,
        items=[i for i in items if i is not None],
        etag=resp.headers.get("ETag"),
        last_modified=resp.headers.get("Last-Modified"),
    )


def _entry_to_item(entry) -> RawItem | None:
    url = entry.get("link") or entry.get("id")
    title = clean_text(entry.get("title"), 400)
    if not url or not title:
        return None

    published = to_utc_iso(
        entry.get("published_parsed")
        or entry.get("updated_parsed")
        or entry.get("published")
        or entry.get("updated")
    )

    # 摘要：優先 summary，其次 content
    summary = entry.get("summary")
    content_html = None
    contents = entry.get("content") or []
    if contents:
        content_html = contents[0].get("value")
        if not summary:
            summary = content_html

    return RawItem(
        guid=str(entry.get("id") or url),
        url=url,
        title=title,
        author=clean_text(entry.get("author"), 120),
        published_at=published,
        summary=_strip_html(summary),
        image_url=_find_image(entry),
        content_html=content_html,
    )


def _strip_html(value: str | None, limit: int = 1200) -> str | None:
    if not value:
        return None
    import re
    text = re.sub(r"<[^>]+>", " ", value)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                .replace("&#39;", "'"))
    return clean_text(text, limit)


def _find_image(entry) -> str | None:
    for thumb in entry.get("media_thumbnail") or []:
        if thumb.get("url"):
            return thumb["url"]
    for media in entry.get("media_content") or []:
        if media.get("url"):
            return media["url"]
    for link in entry.get("links") or []:
        if str(link.get("type", "")).startswith("image/") and link.get("href"):
            return link["href"]
    return None


__all__ = ["fetch"]
