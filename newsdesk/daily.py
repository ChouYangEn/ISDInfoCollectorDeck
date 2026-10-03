"""每日簡報：把過去一天的文章挑成一則簡報。

    candidates()   從資料庫撈候選。不呼叫 AI，不花錢
    run()          整條流程：挑選 → 讀內文 → 寫稿 → 回傳內容。dry_run=True 不記錄
    render_html()  Telegram HTML；render_text() 是終端機與存檔用的純文字
    split_blocks()   長簡報切成好幾則，每則不超過 Telegram 的上限

**這支程式不送訊息。** 它只產出內容與編號，送出與回饋互動是觸發它的那一端
（MyFirstTelegramClawBot）的事：那邊拿著 bot token，這邊不該有第二份。
見 docs/handoff.md 的 D11。

一則簡報有五段，名額是固定的：

    成長・導讀  2 篇  讀者會想讀細節：3 個重點＋一個「問自己」，好決定要不要讀全文
    大事       ≤4 件  濃縮成「發生什麼 → 對你的影響」
    快訊       ≤5 則  一句話；另外把 arXiv 論文歸納成「最近在研究哪幾類」
    探索        1 則  刻意挑讀者平常不會點的

幾條刻意的設計（決策紀錄見 docs/handoff.md）：

- 先便宜地看全部標題，再只對挑中的幾篇讀內文。整理台舊的做法是先依權重抽
  兩百篇再讓 AI 讀，但沒有個人訊號時，權重等於寫入順序，挑到的不是重要的。
- 名額固定，沒有哪一段會因為讀者少看就消失；「探索」更是刻意往外挑。這是在
  對抗推薦系統「越推越窄」的毛病。
- AI 只能引用這一批裡真的存在的文章編號，指不到的直接丟掉，不會憑空生出新聞。
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import ai, config, db, extract, feedback, pipeline, store

TW = db.TW                            # 台灣時間；日期的換算在 db.tw_day
WEEKDAYS = "一二三四五六日"
TG_LIMIT = 4096                       # Telegram 單則訊息的字元上限

# 分類 → 在簡報裡的用途。金融交給另一個專案，這裡不收。
LANE_OF_CATEGORY = {
    "mind": "growth", "startup": "growth",
    "world": "news", "war": "news", "tech": "news", "ai": "news", "chips": "news",
    "science": "curiosity", "gaming": "curiosity", "style": "curiosity",
}
LANE_LABELS = {"growth": "成長", "news": "大事", "curiosity": "好奇心", "paper": "論文"}
LANE_ORDER = ("growth", "news", "curiosity", "paper")
# 每一類最多送幾個標題給 AI，免得某一天特別多的時候整包爆掉。論文只是要歸納
# 「在研究哪幾類」，一百多篇就夠看出輪廓。（9/22 實測：大事 336、論文 160 篇）
LANE_CAPS = {"growth": 80, "news": 250, "curiosity": 100, "paper": 120}
# 同一個來源在同一類最多送幾則（論文除外）。不然戰爭那兩個通訊社一天就佔掉大事的兩成。
SOURCE_CAP = 20
# 簡報裡每一段的名額
QUOTA = {"growth": 2, "news": 4, "papers": 5, "quick": 5}
# 推過的文章多久之內不再推：成長類是長青內容，要擋久一點
RESEND_AFTER_DAYS = {"growth": 30, "other": 3}

SYSTEM = (
    "你在幫一位很忙的讀者準備每天早上的簡報。他不想讀長文，只想知道真正重要的事；"
    "但成長類的內容他會想讀細節，好決定要不要讀全文。"
    "你只能根據提供的材料，不可以加入材料裡沒有的事實、數字或人名。"
    "用繁體中文、台灣用語，不要客套開場。"
)

# data/profile.md 不存在時用這份。個人的版本放 data/，不進版控。
DEFAULT_PROFILE = """\
- 想知道真正重要的大事，但只要知道發生什麼、對自己有什麼影響、可以做什麼。
- 對個人成長有興趣：心理學、思考與做決策、創業、人生選擇。這類會想讀細節。
- 論文、戰爭、科技、遊戲的快訊一句話就好。
- 不要：八卦、社會新聞、個股漲跌、只是在渲染情緒的標題。
"""


# ---------------------------------------------------------------------------
# 候選
# ---------------------------------------------------------------------------

@dataclass
class Candidate:
    id: int
    lane: str
    source_key: str
    source_name: str
    title: str
    url: str
    summary: str


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def day_label(dt: datetime) -> str:
    local = dt.astimezone(TW)
    return f"{local.month}/{local.day}（{WEEKDAYS[local.weekday()]}）"


def _lane(source_key: str, category: str) -> str | None:
    if source_key.startswith("arxiv_"):
        return "paper"
    return LANE_OF_CATEGORY.get(category)


def candidates(now: datetime | None = None, *, window_hours: int | None = None,
               growth_days: int | None = None) -> list[Candidate]:
    """這一期可以挑的文章。只撈啟用中的來源，推過的不再撈。"""
    now = now or datetime.now(timezone.utc)
    recent_cut = _iso(now - timedelta(hours=window_hours or config.DAILY_WINDOW_HOURS))
    growth_cut = _iso(now - timedelta(days=growth_days or config.DAILY_GROWTH_DAYS))
    conn = db.get_conn()

    sent: dict[int, str] = {}
    oldest = db.tw_day(now - timedelta(days=RESEND_AFTER_DAYS["growth"]))
    for r in conn.execute("SELECT article_id, day FROM daily_items WHERE day >= ?", (oldest,)):
        sent[r["article_id"]] = max(sent.get(r["article_id"], ""), r["day"])
    recent_day = db.tw_day(now - timedelta(days=RESEND_AFTER_DAYS["other"]))

    rows = conn.execute(
        """SELECT a.id, a.category, a.source_key, s.name AS source_name, a.title,
                  a.url, a.feed_summary,
                  COALESCE(a.published_at, a.fetched_at) AS ts
           FROM articles a JOIN sources s ON s.key = a.source_key
           WHERE s.enabled = 1 AND a.is_hidden = 0
             AND COALESCE(a.published_at, a.fetched_at) >= ?
             AND COALESCE(a.published_at, a.fetched_at) <= ?
           ORDER BY ts DESC""",
        (growth_cut, _iso(now)),        # 上限是 now：重播舊資料時不要撈到「未來」的文章
    ).fetchall()

    out: list[Candidate] = []
    taken = {lane: 0 for lane in LANE_ORDER}
    per_source: dict[tuple[str, str], int] = {}
    # 長期沒被喜歡的來源少送一點標題。降配額不是停用：它的東西還是進得來，
    # 只是不會再佔掉某一類的兩成（docs/handoff.md D13）。
    caps = feedback.source_caps(SOURCE_CAP, now)
    for r in rows:
        lane = _lane(r["source_key"], r["category"])
        if lane is None:
            continue
        if lane != "growth" and r["ts"] < recent_cut:
            continue
        last_sent = sent.get(r["id"])
        if last_sent and (lane == "growth" or last_sent >= recent_day):
            continue
        if taken[lane] >= LANE_CAPS[lane]:
            continue
        if lane != "paper":
            key = (lane, r["source_key"])
            if per_source.get(key, 0) >= caps.get(r["source_key"], SOURCE_CAP):
                continue
            per_source[key] = per_source.get(key, 0) + 1
        taken[lane] += 1
        out.append(Candidate(
            id=r["id"], lane=lane, source_key=r["source_key"],
            source_name=r["source_name"], title=_one_line(r["title"], 200),
            url=r["url"], summary=_one_line(r["feed_summary"] or "", 240),
        ))
    return out


def profile() -> str:
    try:
        text = config.PROFILE_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    return text or DEFAULT_PROFILE


# ---------------------------------------------------------------------------
# 第一段：挑選
# ---------------------------------------------------------------------------

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "growth": {
            "type": "array",
            "description": "成長類，最多 2 篇，只能從〔成長〕挑",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "why": {"type": "string", "description": "為什麼挑這篇，一句話"},
                },
                "required": ["id", "why"],
            },
        },
        "news": {
            "type": "array",
            "description": "大事，最多 4 件。同一件事的多篇文章合併成一件",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "這件事叫什麼，一句話"},
                    "ids": {"type": "array", "items": {"type": "integer"},
                            "description": "報導這件事的全部文章編號"},
                },
                "required": ["title", "ids"],
            },
        },
        "papers": {
            "type": "array",
            "description": "把〔論文〕歸納成 3 到 5 個研究方向",
            "items": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string", "description": "讀者看得懂的主題名稱，不要堆術語"},
                    "count": {"type": "integer", "description": "大約幾篇"},
                    "example_id": {"type": "integer", "description": "一篇代表作的編號"},
                },
                "required": ["theme", "count", "example_id"],
            },
        },
        "quick": {
            "type": "array",
            "description": "快訊，最多 5 則，每則一句話",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "line": {"type": "string", "description": "一句話講清楚發生什麼"},
                },
                "required": ["id", "line"],
            },
        },
        "explore": {
            "type": "object",
            "description": "探索 1 篇：讀者平常不會點、但可能打開視野的",
            "properties": {
                "id": {"type": "integer"},
                "why": {"type": "string"},
            },
            "required": ["id", "why"],
        },
    },
    "required": ["growth", "news", "papers", "quick", "explore"],
}


def _one_line(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", html.unescape(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _feedback_block(signals: dict) -> str:
    """讀者最近的回饋，寫成給模型看的傾向。

    刻意說成「傾向參考、會淡化」而不是規則：名額固定、每段都要填滿，才不會因為
    幾次負評讓某一類從此消失（docs/handoff.md D13）。「寫得不好」不在這裡——
    那是寫稿的問題，不該改變挑選。
    """
    titles = {
        "liked": "說「想多看這類」的：",
        "avoid": "說「對這類沒興趣」的：",
        "dull": "當時被選進大事、但他說「不夠重要」的：",
        "missed": "他回報「這個你漏掉了」的：",
    }
    parts = [f"{titles[k]}\n" + "\n".join(f"- {t}" for t in signals.get(k) or [])
             for k in titles if signals.get(k)]
    if not parts:
        return ""
    return ("\n讀者最近的回饋（**傾向參考，不是硬規則**，而且會隨時間淡化）：\n"
            + "\n".join(parts)
            + "\n不要因為這些就讓某一段空著：名額照舊，寧可挑到他沒表態過的題材，"
              "也不要重複挑他說過沒興趣的。\n")


def _triage_prompt(cands: list[Candidate], label: str, profile_text: str,
                   recent_headlines: list[str], signals: dict | None = None,
                   unseen: list[str] | None = None) -> str:
    groups: dict[str, list[Candidate]] = {lane: [] for lane in LANE_ORDER}
    for c in cands:
        groups[c.lane].append(c)

    # 照來源分組、每行只放編號與標題：同一個來源名稱重複五百次是白花的 token。
    lines: list[str] = []
    for lane in LANE_ORDER:
        lines.append(f"\n〔{LANE_LABELS[lane]}〕（{len(groups[lane])} 篇）")
        if lane == "paper":
            lines += [f"#{c.id} {_one_line(c.title, 120)}" for c in groups[lane]]
            continue
        by_source: dict[str, list[Candidate]] = {}
        for c in groups[lane]:
            by_source.setdefault(c.source_name, []).append(c)
        for name, items in by_source.items():
            lines.append(f"［{name}］")
            for c in items:
                if lane == "growth" and c.summary:
                    lines.append(f"#{c.id} {c.title}｜{_one_line(c.summary, 160)}")
                else:
                    lines.append(f"#{c.id} {_one_line(c.title, 140)}")

    recent = ""
    if recent_headlines:
        recent = ("\n最近兩天已經報過這些大事，除非有重大新進展，不要再選：\n"
                  + "\n".join(f"- {h}" for h in recent_headlines))

    return (
        f"今天是 {label}（台灣時間）。下面是準備每日簡報的候選文章，已經依用途分組，"
        "每行開頭是文章編號。\n\n"
        f"讀者的興趣檔：\n{profile_text}\n\n"
        "請挑出：\n"
        f"- growth：從〔成長〕挑 {QUOTA['growth']} 篇，最能幫讀者想清楚什麼值得追求、"
        "或給他能量的。優先挑不會過期、讀得到全文的文章；付費牆、時事短評、跟大事同一件事"
        "的不要。附一句理由。\n"
        f"- news：從〔大事〕挑最多 {QUOTA['news']} 件真正重要、而且對讀者有實際影響的事"
        "（工作與產業、AI 與科技平台的變動、影響生活的政策與物價、重大的國際局勢；參考興趣檔）。"
        "講同一件事的多篇文章合併成一件，列出全部相關編號；很多家來源都在報的通常比較重要。"
        "選舉民調、政治口水、媒體糾紛、社會新聞、八卦、個股漲跌都不要——如果你只寫得出"
        "「知道就好」，它就不夠格。夠格的不到 4 件就少挑。\n"
        f"- papers：把〔論文〕歸納成 3 到 {QUOTA['papers']} 個研究方向，寫讀者看得懂的中文主題名稱"
        "（不要中英夾雜、不要堆術語），附大約篇數和一篇代表作的編號。\n"
        f"- quick：快訊 3 到 {QUOTA['quick']} 則，從〔大事〕沒入選的或〔好奇心〕挑，戰爭、科技、"
        "遊戲都可以。每則一句話，講清楚發生什麼。\n"
        "- explore：探索 1 篇，刻意挑讀者平常不會點、但可能打開視野的，任何一組都可以。"
        "**這一則不受回饋影響**——它就是留給意外的出口。附一句理由。"
        + (f"優先從這幾個最近沒出現過的來源挑：{'、'.join(unseen)}。\n" if unseen else "\n")
        + "\n規則：只能用下面出現過的編號；同一篇不要出現在兩個地方；寧缺勿濫，湊不滿就少給。"
        f"{_feedback_block(signals or {})}{recent}\n" + "\n".join(lines)
    )


def _as_id(value) -> int | None:
    """AI 偶爾會把編號寫成 "#123" 或字串，收斂回整數。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        digits = value.strip().lstrip("#")
        return int(digits) if digits.isdigit() else None
    return None


