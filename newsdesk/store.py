"""文章與筆記的讀寫。db.py 管 schema，這裡管業務邏輯。

閱讀狀態的規則（你特別提過的那件事）：
- 「點開」和「已讀」是兩件不同的事。點開只會 +1 open_count 跟記時間，
  絕對不會自動標成已讀。已讀只有你按下按鈕才會發生。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import db
from .fetchers.base import RawItem

ARTICLE_LIST_FIELDS = """
    a.id, a.source_key, a.category, a.url, a.title, a.author,
    a.published_at, a.fetched_at, a.feed_summary, a.word_count, a.image_url,
    a.extract_status, a.extract_error, a.score, a.comments, a.comments_url,
    a.is_read, a.read_at, a.opened_at, a.open_count, a.is_kept, a.rating,
    a.ai_summary,
    s.name AS source_name, s.home_url AS source_home
"""


# ---------------------------------------------------------------------------
# 寫入
# ---------------------------------------------------------------------------

def upsert_article(conn: sqlite3.Connection, source_key: str, category: str,
                   item: RawItem) -> tuple[int | None, bool]:
    """寫入一篇文章。回傳 (article_id, 是否為新文章)。

    已經存在的文章只更新分數/留言數這種會變動的欄位，
    絕對不動 is_read / notes / tags —— 你的閱讀痕跡不會被抓取覆蓋掉。
    """
    existing = conn.execute(
        "SELECT id FROM articles WHERE source_key=? AND guid=?",
        (source_key, item.guid),
    ).fetchone()

    if existing:
        conn.execute(
            """UPDATE articles SET score=COALESCE(?, score),
                   comments=COALESCE(?, comments)
               WHERE id=?""",
            (item.score, item.comments, existing["id"]),
        )
        return existing["id"], False

    cur = conn.execute(
        """INSERT INTO articles
           (source_key, category, guid, url, title, author, published_at,
            fetched_at, feed_summary, image_url, score, comments, comments_url,
            content_html, extract_status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (source_key, category, item.guid, item.url, item.title, item.author,
         item.published_at, db.now_iso(), item.summary, item.image_url,
         item.score, item.comments, item.comments_url, item.content_html,
         "pending"),
    )
    article_id = cur.lastrowid
    db.fts_index(conn, article_id)
    return article_id, True


def save_extraction(article_id: int, extraction) -> None:
    with db.tx() as conn:
        conn.execute(
            """UPDATE articles
               SET content_text=COALESCE(?, content_text),
                   content_html=COALESCE(?, content_html),
                   word_count=?, extract_status=?, extract_error=?
               WHERE id=?""",
            (extraction.text, extraction.html, extraction.word_count,
             extraction.status, extraction.error, article_id),
        )
        db.fts_index(conn, article_id)


def mark_extract_skipped(article_id: int, reason: str) -> None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE articles SET extract_status='skipped', extract_error=? WHERE id=?",
            (reason, article_id),
        )


