"""Reddit 抓取器。

為什麼不用 /top.json：
    Reddit 從 2023 年起把未登入的 `.json` 端點鎖掉了。現在 www.reddit.com 的
    `.json` 一律回 403，old.reddit.com 的 `.json` 更陰險 —— 回 200 但內容是
    一頁 HTML 阻擋頁，程式會以為自己拿到資料。
    還活著的只剩公開的 Atom feed（網址結尾 /.rss），不需要帳號也不需要 key。

代價是 Atom feed 沒有分數與留言數，所以 Reddit 來的文章在清單上不會顯示
「N 分」。要拿回這些欄位就得去申請 Reddit OAuth app、走 authenticated API，
那是另一個層級的複雜度（要存 client secret、要換 token、要處理過期），
對一個本機單人工具不划算。

限流：
    未登入的 Reddit 是以 IP 計算的，而且很兇 —— 實測即使兩次請求隔 12 秒
    還是可能吃 429。所以這裡不吃 http.throttle 的通用間隔，自己用一把鎖把
    所有 Reddit 請求排成一列，彼此至少隔 MIN_GAP 秒，並且限流時退避重試
    一次。這也是為什麼 sources 設定裡的 subreddit 不要放太多 —— 每多一個，
    整輪抓取就多等十幾秒，而且更容易全部被擋。

    額度用完不一定回 429：實測額度歸零後 Reddit 會回 403（回應仍帶
    `x-ratelimit-remaining: 0.0`），不是真的說這個版是私人版或被封鎖。
    所以判斷限流時兩種狀態碼都要認，見 `_is_ratelimited`——不然這種
    暫時性的額度問題會被誤判成永久性的「版被封鎖」，在介面上留一個
    看起來像壞掉、但其實下一輪就會自己好的紅色警告。
"""

from __future__ import annotations

import re
import threading
import time

import feedparser

from .. import http
from ..sources import Source
from .base import FetchResult, RawItem, clean_text, to_utc_iso

LISTING = "top"
TIMEFRAME = "week"

# 兩次 Reddit 請求之間至少隔幾秒。再短就等著吃 429。
MIN_GAP = 10.0
# 吃到 429 之後退避多久再試一次。只重試一次，不要一直敲人家。
BACKOFF = 25.0

_gate = threading.Lock()
_last_hit = 0.0

# 從 Atom 內容尾巴那串 [link] [comments] 裡把外連網址挖出來
_LINK_RE = re.compile(r'<a\s+href="([^"]+)"[^>]*>\s*\[link\]\s*</a>', re.I)


def _is_ratelimited(resp) -> bool:
    """判斷這次回應是不是「額度用完」，而不是真的 404／403。

    Reddit 額度歸零時不保證回 429 —— 實測也會回 403，但頭裡仍帶著
    `x-ratelimit-remaining: 0.0`。只看狀態碼會把這種暫時性的限流
    誤判成「版被封鎖」。
    """
    if resp.status_code == 429:
        return True
    if resp.status_code != 403:
        return False
    remaining = resp.headers.get("x-ratelimit-remaining")
    if remaining is None:
        return False
    try:
        return float(remaining) <= 0
    except ValueError:
        return False


def fetch(source: Source, limit: int = 25) -> FetchResult:
    subreddit = _subreddit_name(source.url)
    if not subreddit:
        return FetchResult(ok=False, error=f"看不懂的 subreddit 設定：{source.url!r}")

    url = (f"https://www.reddit.com/r/{subreddit}/{LISTING}/.rss"
           f"?t={TIMEFRAME}&limit={limit}")

    resp = None
    for attempt in (1, 2):
        try:
            resp = _paced_get(url)
        except Exception as e:
            return FetchResult(ok=False, error=f"連不上：{type(e).__name__}: {e}")
        if not _is_ratelimited(resp):
            break
        if attempt == 1:
            time.sleep(BACKOFF)

    if _is_ratelimited(resp):
        return FetchResult(
            ok=False,
            error=f"Reddit 限流（HTTP {resp.status_code}，額度用完），"
                  f"退避 {BACKOFF:.0f} 秒重試後還是被擋。來源沒壞，下一輪就好。"
                  f"subreddit 設太多、或跟其他工具共用同一個 IP，會讓這個更常發生。",
        )
    if resp.status_code == 404:
        return FetchResult(ok=False, error=f"找不到 r/{subreddit}，名稱拼錯或版被關了")
    if resp.status_code == 403:
        return FetchResult(ok=False, error=f"r/{subreddit} 是私人版或已封鎖")
    if resp.status_code >= 400:
        return FetchResult(ok=False, error=f"HTTP {resp.status_code}")

    parsed = feedparser.parse(resp.content)
    if not parsed.version:
        # 回 200 但不是 feed，多半是被丟到驗證頁或阻擋頁
        return FetchResult(
            ok=False,
            error=f"回應不是 feed（Content-Type: {resp.headers.get('Content-Type', '?')}），"
                  f"通常代表被 Reddit 擋去看驗證頁了",
        )

    items = [_entry_to_item(e) for e in parsed.entries[:limit]]
    return FetchResult(ok=True, items=[i for i in items if i is not None])


def _paced_get(url: str):
    """把所有 Reddit 請求排成一列，彼此至少隔 MIN_GAP 秒。

    刻意在持鎖的狀態下 sleep：抓取是多執行緒的，如果放掉鎖再睡，
    幾個 worker 會同時醒來一起送出請求，等於沒有限速。
    """
    global _last_hit
    with _gate:
        wait = MIN_GAP - (time.monotonic() - _last_hit)
        if wait > 0:
            time.sleep(wait)
        try:
            return http.session().get(url, timeout=25,
                                      headers={"Accept": "application/atom+xml, application/xml"})
        finally:
            _last_hit = time.monotonic()


def _subreddit_name(raw: str) -> str:
    """接受 'LocalLLaMA'、'r/LocalLLaMA'、'/r/LocalLLaMA/' 三種寫法。

    （原本寫 raw.lstrip("r/")，那是按字元剝除，會把 'rust' 剝成 'ust'。）
    """
    name = raw.strip().strip("/")
    if name.lower().startswith("r/"):
        name = name[2:]
    return name.strip("/")


def _entry_to_item(entry) -> RawItem | None:
    permalink = entry.get("link")
    title = clean_text(entry.get("title"), 400)
    if not permalink or not title:
        return None

    content_html = None
    contents = entry.get("content") or []
    if contents:
        content_html = contents[0].get("value")

    # 外連貼文的原文網址藏在內容尾巴的 [link] 錨點裡；自貼文那個錨點會指回討論串。
    target = permalink
    if content_html:
        m = _LINK_RE.search(content_html)
        if m and m.group(1) != permalink:
            target = m.group(1)

    thumb = None
    for t in entry.get("media_thumbnail") or []:
        if t.get("url"):
            thumb = t["url"]
            break

    return RawItem(
        guid=str(entry.get("id") or permalink),
        url=target,
        title=title,
        author=clean_text(entry.get("author"), 80),
        published_at=to_utc_iso(entry.get("published_parsed") or entry.get("updated_parsed")),
        summary=_strip_html(content_html),
        image_url=thumb,
        comments_url=permalink,
        content_html=content_html,
    )


def _strip_html(value: str | None, limit: int = 800) -> str | None:
    if not value:
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
                .replace("&#39;", "'"))
    # Atom 內容尾巴固定是 submitted by /u/xxx [link] [comments]，那不是摘要
    text = re.sub(r"submitted by\s+/u/\S+.*$", "", text, flags=re.I | re.S)
    return clean_text(text, limit)


__all__ = ["fetch"]
