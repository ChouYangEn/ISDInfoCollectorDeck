"""命令列工具。

    python -m newsdesk.cli doctor      逐一測試每個來源，告訴你哪些死了
    python -m newsdesk.cli fetch       抓一輪（給 cron 用，不用開瀏覽器）
    python -m newsdesk.cli stats       看目前存了多少東西
    python -m newsdesk.cli digest      在終端機印出「我錯過了什麼」
    python -m newsdesk.cli export      把全部資料倒成 JSON
    python -m newsdesk.cli demo       塞示範資料，先看看介面長怎樣
    python -m newsdesk.cli reindex     重建全文搜尋索引
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import ai, config, console, db, demo, fetchers, pipeline, sources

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


def cmd_digest(args) -> int:
    _setup()
    try:
        result = ai.build_digest(category=args.category, limit=args.limit)
    except ai.AIUnavailable as e:
        print(f"{RED}{e}{OFF}")
        return 1
    if not result.get("ok"):
        print(result.get("reason"))
        return 1
    print(f"\n{DIM}讀了 {result['article_count']} 篇未讀｜{result['model']}{OFF}\n")
    print(result["body"])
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
        "digests": [dict(r) for r in conn.execute("SELECT * FROM digests").fetchall()],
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

    p = sub.add_parser("digest", help="在終端機印出 AI 簡報")
    p.add_argument("--category", help="限定某個分類")
    p.add_argument("--limit", type=int, default=60)
    p.set_defaults(func=cmd_digest)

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
