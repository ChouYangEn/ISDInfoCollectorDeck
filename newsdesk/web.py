"""Flask 應用。

架構：後端只吐 JSON，前端一頁式（templates/index.html + static/app.js）。
這樣標記已讀、寫筆記、切分頁都不會整頁重新載入，看新聞的時候不會被打斷。
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request

from . import __version__, ai, briefs, config, db, pipeline, sources, store


def create_app() -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False

    migrated = db.init_db()
    if migrated:
        print(f"[資料庫] 升級到 schema v{db.SCHEMA_VERSION}，補上欄位：{'、'.join(migrated)}")
    sync = sources.sync_to_db()
    if sync["added"] or sync["retired"]:
        print(f"[設定] 來源同步：新增 {sync['added']}，停用 {sync['retired']}")

    _register_routes(app)
    return app


def _register_routes(app: Flask) -> None:

    # ---------------------------------------------------------------- 頁面 --
    @app.route("/")
    def index():
        return render_template(
            "index.html",
            version=__version__,
            ai_enabled=ai.available(),
            categories=config.CATEGORIES,
        )

    # ------------------------------------------------------------ 啟動資料 --
    @app.get("/api/bootstrap")
    def bootstrap():
        by_cat = db.counts_by_category()
        undigested = briefs.undigested_counts()
        cats = [
            {**c, **by_cat.get(c["key"], {"total": 0, "unread": 0, "kept": 0}),
             "undigested": undigested.get(c["key"], 0)}
            for c in config.CATEGORIES
        ]
        last_visit = db.meta_get("last_visit_at")
        db.meta_set("last_visit_at", db.now_iso())

        src_rows = db.get_conn().execute(
            """SELECT s.key, s.name, s.category, s.kind, s.url, s.home_url,
                      s.enabled, s.last_ok_at, s.last_error, s.last_error_at, s.note,
                      (SELECT count(*) FROM articles a
                        WHERE a.source_key=s.key AND a.is_read=0 AND a.is_hidden=0) AS unread
               FROM sources s WHERE s.enabled=1 ORDER BY s.sort_order"""
        ).fetchall()

        return jsonify({
            "version": __version__,
            "categories": cats,
            "totals": db.global_counts(),
            "sources": [dict(r) for r in src_rows],
            "tags": store.all_tags(),
            "ai_enabled": ai.available(),
            "ai_model": config.AI_MODEL if ai.available() else None,
            "last_fetch_at": db.meta_get("last_fetch_at"),
            "last_visit_at": last_visit,
            "days_away": _days_since(last_visit),
            "auto_fetch_minutes": config.AUTO_FETCH_MINUTES,
            "fetch_state": pipeline.STATE.snapshot(),
            "brief_state": briefs.STATE.snapshot(),
            "undigested_total": sum(undigested.values()),
        })

    # -------------------------------------------------------------- 文章 --
    @app.get("/api/articles")
    def api_articles():
        return jsonify(store.list_articles(
            category=request.args.get("category"),
            status=request.args.get("status", "all"),
            source_key=request.args.get("source") or None,
            query=request.args.get("q") or None,
            tag=request.args.get("tag") or None,
            limit=min(int(request.args.get("limit", 50)), 200),
            offset=int(request.args.get("offset", 0)),
        ))

    @app.get("/api/articles/<int:article_id>")
    def api_article(article_id: int):
        article = store.get_article(article_id)
        if article is None:
            return jsonify({"error": "找不到這篇文章"}), 404
        return jsonify(article)

    @app.post("/api/articles/<int:article_id>/open")
    def api_open(article_id: int):
        # 只記錄「點開過」。刻意不動已讀狀態。
        return jsonify(store.record_open(article_id) or {})

    @app.post("/api/articles/<int:article_id>/read")
    def api_read(article_id: int):
        is_read = bool((request.json or {}).get("read", True))
        state = store.set_read(article_id, is_read)
        if state is None:
            return jsonify({"error": "找不到這篇文章"}), 404
        return jsonify({"state": state, "counts": db.counts_by_category(),
                        "totals": db.global_counts()})

    @app.post("/api/articles/<int:article_id>/keep")
    def api_keep(article_id: int):
        is_kept = bool((request.json or {}).get("kept", True))
        state = store.set_kept(article_id, is_kept)
        if state is None:
            return jsonify({"error": "找不到這篇文章"}), 404
        return jsonify({"state": state, "counts": db.counts_by_category(),
                        "totals": db.global_counts()})

    @app.post("/api/articles/<int:article_id>/rating")
    def api_rating(article_id: int):
        rating = (request.json or {}).get("rating")
        return jsonify(store.set_rating(article_id, rating) or {})

    @app.post("/api/articles/read-many")
    def api_read_many():
        ids = [int(i) for i in (request.json or {}).get("ids", [])]
        n = store.mark_many_read(ids)
        return jsonify({"marked": n, "counts": db.counts_by_category(),
                        "totals": db.global_counts()})

    # -------------------------------------------------------------- 筆記 --
    @app.post("/api/articles/<int:article_id>/notes")
    def api_add_note(article_id: int):
        body = (request.json or {}).get("body", "")
        try:
            return jsonify(store.add_note(article_id, body)), 201
        except ValueError as e:
            return jsonify({"error": str(e)}), 400

    @app.put("/api/notes/<int:note_id>")
    def api_update_note(note_id: int):
        body = (request.json or {}).get("body", "")
        try:
            note = store.update_note(note_id, body)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        if note is None:
            return jsonify({"error": "找不到這則筆記"}), 404
        return jsonify(note)

    @app.delete("/api/notes/<int:note_id>")
    def api_delete_note(note_id: int):
        store.delete_note(note_id)
        return jsonify({"deleted": True})

    @app.get("/api/notes")
    def api_notes():
        return jsonify({"items": store.recent_notes(
            limit=min(int(request.args.get("limit", 40)), 200))})

    # -------------------------------------------------------------- 標籤 --
    @app.post("/api/articles/<int:article_id>/tags")
    def api_set_tags(article_id: int):
        names = (request.json or {}).get("tags", [])
        if not isinstance(names, list):
            return jsonify({"error": "tags 必須是一個陣列"}), 400
        return jsonify({"tags": store.set_tags(article_id, names),
                        "all_tags": store.all_tags()})

    # -------------------------------------------------------------- 抓取 --
    @app.post("/api/fetch")
    def api_fetch():
        only = (request.json or {}).get("sources")
        started = pipeline.run_in_background(only)
        return jsonify({
            "started": started,
            "message": "開始抓取" if started else "已經在抓了，等它跑完",
            "state": pipeline.STATE.snapshot(),
        })

    @app.get("/api/fetch/status")
    def api_fetch_status():
        snap = pipeline.STATE.snapshot()
        snap["counts"] = db.counts_by_category()
        snap["totals"] = db.global_counts()
        snap["last_fetch_at"] = db.meta_get("last_fetch_at")
        return jsonify(snap)

    @app.get("/api/health")
    def api_health():
        rows = db.get_conn().execute(
            """SELECT key, name, category, last_ok_at, last_error, last_error_at,
                      ok_count, fail_count
               FROM sources WHERE enabled=1 ORDER BY
               CASE WHEN last_error IS NOT NULL THEN 0 ELSE 1 END, sort_order"""
        ).fetchall()
        runs = db.get_conn().execute(
            "SELECT * FROM fetch_runs ORDER BY started_at DESC LIMIT 10"
        ).fetchall()
        return jsonify({"sources": [dict(r) for r in rows],
                        "runs": [dict(r) for r in runs],
                        "config_path": str(sources.active_config_path())})

    # ------------------------------------------------------------ 整理台 --
    def _scope_args() -> tuple[str, list[int] | None, bool]:
        payload = request.json or {}
        raw_ids = payload.get("ids") or None
        ids = [int(i) for i in raw_ids] if raw_ids else None
        return (payload.get("scope") or "all", ids,
                bool(payload.get("include_digested")))

    @app.post("/api/briefs/estimate")
    def api_brief_estimate():
        """按下去之前先看這次會送多少、大概花多少。不呼叫 AI，不花錢。"""
        scope, ids, include_digested = _scope_args()
        selection = briefs.select(scope, ids=ids, include_digested=include_digested)
        return jsonify(briefs.estimate(selection))

    @app.post("/api/briefs/build")
    def api_brief_build():
        if not ai.available():
            return jsonify({"ok": False, "reason": "AI 功能沒開，整理不了。"}), 503
        scope, ids, include_digested = _scope_args()
        started = briefs.run_in_background(scope, ids=ids,
                                           include_digested=include_digested)
        return jsonify({
            "started": started,
            "message": "開始整理" if started else "已經在整理了，等它跑完",
            "state": briefs.STATE.snapshot(),
        })

    @app.get("/api/briefs/status")
    def api_brief_status():
        snap = briefs.STATE.snapshot()
        snap["undigested"] = briefs.undigested_counts()
        snap["undigested_total"] = sum(snap["undigested"].values())
        return jsonify(snap)

    @app.get("/api/briefs")
    def api_briefs():
        return jsonify({
            "items": briefs.recent(limit=min(int(request.args.get("limit", 40)), 200)),
            "undigested": briefs.undigested_counts(),
        })

    @app.get("/api/briefs/<int:brief_id>")
    def api_brief(brief_id: int):
        brief = briefs.get(brief_id)
        if brief is None:
            return jsonify({"error": "找不到這一期"}), 404
        return jsonify(brief)

    @app.delete("/api/briefs/<int:brief_id>")
    def api_brief_delete(brief_id: int):
        return jsonify(briefs.delete(brief_id))

    @app.post("/api/briefs/skip-old")
    def api_brief_skip_old():
        """把 N 天前還沒整理的直接蓋章。不送 AI、不花錢，文章一篇都不刪。"""
        payload = request.json or {}
        try:
            days = int(payload.get("days", 30))
        except (TypeError, ValueError):
            return jsonify({"error": "days 要是一個數字"}), 400
        if days < 1:
            return jsonify({"error": "days 至少要是 1，不然會把今天抓的也蓋掉"}), 400
        n = briefs.skip_older_than(days, scope=payload.get("scope") or "all")
        return jsonify({"skipped": n, "undigested": briefs.undigested_counts()})

    @app.get("/api/brief-cards")
    def api_brief_cards():
        return jsonify({"items": briefs.cards(
            category=request.args.get("category"),
            kept_only=request.args.get("kept") == "1",
            query=request.args.get("q") or None,
            limit=min(int(request.args.get("limit", 120)), 400),
        )})

    @app.post("/api/brief-cards/<int:card_id>/keep")
    def api_brief_card_keep(card_id: int):
        kept = bool((request.json or {}).get("kept", True))
        state = briefs.set_card_kept(card_id, kept)
        if state is None:
            return jsonify({"error": "找不到這張卡"}), 404
        return jsonify(state)

    # ---------------------------------------------------------------- AI --
    @app.post("/api/digest")
    def api_digest():
        payload = request.json or {}
        category = payload.get("category")
        try:
            result = ai.build_digest(category=category,
                                     limit=int(payload.get("limit", 60)))
        except ai.AIUnavailable as e:
            return jsonify({"ok": False, "reason": str(e)}), 503
        return jsonify(result)

    @app.get("/api/digest/latest")
    def api_digest_latest():
        return jsonify(ai.latest_digest(request.args.get("category")) or {})

    @app.post("/api/articles/<int:article_id>/summarize")
    def api_summarize(article_id: int):
        try:
            return jsonify(ai.summarize_article(
                article_id, force=bool((request.json or {}).get("force"))))
        except ai.AIUnavailable as e:
            return jsonify({"ok": False, "reason": str(e)}), 503
        except ValueError as e:
            return jsonify({"ok": False, "reason": str(e)}), 404

    @app.post("/api/synthesize")
    def api_synthesize():
        question = (request.json or {}).get("question", "").strip()
        if not question:
            return jsonify({"ok": False, "reason": "要先給一個問題"}), 400
        try:
            return jsonify(ai.synthesize(question))
        except ai.AIUnavailable as e:
            return jsonify({"ok": False, "reason": str(e)}), 503

    # ------------------------------------------------------------ 錯誤處理 --
    @app.errorhandler(500)
    def on_error(e):
        return jsonify({"error": "伺服器出錯了，看終端機的錯誤訊息", "detail": str(e)}), 500


def _days_since(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        from dateutil import parser as dp
        delta = datetime.now(timezone.utc) - dp.isoparse(iso)
        return max(0, delta.days)
    except (ValueError, TypeError):
        return None