def _items(data, key: str) -> list[dict]:
    value = data.get(key) if isinstance(data, dict) else None
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def validate_picks(data, by_id: dict[int, Candidate]) -> dict:
    """把 AI 的挑選收斂成合法的結果：編號要存在、要在對的組別、同一篇只出現一次、名額不超過。"""
    used: set[int] = set()

    def usable(raw, lanes: set[str]) -> int | None:
        i = _as_id(raw)
        if i is None or i in used or i not in by_id or by_id[i].lane not in lanes:
            return None
        return i

    growth = []
    for g in _items(data, "growth"):
        i = usable(g.get("id"), {"growth"})
        if i is not None and len(growth) < QUOTA["growth"]:
            growth.append({"id": i, "why": str(g.get("why") or "")})
            used.add(i)

    news = []
    for n in _items(data, "news"):
        if len(news) >= QUOTA["news"]:
            break
        ids: list[int] = []
        for raw in n.get("ids") or []:
            i = usable(raw, {"news", "curiosity"})
            if i is not None and i not in ids:
                ids.append(i)
        if ids:
            news.append({"title": str(n.get("title") or ""), "ids": ids})
            used.update(ids)

    explore = None
    e = data.get("explore") if isinstance(data, dict) else None
    if isinstance(e, dict):
        i = usable(e.get("id"), set(LANE_ORDER))
        if i is not None:
            explore = {"id": i, "why": str(e.get("why") or "")}
            used.add(i)

    quick = []
    for q in _items(data, "quick"):
        line = str(q.get("line") or "").strip()
        i = usable(q.get("id"), {"news", "curiosity"})
        if i is not None and line and len(quick) < QUOTA["quick"]:
            quick.append({"id": i, "line": line})
            used.add(i)

    papers = []
    for p in _items(data, "papers"):
        i = _as_id(p.get("example_id"))
        theme = str(p.get("theme") or "").strip()
        if i in by_id and by_id[i].lane == "paper" and theme and len(papers) < QUOTA["papers"]:
            try:
                count = max(1, int(p.get("count") or 1))
            except (TypeError, ValueError):
                count = 1
            papers.append({"theme": theme, "count": count, "id": i})

    return {"growth": growth, "news": news, "papers": papers, "quick": quick, "explore": explore}


