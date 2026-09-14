"""塞一批假文章進去，用來看介面長什麼樣。

用途：
- 第一次拿到專案，還沒抓資料，想先看看版面
- 改介面的時候不用等真的抓取
- 我（或未來的你）要驗證版面時有穩定的素材

    python -m newsdesk.cli demo        塞進去
    python -m newsdesk.cli demo --clear 清掉

假文章的 source_key 一律是 demo_ 開頭，--clear 只會刪這些，
不會動到你真的抓回來的東西。

也會塞一期假的整理結果，這樣整理台不用真的花錢呼叫 AI 就看得到長什麼樣。
那一期的 scope_label 寫「示範」，一眼認得出來不是真的整理出來的。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from . import db, store
from .extract import Extraction
from .fetchers.base import RawItem

DEMO_PREFIX = "demo_"

# (分類, 來源顯示名, 標題, 摘要, 正文開頭, 幾小時前)
SAMPLES = [
    ("chips", "SemiAnalysis",
     "先進封裝產能成為 AI 加速器出貨的實際瓶頸",
     "分析指出，晶圓產能已非限制因素，真正卡住出貨的是 CoWoS 這類先進封裝的月產能爬坡速度。",
     "過去兩年市場習慣把 AI 晶片的供給問題歸因於晶圓廠產能，但從今年的出貨數字回推，"
     "限制條件其實落在先進封裝。CoWoS 的月產能雖然持續擴張，但擴產週期以季為單位計算，"
     "而客戶端的訂單修正以週為單位發生，兩者的時間尺度不匹配。",
     3),
    ("ai", "arXiv cs.LG",
     "Sparse Attention Routing for Long-Context Inference",
     "提出一種在推論階段動態決定注意力稀疏模式的方法，在 128k 上下文長度下把延遲降低約 40%。",
     "We introduce a routing mechanism that decides, per attention head and per layer, "
     "which subset of the key-value cache to attend over.",
     6),
    ("finance", "鉅亨網 頭條",
     "外資連續第五個交易日買超，集中在電子上游",
     "台股今日收盤上漲，外資買超集中在半導體與被動元件族群，法人認為與庫存回補循環有關。",
     "台股今日以上漲作收，成交量較前一交易日放大。三大法人合計買超，其中外資已連續第五個交易日站在買方。"
     "從類股結構來看，買盤明顯集中在電子上游。",
     2),
    ("tech", "Hacker News 熱門",
     "Why we moved our entire pipeline back to SQLite",
     "A team describes replacing a managed Postgres cluster with a single SQLite file, and what broke.",
     "We ran a three-node managed Postgres cluster for four years. Last quarter we replaced it "
     "with one SQLite file on one machine. This post is about what that actually cost us.",
     9),
    ("world", "中央社 國際",
     "歐盟就人工智慧法案實施細則達成初步共識",
     "成員國代表就高風險系統的認定標準取得進展，通用型模型的義務條款仍在協商。",
     "歐盟成員國代表在最新一輪會議後表示，關於人工智慧法案實施細則的討論已取得進展，"
     "特別是在高風險系統的認定標準上。",
     14),
    ("startup", "Stratechery",
     "The Distribution Advantage Is Back",
     "An argument that incumbent distribution now matters more than model quality for AI products.",
     "For about eighteen months the assumption was that a sufficiently better model would win "
     "regardless of who shipped it. That assumption is now being tested and, so far, failing.",
     20),
    ("science", "Quanta Magazine",
     "A New Proof Sharpens a Century-Old Bound in Number Theory",
     "Two mathematicians have improved an estimate that had resisted refinement since the 1920s.",
     "The result concerns how densely a certain family of sequences can be packed, a question "
     "that first appeared in a 1927 paper and has been essentially untouched since.",
     26),
    ("gaming", "GamesIndustry.biz",
     "Indie publishers report shorter discovery windows on storefronts",
     "Several publishers say the effective visibility window for a new release has narrowed noticeably.",
     "Multiple independent publishers report that the period during which a new release receives "
     "meaningful algorithmic surfacing has shortened over the past year.",
     30),
    ("ai", "Hugging Face Blog",
     "在單張消費級顯示卡上微調 8B 模型的實務筆記",
     "整理了在 24GB 顯存限制下，量化、梯度檢查點與資料集切分的取捨。",
     "這篇整理的是在單張 24GB 顯示卡上微調 8B 參數模型時，實際遇到的取捨。"
     "重點不在理論上可不可行，而是在哪些設定下訓練會在第幾個 step 爆掉。",
     34),
    ("chips", "Tom's Hardware",
     "記憶體合約價連續三季上調，模組廠反映終端接受度分歧",
     "DRAM 與 NAND 合約價持續走高，但消費端與伺服器端的價格傳導速度差異明顯。",
     "記憶體合約價已連續三個季度上調。伺服器客戶的接受度相對高，消費性產品線的傳導則慢得多。",
     40),
    ("finance", "MarketWatch Top Stories",
     "Earnings season shows widening gap between AI capex and revenue recognition",
     "Several large caps raised capital-expenditure guidance while keeping revenue outlooks unchanged.",
     "The pattern across this earnings season has been consistent: capital expenditure guidance up, "
     "revenue guidance flat. The gap has to close in one direction or the other.",
     48),
    ("tech", "The Verge",
     "Browser vendors align on a shared extension manifest timeline",
     "After two years of divergence, major browsers have agreed on a common deprecation schedule.",
     "The agreement covers the deprecation timeline only, not the API surface itself, "
     "which remains meaningfully different between implementations.",
     54),
]

DEMO_NOTES = {
    0: "這條跟我在追的封裝供應鏈有關，下週財報要對一下 CoWoS 的產能數字。",
    5: "分銷優勢這個論點可以套到我自己的產品上：先想清楚誰願意幫我把東西放到使用者面前。",
}
DEMO_TAGS = {0: ["半導體", "供應鏈"], 5: ["創業", "值得重讀"], 10: ["財報季"]}
DEMO_KEPT = {0, 5, 10}
DEMO_READ = {3, 4, 7, 11}


def seed() -> int:
    now = datetime.now(timezone.utc)
    created: list[int] = []

    for i, (category, source_name, title, summary, body, hours_ago) in enumerate(SAMPLES):
        # 一個顯示名稱對應一個 key，不然同分類的兩篇會互相覆蓋來源名稱
        slug = re.sub(r"[^a-z0-9]+", "_", source_name.lower()).strip("_")[:24] or category
        source_key = f"{DEMO_PREFIX}{slug}"
        with db.tx() as conn:
            conn.execute(
                """INSERT INTO sources(key, name, category, kind, url, home_url,
                       lang, enabled, full_text, note, sort_order)
                   VALUES (?,?,?,?,?,?,?,1,1,?,999)
                   ON CONFLICT(key) DO UPDATE SET name=excluded.name, enabled=1""",
                (source_key, source_name, category, "rss",
                 f"https://example.invalid/{category}.xml",
                 "https://example.invalid/", "zh-TW", "示範資料，不是真的來源"),
            )
            article_id, is_new = store.upsert_article(conn, source_key, category, RawItem(
                guid=f"{DEMO_PREFIX}{i}",
                url=f"https://example.invalid/{category}/{i}",
                title=title,
                author="示範作者" if i % 3 == 0 else None,
                published_at=(now - timedelta(hours=hours_ago)).isoformat(timespec="seconds"),
                summary=summary,
                score=(180 - i * 11) if source_name.startswith("Hacker") else None,
            ))
        if not is_new:
            continue
        created.append(article_id)

        paragraphs = [body] + [
            "這一段是示範用的補充內文，讓閱讀版面有足夠的長度可以看出行距與段落節奏。"
            if any("\u4e00" <= c <= "\u9fff" for c in body)
            else "This paragraph exists so the reading view has enough length to show "
                 "line height and paragraph rhythm."
        ] * 3
        text = "\n\n".join(paragraphs)
        store.save_extraction(article_id, Extraction(
            status="ok" if i % 5 != 4 else "blocked",
            text=text,
            html="".join(f"<p>{p}</p>" for p in paragraphs),
            word_count=len(text),
            error=None if i % 5 != 4 else "HTTP 403（付費牆或擋爬蟲）；已改存 feed 自帶的內容",
        ))

        if i in DEMO_READ:
            store.set_read(article_id, True)
        if i in DEMO_KEPT:
            store.set_kept(article_id, True)
        if i in DEMO_TAGS:
            store.set_tags(article_id, DEMO_TAGS[i])
        if i in DEMO_NOTES:
            store.add_note(article_id, DEMO_NOTES[i])
        if i in (0, 5):
            store.set_rating(article_id, 5 if i == 0 else 4)

    _seed_brief(created)
    return len(created)


def clear() -> int:
    with db.tx() as conn:
        n = conn.execute(
            f"SELECT count(*) FROM articles WHERE source_key LIKE '{DEMO_PREFIX}%'"
        ).fetchone()[0]
        # 示範的那一期也要一起走，不然清完文章之後整理台會留一期引用不到任何
        # 東西的空殼。卡片與 card_articles 靠外鍵 CASCADE 跟著刪。
        conn.execute("DELETE FROM briefs WHERE model='demo'")
        conn.execute(f"DELETE FROM articles WHERE source_key LIKE '{DEMO_PREFIX}%'")
        conn.execute(f"DELETE FROM sources WHERE key LIKE '{DEMO_PREFIX}%'")
    db.rebuild_fts()
    return n


# ---------------------------------------------------------------------------
# 一期假的整理結果
# ---------------------------------------------------------------------------

# (領域, 標題, 發生了什麼, 為什麼值得知道, 重要度, 引用 SAMPLES 裡的第幾篇)
DEMO_CARDS = [
    ("chips", "先進封裝取代晶圓產能，成為 AI 晶片出貨的真正瓶頸",
     "分析指出限制條件已經從晶圓廠移到 CoWoS 這類先進封裝。擴產週期以季計算，"
     "但客戶端的訂單修正以週發生，兩個時間尺度對不上。",
     "如果瓶頸真的換了位置，那所有「晶圓產能開出來就會緩解」的推論都要重算。", 3, [0]),
    ("ai", "長上下文推論的成本開始被實際壓下來",
     "一篇 arXiv 論文提出在推論階段動態決定注意力稀疏模式，在 128k 上下文下把延遲降低約四成。",
     "長上下文一直是「能用但太貴」，成本曲線一變，可以做的產品形態就變了。", 2, [1]),
]


def _seed_brief(article_ids: list[int]) -> None:
    """塞一期看得出樣子的整理結果。只引用真的存在的示範文章，不憑空生編號。"""
    if not article_ids:
        return
    now = db.now_iso()
    with db.tx() as conn:
        cur = conn.execute(
            """INSERT INTO briefs(scope, scope_label, covers_from, covers_to,
                   article_count, card_count, overview, model, cost_usd, created_at)
               VALUES ('all', '示範', NULL, NULL, ?, ?, ?, 'demo', 0, ?)""",
            (len(article_ids), len(DEMO_CARDS),
             "這一期最值得注意的是兩件事在同一個方向上：AI 晶片的瓶頸從晶圓產能移到了先進封裝，"
             "而長上下文推論的成本同時被壓下四成。前者限制供給、後者放大需求，中間夾著的是"
             "「算力到底夠不夠」這個問題——短期內答案取決於封裝擴產的速度，不是晶圓廠的數字。"
             "（這是示範用的假資料，按左邊的「整理」才會產生真的。）",
             now),
        )
        brief_id = cur.lastrowid
        for category, title, gist, why, importance, refs in DEMO_CARDS:
            ids = [article_ids[i] for i in refs if i < len(article_ids)]
            if not ids:
                continue
            cc = conn.execute(
                """INSERT INTO brief_cards(brief_id, category, title, gist, why,
                       importance, created_at) VALUES (?,?,?,?,?,?,?)""",
                (brief_id, category, title, gist, why, importance, now),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO card_articles(card_id, article_id) VALUES (?,?)",
                [(cc.lastrowid, aid) for aid in ids],
            )
        conn.execute(
            f"UPDATE articles SET digested_at=?, digest_brief_id=? "
            f"WHERE id IN ({','.join('?' * len(article_ids))})",
            [now, brief_id, *article_ids],
        )
