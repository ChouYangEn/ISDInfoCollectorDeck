"""SQLite 資料層。

設計原則：
- 一個檔案就是你的全部資料（data/newsdesk.db），複製走就等於備份。
- 文章全文存進資料庫，所以原網址掛掉、文章被下架，你的副本還在。
- 用 FTS5 建全文索引，之後要做「AI 二次加工」時可以先用關鍵字撈出候選。
- schema 版本用 PRAGMA user_version 管，之後改欄位才有得升級。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from . import config

SCHEMA_VERSION = 1

_local = threading.local()


# ---------------------------------------------------------------------------
# 連線
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # WAL：讀寫可以並行，背景抓取的同時前端還能看
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def get_conn() -> sqlite3.Connection:
    """每個 thread 一條連線（Flask 與背景抓取在不同 thread）。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """一個交易。出錯自動 rollback。"""
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    key           TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    category      TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- rss | reddit | hackernews | manual
    url           TEXT NOT NULL,
    home_url      TEXT,
    lang          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    full_text     INTEGER NOT NULL DEFAULT 1,   -- 是否嘗試擷取全文
    note          TEXT,
    etag          TEXT,                   -- 條件式請求，沒更新就不重抓
    last_modified TEXT,
    last_ok_at    TEXT,
    last_error    TEXT,
    last_error_at TEXT,
    ok_count      INTEGER NOT NULL DEFAULT 0,
    fail_count    INTEGER NOT NULL DEFAULT 0,
    sort_order    INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS articles (
    id             INTEGER PRIMARY KEY,
    source_key     TEXT NOT NULL REFERENCES sources(key) ON DELETE CASCADE,
    category       TEXT NOT NULL,
    guid           TEXT NOT NULL,         -- 來源給的唯一鍵，用來去重
    url            TEXT NOT NULL,
    title          TEXT NOT NULL,
    author         TEXT,
    published_at   TEXT,                  -- ISO8601 UTC
    fetched_at     TEXT NOT NULL,
    feed_summary   TEXT,                  -- feed 自帶的摘要
    content_text   TEXT,                  -- 封存的全文（純文字）
    content_html   TEXT,                  -- 封存的全文（保留段落結構）
    word_count     INTEGER NOT NULL DEFAULT 0,
    image_url      TEXT,
    lang           TEXT,
    extract_status TEXT NOT NULL DEFAULT 'pending',  -- pending|ok|failed|skipped|blocked
    extract_error  TEXT,
    score          INTEGER,               -- Reddit / HN 的分數
    comments       INTEGER,
    comments_url   TEXT,

    -- 你的閱讀狀態
    is_read     INTEGER NOT NULL DEFAULT 0,
    read_at     TEXT,
    opened_at   TEXT,                     -- 點開過（但這不等於已讀）
    open_count  INTEGER NOT NULL DEFAULT 0,
    is_kept     INTEGER NOT NULL DEFAULT 0,   -- 保留 / 加星
    kept_at     TEXT,
    is_hidden   INTEGER NOT NULL DEFAULT 0,   -- 從清單隱藏，但資料還在
    rating      INTEGER,                      -- 1..5，之後給 AI 當權重用

    ai_summary     TEXT,
    ai_summary_at  TEXT,

    UNIQUE(source_key, guid)
);