# ---------------------------------------------------------------------------
# 讀內文
# ---------------------------------------------------------------------------

def reading_minutes(text: str) -> int | None:
    """粗估讀完要幾分鐘。只有一兩句摘要的不估，免得寫出「約 1 分鐘」誤導人。"""
    if not text or len(text) < 800:
        return None
    cjk = len(re.findall(r"[一-鿿]", text))
    latin = len(re.findall(r"[A-Za-z]+", text))
    return max(1, round(cjk / 400 + latin / 230))


def _body(article_id: int, limit: int, *, fetch_missing: bool) -> tuple[str, int | None]:
    """某篇文章要送給 AI 的內文，以及估計的閱讀時間。

    成長類要寫三個重點，只有 feed 摘要不夠用，所以沒封存全文的會當場去原站抓一次
    （照樣遵守 robots.txt 與限速），抓到就存回資料庫。
    """
    row = db.get_conn().execute(
        "SELECT url, content_text, feed_summary, extract_status FROM articles WHERE id=?",
        (article_id,),
    ).fetchone()
    if row is None:
        return "", None
    text = row["content_text"] or ""
    if len(text) < 400 and fetch_missing and row["extract_status"] != "ok":
        got = extract.extract(row["url"])
        if got.status == "ok" and got.text:
            store.save_extraction(article_id, got)
            text = got.text
    minutes = reading_minutes(text)
    if not text:
        text = html.unescape(re.sub(r"<[^>]+>", " ", row["feed_summary"] or ""))
    return _squash(text)[:limit], minutes


