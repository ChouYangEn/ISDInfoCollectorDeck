"""冒煙測試：不連外網，用假資料把整條路徑走一遍。

    python -m tests.test_smoke

會建一個暫時的資料庫（不會動到你的 data/newsdesk.db），
測 RSS 解析 → 寫入去重 → 閱讀狀態 → 筆記標籤 → 全文搜尋 → 所有 API 端點。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="newsdesk-test-")
os.environ["NEWSDESK_DATA_DIR"] = TMP
os.environ["NEWSDESK_AUTO_FETCH_MINUTES"] = "0"
os.environ.pop("ANTHROPIC_API_KEY", None)
# 明確關掉 AI，不管跑測試的這台機器有沒有裝、登入官方 Claude Code —— 冒煙測試
# 不連外網、不花錢，AI 呼叫一律經過子程序打 Claude Code，絕對不能在測試裡發生。
os.environ["NEWSDESK_AI_AUTH"] = "off"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from newsdesk import console, db, sources, store  # noqa: E402

# 繁體中文版 Windows 的 cp950 主控台印不出 ✓／✗，不先轉 UTF-8 會中斷測試
console.setup()
from newsdesk.fetchers import rss  # noqa: E402
from newsdesk.fetchers.base import RawItem, is_too_old, to_utc_iso  # noqa: E402

PASS, FAIL = 0, 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  {console.GREEN}✓{console.OFF} {label}")
    else:
        FAIL += 1
        print(f"  {console.RED}✗{console.OFF} {label} {detail}")


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>測試來源</title>
  <item>
    <title>台積電宣布 2 奈米製程進度</title>
    <link>https://example.test/a1</link>
    <guid>https://example.test/a1</guid>
    <pubDate>Mon, 01 Sep 2025 08:00:00 +0800</pubDate>
    <description>&lt;p&gt;內文段落，講了一些關於半導體產能的事情。&lt;/p&gt;</description>
  </item>
  <item>
    <title>Second story in English</title>
    <link>https://example.test/a2</link>
    <guid>tag:example.test,2025:a2</guid>
    <pubDate>Sun, 31 Aug 2025 20:30:00 +0000</pubDate>
    <description>An English summary of the second story.</description>
  </item>
</channel></rss>"""


