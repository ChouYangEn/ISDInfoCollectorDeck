"""抓取流程：來源 → 候選文章 → 去重寫入 → 擷取全文封存。

分成兩階段是刻意的：
  階段一（快）  掃所有 feed，把新文章的標題與連結先存進來。
  階段二（慢）  再去每個原站抓正文。因為要對每個網域限速，這階段最花時間。

這樣就算階段二被中斷（你關掉程式、網路斷了），標題已經在資料庫裡，
下次跑的時候會從 extract_status='pending' 接著做，不會重頭來過。
"""

from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field

from . import config, db, extract, fetchers, sources, store
from .fetchers.base import is_too_old


@dataclass
class SourceOutcome:
    key: str
    name: str
    ok: bool
    new_articles: int = 0
    seen: int = 0
    not_modified: bool = False
    error: str | None = None


@dataclass
class RunReport:
    started_at: str
    finished_at: str | None = None
    new_articles: int = 0
    extracted: int = 0
    extract_failed: int = 0
    sources_ok: int = 0
    sources_failed: int = 0
    outcomes: list[SourceOutcome] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["outcomes"] = [asdict(o) for o in self.outcomes]
        return d


# ---------------------------------------------------------------------------
# 執行狀態（給 UI 輪詢用）
# ---------------------------------------------------------------------------

class RunState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.phase = "idle"          # idle | feeds | extracting | done | error
        self.done = 0
        self.total = 0
        self.message = ""
        self.last_report: dict | None = None

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "running": self.running,
                "phase": self.phase,
                "done": self.done,
                "total": self.total,
                "message": self.message,
                "last_report": self.last_report,
            }

    def update(self, **kw) -> None:
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def bump(self) -> None:
        with self.lock:
            self.done += 1


STATE = RunState()


# ---------------------------------------------------------------------------
# 階段一：掃 feed
# ---------------------------------------------------------------------------

def _pull_source(src: sources.Source) -> SourceOutcome:
    outcome = SourceOutcome(key=src.key, name=src.name, ok=False)
    try:
        result = fetchers.fetch(src)
    except Exception as e:
        outcome.error = f"抓取器爆掉：{type(e).__name__}: {e}"
        sources.record_error(src.key, outcome.error)
        return outcome

    if not result.ok:
        outcome.error = result.error or "未知錯誤"
        sources.record_error(src.key, outcome.error)
        return outcome

    outcome.ok = True
    outcome.not_modified = result.not_modified
    outcome.seen = len(result.items)

    if not result.not_modified:
        with db.tx() as conn:
            for item in result.items:
                if is_too_old(item.published_at, config.MAX_ARTICLE_AGE_DAYS):
                    continue
                _, is_new = store.upsert_article(conn, src.key, src.category, item)
                if is_new:
                    outcome.new_articles += 1

    sources.record_ok(src.key, etag=result.etag, last_modified=result.last_modified)
    return outcome


def pull_feeds(only_keys: list[str] | None = None) -> list[SourceOutcome]:
    all_sources = [s for s in sources.all_from_db() if s.is_fetchable]
    if only_keys:
        wanted = set(only_keys)
        all_sources = [s for s in all_sources if s.key in wanted]

    STATE.update(phase="feeds", done=0, total=len(all_sources),
                 message=f"正在掃 {len(all_sources)} 個來源")

    outcomes: list[SourceOutcome] = []
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        futures = {pool.submit(_pull_source, s): s for s in all_sources}
        for future in as_completed(futures):
            src = futures[future]
            try:
                outcomes.append(future.result())
            except Exception as e:
                outcomes.append(SourceOutcome(
                    key=src.key, name=src.name, ok=False,
                    error=f"{type(e).__name__}: {e}",
                ))
            STATE.bump()
    return outcomes


# ---------------------------------------------------------------------------
# 階段二：擷取全文
# ---------------------------------------------------------------------------

def _extract_one(row) -> bool:
    article_id = row["id"]
    if not row["full_text"]:
        store.mark_extract_skipped(article_id, "來源設定為不抓全文")
        return False
    try:
        result = extract.extract(row["url"], fallback_html=row["content_html"])
        store.save_extraction(article_id, result)
        return result.status == "ok"
    except Exception as e:
        store.save_extraction(article_id, extract.Extraction(
            status="failed", error=f"{type(e).__name__}: {e}"))
        return False


def extract_pending(limit: int | None = None) -> tuple[int, int]:
    """回傳 (成功數, 處理總數)。"""
    limit = limit or config.MAX_EXTRACT_PER_RUN
    rows = store.pending_extraction(limit)
    if not rows:
        return 0, 0

    STATE.update(phase="extracting", done=0, total=len(rows),
                 message=f"正在封存 {len(rows)} 篇全文")

    ok = 0
    # 擷取的 worker 數放少一點：這階段是打別人的網站，不是打 feed。
    workers = max(2, config.MAX_WORKERS // 2)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_extract_one, r) for r in rows]
        for future in as_completed(futures):
            try:
                if future.result():
                    ok += 1
            except Exception:
                pass
            STATE.bump()
    return ok, len(rows)


# ---------------------------------------------------------------------------
# 完整一輪
# ---------------------------------------------------------------------------

def run(only_keys: list[str] | None = None, do_extract: bool = True) -> RunReport:
    report = RunReport(started_at=db.now_iso())
    STATE.update(running=True, phase="feeds", message="開始抓取", done=0, total=0)

    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO fetch_runs(started_at) VALUES (?)", (report.started_at,)
        )
        run_id = cur.lastrowid

    try:
        report.outcomes = pull_feeds(only_keys)
        report.sources_ok = sum(1 for o in report.outcomes if o.ok)
        report.sources_failed = sum(1 for o in report.outcomes if not o.ok)
        report.new_articles = sum(o.new_articles for o in report.outcomes)

        if do_extract:
            ok, total = extract_pending()
            report.extracted = ok
            report.extract_failed = total - ok

        STATE.update(phase="done", message="抓完了")
    except Exception:
        STATE.update(phase="error", message=traceback.format_exc(limit=3))
        raise
    finally:
        report.finished_at = db.now_iso()
        with db.tx() as conn:
            conn.execute(
                """UPDATE fetch_runs SET finished_at=?, sources_ok=?, sources_failed=?,
                       new_articles=?, extracted=?, detail=?
                   WHERE id=?""",
                (report.finished_at, report.sources_ok, report.sources_failed,
                 report.new_articles, report.extracted,
                 _summarise_failures(report), run_id),
            )
        db.meta_set("last_fetch_at", report.finished_at)
        STATE.update(running=False, last_report=report.as_dict())

    return report


def _summarise_failures(report: RunReport) -> str:
    failures = [f"{o.name}: {o.error}" for o in report.outcomes if not o.ok]
    return "\n".join(failures[:40])


def run_in_background(only_keys: list[str] | None = None) -> bool:
    """給 web UI 用。已經在跑就回 False，不會排隊疊起來。"""
    if STATE.snapshot()["running"]:
        return False

    def worker() -> None:
        try:
            run(only_keys)
        except Exception:
            traceback.print_exc()

    threading.Thread(target=worker, name="newsdesk-fetch", daemon=True).start()
    return True
