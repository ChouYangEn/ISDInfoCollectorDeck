"""命令列工具。

    python -m newsdesk.cli doctor      逐一測試每個來源，告訴你哪些死了
    python -m newsdesk.cli fetch       抓一輪（給 cron 用，不用開瀏覽器）
    python -m newsdesk.cli stats       看目前存了多少東西
    python -m newsdesk.cli brief       整理一輪，把沒整理過的壓成主題卡
    python -m newsdesk.cli cards       在終端機翻整理過的卡片
    python -m newsdesk.cli daily       產生今天的簡報並送到 Telegram
    python -m newsdesk.cli telegram-check  檢查 Telegram 設定、找 chat id
    python -m newsdesk.cli export      把全部資料倒成 JSON
    python -m newsdesk.cli demo       塞示範資料，先看看介面長怎樣
    python -m newsdesk.cli reindex     重建全文搜尋索引
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from . import (ai, briefs, config, console, daily, db, demo, fetchers, pipeline,
               sources, telegram)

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
    """產生今天的簡報。--dry-run 只印出來，不送 Telegram、不記錄。"""
    _setup()
    now = None
    if args.at:
        now = datetime.fromisoformat(args.at)
        if now.tzinfo is None:          # 沒寫時區就當台灣時間
            now = now.replace(tzinfo=daily.TW)
    result = daily.run(dry_run=args.dry_run, fetch=not args.no_fetch, now=now,
                       window_hours=args.hours)
    if result.get("fetch_error"):
        print(f"{YELLOW}抓新資料失敗，改用資料庫裡現有的：{result['fetch_error']}{OFF}")
    if result.get("text"):
        print(result["text"])
    if not result.get("ok"):
        print(f"\n{RED}{result.get('reason')}{OFF}")
        return 1
    where = f"{DIM}--dry-run，沒有送出{OFF}" if args.dry_run else \
        f"{GREEN}已送到 Telegram（{result.get('messages', 1)} 則）{OFF}"
    split = result.get("cost_split") or {}
    detail = f"（挑選 ${split.get('triage', 0):.4f}＋寫稿 ${split.get('compose', 0):.4f}）" if split else ""
    print(f"\n候選 {result['candidates']} 篇｜花費 ${result['cost_usd']:.4f}{detail}｜"
          f"模型 {result.get('model')}｜{where}")
    return 0


def cmd_telegram_check(args) -> int:
    """確認 bot token 有效、chat id 有設；需要的話幫你找 chat id、送一則測試訊息。"""
    try:
        bot = telegram.me()
    except telegram.TelegramError as e:
        print(f"{RED}{e}{OFF}")
        return 1
    print(f"{GREEN}bot 正常{OFF}：@{bot.get('username')}（{bot.get('first_name')}）")
    print(f"設定來源：{telegram.credentials_source()}")

    if args.find_chat:
        chats = telegram.recent_chats()
        if not chats:
            print("最近沒有人傳訊息給這個 bot。先在 Telegram 傳一則訊息給它，再跑一次。")
        for c in chats:
            print(f"  chat id {c['id']}  {c['type']}  {c['name']}")
        if chats:
            print(f"{DIM}把你的 chat id 填進 .env 的 TELEGRAM_CHAT_ID{OFF}")

    if telegram.credentials()[1]:
        print("chat id 已設定")
    else:
        print(f"{YELLOW}chat id 還沒設定{OFF}（用 --find-chat 找）")
        return 1

    if args.send_test:
        try:
            telegram.send("情報桌：連線測試成功。之後每天早上的簡報會送到這裡。")
        except telegram.TelegramError as e:
            print(f"{RED}{e}{OFF}")
            return 1
        print(f"{GREEN}測試訊息送出了{OFF}")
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

    p = sub.add_parser("daily", help="產生今天的簡報並送到 Telegram")
    p.add_argument("--dry-run", action="store_true",
                   help="只印出來，不送 Telegram、不記錄（還是會呼叫 AI）")
    p.add_argument("--no-fetch", action="store_true", help="不先抓新資料，直接用資料庫裡的")
    p.add_argument("--hours", type=int, default=None,
                   help=f"大事／快訊往回看幾小時（預設 {config.DAILY_WINDOW_HOURS}）")
    p.add_argument("--at", default=None,
                   help="假裝現在是這個時間，重播舊資料用，例如 2026-09-15T07:00")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("telegram-check", help="檢查 Telegram 設定")
    p.add_argument("--find-chat", action="store_true",
                   help="讀最近的訊息找 chat id（共用 ClawBot 或 bot 同時被別的程式收訊息時別用）")
    p.add_argument("--send-test", action="store_true", help="送一則測試訊息")
    p.set_defaults(func=cmd_telegram_check)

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