def pending_extraction(limit: int) -> list[sqlite3.Row]:
    return db.get_conn().execute(
        """SELECT a.id, a.url, a.content_html, s.full_text
           FROM articles a JOIN sources s ON s.key = a.source_key
           WHERE a.extract_status='pending'
           ORDER BY (a.published_at IS NULL), a.published_at DESC, a.id DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()


# ---------------------------------------------------------------------------
# 查詢
# ---------------------------------------------------------------------------

def list_articles(*, category: str | None = None, status: str = "all",
                  source_key: str | None = None, query: str | None = None,
                  tag: str | None = None, limit: int = 50,
                  offset: int = 0) -> dict[str, Any]:
    """status: all | unread | read | kept | archived"""
    where = ["a.is_hidden = 0"]
    params: list[Any] = []
    join = "JOIN sources s ON s.key = a.source_key"

    if category and category != "all":
        where.append("a.category = ?")
        params.append(category)
    if source_key:
        where.append("a.source_key = ?")
        params.append(source_key)

    if status == "unread":
        where.append("a.is_read = 0")
    elif status == "read":
        where.append("a.is_read = 1")
    elif status == "kept":
        where.append("a.is_kept = 1")
    elif status == "archived":
        where.append("a.extract_status = 'ok'")

    if tag:
        join += (" JOIN article_tags at2 ON at2.article_id = a.id"
                 " JOIN tags t2 ON t2.id = at2.tag_id")
        where.append("t2.name = ?")
        params.append(tag)

    if query:
        fts = _fts_query(query)
        if fts:
            where.append("a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?)")
            params.append(fts)
        else:
            where.append("(a.title LIKE ? OR a.content_text LIKE ?)")
            params += [f"%{query}%", f"%{query}%"]

    clause = " AND ".join(where)
    conn = db.get_conn()

    total = conn.execute(
        f"SELECT count(*) FROM articles a {join} WHERE {clause}", params
    ).fetchone()[0]

    rows = conn.execute(
        f"""SELECT {ARTICLE_LIST_FIELDS}
            FROM articles a {join}
            WHERE {clause}
            ORDER BY (a.published_at IS NULL), a.published_at DESC, a.id DESC
            LIMIT ? OFFSET ?""",
        params + [limit, offset],
    ).fetchall()

    return {
        "total": total,
        "items": [dict(r) for r in rows],
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < total,
    }


def get_article(article_id: int) -> dict | None:
    conn = db.get_conn()
    row = conn.execute(
        """SELECT a.*, s.name AS source_name, s.home_url AS source_home,
                  s.lang AS source_lang
           FROM articles a JOIN sources s ON s.key = a.source_key
           WHERE a.id = ?""",
        (article_id,),
    ).fetchone()
    if row is None:
        return None

    article = dict(row)
    article["notes"] = [dict(n) for n in conn.execute(
        "SELECT * FROM notes WHERE article_id=? ORDER BY created_at", (article_id,)
    ).fetchall()]
    article["tags"] = [r["name"] for r in conn.execute(
        """SELECT t.name FROM tags t
           JOIN article_tags at ON at.tag_id = t.id
           WHERE at.article_id=? ORDER BY t.name""",
        (article_id,),
    ).fetchall()]
    return article


def _fts_query(raw: str) -> str | None:
    """把使用者輸入轉成安全的 FTS5 查詢。有引號等特殊字元就退回 LIKE。"""
    cleaned = raw.strip()
    if not cleaned or any(c in cleaned for c in '"*():^-'):
        return None
    terms = [t for t in cleaned.split() if t]
    if not terms:
        return None
    return " ".join(f'"{t}"' for t in terms)


# ---------------------------------------------------------------------------
# 閱讀狀態
# ---------------------------------------------------------------------------

def set_read(article_id: int, is_read: bool) -> dict | None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE articles SET is_read=?, read_at=? WHERE id=?",
            (int(is_read), db.now_iso() if is_read else None, article_id),
        )
    return _state(article_id)


def record_open(article_id: int) -> dict | None:
    """點開一篇文章。刻意不碰 is_read —— 點開不等於看完。"""
    with db.tx() as conn:
        conn.execute(
            "UPDATE articles SET opened_at=?, open_count=open_count+1 WHERE id=?",
            (db.now_iso(), article_id),
        )
    return _state(article_id)


def set_kept(article_id: int, is_kept: bool) -> dict | None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE articles SET is_kept=?, kept_at=? WHERE id=?",
            (int(is_kept), db.now_iso() if is_kept else None, article_id),
        )
    return _state(article_id)


def set_rating(article_id: int, rating: int | None) -> dict | None:
    if rating is not None:
        rating = max(1, min(5, int(rating)))
    with db.tx() as conn:
        conn.execute("UPDATE articles SET rating=? WHERE id=?", (rating, article_id))
    return _state(article_id)


def hide(article_id: int) -> None:
    with db.tx() as conn:
        conn.execute("UPDATE articles SET is_hidden=1 WHERE id=?", (article_id,))


def mark_many_read(ids: list[int]) -> int:
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with db.tx() as conn:
        cur = conn.execute(
            f"UPDATE articles SET is_read=1, read_at=? WHERE id IN ({placeholders}) AND is_read=0",
            [db.now_iso()] + ids,
        )
        return cur.rowcount


def _state(article_id: int) -> dict | None:
    row = db.get_conn().execute(
        """SELECT id, is_read, read_at, is_kept, kept_at, opened_at, open_count, rating
           FROM articles WHERE id=?""",
        (article_id,),
    ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# 筆記
# ---------------------------------------------------------------------------

def add_note(article_id: int, body: str) -> dict:
    body = body.strip()
    if not body:
        raise ValueError("筆記不能是空的")
    now = db.now_iso()
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO notes(article_id, body, created_at, updated_at) VALUES (?,?,?,?)",
            (article_id, body, now, now),
        )
        note_id = cur.lastrowid
    return {"id": note_id, "article_id": article_id, "body": body,
            "created_at": now, "updated_at": now}


def update_note(note_id: int, body: str) -> dict | None:
    body = body.strip()
    if not body:
        raise ValueError("筆記不能是空的")
    with db.tx() as conn:
        conn.execute("UPDATE notes SET body=?, updated_at=? WHERE id=?",
                     (body, db.now_iso(), note_id))
    row = db.get_conn().execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
    return dict(row) if row else None


def delete_note(note_id: int) -> None:
    with db.tx() as conn:
        conn.execute("DELETE FROM notes WHERE id=?", (note_id,))


def recent_notes(limit: int = 30) -> list[dict]:
    rows = db.get_conn().execute(
        """SELECT n.*, a.title, a.category, a.url, s.name AS source_name
           FROM notes n
           JOIN articles a ON a.id = n.article_id
           JOIN sources s ON s.key = a.source_key
           ORDER BY n.updated_at DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 標籤
# ---------------------------------------------------------------------------

def set_tags(article_id: int, names: list[str]) -> list[str]:
    cleaned = []
    for n in names:
        n = str(n).strip()
        if n and n not in cleaned:
            cleaned.append(n[:40])

    with db.tx() as conn:
        conn.execute("DELETE FROM article_tags WHERE article_id=?", (article_id,))
        for name in cleaned:
            conn.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
            tag_id = conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()["id"]
            conn.execute(
                "INSERT OR IGNORE INTO article_tags(article_id, tag_id, created_at) VALUES (?,?,?)",
                (article_id, tag_id, db.now_iso()),
            )
        # 清掉沒人用的標籤
        conn.execute(
            "DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM article_tags)"
        )
    return cleaned


def all_tags() -> list[dict]:
    rows = db.get_conn().execute(
        """SELECT t.name, count(at.article_id) AS n
           FROM tags t LEFT JOIN article_tags at ON at.tag_id = t.id
           GROUP BY t.id ORDER BY n DESC, t.name"""
    ).fetchall()
    return [dict(r) for r in rows]