def _squash(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


# ---------------------------------------------------------------------------
# 第二段：寫稿
# ---------------------------------------------------------------------------

COMPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "growth": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "對應〔成長 N〕的 N"},
                    "title": {"type": "string", "description": "通順的中文標題"},
                    "points": {"type": "array", "items": {"type": "string"},
                               "description": "3 個重點，每點一句、要具體"},
                    "ask": {"type": "string", "description": "一個讓讀者停下來想的問題"},
                },
                "required": ["index", "title", "points", "ask"],
            },
        },
        "news": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "對應〔大事 N〕的 N"},
                    "headline": {"type": "string"},
                    "what": {"type": "string", "description": "一到兩句，發生什麼"},
                    "impact": {"type": "string",
                               "description": "一句，對讀者的影響或他可以做什麼；沒有就只寫「知道就好」，不加但書"},
                },
                "required": ["index", "headline", "what", "impact"],
            },
        },
        "explore": {
            "type": "object",
            "properties": {
                "headline": {"type": "string"},
                "line": {"type": "string", "description": "一到兩句，這是什麼、為什麼可能有趣"},
            },
            "required": ["headline", "line"],
        },
    },
    "required": ["growth", "news", "explore"],
}


def _compose_prompt(picks: dict, by_id: dict[int, Candidate], bodies: dict[int, str],
                    profile_text: str) -> str:
    parts: list[str] = []
    for n, g in enumerate(picks["growth"], 1):
        c = by_id[g["id"]]
        parts.append(f"〔成長 {n}〕#{c.id}｜{c.source_name}｜{c.title}\n"
                     f"挑選理由：{g['why']}\n內文：\n{bodies.get(c.id, '')}")
    for n, ev in enumerate(picks["news"], 1):
        block = [f"〔大事 {n}〕{ev['title']}"]
        for i in ev["ids"][:3]:
            c = by_id[i]
            block.append(f"#{c.id}｜{c.source_name}｜{c.title}\n{bodies.get(i, '')}")
        parts.append("\n".join(block))
    if picks["explore"]:
        c = by_id[picks["explore"]["id"]]
        parts.append(f"〔探索〕#{c.id}｜{c.source_name}｜{c.title}\n"
                     f"挑選理由：{picks['explore']['why']}\n{bodies.get(c.id, '')}")

    return (
        "下面是今天簡報要用的材料。照 schema 回傳，用繁體中文、台灣用語。\n\n"
        f"讀者的興趣檔：\n{profile_text}\n\n"
        "規則：\n"
        "- 只能根據提供的內文寫，不可以加入內文沒有的事實、數字、人名。內文不夠就少寫，不要湊。\n"
        "- growth（成長・導讀）：讀者會想讀細節，好決定要不要讀全文。index 對應〔成長 N〕的 N；"
        "title 翻成通順的中文標題；points 寫 3 個重點，每點一句、要具體，講出文章真正的主張或例子，不要寫"
        "「作者探討了…」；ask 寫一個「問自己」的問題，跟讀者的狀況有關、能讓他停下來想。"
        "內文只有一兩句摘要的話，points 只寫你確定的部分。\n"
        "- news（大事）：濃縮。index 對應〔大事 N〕的 N；headline 一句話；what 一到兩句講發生"
        "什麼；impact 一句講對讀者的影響、或他可以做什麼。真的沒有直接影響，就只寫「知道就好」"
        "四個字——不要寫「知道就好，但……」這種但書，程式會把只寫得出「知道就好」的降成快訊。\n"
        "- explore（探索）：headline 一句話；line 一到兩句講這是什麼、為什麼可能有趣。"
        "沒有〔探索〕材料的話兩欄都填空字串。\n"
        "- 不要客套，不要「這篇文章討論了」這種開場。\n\n"
        + "\n\n".join(parts)
    )


