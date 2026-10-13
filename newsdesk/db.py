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
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from . import config

SCHEMA_VERSION = 5

TW = timezone(timedelta(hours=8))     # 台灣沒有日光節約時間，用固定時差就好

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


def tw_day(dt: datetime | None = None) -> str:
    """台灣時間的日期。簡報與回饋都以「台灣的哪一天」為單位。"""
    dt = dt or datetime.now(timezone.utc)
    return dt.astimezone(TW).strftime("%Y-%m-%d")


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

-- ---------------------------------------------------------------------------
-- 整理台
-- ---------------------------------------------------------------------------
-- 一次「整理」＝一期 brief。一期裡面有數張主題卡（brief_cards），每張卡都要
-- 至少連到一篇真的存在的來源文章（card_articles）——AI 引用不到來源的卡片
-- 在寫進資料庫之前就會被丟掉，所以這裡不會有憑空生出來的東西。
--
-- 卡片一旦寫進來就是純資料。之後怎麼翻、怎麼分組、怎麼搜尋都只是查這幾張表，
-- 不會再呼叫一次 AI。會花錢的只有「吃新文章」那一步。
CREATE TABLE IF NOT EXISTS briefs (
    id            INTEGER PRIMARY KEY,
    scope         TEXT NOT NULL,          -- all | <category key> | selection
    scope_label   TEXT NOT NULL,          -- 顯示用：「全領域」「戰爭快訊」「手選 8 篇」
    covers_from   TEXT,                   -- 這期吃掉的文章裡最早的發布時間
    covers_to     TEXT,
    article_count INTEGER NOT NULL DEFAULT 0,   -- 送進 AI 的篇數（不是進了卡片的篇數）
    card_count    INTEGER NOT NULL DEFAULT 0,
    overview      TEXT,                   -- 跨領域總覽，只有整理全領域時才有
    model         TEXT,
    cost_usd      REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_briefs_created ON briefs(created_at DESC);

CREATE TABLE IF NOT EXISTS brief_cards (
    id         INTEGER PRIMARY KEY,
    brief_id   INTEGER NOT NULL REFERENCES briefs(id) ON DELETE CASCADE,
    category   TEXT NOT NULL,
    title      TEXT NOT NULL,             -- 主題名，不是某一篇的標題
    gist       TEXT NOT NULL,             -- 發生了什麼
    why        TEXT,                      -- 為什麼值得知道
    importance INTEGER NOT NULL DEFAULT 1, -- 1~3，3 最重要
    is_kept    INTEGER NOT NULL DEFAULT 0, -- 卡片也可以釘起來
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_brief ON brief_cards(brief_id, importance DESC);
CREATE INDEX IF NOT EXISTS idx_cards_cat   ON brief_cards(category, created_at DESC);

CREATE TABLE IF NOT EXISTS card_articles (
    card_id    INTEGER NOT NULL REFERENCES brief_cards(id) ON DELETE CASCADE,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    PRIMARY KEY (card_id, article_id)
);
CREATE INDEX IF NOT EXISTS idx_card_articles_article ON card_articles(article_id);

-- ---------------------------------------------------------------------------
-- 每日簡報
-- ---------------------------------------------------------------------------
-- 每天那一則簡報裡有哪些文章。用途有兩個：成長類不會重複推同一篇；
-- 回饋照簡報裡的編號（position）對回文章。
-- 產生簡報時就寫進來，--dry-run 不會。送出是觸發者（ClawBot）的事。
CREATE TABLE IF NOT EXISTS daily_items (
    day        TEXT NOT NULL,              -- 簡報日期（台灣時間）YYYY-MM-DD
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    section    TEXT NOT NULL,              -- growth | news | quick | explore
    position   INTEGER NOT NULL,           -- 簡報裡的編號
    sent_at    TEXT NOT NULL,
    PRIMARY KEY (day, article_id)
);
CREATE INDEX IF NOT EXISTS idx_daily_items_article ON daily_items(article_id);

-- 編號對應的標題。回饋介面（Telegram 的按鈕、問答）要顯示「第 3 則是什麼」，
-- 而一個編號可能對應好幾篇文章（同一件大事的多家報導），標題存在這裡才有單一來源。
CREATE TABLE IF NOT EXISTS daily_positions (
    day      TEXT NOT NULL,
    position INTEGER NOT NULL,
    section  TEXT NOT NULL,
    title    TEXT NOT NULL,
    PRIMARY KEY (day, position)
);

-- 讀者的回饋。刻意分軸（axis）存，不是一個分數：
--   like       這類好，想多看          ┐ 這兩個是對立的，記一個會刪掉另一個
--   topic      沒興趣，這類少一點      ┘
--   importance 題材對，但這件事不夠重要（只影響「什麼算大事」的判準）
--   craft      選得對，但寫得不好（**不影響選材**，只進品質報表）
--   overall    對整則簡報的評價（position 是 NULL）
--   note       自由文字；不當場解析，累積起來給人看、或拿去改興趣檔
-- 把三件事壓成一個 👍／👎 的後果是「寫得爛」會讓系統不再推你最愛的題材。
-- 星等評分（daily_ratings）也是換算成這幾個軸寫進來，見 feedback._apply_rating()。
CREATE TABLE IF NOT EXISTS daily_feedback (
    id         INTEGER PRIMARY KEY,
    day        TEXT NOT NULL,
    position   INTEGER,                    -- NULL＝對整則簡報，不是對某一則
    axis       TEXT NOT NULL,
    value      TEXT NOT NULL DEFAULT '',
    note       TEXT,
    created_at TEXT NOT NULL
);
-- 同一則的同一個軸只留最後一次（position 是 NULL 的那幾種不受這個限制：
-- SQLite 的唯一索引把 NULL 當成彼此不同，所以自由文字可以累積很多筆）。
CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_feedback_once
    ON daily_feedback(day, position, axis);
CREATE INDEX IF NOT EXISTS idx_daily_feedback_day ON daily_feedback(day);

-- 「該推沒推」的回報。只看推出去的東西的回饋，覆蓋率永遠學不會。
CREATE TABLE IF NOT EXISTS daily_missed (
    id         INTEGER PRIMARY KEY,
    day        TEXT NOT NULL,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- 逐則的星等評分（D14）：使用者「給了什麼」。一則只留一筆，重評整筆換掉。
-- 它對選材的效果另外換算成 daily_feedback 的軸（like／topic／importance／craft），
-- 所以 signals()、source_caps() 照舊只看 daily_feedback，不會多一條路；
-- 這張表負責「再打開時看得到剛剛給了幾顆星」，以及之後的分析。
CREATE TABLE IF NOT EXISTS daily_ratings (
    day          TEXT NOT NULL,
    position     INTEGER NOT NULL,
    like_stars   INTEGER,                     -- 喜歡 1–5，NULL＝沒給
    useful_stars INTEGER,                     -- 有用 1–5，NULL＝沒給
    craft        INTEGER NOT NULL DEFAULT 0,  -- 1＝寫得不好
    note         TEXT,
    rated_at     TEXT NOT NULL,               -- 最後一次評的時間
    PRIMARY KEY (day, position)
);

-- 「今天沒空看」。**不是回饋**：效果等於沒有回覆，不進選材、不進報表，
-- 只留著之後看「哪幾天忙」。按幾次就記幾筆，介面顯示最後一次。
CREATE TABLE IF NOT EXISTS daily_skips (
    id         INTEGER PRIMARY KEY,
    day        TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_skips_day ON daily_skips(day);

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

    -- 整理狀態。這是「同一篇不會被 AI 讀第二次」的依據，跟已讀狀態無關：
    -- 只要送進過整理流程就蓋章，不管它最後有沒有被寫進任何一張卡片。
    -- （沒被寫進卡片的那些如果不蓋章，下一輪會再被撈出來，再付一次錢。）
    digested_at     TEXT,
    digest_brief_id INTEGER,   -- 最後被哪一期吃掉。刻意不設外鍵，見 _migrate()

    UNIQUE(source_key, guid)
);

CREATE INDEX IF NOT EXISTS idx_articles_cat_pub    ON articles(category, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_read       ON articles(is_read, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_kept       ON articles(is_kept, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_source     ON articles(source_key, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_extract    ON articles(extract_status);
CREATE INDEX IF NOT EXISTS idx_articles_url        ON articles(url);
-- 「還沒整理過的有哪些」是整理台每次開啟都要算的，給它一個索引。
CREATE INDEX IF NOT EXISTS idx_articles_undigested ON articles(digested_at, category);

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


# 舊資料庫要補的東西。key 是升上去之後的版本號。
#
# 只放 ALTER TABLE ADD COLUMN。新的「表」不用寫在這裡——SCHEMA 裡全部是
# CREATE TABLE IF NOT EXISTS，跑一次就補齊了。加欄位沒有這種待遇，所以
# 只有加欄位需要列在這。
#
# digest_brief_id 刻意不帶 REFERENCES：SQLite 的 ALTER TABLE 沒辦法在事後
# 補一個跟新建資料庫「長得一模一樣」的外鍵約束，留著會讓新舊兩種資料庫的
# schema 不一致，之後查起問題來很煩。它只是一個「最後被哪一期吃掉」的軟指標，
# 那一期被刪掉時由 briefs.delete() 自己清乾淨。
MIGRATIONS: dict[int, list[str]] = {
    2: [
        "ALTER TABLE articles ADD COLUMN digested_at TEXT",
        "ALTER TABLE articles ADD COLUMN digest_brief_id INTEGER",
    ],
}


def _migrate(conn: sqlite3.Connection) -> list[str]:
    """把舊資料庫補到現在的 schema。回傳做了哪些事（給啟動訊息用）。

    一定要在 executescript(SCHEMA) 之前跑：SCHEMA 裡的 idx_articles_undigested
    建在 digested_at 上，欄位還沒補就建索引會直接報錯。

    全新的資料庫在這裡什麼都不會發生（articles 表都還不存在），
    因為 SCHEMA 已經把欄位寫在建表語句裡了。
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'"
    ).fetchone():
        return []

    version = conn.execute("PRAGMA user_version").fetchone()[0]
    existing = {r[1] for r in conn.execute("PRAGMA table_info(articles)")}
    done: list[str] = []
    for target in sorted(MIGRATIONS):
        if version >= target:
            continue
        for stmt in MIGRATIONS[target]:
            column = stmt.rsplit("ADD COLUMN ", 1)[-1].split()[0]
            if column in existing:
                continue
            conn.execute(stmt)
            done.append(column)

    # v3：舊的 digests 表已經沒有任何程式在讀寫了（整理成簡報那個功能退場，
    # 工作由 briefs 接手）。**只在它是空的時候才刪**——裡面要是真的有東西，
    # 那是使用者的資料，寧可留一張沒人用的表，也不要替他決定丟掉。
    if version < 3 and conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='digests'"
    ).fetchone():
        if conn.execute("SELECT count(*) FROM digests").fetchone()[0] == 0:
            conn.execute("DROP TABLE digests")
            done.append("移除空的 digests 表")
        else:
            done.append("digests 表還有資料，先留著沒刪")
    return done


def init_db() -> list[str]:
    conn = get_conn()
    migrated = _migrate(conn)
    conn.executescript(SCHEMA)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    return migrated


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
