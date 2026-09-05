"""所有抓取器共用的資料結構。

每個抓取器都吃一個 Source，吐一個 FetchResult。
FetchResult 裡是還沒進資料庫的候選文章（RawItem），
去重、寫入、擷取全文都是 pipeline 的事，抓取器只管把東西拿回來。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from dateutil import parser as date_parser


@dataclass
class RawItem:
    guid: str
    url: str
    title: str
    author: str | None = None
    published_at: str | None = None      # ISO8601 UTC
    summary: str | None = None
    image_url: str | None = None
    score: int | None = None
    comments: int | None = None
    comments_url: str | None = None
    # 有些來源（Reddit self post、arXiv）在 feed 裡就給了完整內容，
    # 直接用，不用再去原站抓一次。
    content_html: str | None = None


@dataclass
class FetchResult:
    ok: bool
    items: list[RawItem] = field(default_factory=list)
    error: str | None = None
    not_modified: bool = False           # 伺服器回 304，內容沒變
    etag: str | None = None
    last_modified: str | None = None


# ---------------------------------------------------------------------------
# 時間處理
# ---------------------------------------------------------------------------

def to_utc_iso(value) -> str | None:
    """把各種奇形怪狀的時間格式統一成 ISO8601 UTC。轉不動就回 None。"""
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value, tz=timezone.utc)
        elif isinstance(value, datetime):
            dt = value
        elif isinstance(value, time_struct_types):
            dt = datetime(*value[:6], tzinfo=timezone.utc)
        else:
            dt = date_parser.parse(str(value))
    except (ValueError, TypeError, OverflowError):
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# feedparser 回傳的是 time.struct_time
import time as _time  # noqa: E402
time_struct_types = (_time.struct_time,)


def is_too_old(published_iso: str | None, max_age_days: int) -> bool:
    """沒有時間資訊的一律當作新的收進來，寧可多收也不要漏。"""
    if not published_iso:
        return False
    try:
        dt = date_parser.isoparse(published_iso)
    except (ValueError, TypeError):
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    return dt < cutoff


def clean_text(value: str | None, limit: int = 2000) -> str | None:
    if not value:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None
