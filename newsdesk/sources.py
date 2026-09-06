"""讀 config/sources.yaml，驗證欄位，同步進資料庫。

「同步」的意思：
- YAML 有、DB 沒有 → 新增
- 兩邊都有         → 更新顯示用欄位（名稱、分類、網址…），但保留抓取狀態
- YAML 刪掉了       → DB 裡標成 enabled=0，文章不刪。
  因為你抓回來的文章是你的資產，不該因為改設定就消失。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import config, db

VALID_KINDS = {"rss", "reddit", "hackernews", "manual"}
KEY_RE = re.compile(r"^[a-z0-9_]+$")


class SourceConfigError(ValueError):
    pass


@dataclass
class Source:
    key: str
    name: str
    category: str
    kind: str
    url: str
    home_url: str | None = None
    lang: str | None = None
    enabled: bool = True
    full_text: bool = True
    note: str | None = None
    sort_order: int = 100
    # 從 DB 帶回來的執行狀態
    etag: str | None = None
    last_modified: str | None = None
    last_ok_at: str | None = None
    last_error: str | None = None
    last_error_at: str | None = None
    ok_count: int = 0
    fail_count: int = 0

    @property
    def is_fetchable(self) -> bool:
        return self.enabled and self.kind != "manual"


@dataclass
class LoadResult:
    sources: list[Source] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    path: Path | None = None


def active_config_path() -> Path:
    """使用者自訂的優先，沒有就用預設。"""
    if config.SOURCES_USER.exists():
        return config.SOURCES_USER
    return config.SOURCES_DEFAULT


def load_yaml(path: Path | None = None) -> LoadResult:
    path = path or active_config_path()
    result = LoadResult(path=path)

    if not path.exists():
        result.errors.append(f"找不到來源設定檔：{path}")
        return result

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        result.errors.append(f"YAML 格式壞了（{path.name}）：{e}")
        return result

    entries = raw.get("sources")
    if not isinstance(entries, list):
        result.errors.append(f"{path.name} 最外層需要一個 sources: 清單")
        return result

    seen: set[str] = set()
    for i, entry in enumerate(entries, start=1):
        try:
            src = _parse_entry(entry, index=i)
        except SourceConfigError as e:
            result.errors.append(str(e))
            continue
        if src.key in seen:
            result.errors.append(f"第 {i} 筆：key「{src.key}」重複了")
            continue
        seen.add(src.key)
        src.sort_order = i
        result.sources.append(src)

    return result


def _parse_entry(entry: Any, index: int) -> Source:
    if not isinstance(entry, dict):
        raise SourceConfigError(f"第 {index} 筆不是一個物件（少了縮排或 - 號？）")

    def need(field_name: str) -> str:
        val = entry.get(field_name)
        if not isinstance(val, str) or not val.strip():
            raise SourceConfigError(f"第 {index} 筆缺少必填欄位 {field_name}")
        return val.strip()

    key = need("key")
    if not KEY_RE.match(key):
        raise SourceConfigError(f"第 {index} 筆的 key「{key}」只能用小寫英數與底線")

    kind = need("kind")
    if kind not in VALID_KINDS:
        raise SourceConfigError(
            f"{key}：kind「{kind}」不認得，只能是 {'、'.join(sorted(VALID_KINDS))}"
        )

    category = need("category")
    if category not in config.CATEGORY_LABELS:
        raise SourceConfigError(
            f"{key}：category「{category}」不在設定的分類裡。"
            f"可用：{'、'.join(config.CATEGORY_LABELS)}（要新增請改 newsdesk/config.py）"
        )

    return Source(
        key=key,
        name=need("name"),
        category=category,
        kind=kind,
        url=need("url"),
        home_url=entry.get("home_url") or None,
        lang=entry.get("lang") or None,
        enabled=bool(entry.get("enabled", True)),
        full_text=bool(entry.get("full_text", True)),
        note=entry.get("note") or None,
    )


# ---------------------------------------------------------------------------
# 與資料庫同步
# ---------------------------------------------------------------------------

def sync_to_db(result: LoadResult | None = None) -> dict[str, int]:
    result = result or load_yaml()
    stats = {"added": 0, "updated": 0, "retired": 0}
    yaml_keys = {s.key for s in result.sources}

    with db.tx() as conn:
        existing = {
            r["key"] for r in conn.execute("SELECT key FROM sources").fetchall()
        }

        for src in result.sources:
            if src.key in existing:
                conn.execute(
                    """UPDATE sources SET name=?, category=?, kind=?, url=?, home_url=?,
                           lang=?, enabled=?, full_text=?, note=?, sort_order=?
                       WHERE key=?""",
                    (src.name, src.category, src.kind, src.url, src.home_url,
                     src.lang, int(src.enabled), int(src.full_text), src.note,
                     src.sort_order, src.key),
                )
                stats["updated"] += 1
            else:
                conn.execute(
                    """INSERT INTO sources
                       (key, name, category, kind, url, home_url, lang, enabled,
                        full_text, note, sort_order)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (src.key, src.name, src.category, src.kind, src.url, src.home_url,
                     src.lang, int(src.enabled), int(src.full_text), src.note,
                     src.sort_order),
                )
                stats["added"] += 1

        # 設定檔裡被移除的：停用，但文章留著。
        # demo_ 開頭的是 `cli demo` 塞的示範來源，本來就不在 YAML 裡，別掃到。
        for key in existing - yaml_keys:
            if key.startswith("demo_"):
                continue
            cur = conn.execute(
                "UPDATE sources SET enabled=0 WHERE key=? AND enabled=1", (key,)
            )
            if cur.rowcount:
                stats["retired"] += 1

    return stats


def all_from_db(include_disabled: bool = False) -> list[Source]:
    sql = "SELECT * FROM sources"
    if not include_disabled:
        sql += " WHERE enabled=1"
    sql += " ORDER BY sort_order, name"
    rows = db.get_conn().execute(sql).fetchall()
    return [_row_to_source(r) for r in rows]


def get(key: str) -> Source | None:
    row = db.get_conn().execute("SELECT * FROM sources WHERE key=?", (key,)).fetchone()
    return _row_to_source(row) if row else None


def _row_to_source(r) -> Source:
    return Source(
        key=r["key"], name=r["name"], category=r["category"], kind=r["kind"],
        url=r["url"], home_url=r["home_url"], lang=r["lang"],
        enabled=bool(r["enabled"]), full_text=bool(r["full_text"]), note=r["note"],
        sort_order=r["sort_order"], etag=r["etag"], last_modified=r["last_modified"],
        last_ok_at=r["last_ok_at"], last_error=r["last_error"],
        last_error_at=r["last_error_at"], ok_count=r["ok_count"],
        fail_count=r["fail_count"],
    )


def record_ok(key: str, etag: str | None = None, last_modified: str | None = None) -> None:
    with db.tx() as conn:
        conn.execute(
            """UPDATE sources
               SET last_ok_at=?, last_error=NULL, last_error_at=NULL,
                   ok_count=ok_count+1,
                   etag=COALESCE(?, etag), last_modified=COALESCE(?, last_modified)
               WHERE key=?""",
            (db.now_iso(), etag, last_modified, key),
        )


def record_error(key: str, message: str) -> None:
    with db.tx() as conn:
        conn.execute(
            """UPDATE sources SET last_error=?, last_error_at=?, fail_count=fail_count+1
               WHERE key=?""",
            (message[:500], db.now_iso(), key),
        )