CREATE INDEX IF NOT EXISTS idx_articles_cat_pub    ON articles(category, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_read       ON articles(is_read, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_kept       ON articles(is_kept, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_source     ON articles(source_key, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_extract    ON articles(extract_status);
CREATE INDEX IF NOT EXISTS idx_articles_url        ON articles(url);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_article ON notes(article_id, created_at);

CREATE TABLE IF NOT EXISTS tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS article_tags (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (article_id, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_article_tags_tag ON article_tags(tag_id);

CREATE TABLE IF NOT EXISTS digests (
    id            INTEGER PRIMARY KEY,
    category      TEXT,                  -- NULL = 全部分類
    covers_from   TEXT,
    covers_to     TEXT,
    article_count INTEGER NOT NULL DEFAULT 0,
    body          TEXT NOT NULL,
    model         TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_digests_created ON digests(created_at DESC);

CREATE TABLE IF NOT EXISTS fetch_runs (
    id             INTEGER PRIMARY KEY,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    sources_ok     INTEGER NOT NULL DEFAULT 0,
    sources_failed INTEGER NOT NULL DEFAULT 0,
    new_articles   INTEGER NOT NULL DEFAULT 0,
    extracted      INTEGER NOT NULL DEFAULT 0,
    detail         TEXT
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- 全文檢索。
-- 這裡刻意用「一般」FTS5 表（會自己存一份文字），而不是省空間的
-- contentless 表：contentless 不支援 DELETE，舊版 SQLite 上會直接報錯。
-- 個人工具，硬碟不值錢，可靠比省空間重要。
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title, content_text, feed_summary,
    tokenize='unicode61 remove_diacritics 2'
);
"""


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


# ---------------------------------------------------------------------------
# meta 小工具
# ---------------------------------------------------------------------------

def meta_get(key: str, default: Any = None) -> Any:
    row = get_conn().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except (json.JSONDecodeError, TypeError):
        return row["value"]


def meta_set(key: str, value: Any) -> None:
    with tx() as conn:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )


# ---------------------------------------------------------------------------
# FTS 同步
# ---------------------------------------------------------------------------

def fts_index(conn: sqlite3.Connection, article_id: int) -> None:
    """把一篇文章寫進（或更新）全文索引。"""
    row = conn.execute(
        "SELECT title, content_text, feed_summary FROM articles WHERE id=?",
        (article_id,),
    ).fetchone()
    if row is None:
        return
    conn.execute("DELETE FROM articles_fts WHERE rowid=?", (article_id,))
    conn.execute(
        "INSERT INTO articles_fts(rowid, title, content_text, feed_summary) VALUES (?,?,?,?)",
        (article_id, row["title"] or "", row["content_text"] or "", row["feed_summary"] or ""),
    )


def rebuild_fts() -> int:
    """整個重建索引。schema 改動或索引壞掉時用。"""
    with tx() as conn:
        conn.execute("DELETE FROM articles_fts")
        conn.execute(
            "INSERT INTO articles_fts(rowid, title, content_text, feed_summary) "
            "SELECT id, COALESCE(title,''), COALESCE(content_text,''), COALESCE(feed_summary,'') "
            "FROM articles"
        )
        return conn.execute("SELECT count(*) FROM articles").fetchone()[0]


# ---------------------------------------------------------------------------
# 統計
# ---------------------------------------------------------------------------

def counts_by_category() -> dict[str, dict[str, int]]:
    rows = get_conn().execute(
        """
        SELECT category,
               count(*)                                  AS total,
               sum(CASE WHEN is_read=0 THEN 1 ELSE 0 END) AS unread,
               sum(CASE WHEN is_kept=1 THEN 1 ELSE 0 END) AS kept
        FROM articles
        WHERE is_hidden=0
        GROUP BY category
        """
    ).fetchall()
    return {
        r["category"]: {
            "total": r["total"] or 0,
            "unread": r["unread"] or 0,
            "kept": r["kept"] or 0,
        }
        for r in rows
    }


def global_counts() -> dict[str, int]:
    r = get_conn().execute(
        """
        SELECT count(*)                                       AS total,
               sum(CASE WHEN is_read=0 THEN 1 ELSE 0 END)     AS unread,
               sum(CASE WHEN is_kept=1 THEN 1 ELSE 0 END)     AS kept,
               sum(CASE WHEN extract_status='ok' THEN 1 ELSE 0 END) AS archived
        FROM articles WHERE is_hidden=0
        """
    ).fetchone()
    return {
        "total": r["total"] or 0,
        "unread": r["unread"] or 0,
        "kept": r["kept"] or 0,
        "archived": r["archived"] or 0,
    }
