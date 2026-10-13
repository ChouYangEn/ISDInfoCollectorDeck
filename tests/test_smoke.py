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
# Telegram 也一樣：就算 .env 裡填了真的 bot，測試也絕對不能送出任何訊息。
# 設成空字串而不是 pop 掉，因為 config 讀 .env 用的是 setdefault，已存在的鍵不會被覆蓋。
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""
# 還要關掉「沒填就讀 ClawBot 設定檔」：不然測試會在旁邊的資料夾找到真的 bot。
os.environ["NEWSDESK_TELEGRAM_CLAWBOT_CONFIG"] = ""

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from newsdesk import briefs, config, console, db, sources, store  # noqa: E402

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

    # ---------------------------------------------------------- 整理台 ---
    # 這一段的重點只有一個：同一篇文章不會被 AI 讀第二次。
    # 整個測試不呼叫任何 AI（NEWSDESK_AI_AUTH=off），走的是選材與蓋章那條路。
    print("\n整理台")

    sel = briefs.select("all")
    all_ids = [p.id for p in sel.picks]
    check("選材撈得到還沒整理的文章", len(all_ids) == 3, f"(實得 {len(all_ids)})")
    check("保留過的排在最前面", sel.picks[0].id == id2,
          f"(第一名是 {sel.picks[0].id}，期望保留過的 {id2})")

    est = briefs.estimate(sel)
    check("預估算得出金額", est["est_cost_usd"] > 0 and est["articles"] == 3)
    check("預估不會去呼叫 AI", est["batches"] >= 1)

    # 模擬「送進 AI、只有一篇進了卡片」
    fake = {"cards": [
        {"category": "chips", "title": "一件真的事", "gist": "有依據",
         "why": "", "importance": 3, "sources": [id2]},
        {"category": "chips", "title": "編出來的", "gist": "引用不到來源",
         "why": "", "importance": 3, "sources": [987654]},
        {"category": "不存在的領域", "title": "領域填錯但來源是對的",
         "gist": "應該被修正成來源文章的領域", "why": "", "importance": 9,
         "sources": [id1]},
        {"category": "chips", "title": "", "gist": "沒有標題",
         "why": "", "importance": 1, "sources": [id1]},
    ]}
    clean, dropped = briefs.validate(fake, {p.id: p.category for p in sel.picks})
    check("引用不到來源的卡片被丟掉", dropped == 2, f"(丟掉 {dropped} 張，期望 2)")
    check("領域填錯會用來源文章的領域修正",
          any(c["title"].startswith("領域填錯") and c["category"] in config.CATEGORY_LABELS
              for c in clean))
    check("importance 會夾回 1~3", all(1 <= c["importance"] <= 3 for c in clean))

    brief_id = briefs._persist(sel, sel.picks, clean, "示範總覽", "test-model", 0.0)
    check("一期存得起來", briefs.get(brief_id) is not None)
    check("卡片連得到來源文章",
          all(len(c["sources"]) >= 1 for c in briefs.get(brief_id)["cards"]))

    # 這是整個功能的核心保證
    check("送進去的每一篇都蓋章（不是只有進卡片的那些）",
          len(briefs.select("all").picks) == 0,
          f"(還剩 {len(briefs.select('all').picks)} 篇沒蓋章)")
    check("未整理計數歸零", sum(briefs.undigested_counts().values()) == 0)
    carded = {a["id"] for c in briefs.get(brief_id)["cards"] for a in c["sources"]}
    check("沒進卡片的文章一樣算整理過", len(carded) < 3 and len(carded) >= 1,
          f"(進卡片的只有 {len(carded)} 篇，但三篇都該蓋章)")

    check("明確指定才會重讀已整理的",
          len(briefs.select("all", include_digested=True).picks) == 3)

    # 刪掉一期不該把文章放回未整理清單 —— 那些文章確實已經被讀過、付過錢了
    briefs.delete(brief_id)
    check("刪掉一期之後卡片跟著走", len(briefs.cards()) == 0)
    check("刪掉一期不會讓文章重新變成未整理",
          len(briefs.select("all").picks) == 0)

    # skip-old：不花錢就把舊帳清掉，但不能誤傷新的
    with db.tx() as conn:
        conn.execute("UPDATE articles SET digested_at=NULL")
    n_skipped = briefs.skip_older_than(3650)
    check("skip-old 不會誤傷太新的文章", n_skipped == 0,
          f"(誤蓋了 {n_skipped} 篇)")
    check("skip-old 的預覽不會真的寫入",
          briefs.skip_older_than(1, dry_run=True) == 3
          and len(briefs.select("all").picks) == 3)
    check("skip-old 會蓋掉夠舊的", briefs.skip_older_than(1) == 3)
    check("skip-old 之後未整理歸零", sum(briefs.undigested_counts().values()) == 0)
    with db.tx() as conn:
        conn.execute("UPDATE articles SET digested_at=NULL")

    # ------------------------------------------------------------- API ---
    print("\nHTTP API")
    from newsdesk.web import create_app
    app = create_app()
    client = app.test_client()

    r = client.get("/")
    check("首頁 200", r.status_code == 200)
    check("首頁有三欄骨架", b'class="inspector"' in r.data and b'class="rail"' in r.data)
    check("首頁有兩個大分頁", b'data-deck="brief"' in r.data and b'data-deck="desk"' in r.data)

    r = client.get("/api/bootstrap")
    check("bootstrap 200", r.status_code == 200)
    boot = r.get_json()
    check("bootstrap 有分類與來源",
          len(boot["categories"]) == len(config.CATEGORIES) and len(boot["sources"]) > 30,
          f'(分類 {len(boot["categories"])}、來源 {len(boot["sources"])})')
    check("bootstrap 帶未整理計數",
          all("undigested" in c for c in boot["categories"])
          and "undigested_total" in boot)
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

    r = client.post("/api/briefs/build", json={"scope": "all"})
    check("AI 關閉時整理回 503 而不是靜靜失敗", r.status_code == 503)

    r = client.post("/api/briefs/estimate", json={"scope": "all"})
    check("預估在 AI 關閉時照樣算得出來（它本來就不呼叫 AI）",
          r.status_code == 200 and r.get_json()["articles"] == 3)

    check("期數清單 API", client.get("/api/briefs").status_code == 200)
    check("卡片清單 API", client.get("/api/brief-cards").status_code == 200)
    check("不存在的期數回 404", client.get("/api/briefs/999999").status_code == 404)
    check("skip-old 擋掉 days<1（不然會把今天抓的也蓋掉）",
          client.post("/api/briefs/skip-old", json={"days": 0}).status_code == 400)

    check("靜態 CSS 有出", client.get("/static/app.css").status_code == 200)
    check("靜態 JS 有出", client.get("/static/app.js").status_code == 200)

    # ---------------------------------------------------------- 索引重建 ---
    print("\n維護")
    check("重建索引", db.rebuild_fts() == 3)
    check("重建後還搜得到", store.list_articles(query="CoWoS")["total"] == 1)

    # -------------------------------------------------------- 每日簡報 ---
    # 不呼叫 AI、不連網：挑選與寫稿用假的 ai_call。這支程式不送訊息。
    print("\n每日簡報")
    from datetime import datetime, timedelta, timezone

    from newsdesk import ai, daily
    from newsdesk.extract import Extraction

    now = datetime(2026, 9, 22, 22, 30, tzinfo=timezone.utc)      # 台灣時間 9/23 06:30

    def add(source_key: str, category: str, guid: str, title: str, hours_ago: float) -> int:
        item = RawItem(guid=guid, url=f"https://example.test/{guid}", title=title,
                       published_at=(now - timedelta(hours=hours_ago)).isoformat(timespec="seconds"),
                       summary="feed 摘要")
        with db.tx() as conn:
            aid, _ = store.upsert_article(conn, source_key, category, item)
        return aid

    g1 = add("fs_blog", "mind", "d-g1", "How to decide what matters", 30)
    g_old = add("fs_blog", "mind", "d-gold", "An essay from last month", 24 * 10)
    n1 = add("bbc_world", "world", "d-n1", "Big event <script>", 2)
    n2 = add("bbc_world", "world", "d-n2", "Same event, other angle", 3)
    p1 = add("arxiv_ai", "ai", "d-p1", "A paper about agents", 5)
    q1 = add("bahamut_gnn", "gaming", "d-q1", "新遊戲公開", 4)
    q2 = add("bahamut_gnn", "gaming", "d-q2", "另一則遊戲消息", 6)
    off = add("yahoo_tw", "world", "d-off", "停用來源的新聞", 1)
    future = add("bbc_world", "world", "d-future", "從未來來的新聞", -5)
    store.save_extraction(g1, Extraction(status="ok", text="A long essay about choices. " * 120))

    cands = daily.candidates(now)
    lanes = {c.id: c.lane for c in cands}
    check("候選依用途分道", lanes.get(g1) == "growth" and lanes.get(n1) == "news"
          and lanes.get(p1) == "paper" and lanes.get(q1) == "curiosity", str(lanes))
    check("停用來源的文章不會進候選", off not in lanes)
    check("成長類往回看一週，更舊的不收", g_old not in lanes)
    check("重播時不會撈到「未來」的文章", future not in lanes)

    by_id = {c.id: c for c in cands}
    picks = daily.validate_picks({
        "growth": [{"id": g1, "why": "x"}, {"id": n1, "why": "這不是成長類"}],
        "news": [{"title": "大事", "ids": [n1, n2, 999999, f"#{n2}"]}],
        "papers": [{"theme": "代理人", "count": 3, "example_id": p1},
                   {"theme": "拿新聞冒充論文", "count": 1, "example_id": n1}],
        "quick": [{"id": q1, "line": "一句話"}, {"id": n1, "line": "已經在大事裡了"}],
        "explore": {"id": 424242, "why": "不存在的編號"},
    }, by_id)
    check("成長只收成長類的文章", [g["id"] for g in picks["growth"]] == [g1])
    check("大事丟掉不存在的編號，字串編號收斂成整數，不重複",
          picks["news"] and picks["news"][0]["ids"] == [n1, n2], str(picks["news"]))
    check("論文的代表作必須真的是論文", [p["theme"] for p in picks["papers"]] == ["代理人"])
    check("同一篇不會同時出現在兩段", [q["id"] for q in picks["quick"]] == [q1])
    check("指不到的探索直接丟掉", picks["explore"] is None)

    calls: list = []

    def fake_ai(prompt, *, system, schema, max_budget_usd, model):
        calls.append((schema, model))
        if schema is daily.TRIAGE_SCHEMA:
            return ({"growth": [{"id": g1, "why": "跟做決定有關"}],
                     "news": [{"title": "大事", "ids": [n1, n2]}],
                     "papers": [{"theme": "代理人", "count": 1, "example_id": p1}],
                     "quick": [{"id": q1, "line": "新遊戲公開了"}],
                     "explore": {"id": q2, "why": "換個領域"}}, 0.01, model)
        return ({"growth": [{"index": 1, "title": "怎麼決定什麼重要",
                             "points": ["重點一", "重點二", "重點三"], "ask": "你呢？"}],
                 "news": [{"index": 1, "headline": "大事 <b>標題</b>",
                           "what": "發生了一件事", "impact": "知道就好"}],
                 "explore": {"headline": "探索的標題", "line": "可能有趣"}}, 0.02, model)

    r = daily.run(dry_run=True, fetch=False, now=now, fetch_missing=False, ai_call=fake_ai)
    check("dry-run 產生得出簡報", r["ok"] and "怎麼決定什麼重要" in r.get("text", ""), r.get("reason", ""))
    check("簡報切成可以直接送出的幾則（HTML 與純文字兩種都給）",
          r["blocks"] and "\n\n".join(r["blocks"]) == r["html"]
          and r["text_blocks"] and "\n\n".join(r["text_blocks"]) == r["text"])
    check("每一則都附編號、段落與標題",
          [(i["position"], i["section"]) for i in r["items"]]
          == [(1, "growth"), (2, "quick"), (3, "quick"), (4, "explore")]
          and r["items"][0]["title"] == "怎麼決定什麼重要", str(r["items"]))
    check("dry-run 不會記錄推過的文章",
          db.get_conn().execute("SELECT count(*) FROM daily_items").fetchone()[0] == 0)
    check("挑選與寫稿都用每日簡報指定的模型",
          len(calls) == 2 and all(m == config.DAILY_MODEL for _, m in calls))
    check("花費是兩段加總", abs(r["cost_usd"] - 0.03) < 1e-9, str(r["cost_usd"]))
    check("有全文的成長文章附上閱讀時間", "分鐘" in r["text"])
    check("成長導讀的重點照〔成長 N〕的序號對回來", "重點一" in r["text"] and "問自己：你呢？" in r["text"])
    check("AI 寫的內容在 HTML 裡被跳脫", "大事 &lt;b&gt;標題&lt;/b&gt;" in r["html"])
    check("原始標題裡的標籤也被跳脫", "<script>" not in r["html"])
    check("當天的簡報存了一份在 data/daily/",
          (config.DAILY_ARCHIVE_DIR / f"{db.tw_day(now)}.txt").exists())

    r = daily.run(fetch=False, now=now, fetch_missing=False, ai_call=fake_ai)
    check("正式跑一次產生得出內容", r["ok"] and r["blocks"][0].startswith("<b>晨間簡報</b>"),
          r.get("reason", ""))
    rows = {row["article_id"]: row["position"] for row in db.get_conn().execute(
        "SELECT article_id, position FROM daily_items")}
    check("記下每一則在簡報裡的編號", rows == {g1: 1, n1: 2, n2: 2, q1: 3, q2: 4}, str(rows))
    titles = {row["position"]: row["title"] for row in db.get_conn().execute(
        "SELECT position, title FROM daily_positions")}
    check("編號對應的標題也記下來（回饋介面要顯示）",
          titles.get(1) == "怎麼決定什麼重要" and len(titles) == 4, str(titles))
    check("推過的成長文章隔天不會再推",
          g1 not in {c.id for c in daily.candidates(now + timedelta(days=1))})

    calls.clear()
    r = daily.run(fetch=False, now=now, fetch_missing=False, once_per_day=True, ai_call=fake_ai)
    check("--once-per-day：今天跑過就跳過，不花 AI 的錢",
          r["ok"] and r["skipped"] and calls == [], str(r.get("reason")))

    def broken_ai(*args, **kwargs):
        raise ai.AIUnavailable("額度用完了")

    r = daily.run(fetch=False, now=now, fetch_missing=False, ai_call=broken_ai)
    check("AI 掛掉時回報原因，不丟例外", not r["ok"] and "額度用完了" in r.get("reason", ""),
          r.get("reason", ""))

    # 大事只寫得出「知道就好」的要降成快訊，名額留給真的有影響的。
    # 用兩天後的時間點和一組新文章，避開上面已經推過的那幾篇。
    later = now + timedelta(days=2)
    g2 = add("fs_blog", "mind", "d-g2", "Another essay", -47)
    n3 = add("bbc_world", "world", "d-n3", "A minor event", -46)

    def shrug_ai(prompt, *, system, schema, max_budget_usd, model):
        if schema is daily.TRIAGE_SCHEMA:
            return ({"growth": [{"id": g2, "why": "x"}],
                     "news": [{"title": "小事", "ids": [n3]}],
                     "papers": [], "quick": [], "explore": {"id": 0, "why": ""}}, 0.0, model)
        return ({"growth": [{"index": 1, "title": "另一篇", "points": ["甲"], "ask": "乙"}],
                 "news": [{"index": 1, "headline": "一件小事", "what": "發生了",
                           "impact": "知道就好。"}],
                 "explore": {"headline": "", "line": ""}}, 0.0, model)

    r = daily.run(dry_run=True, fetch=False, now=later, fetch_missing=False, ai_call=shrug_ai)
    check("只寫得出「知道就好」的大事降成快訊",
          r["ok"] and "【大事】" not in r["text"]
          and "一件小事" in r["text"].split("【快訊】")[-1],
          r.get("reason", "") or r.get("text", "")[:200])

    for k in range(25):
        add("bbc_world", "world", f"d-cap{k}", f"cap test {k}", 1 + k * 0.1)
    n_bbc = sum(1 for c in daily.candidates(now) if c.source_key == "bbc_world")
    check("同一個來源最多送 SOURCE_CAP 則標題給 AI", n_bbc == daily.SOURCE_CAP, f"(實得 {n_bbc})")

    # 第二次（真的記錄）：讓 bbc_world 在兩天裡湊出三個負評，測來源降配額
    daily.run(fetch=False, now=later, fetch_missing=False, ai_call=shrug_ai)

    # ------------------------------------------------------------ 回饋 ---
    print("\n回饋")
    from newsdesk import feedback

    day, day2 = db.tw_day(now), db.tw_day(later)
    r = feedback.record({"day": day, "overall": "ok", "note": "今天整體普通",
                         "missed": ["台積電法說會沒出現"],
                         "votes": [{"item": 1, "vote": "good", "note": "這篇有用"},
                                   {"item": 2, "vote": "no-interest"},
                                   {"item": 3, "vote": "unimportant"},
                                   {"item": 4, "vote": "bad-writing"},
                                   {"item": 99, "vote": "good"}]})
    check("收得下單則、整體、留言與漏掉的", r["ok"] and r["saved"] == 7, str(r))
    check("那天不存在的編號跳過、不當成失敗", r["unknown"] == [99])
    check("只有表態過喜不喜歡才算回饋完（不重要／沒寫好不算）",
          r["pending"] == [3, 4], str(r["pending"]))

    feedback.record({"day": day, "votes": [{"item": 1, "vote": "no-interest"}]})
    axes = {f["axis"] for f in feedback.items(day)["items"][0]["feedback"]}
    check("「想多看」與「沒興趣」互斥，記後面的", axes == {"topic"}, str(axes))

    feedback.record({"day": day, "votes": [{"item": 1, "vote": "good"},
                                           {"item": 1, "vote": "bad-writing"}]})
    axes = {f["axis"] for f in feedback.items(day)["items"][0]["feedback"]}
    check("「喜歡」與「沒寫好」可以並存（題材對但寫得爛）", axes == {"like", "craft"}, str(axes))

    s = feedback.signals(now=later)
    check("挑選看得到想多看、沒興趣、不夠重要的例子",
          "怎麼決定什麼重要" in s["liked"] and any("大事" in t for t in s["avoid"])
          and "新遊戲公開了" in s["dull"], str(s))
    check("寫得不好完全不進選材",
          not any("探索的標題" in t for group in s.values() for t in group), str(s))
    check("回報漏掉的事會進挑選", s["missed"] == ["台積電法說會沒出現"])

    old = feedback.signals(now=later + timedelta(days=45))
    check("負面回饋過了 30 天就淡化掉", old["avoid"] == [] and old["dull"] == [], str(old))
    check("正面回饋的窗比較長，還在", old["liked"] == ["怎麼決定什麼重要"], str(old))

    feedback.record({"day": day, "votes": [{"item": 2, "vote": "unimportant"}]})
    caps = feedback.source_caps(daily.SOURCE_CAP, now=later)
    check("還沒滿三個負評的來源不降配額", "bbc_world" not in caps, str(caps))
    feedback.record({"day": day2, "votes": [{"item": 2, "vote": "no-interest"}]})
    caps = feedback.source_caps(daily.SOURCE_CAP, now=later)
    check("四週沒拿過 👍 又三個負評的來源降配額，不是停用",
          caps.get("bbc_world") == daily.SOURCE_CAP // 3 and "fs_blog" not in caps, str(caps))

    n_bbc = sum(1 for c in daily.candidates(now) if c.source_key == "bbc_world")
    check("降配額之後真的少送標題給 AI", n_bbc == daily.SOURCE_CAP // 3, f"(實得 {n_bbc})")

    prompt = daily._triage_prompt([], "9/25（五）", "興趣檔", [], feedback.signals(now=later),
                                  feedback.unseen_sources(now=later))
    check("挑選的 prompt 帶著回饋，而且說明是傾向、不是規則",
          "想多看這類" in prompt and "不是硬規則" in prompt, prompt[-400:])
    check("「沒寫好」的那一則不會出現在挑選的 prompt 裡", "探索的標題" not in prompt)
    check("探索明寫不受回饋影響", "這一則不受回饋影響" in prompt)

    bad = feedback.record({"day": "2020-01-01", "votes": [{"item": 1, "vote": "good"}]})
    check("那天沒有簡報時說清楚，不會寫進去", not bad["ok"] and "沒有簡報" in bad["reason"])
    bad = feedback.record({"day": day, "votes": [{"item": 1, "vote": "唬爛"}]})
    check("不認識的回饋選項直接拒絕", not bad["ok"] and "vote 只能是" in bad["reason"])

    rep = feedback.report(now=later)
    check("報表分得出「沒寫好」與「沒興趣」",
          rep["craft"] and rep["sources"] and rep["overall"].get("ok") == 1
          and [n["text"] for n in rep["notes"]] == ["今天整體普通"], str(rep["notes"]))
    check("選項文案由情報桌定義，介面不用自己寫一份",
          [o["vote"] for o in feedback.items(day)["vote_options"]] == list(feedback.VOTES))

    long_text = "\n\n".join(["段落" * 300] * 10)
    parts = daily.split_blocks(long_text)
    check("長簡報在段落之間拆開，每則不超過上限",
          len(parts) >= 2 and all(len(p) <= daily.TG_LIMIT for p in parts)
          and "\n\n".join(parts) == long_text)

    # ------------------------------------------------------- 星等評分 ---
    # 另開一天、用一個還沒被回饋過的來源（arxiv_ai），報表上的數字才算得清楚。
    print("\n星等評分與今天沒空看（D14）")
    import contextlib
    import io
    import json
    from collections import Counter

    from newsdesk import cli

    then = later + timedelta(days=1)
    day3 = db.tw_day(then)
    titles3 = {1: "星等一", 2: "星等二", 3: "星等三", 4: "星等四：先按過舊按鈕", 5: "星等五"}
    ids3 = {pos: add("arxiv_ai", "ai", f"d-r{pos}", title, 40 + pos)
            for pos, title in titles3.items()}
    with db.tx() as c:
        for pos, title in titles3.items():
            c.execute("INSERT INTO daily_positions(day, position, section, title) VALUES (?,?,?,?)",
                      (day3, pos, "quick", title))
            c.execute("INSERT INTO daily_items(day, article_id, section, position, sent_at) "
                      "VALUES (?,?,?,?,?)", (day3, ids3[pos], "quick", pos, db.now_iso()))

    def axes3(pos: int) -> set:
        return {f["axis"] for f in feedback.items(day3)["items"][pos - 1]["feedback"]}

    def rating3(pos: int) -> dict | None:
        got = feedback.items(day3)["items"][pos - 1]["rating"]
        return {k: v for k, v in got.items() if k != "at"} if got else None

    def run_cli(argv: list, stdin: str | None = None) -> tuple:
        """在同一個程序裡跑 CLI，拿結束碼與最後一行 JSON（跟 ClawBot 讀的方式一樣）。"""
        buf, old_stdin = io.StringIO(), sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(buf):
                code = cli.main(argv)
        finally:
            sys.stdin = old_stdin
        lines = buf.getvalue().strip().splitlines()
        return code, (json.loads(lines[-1]) if "--json" in argv else buf.getvalue())

    fresh = feedback.items(day3)
    check("還沒評過：每一則的 rating 是 null、skipped_at 是 null",
          all(i["rating"] is None for i in fresh["items"]) and fresh["skipped_at"] is None
          and fresh["pending"] == [1, 2, 3, 4, 5], str(fresh["pending"]))

    code, out = run_cli(["daily-items", "--day", day3, "--json"])
    old_keys = {"ok", "day", "items", "pending", "overall", "notes", "missed",
                "vote_options", "overall_options"}
    check("daily-items --json：原本的欄位都在，只多了 skipped_at",
          code == 0 and set(out) == old_keys | {"skipped_at"}, str(sorted(out)))
    check("daily-items --json：每一則多了 rating，其他欄位照舊",
          set(out["items"][0]) == {"position", "section", "title", "article_ids", "feedback",
                                   "rating", "answered"}, str(sorted(out["items"][0])))

    r = feedback.record({"day": day3, "ratings": [
        {"item": 1, "like": 5, "useful": 4, "craft": False, "note": "很有用"},
        {"item": 2, "like": 1, "useful": 2, "craft": True},
        {"item": 3, "like": 3},
        {"item": 99, "like": 4}]})
    check("收得下星等評分，那天不存在的編號跳過",
          r["ok"] and r["saved"] == 3 and r["unknown"] == [99], str(r))
    got = r["items"][0]["rating"]
    check("回應就帶著剛剛的評分（連時間）",
          {k: got[k] for k in ("like", "useful", "craft", "note")}
          == {"like": 5, "useful": 4, "craft": False, "note": "很有用"} and got["at"], str(got))
    check("喜歡 4–5 → 想多看", axes3(1) == {"like"}, str(axes3(1)))
    check("喜歡 1–2 → 沒興趣；有用 1–2 → 不夠重要；✂ → 沒寫好",
          axes3(2) == {"topic", "importance", "craft"}, str(axes3(2)))
    check("3 顆星是普通，不留任何傾向", axes3(3) == set(), str(axes3(3)))
    check("評過星等就算回饋過（3 顆星也是），還沒評的才在 pending",
          r["pending"] == [4, 5] and r["items"][2]["answered"], str(r["pending"]))

    feedback.record({"day": day3, "ratings": [{"item": 1, "like": 3}]})
    check("重評整筆換掉：這次沒給的欄位清空，不跟上一次合併",
          rating3(1) == {"like": 3, "useful": None, "craft": False, "note": ""}, str(rating3(1)))
    check("改成 3 顆星清掉之前的「想多看」", axes3(1) == set(), str(axes3(1)))
    feedback.record({"day": day3, "ratings": [{"item": 2, "like": 3, "useful": 3}]})
    check("改成 3 顆星清掉之前的沒興趣、不夠重要；沒勾 ✂ 就拿掉沒寫好",
          axes3(2) == set() and rating3(2)["craft"] is False, str(axes3(2)))
    feedback.record({"day": day3, "ratings": [{"item": 1, "like": 2, "note": "不想看這類"}]})
    check("想多看 → 沒興趣（最後一次為準）", axes3(1) == {"topic"}, str(axes3(1)))

    conn = db.get_conn()

    def snapshot() -> list:
        return [tuple(row) for row in conn.execute(
            "SELECT id, position, axis, value, note, created_at FROM daily_feedback "
            "WHERE day=? ORDER BY id", (day3,))]

    before = snapshot()
    feedback.record({"day": day3, "ratings": [{"item": 1, "like": 2, "note": "不想看這類"}]})
    check("同樣的評分再送一次，換算出來的軸一筆都不改寫", snapshot() == before)
    check("一則只留一筆評分", conn.execute(
        "SELECT count(*) FROM daily_ratings WHERE day=? AND position=1", (day3,)).fetchone()[0] == 1)

    feedback.record({"day": day3, "votes": [{"item": 4, "vote": "good"},
                                            {"item": 4, "vote": "unimportant"}]})
    check("舊的單選按鈕照樣能用", axes3(4) == {"like", "importance"} and rating3(4) is None,
          str(axes3(4)))
    feedback.record({"day": day3, "ratings": [{"item": 4, "useful": 5}]})
    check("之後評星等就以星等為準（喜歡沒給＝不留想多看；有用 5＝拿掉不重要）",
          axes3(4) == set(), str(axes3(4)))
    feedback.record({"day": day3, "votes": [{"item": 4, "vote": "no-interest"}],
                     "ratings": [{"item": 4, "like": 5}]})
    check("同一包裡兩種都給同一則：votes 先寫、ratings 後寫", axes3(4) == {"like"}, str(axes3(4)))

    kept = rating3(2)
    for bad_rating, label in [({"item": 2, "like": 0}, "0 顆星"), ({"item": 2, "like": 6}, "6 顆星"),
                              ({"item": 2, "useful": "x"}, "字串"), ({"item": 2, "like": "4"}, "數字字串"),
                              ({"item": 2, "like": True}, "true"), ({"item": 2, "like": 4.5}, "小數")]:
        bad = feedback.record({"day": day3, "ratings": [{"item": 3, "like": 5}, bad_rating]})
        check(f"星星不合格（{label}）直接拒絕", not bad["ok"] and "1～5" in bad["reason"],
              str(bad))
    bad = feedback.record({"day": day3, "ratings": [{"item": 2, "craft": "yes"}]})
    check("craft 只收 true／false", not bad["ok"] and "craft" in bad["reason"], str(bad))
    bad = feedback.record({"day": day3, "ratings": [
        {"item": 2, "like": None, "useful": None, "craft": False, "note": "   "}]})
    check("什麼都沒給的評分直接拒絕", not bad["ok"] and "空的" in bad["reason"], str(bad))
    bad = feedback.record({"day": day3, "ratings": {"item": 2, "like": 4}})
    check("ratings 不是陣列直接拒絕", not bad["ok"] and "陣列" in bad["reason"], str(bad))
    check("一包裡只要有一筆不合格，整包都不寫（連前面合格的那筆）",
          rating3(2) == kept and rating3(3)["like"] == 3, str(rating3(3)))

    # 最後的樣子：1 沒興趣、2 喜歡但沒寫好、3 喜歡但不重要、4 喜歡（上面那包）
    feedback.record({"day": day3, "ratings": [
        {"item": 2, "like": 4, "craft": True, "note": "摘要太長"},
        {"item": 3, "like": 5, "useful": 1, "note": "題材好，但這件不重要"}]})
    s = feedback.signals(now=then)
    check("星等換算出來的軸進挑選：想多看、沒興趣、不夠重要",
          {"星等二", "星等三", "星等四：先按過舊按鈕"} <= set(s["liked"])
          and "星等一" in s["avoid"] and "星等三" in s["dull"], str(s))
    check("星等的 ✂ 一樣不進選材", "星等二" not in s["avoid"] + s["dull"], str(s))

    rep = feedback.report(now=then)
    src = next((x for x in rep["sources"] if x["source"] == "arxiv_ai"), {})
    expect = Counter(f["axis"] for i in feedback.items(day3)["items"] for f in i["feedback"])
    check("報表只數換算出來的軸，原始的星星不會多算一次",
          src.get("sent") == 5 and all(src.get(a) == expect.get(a, 0)
                                       for a in ("like", "topic", "importance", "craft")),
          f"{src} vs {dict(expect)}")
    check("寫得不好的清單帶著評分時寫的留言",
          any(x["day"] == day3 and x["position"] == 2 and x["note"] == "摘要太長"
              for x in rep["craft"]), str(rep["craft"]))
    check("評分的留言進報表的留言，各一次",
          sorted(n["text"] for n in rep["notes"] if n["day"] == day3)
          == sorted(["不想看這類", "摘要太長", "題材好，但這件不重要"]), str(rep["notes"]))
    check("評分的留言不混進那天的整體留言", feedback.items(day3)["notes"] == [])

    before = (feedback.signals(now=then), feedback.report(now=then),
              feedback.source_caps(daily.SOURCE_CAP, now=then), feedback.items(day3))
    r = feedback.record({"day": day3, "skip": True})
    after = (feedback.signals(now=then), feedback.report(now=then),
             feedback.source_caps(daily.SOURCE_CAP, now=then), feedback.items(day3))
    check("今天沒空看：記下時間", r["ok"] and r["saved"] == 1 and after[3]["skipped_at"], str(r))
    check("今天沒空看不影響選材、降配額、報表",
          before[0] == after[0] and before[1] == after[1] and before[2] == after[2])
    check("今天沒空看不算回饋：pending、評分、整體留言都不變",
          {k: v for k, v in before[3].items() if k != "skipped_at"}
          == {k: v for k, v in after[3].items() if k != "skipped_at"})
    feedback.record({"day": day3, "skip": True})
    last = conn.execute("SELECT created_at FROM daily_skips WHERE day=? ORDER BY id DESC LIMIT 1",
                        (day3,)).fetchone()[0]
    check("按幾次記幾筆，skipped_at 是最後一次",
          conn.execute("SELECT count(*) FROM daily_skips WHERE day=?", (day3,)).fetchone()[0] == 2
          and feedback.items(day3)["skipped_at"] == last)
    check("別天的 skipped_at 還是 null", feedback.items(day)["skipped_at"] is None)
    bad = feedback.record({"day": day3, "skip": "yes"})
    check("skip 只收 true／false", not bad["ok"] and "skip" in bad["reason"], str(bad))

    code, out = run_cli(["daily-items", "--day", day3, "--json"])
    item = out["items"][1]
    check("daily-items --json 的 rating：like／useful／craft／note／at",
          code == 0 and set(item["rating"]) == {"like", "useful", "craft", "note", "at"}
          and item["rating"]["like"] == 4 and item["rating"]["useful"] is None
          and item["rating"]["craft"] is True and item["answered"] is True
          and out["items"][4]["rating"] is None and out["skipped_at"] == last, str(item))
    code, out = run_cli(["feedback", "--day", day3, "--stdin", "--json"],
                        json.dumps({"ratings": [{"item": 5, "like": 4, "useful": 2}]}))
    check("feedback --stdin --json 收 ratings，回應照舊的樣子、每一則帶著 rating",
          code == 0 and set(out) == {"ok", "day", "saved", "unknown", "pending", "items"}
          and out["items"][4]["rating"]["like"] == 4 and out["pending"] == [], str(out)[:300])
    code, out = run_cli(["feedback", "--day", day3, "--stdin", "--json"],
                        json.dumps({"ratings": [{"item": 5, "like": 6}]}))
    check("星星不合格時 CLI 回 ok=false 與原因、結束碼 1",
          code == 1 and out["ok"] is False and "1～5" in out["reason"], str(out))

    code, out = run_cli(["feedback", "--day", day3, "--item", "5", "--like", "1", "--useful", "5",
                         "--craft", "--note", "手動評的", "--json"])
    check("手動打的 --item --like --useful --craft --note 記成一筆星等評分",
          code == 0 and {k: v for k, v in out["items"][4]["rating"].items() if k != "at"}
          == {"like": 1, "useful": 5, "craft": True, "note": "手動評的"}
          and axes3(5) == {"topic", "craft"}, str(out)[:300])
    code, out = run_cli(["feedback", "--day", day3, "--item", "5", "--useful", "9", "--json"])
    check("手動打的星星超出範圍也回 JSON 的原因（不是 argparse 的錯誤）",
          code == 1 and "1～5" in out["reason"], str(out))
    code, text = run_cli(["feedback", "--day", day3, "--item", "5", "--like", "4",
                          "--vote", "good"])
    check("--vote 跟星等不能一起給", code == 1 and "擇一" in text, text)
    code, text = run_cli(["feedback", "--day", day3, "--like", "4"])
    check("星等沒配 --item 直接拒絕", code == 1 and "--item" in text, text)
    n_skips = conn.execute("SELECT count(*) FROM daily_skips WHERE day=?", (day3,)).fetchone()[0]
    code, out = run_cli(["feedback", "--day", day3, "--skip", "--json"])
    check("--skip 記一筆今天沒空看", code == 0 and out["saved"] == 1 and conn.execute(
        "SELECT count(*) FROM daily_skips WHERE day=?", (day3,)).fetchone()[0] == n_skips + 1)

    code, text = run_cli(["daily-items", "--day", day3])
    check("daily-items 給人看的版本畫出星星、✂、留言，以及換算成哪些軸",
          code == 0 and "喜歡★1 有用★5 ✂ 「手動評的」" in text and "→ topic、craft" in text,
          text)
    check("daily-items 給人看的版本寫出按過今天沒空看", "今天沒空看" in text, text)

    print(f"\n{console.BOLD}{PASS} 通過，{FAIL} 失敗{console.OFF}")
    if FAIL == 0:
        print(f"{console.GREEN}整條路徑都通。{console.OFF}\n")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
