"""把整篇文章的正文從網頁裡挖出來，存成你自己的副本。

這是整個系統你最在意的那件事：連結會失效、文章會下架、網站會收掉，
但只要抓下來過一次，那份文字就永遠在你的 data/newsdesk.db 裡。

用 trafilatura 做正文萃取（去掉導覽列、廣告、推薦區塊，只留文章本體）。
擷取結果分成幾種狀態，UI 上會誠實顯示，不會假裝有全文：
    ok       正文抓到了
    skipped  來源設定 full_text: false，或 feed 本身已附完整內容
    blocked  robots.txt 不允許，或對方回 403 / 付費牆
    failed   連不上、逾時、萃取不出東西
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import trafilatura

from . import config, http


@dataclass
class Extraction:
    status: str                     # ok | blocked | failed | skipped
    text: str | None = None
    html: str | None = None
    word_count: int = 0
    error: str | None = None
    title: str | None = None
    author: str | None = None
    published_at: str | None = None


# 這些網域抓全文沒意義（PDF、影片、商店頁），直接跳過省時間
SKIP_DOMAINS = {
    "arxiv.org", "youtube.com", "youtu.be", "twitter.com", "x.com",
    "store.steampowered.com", "itch.io", "reddit.com", "www.reddit.com",
    "i.redd.it", "v.redd.it", "imgur.com", "github.com",
}

PAYWALL_HINTS = re.compile(
    r"(subscribe to (continue|read)|訂閱後繼續閱讀|本文為訂閱會員專屬|"
    r"become a (member|subscriber)|付費文章|會員專屬內容)",
    re.IGNORECASE,
)


def extract(url: str, *, fallback_html: str | None = None) -> Extraction:
    """抓一個網址的正文。fallback_html 是 feed 已經給的內容，抓不到時拿來墊底。"""

    host = http.domain_of(url)
    if host in SKIP_DOMAINS or host.removeprefix("www.") in SKIP_DOMAINS:
        return _from_fallback(fallback_html, "skipped", f"{host} 不適合抓全文")

    if not http.robots_allows(url):
        return _from_fallback(fallback_html, "blocked", "對方的 robots.txt 不允許抓這頁")

    try:
        resp = http.get(url, timeout=config.HTTP_TIMEOUT)
    except PermissionError as e:
        return _from_fallback(fallback_html, "blocked", str(e))
    except Exception as e:
        return _from_fallback(fallback_html, "failed", f"{type(e).__name__}: {e}")

    if resp.status_code in (401, 402, 403):
        return _from_fallback(fallback_html, "blocked",
                              f"HTTP {resp.status_code}（付費牆或擋爬蟲）")
    if resp.status_code >= 400:
        return _from_fallback(fallback_html, "failed", f"HTTP {resp.status_code}")

    ctype = resp.headers.get("Content-Type", "")
    if "html" not in ctype and "xml" not in ctype:
        return _from_fallback(fallback_html, "skipped", f"不是網頁（{ctype or '未知型態'}）")

    try:
        text = trafilatura.extract(
            resp.text,
            url=url,
            include_comments=False,
            include_tables=True,
            favor_recall=True,
        )
        html = trafilatura.extract(
            resp.text,
            url=url,
            include_comments=False,
            include_tables=True,
            favor_recall=True,
            output_format="html",
        )
    except Exception as e:
        return _from_fallback(fallback_html, "failed", f"萃取失敗：{type(e).__name__}: {e}")

    if not text or len(text.strip()) < 120:
        # 太短通常代表：整頁是 JS 動態載入的，或撞到付費牆
        note = "抓到的正文太短"
        if text and PAYWALL_HINTS.search(text):
            return _from_fallback(fallback_html, "blocked", "看起來是付費牆，只拿到前言")
        return _from_fallback(fallback_html, "failed", note)

    if PAYWALL_HINTS.search(text[:1500]):
        meta = _metadata(resp.text, url)
        return Extraction(status="blocked", text=text.strip(), html=html,
                          word_count=_count_words(text),
                          error="頁面含付費牆提示，存下來的可能只有前段",
                          **meta)

    meta = _metadata(resp.text, url)
    return Extraction(status="ok", text=text.strip(), html=html,
                      word_count=_count_words(text), **meta)


def _metadata(raw_html: str, url: str) -> dict:
    """順手把網頁自己標的標題、作者、日期撈出來，通常比 feed 準。"""
    try:
        md = trafilatura.extract_metadata(raw_html, default_url=url)
    except Exception:
        return {"title": None, "author": None, "published_at": None}
    if md is None:
        return {"title": None, "author": None, "published_at": None}
    return {
        "title": (md.title or None),
        "author": (md.author or None),
        "published_at": (md.date or None),
    }


def _from_fallback(fallback_html: str | None, status: str, error: str) -> Extraction:
    """抓不到原站正文時，把 feed 自帶的內容當成封存副本，總比什麼都沒有好。"""
    if not fallback_html:
        return Extraction(status=status, error=error)
    text = re.sub(r"<[^>]+>", " ", fallback_html)
    text = " ".join(text.split())
    if len(text) < 60:
        return Extraction(status=status, error=error)
    return Extraction(
        status=status,
        text=text,
        html=fallback_html,
        word_count=_count_words(text),
        error=f"{error}；已改存 feed 自帶的內容",
    )


def _count_words(text: str) -> int:
    """中英文混排的字數。CJK 一個字算一個，英文照空白切。"""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]", text))
    latin = len(re.findall(r"[A-Za-z0-9]+", text))
    return cjk + latin