# ---------------------------------------------------------------------------
# 組裝與輸出
# ---------------------------------------------------------------------------

@dataclass
class Digest:
    day: str
    label: str
    growth: list[dict] = field(default_factory=list)
    news: list[dict] = field(default_factory=list)
    papers: list[dict] = field(default_factory=list)
    quick: list[dict] = field(default_factory=list)
    explore: dict | None = None
    total_candidates: int = 0

    def numbered(self) -> list[dict]:
        """簡報裡每一則的編號、段落、標題、對應的文章。回饋與紀錄都照這個。

        標題是給回饋介面顯示用的（「第 3 則：…」），所以用讀者看到的那一行，
        不是原始文章標題。論文那一段是歸納出來的主題、不對應單篇文章，沒有編號。
        """
        rows: list[dict] = []

        def add(section: str, title: str, ids: list[int]) -> None:
            rows.append({"position": len(rows) + 1, "section": section,
                         "title": _one_line(title, 120), "ids": ids})

        for g in self.growth:
            add("growth", g["title"], [g["id"]])
        for n in self.news:
            add("news", n["headline"], n["ids"])
        for q in self.quick:
            add("quick", q["line"], q.get("ids") or [q["id"]])
        if self.explore:
            add("explore", self.explore["headline"], [self.explore["id"]])
        return rows


