"""命令列工具。

    python -m newsdesk.cli doctor      逐一測試每個來源，告訴你哪些死了
    python -m newsdesk.cli fetch       抓一輪（給 cron 用，不用開瀏覽器）
    python -m newsdesk.cli stats       看目前存了多少東西
    python -m newsdesk.cli brief       整理一輪，把沒整理過的壓成主題卡
    python -m newsdesk.cli cards       在終端機翻整理過的卡片
    python -m newsdesk.cli daily       產生今天的簡報（不送訊息，--json 給程式吃）
    python -m newsdesk.cli daily-items 某天簡報的編號與回饋狀態
    python -m newsdesk.cli feedback    記下讀者的回饋（--json 給程式吃）
    python -m newsdesk.cli feedback-report  來源體檢與品質問題
    python -m newsdesk.cli export      把全部資料倒成 JSON
    python -m newsdesk.cli demo       塞示範資料，先看看介面長怎樣
    python -m newsdesk.cli reindex     重建全文搜尋索引
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from . import (ai, briefs, config, console, daily, db, demo, feedback, fetchers,
               pipeline, sources)

# 先把終端機調成能安全輸出 UTF-8（繁體中文版 Windows 的 cp950 主控台
# 印到 ✓ 之類的字元會直接丟 UnicodeEncodeError 中斷），再取顏色 ——
# 環境不支援 ANSI 時 console 會把色碼換成空字串。
console.setup()

GREEN, RED, YELLOW, DIM, OFF = (
    console.GREEN, console.RED, console.YELLOW, console.DIM, console.OFF)


def _setup() -> None:
    migrated = db.init_db()
    if migrated:
        print(f"[資料庫] 升級到 schema v{db.SCHEMA_VERSION}，補上欄位：{'、'.join(migrated)}")
    sources.sync_to_db()


def _emit(work) -> int:
    """跑一件事，最後印一行 JSON。給程式呼叫用（結束碼 0 成功／1 失敗）。

    例外也收斂成 {"ok": false, "reason": …}：呼叫端要的是看得懂的理由，
    不是 traceback。前面可能有別的訊息（例如資料庫升級），所以讀「最後一行 JSON」。
    """
    _setup()
    try:
        result = work()
    except Exception as e:                      # noqa: BLE001 —— 機器介面不丟例外
        result = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


# ---------------------------------------------------------------------------

def cmd_doctor(args) -> int:
    """一個一個連連看。這是你改完 sources.yaml 之後應該先跑的東西。"""
    _setup()
    targets = [s for s in sources.all_from_db(include_disabled=args.all) if s.is_fetchable]
    print(f"測試 {len(targets)} 個來源（設定檔：{sources.active_config_path()}）\n")

    def probe(src):
        try:
            result = fetchers.fetch(src)
        except Exception as e:
            return src, False, f"{type(e).__name__}: {e}", 0
        if result.not_modified:
            return src, True, "304 沒更新", 0
        return src, result.ok, result.error or "", len(result.items)

    good, bad = [], []
    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as pool:
        futures = [pool.submit(probe, s) for s in targets]
        for future in as_completed(futures):
            src, ok, msg, n = future.result()
            cat = config.CATEGORY_LABELS.get(src.category, src.category)
            if ok:
                good.append(src.key)
                print(f"{GREEN}  ok {OFF} [{cat}] {src.name} {DIM}— {n} 筆{OFF}")
            else:
                bad.append((src, msg))
                print(f"{RED} 壞了{OFF} [{cat}] {src.name}\n       {DIM}{msg}{OFF}")

    print(f"\n{GREEN}{len(good)} 個正常{OFF}，{RED}{len(bad)} 個有問題{OFF}")
    if bad:
        print(f"\n{YELLOW}接下來怎麼辦：{OFF}")
        print("  1. 去那個網站首頁找找看新的 RSS 網址（通常在頁尾，或試 /feed、/rss）")
        print(f"  2. 把新網址填回 {sources.active_config_path()}")
        print("  3. 真的找不到就把那筆設成 enabled: false，或改成 kind: manual 當書籤")
        print("\n有問題的 key：")
        for src, msg in bad:
            print(f"  {src.key:24} {msg[:90]}")
    return 0 if not bad else 1


def cmd_fetch(args) -> int:
    _setup()
    only = args.source or None
    report = pipeline.run(only_keys=only, do_extract=not args.no_extract)
    print(f"\n來源：{GREEN}{report.sources_ok} 成功{OFF}／{RED}{report.sources_failed} 失敗{OFF}")
    print(f"新文章：{report.new_articles} 篇")
    print(f"封存全文：{report.extracted} 篇成功，{report.extract_failed} 篇沒抓到")
    if report.sources_failed:
        print(f"\n{YELLOW}失敗的來源：{OFF}")
        for o in report.outcomes:
            if not o.ok:
                print(f"  {o.name}: {o.error}")
        print(f"\n跑 `python -m newsdesk.cli doctor` 看詳細狀況")
    return 0


def cmd_stats(args) -> int:
    _setup()
    totals = db.global_counts()
    print(f"資料庫：{config.DB_PATH}")
    size = config.DB_PATH.stat().st_size / 1_048_576 if config.DB_PATH.exists() else 0
    print(f"大小：{size:.1f} MB\n")
    print(f"文章總數  {totals['total']}")
    print(f"未讀      {totals['unread']}")
    print(f"保留      {totals['kept']}")
    print(f"已封存全文 {totals['archived']}\n")

    for c in config.CATEGORIES:
        n = db.counts_by_category().get(c["key"], {})
        print(f"  {c['label']:<8} 共 {n.get('total', 0):>5}　未讀 {n.get('unread', 0):>5}")

    rows = db.get_conn().execute(
        """SELECT extract_status, count(*) n FROM articles
           GROUP BY extract_status ORDER BY n DESC"""
    ).fetchall()
    print("\n封存狀態：")
    for r in rows:
        print(f"  {r['extract_status']:<10} {r['n']}")
    return 0


def cmd_brief(args) -> int:
    """整理一輪。--dry-run 只印預估，不呼叫 AI、不花錢。"""
    _setup()
    selection = briefs.select(args.scope, include_digested=args.redo)
    est = briefs.estimate(selection)
    if not est["articles"]:
        print(f"{est['scope_label']}裡沒有還沒整理過的文章。")
        return 0

    print(f"\n範圍 {est['scope_label']}｜送 {est['articles']} 篇、分 {est['batches']} 批"
          f"｜估 {YELLOW}${est['est_cost_usd']:.2f}{OFF}｜模型 {est['model']}")
    if est["deferred"]:
        print(f"{DIM}另外 {est['deferred']} 篇留到下一輪{OFF}")
    if est["reused_summaries"]:
        print(f"{DIM}其中 {est['reused_summaries']} 篇直接用已有的摘要，不重送全文{OFF}")
    if args.dry_run:
        print(f"\n{DIM}--dry-run，沒有真的呼叫 AI{OFF}")
        return 0

    print()
    result = briefs.build(args.scope, include_digested=args.redo)
    if not result.get("ok"):
        print(f"{RED}{result.get('reason')}{OFF}")
        return 1
    print(f"{GREEN}整理完了{OFF}：{result['cards']} 張卡，讀了 {result['articles']} 篇，"
          f"實際花費 ${result['cost_usd']:.4f}（估 ${result['est_cost_usd']:.2f}）")
    if result["dropped"]:
        print(f"{DIM}丟掉 {result['dropped']} 張引用不到來源的卡片{OFF}")
    for e in result["errors"]:
        print(f"{YELLOW}⚠ {e}{OFF}")
    return 0


def cmd_cards(args) -> int:
    """在終端機翻整理過的卡片。純查表，不花錢。"""
    _setup()
    items = briefs.cards(category=args.category, query=args.query, limit=args.limit)
    if not items:
        print("還沒有卡片。先跑 python -m newsdesk.cli brief")
        return 0
    last = None
    for c in items:
        if c["category"] != last:
            last = c["category"]
            print(f"\n{DIM}── {config.CATEGORY_LABELS.get(last, last)} ──{OFF}")
        mark = {3: f"{RED}▌{OFF}", 2: "▌", 1: f"{DIM}▌{OFF}"}[c["importance"]]
        print(f"{mark} {c['title']}")
        print(f"  {DIM}{c['gist']}{OFF}")
        print(f"  {DIM}來源 {len(c['sources'])} 篇｜{c['scope_label']}{OFF}")
    return 0


def cmd_skip_old(args) -> int:
    """把舊的未整理文章直接蓋章。不送 AI、不花錢，文章一篇都不刪。"""
    _setup()
    n = briefs.skip_older_than(args.days, scope=args.scope, dry_run=True)
    print(f"{args.days} 天前還沒整理的有 {n} 篇")
    if args.dry_run or not n:
        return 0
    n = briefs.skip_older_than(args.days, scope=args.scope)
    print(f"{n} 篇標成已整理（沒有呼叫 AI，沒有任何費用）")
    print(f"{DIM}文章本身一篇都沒刪，檯面上照樣搜得到{OFF}")
    return 0


def cmd_daily(args) -> int:
    """產生今天的簡報。不送訊息——送出是呼叫端（Telegram bot）的事。

    --json 印一行 JSON 給程式吃：{ok, day, blocks, items, cost_usd…}。
    """
    now = None
    if args.at:
        now = datetime.fromisoformat(args.at)
        if now.tzinfo is None:          # 沒寫時區就當台灣時間
            now = now.replace(tzinfo=daily.TW)
    if args.json:
        return _emit(lambda: daily.run(
            dry_run=args.dry_run, fetch=not args.no_fetch, now=now,
            window_hours=args.hours, once_per_day=args.once_per_day))

    _setup()
    result = daily.run(dry_run=args.dry_run, fetch=not args.no_fetch, now=now,
                       window_hours=args.hours, once_per_day=args.once_per_day)
    if result.get("fetch_error"):
        print(f"{YELLOW}抓新資料失敗，改用資料庫裡現有的：{result['fetch_error']}{OFF}")
    if result.get("skipped"):
        print(f"{DIM}{result.get('reason')}{OFF}")
        return 0
    if result.get("text"):
        print(result["text"])
    if not result.get("ok"):
        print(f"\n{RED}{result.get('reason')}{OFF}")
        return 1
    state = f"{DIM}--dry-run，沒有記錄{OFF}" if args.dry_run else \
        f"{GREEN}已記錄{OFF}（{len(result.get('blocks') or [])} 則待送）"
    split = result.get("cost_split") or {}
    detail = f"（挑選 ${split.get('triage', 0):.4f}＋寫稿 ${split.get('compose', 0):.4f}）" if split else ""
    print(f"\n候選 {result['candidates']} 篇｜花費 ${result['cost_usd']:.4f}{detail}｜"
          f"模型 {result.get('model')}｜{state}")
    return 0


def _day(value: str | None) -> str:
    """--day 收 today／yesterday／YYYY-MM-DD。日期以台灣時間為準。"""
    value = (value or "today").strip().lower()
    if value in ("today", "t", ""):
        return db.tw_day()
    if value in ("yesterday", "y"):
        return db.tw_day(datetime.now(timezone.utc) - timedelta(days=1))
    return value


def _tw_time(iso: str) -> str:
    """資料庫裡的 UTC 時間 → 台灣時間的「月/日 時:分」，給人看的。"""
    try:
        return datetime.fromisoformat(iso).astimezone(db.TW).strftime("%m/%d %H:%M")
    except ValueError:
        return iso


def _stars(rating: dict) -> str:
    """一則星等評分的人看版本：喜歡★4 有用★2 ✂「留言」。沒給的那一項就不寫。"""
    parts = []
    if rating["like"] is not None:
        parts.append(f"喜歡★{rating['like']}")
    if rating["useful"] is not None:
        parts.append(f"有用★{rating['useful']}")
    if rating["craft"]:
        parts.append("✂")
    if rating["note"]:
        parts.append(f"「{rating['note']}」")
    return " ".join(parts)


def cmd_daily_items(args) -> int:
    """那天的簡報有哪幾則、哪幾則還沒回饋過。回饋介面照這個畫選項。"""
    day = _day(args.day)
    if args.json:
        return _emit(lambda: feedback.items(day, pending_only=args.pending))

    _setup()
    data = feedback.items(day, pending_only=args.pending)
    if not data["items"]:
        print(f"{day} 沒有{'還沒回饋的' if args.pending else ''}項目。")
        return 0
    print(f"{day} 的簡報（整體評價：{feedback.OVERALL.get(data['overall'] or '', '還沒給')}）\n")
    if data["skipped_at"]:
        print(f"{YELLOW}按過「今天沒空看」（{_tw_time(data['skipped_at'])}）{OFF}\n")
    for i in data["items"]:
        axes = "、".join(f["axis"] for f in i["feedback"])
        if i["rating"]:
            # 星等是他給的，軸是換算出來、真的會影響挑選的那幾個
            marks = _stars(i["rating"]) + (f"  {DIM}→ {axes}{OFF}" if axes else "")
        else:
            marks = axes or f"{DIM}還沒回饋{OFF}"
        print(f"{i['position']:>2}. [{i['section']}] {i['title']}\n    {marks}")
    for n in data["notes"]:
        print(f"\n{DIM}整體留言：{n}{OFF}")
    print(f"\n還沒回饋的編號：{data['pending'] or '（都回饋過了）'}")
    return 0


def cmd_feedback(args) -> int:
    """收回饋。單則用 --item 配 --like/--useful/--craft（星等）或 --vote（舊的單選），
    整體用 --overall，今天沒空看用 --skip，一次給一包用 --stdin。"""
    payload: dict = {"day": _day(args.day)}
    if args.stdin:
        raw = json.load(sys.stdin)
        if not isinstance(raw, dict):
            print(f"{RED}stdin 要是一個 JSON 物件{OFF}")
            return 1
        payload.update(raw)
        payload["day"] = _day(raw.get("day") or args.day)
    rated = args.like is not None or args.useful is not None or args.craft
    if args.item is not None:
        if args.vote and rated:
            print(f"{RED}--vote 跟 --like／--useful／--craft 擇一：前者是舊的單選，後者是星等評分{OFF}")
            return 1
        if args.vote:
            payload.setdefault("votes", []).append(
                {"item": args.item, "vote": args.vote, "note": args.note or ""})
        elif rated:
            # 星星合不合格交給 feedback.record 檢查，--json 時才會拿到 JSON 的錯誤訊息
            payload.setdefault("ratings", []).append(
                {"item": args.item, "like": args.like, "useful": args.useful,
                 "craft": args.craft, "note": args.note or ""})
        else:
            print(f"{RED}--item 要配 --like／--useful／--craft（星等），"
                  f"或 --vote（{'／'.join(feedback.VOTES)}）{OFF}")
            return 1
    elif rated:
        print(f"{RED}--like／--useful／--craft 要配 --item（評哪一則）{OFF}")
        return 1
    elif args.note:
        payload["note"] = args.note
    if args.skip:
        payload["skip"] = True
    if args.overall:
        payload["overall"] = args.overall
    if args.missed:
        payload.setdefault("missed", []).extend(args.missed)

    if args.json:
        return _emit(lambda: feedback.record(payload))

    _setup()
    result = feedback.record(payload)
    if not result.get("ok"):
        print(f"{RED}{result.get('reason')}{OFF}")
        return 1
    print(f"{GREEN}收到 {result['saved']} 筆{OFF}（{result['day']}）")
    if result["unknown"]:
        print(f"{YELLOW}這些編號那天不存在，跳過：{result['unknown']}{OFF}")
    print(f"還沒回饋的編號：{result['pending'] or '（都回饋過了）'}")
    return 0


def cmd_feedback_report(args) -> int:
    """來源體檢與品質問題。要不要改興趣檔、要不要換來源，看這個。"""
    if args.json:
        return _emit(lambda: feedback.report(args.days))

    _setup()
    data = feedback.report(args.days)
    print(f"最近 {args.days} 天（{data['since']} 之後）\n")
    print(f"{'來源':<22}{'推出':>5}{'👍':>5}{'🚫':>5}{'🥱':>5}{'✂️':>5}")
    for s in data["sources"]:
        print(f"{s['name'][:20]:<22}{s['sent']:>5}{s['like']:>5}{s['topic']:>5}"
              f"{s['importance']:>5}{s['craft']:>5}")
    if data["demote"]:
        print(f"\n{YELLOW}配額降低的來源{OFF}："
              + "、".join(f"{k}→{v}" for k, v in data["demote"].items()))
    if data["craft"]:
        print(f"\n寫得不好（{len(data['craft'])} 則，不影響選材，要改的是寫稿那一段）：")
        for c in data["craft"][:10]:
            print(f"  {c['day']} #{c['position']} {c['title']}"
                  + (f"\n    {DIM}{c['note']}{OFF}" if c["note"] else ""))
    if data["overall"]:
        print("\n整體評價：" + "、".join(
            f"{feedback.OVERALL.get(k, k)} {v}" for k, v in data["overall"].items()))
    if data["missed"]:
        print(f"\n回報漏掉的（{len(data['missed'])} 筆）：")
        for m in data["missed"][:10]:
            print(f"  {m['day']} {m['text']}")
    if data["notes"]:
        print(f"\n留言（{len(data['notes'])} 則）：")
        for n in data["notes"][:10]:
            where = f"#{n['position']}" if n["position"] else "整體"
            print(f"  {n['day']} {where} {n['text']}")
    return 0


def cmd_export(args) -> int:
    _setup()
    conn = db.get_conn()
    payload = {
        "exported_at": db.now_iso(),
        "articles": [dict(r) for r in conn.execute(
            "SELECT * FROM articles WHERE is_hidden=0 ORDER BY published_at DESC").fetchall()],
        "notes": [dict(r) for r in conn.execute("SELECT * FROM notes").fetchall()],
        "tags": [dict(r) for r in conn.execute(
            """SELECT t.name, at.article_id FROM tags t
               JOIN article_tags at ON at.tag_id=t.id""").fetchall()],
        "briefs": [dict(r) for r in conn.execute("SELECT * FROM briefs").fetchall()],
        "brief_cards": [dict(r) for r in conn.execute("SELECT * FROM brief_cards").fetchall()],
        "card_articles": [dict(r) for r in conn.execute("SELECT * FROM card_articles").fetchall()],
    }
    out = args.out or "newsdesk-export.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"倒出 {len(payload['articles'])} 篇文章、{len(payload['notes'])} 則筆記 → {out}")
    return 0


def cmd_demo(args) -> int:
    _setup()
    if args.clear:
        print(f"清掉 {demo.clear()} 篇示範文章")
        return 0
    n = demo.seed()
    print(f"塞了 {n} 篇示範文章。跑 `python run.py` 就能看到介面長什麼樣。")
    print("看完要清掉：python -m newsdesk.cli demo --clear")
    return 0


def cmd_reindex(args) -> int:
    _setup()
    n = db.rebuild_fts()
    print(f"重建完成，索引了 {n} 篇")
    return 0


# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="newsdesk", description="情報桌命令列工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="測試每個來源還活著沒")
    p.add_argument("--all", action="store_true", help="連停用的來源也測")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("fetch", help="抓一輪")
    p.add_argument("--source", action="append", help="只抓指定的來源 key，可重複")
    p.add_argument("--no-extract", action="store_true", help="只抓標題，不抓全文")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("stats", help="看存了多少東西")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("brief", help="整理一輪，把沒整理過的文章壓成主題卡")
    p.add_argument("--scope", default="all", help="all 或某個領域的 key")
    p.add_argument("--dry-run", action="store_true",
                   help="只印預估，不呼叫 AI、不花錢")
    p.add_argument("--redo", action="store_true",
                   help="連已經整理過的也重讀（預設不會，同一篇只讀一次）")
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("cards", help="在終端機翻整理過的卡片")
    p.add_argument("--category", default=None)
    p.add_argument("--query", default=None)
    p.add_argument("--limit", type=int, default=60)
    p.set_defaults(func=cmd_cards)

    p = sub.add_parser("skip-old",
                       help="把 N 天前還沒整理的直接標成已整理（不花錢）")
    p.add_argument("--days", type=int, default=5)
    p.add_argument("--scope", default="all")
    p.add_argument("--dry-run", action="store_true", help="只看會影響幾篇，不寫入")
    p.set_defaults(func=cmd_skip_old)

    p = sub.add_parser("daily", help="產生今天的簡報（不送訊息）")
    p.add_argument("--json", action="store_true",
                   help="印一行 JSON：{ok, day, blocks, items, cost_usd…}，給 bot 吃")
    p.add_argument("--once-per-day", action="store_true",
                   help="今天已經產生過就直接跳過，不花錢（排好幾個時段補跑用）")
    p.add_argument("--dry-run", action="store_true",
                   help="只印出來，不記錄（還是會呼叫 AI）")
    p.add_argument("--no-fetch", action="store_true", help="不先抓新資料，直接用資料庫裡的")
    p.add_argument("--hours", type=int, default=None,
                   help=f"大事／快訊往回看幾小時（預設 {config.DAILY_WINDOW_HOURS}）")
    p.add_argument("--at", default=None,
                   help="假裝現在是這個時間，重播舊資料用，例如 2026-09-15T07:00")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("daily-items", help="某天簡報的編號、標題與回饋狀態")
    p.add_argument("--day", default="today", help="today／yesterday／YYYY-MM-DD")
    p.add_argument("--pending", action="store_true", help="只列還沒回饋過的")
    p.add_argument("--json", action="store_true", help="印一行 JSON，給 bot 吃")
    p.set_defaults(func=cmd_daily_items)

    p = sub.add_parser("feedback", help="記下讀者的回饋")
    p.add_argument("--day", default="today", help="today／yesterday／YYYY-MM-DD")
    p.add_argument("--item", type=int, default=None, help="簡報裡的編號")
    p.add_argument("--like", type=int, default=None, metavar="1-5",
                   help="喜歡幾顆星（配 --item；再評一次會整筆換掉）")
    p.add_argument("--useful", type=int, default=None, metavar="1-5",
                   help="有用幾顆星（配 --item）")
    p.add_argument("--craft", action="store_true", help="✂ 寫得不好（配 --item，跟星等一起記）")
    p.add_argument("--vote", choices=list(feedback.VOTES), default=None,
                   help="舊的單選：" + "；".join(f"{k}＝{v['label']}"
                                                for k, v in feedback.VOTES.items()))
    p.add_argument("--overall", choices=list(feedback.OVERALL), default=None,
                   help="對整則簡報的評價")
    p.add_argument("--note", default=None, help="自由文字；配 --item 就是對那一則說的")
    p.add_argument("--missed", action="append", help="回報漏掉的事，可重複")
    p.add_argument("--skip", action="store_true",
                   help="今天沒空看（只記時間，不影響選材、不算回饋）")
    p.add_argument("--stdin", action="store_true",
                   help='從 stdin 收一包 JSON：{"ratings":[{"item":3,"like":4,"useful":2}],'
                        '"votes":[{"item":5,"vote":"good"}],"overall":"ok","skip":true}')
    p.add_argument("--json", action="store_true", help="印一行 JSON，給 bot 吃")
    p.set_defaults(func=cmd_feedback)

    p = sub.add_parser("feedback-report", help="來源體檢與品質問題")
    p.add_argument("--days", type=int, default=feedback.SOURCE_REVIEW_DAYS)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_feedback_report)

    p = sub.add_parser("export", help="倒出全部資料成 JSON")
    p.add_argument("--out", help="輸出檔名")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("demo", help="塞示範資料，先看看介面長什麼樣")
    p.add_argument("--clear", action="store_true", help="清掉示範資料")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("reindex", help="重建全文搜尋索引")
    p.set_defaults(func=cmd_reindex)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
