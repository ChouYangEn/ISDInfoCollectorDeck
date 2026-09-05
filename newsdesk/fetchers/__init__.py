"""依 source.kind 分派到對應的抓取器。

要加新的來源型態（例如自訂的 API），在這裡加一個模組、
註冊進 FETCHERS，再到 sources.py 的 VALID_KINDS 加上名字就好。
"""

from __future__ import annotations

from ..sources import Source
from . import hackernews, reddit, rss
from .base import FetchResult, RawItem

FETCHERS = {
    "rss": rss.fetch,
    "reddit": reddit.fetch,
    "hackernews": hackernews.fetch,
}


def fetch(source: Source) -> FetchResult:
    if source.kind == "manual":
        return FetchResult(ok=True, items=[])
    fn = FETCHERS.get(source.kind)
    if fn is None:
        return FetchResult(ok=False, error=f"沒有 {source.kind} 型態的抓取器")
    return fn(source)


__all__ = ["fetch", "FetchResult", "RawItem", "FETCHERS"]