def assemble(picks: dict, written, by_id: dict[int, Candidate],
             minutes: dict[int, int | None], now: datetime, total: int) -> Digest:
    d = Digest(day=db.tw_day(now), label=day_label(now), total_candidates=total)

    # 成長類照〔成長 N〕的序號對回來。第一版是要 AI 回文章編號，實測它會回 1、2
    # 這種序號，結果重點全部對不上、整段只剩標題。序號對不上時才退回照順序。
    written_growth = _items(written, "growth")
    growth_text = {}
    for g in written_growth:
        i = _as_id(g.get("index"))
        if i is not None:
            growth_text[i] = g
    for n, g in enumerate(picks["growth"], 1):
        c = by_id[g["id"]]
        w = growth_text.get(n) or (written_growth[n - 1] if len(written_growth) >= n else {})
        points = [str(p).strip() for p in (w.get("points") or []) if str(p).strip()][:3]
        d.growth.append({
            "id": c.id, "title": str(w.get("title") or c.title).strip(),
            "source": c.source_name, "url": c.url, "minutes": minutes.get(c.id),
            "points": points, "ask": str(w.get("ask") or "").strip(),
        })

    news_text = {}
    for n in _items(written, "news"):
        i = _as_id(n.get("index"))
        if i is not None:
            news_text[i] = n
    for idx, ev in enumerate(picks["news"], 1):
        w = news_text.get(idx, {})
        seen, sources = set(), []
        for i in ev["ids"]:
            c = by_id[i]
            if c.source_name not in seen:
                seen.add(c.source_name)
                sources.append((c.source_name, c.url))
        d.news.append({
            "ids": ev["ids"], "headline": str(w.get("headline") or ev["title"]).strip(),
            "what": str(w.get("what") or "").strip(), "impact": str(w.get("impact") or "").strip(),
            "sources": sources,
        })

    # 大事只寫得出「知道就好」的，降成快訊：大事的名額留給真的對讀者有影響的。
    # （9/22 實測四件裡有兩件是這樣。）
    kept, demoted = [], []
    for n in d.news:
        (demoted if _no_impact(n["impact"]) else kept).append(n)
    d.news = kept

    for p in picks["papers"]:
        d.papers.append({"theme": p["theme"], "count": p["count"], "url": by_id[p["id"]].url})
    for n in demoted:
        c = by_id[n["ids"][0]]
        d.quick.append({"id": c.id, "line": n["headline"], "source": c.source_name, "url": c.url,
                        "ids": n["ids"]})
    for q in picks["quick"]:
        c = by_id[q["id"]]
        d.quick.append({"id": c.id, "line": q["line"], "source": c.source_name, "url": c.url})

    if picks["explore"]:
        c = by_id[picks["explore"]["id"]]
        w = written.get("explore") if isinstance(written, dict) else None
        w = w if isinstance(w, dict) else {}
        d.explore = {"id": c.id, "headline": str(w.get("headline") or c.title).strip(),
                     "line": str(w.get("line") or "").strip(),
                     "source": c.source_name, "url": c.url}
    return d


def _no_impact(text: str) -> bool:
    return re.sub(r"[\s。．.！!]", "", text or "") in ("", "知道就好")


