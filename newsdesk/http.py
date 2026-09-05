"""共用的 HTTP 層。

做三件事，都是為了「當個有禮貌的抓取者」：
1. 同網域限速：同一個站兩次請求之間至少隔 CRAWL_DELAY 秒。
2. robots.txt：抓全文之前先問對方允不允許。不允許就跳過，不硬幹。
3. 帶身分：User-Agent 誠實寫明是個人閱讀工具。

會被擋是正常的。被擋就記錄下來、留 feed 摘要，不要重試到把人家打爆。
"""

from __future__ import annotations

import threading
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

from . import config

_session_local = threading.local()

# 每個網域上次請求的時間戳，跨 thread 共用
_last_hit: dict[str, float] = {}
_last_hit_lock = threading.Lock()

# robots.txt 解析結果快取
_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_robots_lock = threading.Lock()


def session() -> requests.Session:
    s = getattr(_session_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": config.USER_AGENT,
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        })
        _session_local.s = s
    return s


def domain_of(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except Exception:
        return ""


def throttle(url: str) -> None:
    """同網域限速。會 sleep，所以只在背景 thread 呼叫。"""
    host = domain_of(url)
    if not host:
        return
    with _last_hit_lock:
        last = _last_hit.get(host, 0.0)
        wait = config.CRAWL_DELAY - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        _last_hit[host] = time.time()


def robots_allows(url: str) -> bool:
    """對方的 robots.txt 允不允許我們抓這個網址。

    抓不到 robots.txt（404、逾時）一律當作允許 —— 這是 RFC 的慣例做法。
    """
    host = domain_of(url)
    if not host:
        return False

    with _robots_lock:
        cached = host in _robots_cache
        rp = _robots_cache.get(host)

    if not cached:
        scheme = urlparse(url).scheme or "https"
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(f"{scheme}://{host}/robots.txt")
        try:
            resp = session().get(f"{scheme}://{host}/robots.txt", timeout=8)
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
            else:
                rp = None  # 沒有 robots.txt → 不限制
        except requests.RequestException:
            rp = None
        with _robots_lock:
            _robots_cache[host] = rp

    if rp is None:
        return True
    try:
        return rp.can_fetch(config.USER_AGENT, url)
    except Exception:
        return True


def get(url: str, *, timeout: int | None = None, headers: dict | None = None,
        respect_robots: bool = False, allow_redirects: bool = True) -> requests.Response:
    """一次 GET。呼叫端自己處理例外。"""
    if respect_robots and not robots_allows(url):
        raise PermissionError("robots.txt 不允許抓這個網址")
    throttle(url)
    return session().get(
        url,
        timeout=timeout or config.HTTP_TIMEOUT,
        headers=headers or {},
        allow_redirects=allow_redirects,
    )


def clear_caches() -> None:
    with _robots_lock:
        _robots_cache.clear()
    with _last_hit_lock:
        _last_hit.clear()