def main() -> int:
    print(f"\n{console.BOLD}情報桌冒煙測試{console.OFF}")
    print(f"暫時資料庫：{TMP}\n")

    # ---------------------------------------------------------- 資料庫 ---
    print("資料庫")
    db.init_db()
    check("schema 建立成功", db.get_conn().execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0] >= 8)
    check("FTS5 虛擬表存在", db.get_conn().execute(
        "SELECT count(*) FROM sqlite_master WHERE name='articles_fts'").fetchone()[0] == 1)

    # ---------------------------------------------------------- 設定檔 ---
    print("\n來源設定")
    result = sources.load_yaml()
    check("預設來源檔解析無誤", not result.errors, str(result.errors[:2]))
    check(f"載入 {len(result.sources)} 個來源", len(result.sources) > 30)
    stats = sources.sync_to_db(result)
    check(f"同步進資料庫（新增 {stats['added']}）", stats["added"] == len(result.sources))
    check("重跑同步不會重複新增", sources.sync_to_db(result)["added"] == 0)

    # -------------------------------------------------------- RSS 解析 ---
    print("\nRSS 解析")
    import feedparser
    parsed = feedparser.parse(SAMPLE_RSS)
    items = [rss._entry_to_item(e) for e in parsed.entries]
    check("解出 2 筆", len(items) == 2)
    check("中文標題正確", items[0].title == "台積電宣布 2 奈米製程進度")
    check("HTML 標籤被剝乾淨", "<p>" not in (items[0].summary or ""))
    check("時間轉成 UTC ISO", (items[0].published_at or "").startswith("2025-09-01T00:00:00"))
    check("guid 抓到 tag: 形式", items[1].guid.startswith("tag:"))

    # -------------------------------------------------------- 寫入去重 ---
    print("\n寫入與去重")
    with db.tx() as conn:
        id1, new1 = store.upsert_article(conn, "technews", "chips", items[0])
        id2, new2 = store.upsert_article(conn, "technews", "chips", items[1])
    check("兩筆都是新的", new1 and new2)
    with db.tx() as conn:
        id1b, new1b = store.upsert_article(conn, "technews", "chips", items[0])
    check("同一筆再寫一次不會重複", (not new1b) and id1b == id1)

    with db.tx() as conn:
        store.upsert_article(conn, "technews", "chips", RawItem(
            guid="x3", url="https://example.test/a3",
            title="第三篇：AI 晶片需求與資料中心電力",
            published_at=to_utc_iso("2025-09-02T10:00:00Z"),
            summary="關於資料中心電力消耗的分析"))
    check("總共 3 篇", db.global_counts()["total"] == 3)

    # ------------------------------------------------------ 全文與搜尋 ---
    print("\n全文封存與搜尋")
    from newsdesk.extract import Extraction
    store.save_extraction(id1, Extraction(
        status="ok", text="台積電在法說會上說明 2 奈米量產時程，並提到 CoWoS 封裝產能翻倍。",
        html="<p>台積電在法說會上說明 2 奈米量產時程。</p>", word_count=42))
    art = store.get_article(id1)
    check("全文存進去了", art["extract_status"] == "ok" and "CoWoS" in art["content_text"])

    found = store.list_articles(query="CoWoS")
    check("FTS 搜得到封存全文的關鍵字", found["total"] == 1, f"實際 {found['total']}")
    check("搜不存在的字回 0", store.list_articles(query="zzzznotfound")["total"] == 0)
    check("含特殊字元的搜尋不會炸", store.list_articles(query='a"b(c)')["total"] >= 0)

    # -------------------------------------------------------- 閱讀狀態 ---
    print("\n閱讀狀態（點開 ≠ 已讀）")
    store.record_open(id1)
    store.record_open(id1)
    art = store.get_article(id1)
    check("點開兩次有記錄", art["open_count"] == 2)
    check("點開不會自動標成已讀", art["is_read"] == 0)

    store.set_read(id1, True)
    art = store.get_article(id1)
    check("按下已讀才會變已讀", art["is_read"] == 1 and art["read_at"])
    check("未讀數少 1", db.global_counts()["unread"] == 2)

    store.set_read(id1, False)
    check("可以取消已讀", store.get_article(id1)["is_read"] == 0)

    store.set_kept(id2, True)
    check("保留生效", db.global_counts()["kept"] == 1)
    store.set_rating(id2, 9)
    check("評分被夾在 1..5", store.get_article(id2)["rating"] == 5)

    # 抓取不能覆蓋閱讀痕跡
    store.set_read(id1, True)
    with db.tx() as conn:
        store.upsert_article(conn, "technews", "chips", items[0])
    check("重抓不會洗掉已讀狀態", store.get_article(id1)["is_read"] == 1)

    # ---------------------------------------------------- 筆記與標籤 ---
    print("\n筆記與標籤")
    note = store.add_note(id1, "重點：CoWoS 產能是瓶頸，值得追蹤上游供應商")
    check("筆記存好", store.get_article(id1)["notes"][0]["id"] == note["id"])
    store.update_note(note["id"], "改過的內容")
    check("筆記可修改", store.get_article(id1)["notes"][0]["body"] == "改過的內容")
    try:
        store.add_note(id1, "   ")
        check("空筆記應該被擋", False)
    except ValueError:
        check("空筆記被擋下來", True)

    store.set_tags(id1, ["半導體", "待追蹤", "半導體"])
    check("標籤去重", store.get_article(id1)["tags"] == ["半導體", "待追蹤"])
    check("依標籤篩選", store.list_articles(tag="半導體")["total"] == 1)
    store.set_tags(id1, [])
    check("清空標籤後孤兒標籤被清掉", len(store.all_tags()) == 0)

    # ------------------------------------------------------------ 篩選 ---
    print("\n清單篩選")
    check("依分類", store.list_articles(category="chips")["total"] == 3)
    check("空分類回 0", store.list_articles(category="gaming")["total"] == 0)
    check("只看未讀", store.list_articles(status="unread")["total"] == 2)
    check("只看保留", store.list_articles(status="kept")["total"] == 1)
    check("只看已封存", store.list_articles(status="archived")["total"] == 1)
    check("依來源", store.list_articles(source_key="technews")["total"] == 3)
    page = store.list_articles(limit=2)
    check("分頁 has_more 正確", page["has_more"] and len(page["items"]) == 2)

    # ------------------------------------------------------------ 時效 ---
    print("\n時效判斷")
    check("兩年前的算太舊", is_too_old("2023-01-01T00:00:00+00:00", 14))
    check("沒有日期的照收", not is_too_old(None, 14))

    # ------------------------------------------------------------- API ---
    print("\nHTTP API")
    from newsdesk.web import create_app
    app = create_app()
    client = app.test_client()

    r = client.get("/")
    check("首頁 200", r.status_code == 200)
    check("首頁有三欄骨架", b'class="inspector"' in r.data and b'class="rail"' in r.data)

    r = client.get("/api/bootstrap")
    check("bootstrap 200", r.status_code == 200)
    boot = r.get_json()
    check("bootstrap 有分類與來源", len(boot["categories"]) == 8 and len(boot["sources"]) > 30)
    check("AI 關閉時 ai_enabled=false", boot["ai_enabled"] is False)

    check("文章列表", client.get("/api/articles?status=all").get_json()["total"] == 3)
    check("單篇文章", client.get(f"/api/articles/{id1}").status_code == 200)
    check("不存在的文章回 404", client.get("/api/articles/999999").status_code == 404)

    r = client.post(f"/api/articles/{id2}/read", json={"read": True})
    check("標記已讀 API", r.get_json()["state"]["is_read"] == 1)
    r = client.post(f"/api/articles/{id2}/open")
    check("開啟 API 不影響已讀", r.get_json()["is_read"] == 1)

    r = client.post(f"/api/articles/{id1}/notes", json={"body": "從 API 寫的筆記"})
    check("新增筆記 API 回 201", r.status_code == 201)
    check("空筆記 API 回 400",
          client.post(f"/api/articles/{id1}/notes", json={"body": ""}).status_code == 400)

    check("標籤 API", client.post(f"/api/articles/{id1}/tags",
                                 json={"tags": ["測試"]}).get_json()["tags"] == ["測試"])
    check("健康檢查 API", client.get("/api/health").status_code == 200)
    check("抓取狀態 API", client.get("/api/fetch/status").get_json()["running"] is False)

    r = client.post("/api/digest", json={})
    check("AI 關閉時簡報回 503 並說明原因",
          r.status_code == 503 and "NEWSDESK_AI_AUTH" in r.get_json()["reason"])

    check("靜態 CSS 有出", client.get("/static/app.css").status_code == 200)
    check("靜態 JS 有出", client.get("/static/app.js").status_code == 200)

    # ---------------------------------------------------------- 索引重建 ---
    print("\n維護")
    check("重建索引", db.rebuild_fts() == 3)
    check("重建後還搜得到", store.list_articles(query="CoWoS")["total"] == 1)

    print(f"\n{console.BOLD}{PASS} 通過，{FAIL} 失敗{console.OFF}")
    if FAIL == 0:
        print(f"{console.GREEN}整條路徑都通。{console.OFF}\n")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