def _a(url: str, text: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>'


def render_html(d: Digest) -> str:
    """Telegram 的 HTML。每個段落裡的標籤自己開自己關，這樣長訊息才能安全地在空行拆開。"""
    e = html.escape
    pos = {tuple(r["ids"]): r["position"] for r in d.numbered()}
    blocks = [f"<b>晨間簡報</b> · {e(d.label)}"]

    if d.growth:
        blocks.append("<b>成長・導讀</b>")
        for g in d.growth:
            meta = _a(g["url"], g["source"]) + (f" · 約 {g['minutes']} 分鐘" if g["minutes"] else "")
            lines = [f"<b>{pos[(g['id'],)]}. {e(g['title'])}</b>", meta]
            lines += [f"• {e(p)}" for p in g["points"]]
            if g["ask"]:
                lines.append(f"<i>問自己：{e(g['ask'])}</i>")
            blocks.append("\n".join(lines))

    if d.news:
        blocks.append("<b>大事</b>")
        for n in d.news:
            head = f"<b>{pos[tuple(n['ids'])]}. {e(n['headline'])}</b>"
            if len(n["sources"]) > 1:
                head += f"（{len(n['sources'])} 家報導）"
            lines = [head]
            if n["what"]:
                lines.append(e(n["what"]))
            if n["impact"]:
                lines.append(f"→ {e(n['impact'])}")
            lines.append("、".join(_a(url, name) for name, url in n["sources"][:3]))
            blocks.append("\n".join(lines))

    if d.papers or d.quick:
        lines = ["<b>快訊</b>"]
        if d.papers:
            lines.append("論文最近在研究：")
            lines += [f"• {e(p['theme'])}（約 {p['count']} 篇）· {_a(p['url'], '例')}" for p in d.papers]
        for q in d.quick:
            lines.append(f"{pos[tuple(q.get('ids') or [q['id']])]}. {e(q['line'])} — {_a(q['url'], q['source'])}")
        blocks.append("\n".join(lines))

    if d.explore:
        x = d.explore
        lines = ["<b>探索</b>", f"<b>{pos[(x['id'],)]}. {e(x['headline'])}</b>"]
        if x["line"]:
            lines.append(e(x["line"]))
        lines.append(_a(x["url"], x["source"]))
        blocks.append("\n".join(lines))

    blocks.append(f"<i>從 {d.total_candidates} 篇裡挑的</i>")
    return "\n\n".join(blocks)


def render_text(d: Digest) -> str:
    """終端機與存檔用的純文字版，網址另起一行。"""
    pos = {tuple(r["ids"]): r["position"] for r in d.numbered()}
    out = [f"晨間簡報 · {d.label}"]
    if d.growth:
        out.append("\n【成長・導讀】")
        for g in d.growth:
            meta = g["source"] + (f" · 約 {g['minutes']} 分鐘" if g["minutes"] else "")
            out.append(f"{pos[(g['id'],)]}. {g['title']}\n   {meta}\n   {g['url']}")
            out += [f"   • {p}" for p in g["points"]]
            if g["ask"]:
                out.append(f"   問自己：{g['ask']}")
    if d.news:
        out.append("\n【大事】")
        for n in d.news:
            names = "、".join(name for name, _ in n["sources"][:3])
            out.append(f"{pos[tuple(n['ids'])]}. {n['headline']}（{names}）")
            if n["what"]:
                out.append(f"   {n['what']}")
            if n["impact"]:
                out.append(f"   → {n['impact']}")
    if d.papers or d.quick:
        out.append("\n【快訊】")
        if d.papers:
            out.append("論文最近在研究：")
            out += [f"   • {p['theme']}（約 {p['count']} 篇）" for p in d.papers]
        for q in d.quick:
            out.append(f"{pos[tuple(q.get('ids') or [q['id']])]}. {q['line']} — {q['source']}")
    if d.explore:
        x = d.explore
        out.append("\n【探索】")
        out.append(f"{pos[(x['id'],)]}. {x['headline']}\n   {x['line']}\n   {x['source']} {x['url']}")
    out.append(f"\n（從 {d.total_candidates} 篇裡挑的）")
    return "\n".join(out)


def split_blocks(text: str, limit: int = TG_LIMIT) -> list[str]:
    """把簡報切成好幾則，每則都不超過上限。HTML 版與純文字版都用這個。

    切在空行上是為了不把 HTML 標籤從中間切斷：render_html 讓每個標籤都在同一段裡
    開、同一段裡關。單一段落本身就超過上限的（實務上不會發生）才硬切。
    """
    chunks: list[str] = []
    current = ""
    for para in text.split("\n\n"):
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
        while len(para) > limit:
            chunks.append(para[:limit])
            para = para[limit:]
        current = para
    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------
# 紀錄
# ---------------------------------------------------------------------------

_RUNS_KEY = "daily_runs"


def _recent_headlines(days: int = 2) -> list[str]:
    runs = db.meta_get(_RUNS_KEY) or []
    heads: list[str] = []
    for r in runs[-days:]:
        heads += r.get("headlines", [])
    return heads


def _record(d: Digest, now: datetime) -> None:
    with db.tx() as conn:
        for row in d.numbered():
            conn.execute(
                "INSERT OR REPLACE INTO daily_positions(day, position, section, title) "
                "VALUES (?,?,?,?)",
                (d.day, row["position"], row["section"], row["title"]),
            )
            for i in row["ids"]:
                conn.execute(
                    "INSERT OR IGNORE INTO daily_items(day, article_id, section, position, sent_at) "
                    "VALUES (?,?,?,?,?)",
                    (d.day, i, row["section"], row["position"], _iso(now)),
                )


def ran_today(day: str) -> dict | None:
    """今天已經成功產生過簡報的那一筆紀錄；沒有就 None。

    給 --once-per-day 用：排程可以排好幾個時段（早上沒開機就中午補跑），
    已經跑過的那一天直接跳過，不會再花一次 AI 的錢。
    """
    for entry in reversed(db.meta_get(_RUNS_KEY) or []):
        if entry.get("day") == day:
            return entry
    return None


def _log_run(entry: dict) -> None:
    runs = list(db.meta_get(_RUNS_KEY) or [])
    runs.append(entry)
    db.meta_set(_RUNS_KEY, runs[-60:])


def _archive(day: str, text: str) -> None:
    try:
        config.DAILY_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        (config.DAILY_ARCHIVE_DIR / f"{day}.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass        # 存不了檔不該讓簡報送不出去


# ---------------------------------------------------------------------------
# 整條流程
# ---------------------------------------------------------------------------

def run(*, dry_run: bool = False, fetch: bool = True, now: datetime | None = None,
        window_hours: int | None = None, fetch_missing: bool = True,
        once_per_day: bool = False, ai_call=None) -> dict:
    """產生今天的簡報。dry_run=True 只回傳內容，不寫 daily_items。

    回傳的 blocks 是已經切好、可以一則一則送出的 HTML；送出是呼叫端的事。
    ai_call 可以換掉，測試用假的，不連網、不花錢。
    """
    ai_call = ai_call or ai.call_json
    now = now or datetime.now(timezone.utc)
    report: dict = {"ok": False, "day": db.tw_day(now), "dry_run": dry_run, "cost_usd": 0.0,
                    "skipped": False}

    if once_per_day and not dry_run:
        done = ran_today(report["day"])
        if done:
            report.update(ok=True, skipped=True, blocks=[], items=[],
                          reason=f"今天（{report['day']}）已經產生過簡報了",
                          candidates=done.get("candidates", 0))
            return report

    if fetch:
        try:
            pipeline.run(do_extract=False)
        except Exception as e:          # 抓不到新的就用資料庫裡已經有的，簡報照出
            report["fetch_error"] = f"{type(e).__name__}: {e}"

    cands = candidates(now, window_hours=window_hours)
    report["candidates"] = len(cands)
    if not cands:
        report["reason"] = "這段時間沒有新文章。先跑一次 fetch，或把 --hours 調大。"
        return report

    by_id = {c.id: c for c in cands}
    profile_text = profile()
    budget = config.DAILY_MAX_BUDGET_USD / 2
    cost = 0.0
    split: dict[str, float] = {}
    try:
        raw, spent, model = ai_call(
            _triage_prompt(cands, day_label(now), profile_text, _recent_headlines(),
                           feedback.signals(now), feedback.unseen_sources(now=now)),
            system=SYSTEM, schema=TRIAGE_SCHEMA, max_budget_usd=budget,
            model=config.DAILY_MODEL)
        cost += spent
        split["triage"] = round(spent, 4)
        picks = validate_picks(raw, by_id)
        if not (picks["growth"] or picks["news"] or picks["quick"]):
            report["reason"] = "AI 挑出來的東西都對不上候選文章，這一期不送。"
            report["cost_usd"] = round(cost, 4)
            return report

        bodies: dict[int, str] = {}
        minutes: dict[int, int | None] = {}
        for g in picks["growth"]:
            bodies[g["id"]], minutes[g["id"]] = _body(g["id"], 6000, fetch_missing=fetch_missing)
        for ev in picks["news"]:
            for i in ev["ids"][:3]:
                bodies[i], _ = _body(i, 900, fetch_missing=False)
        if picks["explore"]:
            i = picks["explore"]["id"]
            bodies[i], _ = _body(i, 900, fetch_missing=False)

        written, spent, model = ai_call(
            _compose_prompt(picks, by_id, bodies, profile_text),
            system=SYSTEM, schema=COMPOSE_SCHEMA, max_budget_usd=budget,
            model=config.DAILY_MODEL)
        cost += spent
        split["compose"] = round(spent, 4)
    except ai.AIUnavailable as e:
        # 不自己通知讀者——呼叫端看得到 ok=False 與 reason，該由它決定怎麼講。
        report["reason"] = f"AI 用不了：{e}"
        report["cost_usd"] = round(cost, 4)
        return report

    digest = assemble(picks, written, by_id, minutes, now, len(cands))
    text, body = render_text(digest), render_html(digest)
    _archive(digest.day, text)
    # 兩種版本都給，由送出的那一端決定要哪一種：blocks 是 Telegram HTML（要 parse_mode），
    # text_blocks 是純文字（什麼管道都能送）。選排版是送出者的事，不是情報桌的事。
    report.update(ok=True, text=text, html=body, blocks=split_blocks(body),
                  text_blocks=split_blocks(text),
                  items=digest.numbered(), cost_usd=round(cost, 4), cost_split=split,
                  model=model,
                  counts={"growth": len(digest.growth), "news": len(digest.news),
                          "papers": len(digest.papers), "quick": len(digest.quick),
                          "explore": 1 if digest.explore else 0})
    if dry_run:
        return report

    _record(digest, now)
    _log_run({"day": digest.day, "at": _iso(now), "cost_usd": report["cost_usd"],
              "cost_split": split,
              "model": model, "candidates": len(cands), "counts": report["counts"],
              "headlines": [n["headline"] for n in digest.news]})
    return report
