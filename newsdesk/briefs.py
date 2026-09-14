"""整理台：把抓下來但還沒整理過的文章，壓成一疊主題卡。

這個模組分成三段，順序就是花錢的順序：

    select()   程式篩選。純 SQL 加排序，**不花一毛錢**。
    estimate() 估這一批送出去大概會花多少。也不花錢，給你按下去之前看的。
    build()    真的呼叫 AI（在 ai.py 那邊），然後把結果落地。

會花錢的只有第三段，而且只吃「還沒整理過」的文章。

為什麼要有 select()
-------------------
舊的 build_digest() 每次都撈「全部未讀」重送一遍。你只要沒手動標已讀，
同一篇就會一輪一輪重複付錢。這裡改成三條規則：

1. 只看 digested_at IS NULL 的。
2. 每個領域有上限，而且是按權重挑，不是按時間砍。保留過、評過分、寫過筆記
   的排在最前面——那是你本人標記過在意的東西。
3. 已經有 ai_summary 的直接用摘要，不再送全文。那筆錢已經付過一次了。

權重不是排序而已，它決定「這輪送誰」。超過上限的不會消失，會留在未整理清單
裡等下一輪。
"""

from __future__ import annotations

import sqlite3
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import ai, config, db

# 每百萬 token 的美金基礎單價 (輸入, 輸出)。
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
    # Claude Code CLI 也吃這幾個簡寫
    "opus": (5.0, 25.0),
    "sonnet": (2.0, 10.0),
    "haiku": (1.0, 5.0),
}
_FALLBACK_PRICE = (3.0, 15.0)

# --- 下面這幾個常數是量測出來的，不是猜的 -------------------------------------
#
# 走官方 Claude Code CLI 跟直接打 API 的計價結構不一樣，照 API 定價算會嚴重低估。
# 拿兩次真實呼叫對帳（一次 166 token 的小提示、一次 14,316 token 的整批）之後
# 得到的結果：
#
#   實際輸入 token = 我的估算 × 1.27 + 1600
#       小提示   166 × 1.27 + 1600 =  1,811   實測 1,808
#       整批  14,316 × 1.27 + 1600 = 19,781   實測 19,792
#
#   輸入全部算成 cache 寫入，而且 CLI 用的是 1 小時 TTL，費率是基礎價的 2 倍
#   （不是一般的 1.25 倍）。對帳：
#       小提示  1,808 × $6/M + 516 × $15/M = $0.01859   實測 $0.018597
#       整批   19,792 × $6/M + 14,577 × $15/M = $0.3374 實測 $0.337400
#
#   CLI 每次還會附帶叫一次 Haiku（約等於輸入量，輸出幾乎為零）。
#   thinking token 算在輸出裡，而且量體跟輸入成正比 —— 整批那次 14,577 個
#   輸出 token 裡有 10,927 是 thinking。這是最大的一塊，不能不算。
#
# 這些常數會隨 Claude Code 版本變動，所以 estimate() 還會用你自己前幾次的
# 實際花費做校正，見 _calibration()。
TOKENIZER_FACTOR = 1.27        # 我的字元估算對真實 tokenizer 的偏差
FIXED_INPUT_PER_CALL = 1600    # CLI 自己的系統提示 + json schema
HAIKU_SIDECAR_BASE = 800       # 附帶那次 Haiku 呼叫的固定量
CACHE_WRITE_MULTIPLIER = 2.0   # 1 小時 TTL 的 cache 寫入 = 基礎輸入價 × 2
HAIKU_PRICE_IN = 1.0           # $/百萬 token
THINKING_FACTOR = 0.76         # thinking token ≈ 輸入 × 這個數
THINKING_FLOOR = 300
CARD_OUT_TOKENS = 230          # 一張卡的文字量
ARTICLES_PER_CARD = 2.5        # 幾篇文章會被併成一張卡（實測 48 篇 → 16 張）
OVERVIEW_OUT_TOKENS = 500

# 校正係數存在 meta 裡，滾動平均最近幾次。
_CALIBRATION_KEY = "brief_cost_calibration"
_CALIBRATION_WINDOW = 5


# ---------------------------------------------------------------------------
# 資料結構
# ---------------------------------------------------------------------------

@dataclass
class Pick:
    """一篇被選中、準備送給 AI 的文章。"""

    id: int
    category: str
    title: str
    source_name: str
    published_at: str | None
    body: str            # 真正會送出去的那段文字（已經截斷）
    used_summary: bool   # True = 用的是之前已經付過錢的 ai_summary
    weight: float

    @property
    def chars(self) -> int:
        return len(self.title) + len(self.body)


@dataclass
class Selection:
    scope: str            # all | <category key> | selection
    scope_label: str
    picks: list[Pick] = field(default_factory=list)
    # 符合條件、但這輪因為每領域上限而沒被選進來的篇數。它們留在未整理清單裡。
    held_back: int = 0
    per_category: int = 0

    def __len__(self) -> int:
        return len(self.picks)

    @property
    def by_category(self) -> dict[str, list[Pick]]:
        out: dict[str, list[Pick]] = {}
        for p in self.picks:
            out.setdefault(p.category, []).append(p)
        return out


# ---------------------------------------------------------------------------
# 未整理的有哪些
# ---------------------------------------------------------------------------

def undigested_counts() -> dict[str, int]:
    """每個領域還有幾篇沒整理過。整理台一打開就要顯示這個。"""
    rows = db.get_conn().execute(
        """SELECT category, count(*) AS n FROM articles
           WHERE digested_at IS NULL AND is_hidden = 0
           GROUP BY category"""
    ).fetchall()
    return {r["category"]: r["n"] for r in rows}


# ---------------------------------------------------------------------------
# 選材
# ---------------------------------------------------------------------------

def _weight(row: sqlite3.Row, now: datetime, has_note: bool) -> float:
    """這篇這輪值不值得送。分數高的先送。

    前三項是「你本人標記過」的訊號，刻意給最重的權重：你按過保留、給過分、
    寫過筆記的東西，比任何演算法猜的都準。
    """
    w = 0.0
    if row["is_kept"]:
        w += 50
    w += 12 * (row["rating"] or 0)
    if has_note:
        w += 30
    if not row["is_read"]:
        w += 10            # 沒讀過的比較可能是你還不知道的事
    if row["score"]:
        w += min(row["score"] / 50.0, 10)   # Reddit / HN 的熱度，設上限免得洗版
    if row["extract_status"] == "ok":
        w += 5             # 有全文的整理起來比較有內容

    # 新鮮度：兩週內線性遞減，更舊的不加分但也不扣分
    published = row["published_at"]
    if published:
        try:
            age = (now - datetime.fromisoformat(published)).days
            w += max(0.0, 14 - age)
        except (ValueError, TypeError):
            pass
    return w


def _body_for(row: sqlite3.Row, snippet_chars: int) -> tuple[str, bool]:
    """這篇要送哪段文字出去，以及那是不是「已經付過錢」的摘要。"""
    if row["ai_summary"]:
        return row["ai_summary"].strip(), True
    text = (row["content_text"] or row["feed_summary"] or "").strip()
    return text[:snippet_chars], False


def select(scope: str = "all", *, ids: list[int] | None = None,
           per_category: int | None = None,
           include_digested: bool = False) -> Selection:
    """挑出這輪要送給 AI 的文章。不呼叫 AI，不花錢。

    scope
        "all"            所有還沒整理過的
        "<category key>" 只整理那一個領域
        "selection"      只整理 ids 指定的那幾篇（手選）

    include_digested
        True 就連已經整理過的也重新撈。預設 False——「同一篇不會被讀第二次」
        就是靠這個預設值。只有你在畫面上明確勾「連已整理的也重讀」才會變 True。

    刻意分兩趟查：第一趟只撈排名要用的輕量欄位，第二趟才對贏家撈全文。
    一次撈完看起來比較單純，但整理台每次打開、每次換範圍都會呼叫這支，而
    未整理的文章可能有上萬篇——實測在 16,515 篇上一次撈完要 6.2 秒、吃掉
    95 MB，分兩趟之後剩 0.2 秒。
    """
    per_category = per_category or config.BRIEF_PER_CATEGORY
    conn = db.get_conn()
    where = ["a.is_hidden = 0"]
    params: list = []

    if ids:
        scope = "selection"
        where.append(f"a.id IN ({','.join('?' * len(ids))})")
        params += list(ids)
    else:
        if not include_digested:
            where.append("a.digested_at IS NULL")
        if scope != "all":
            where.append("a.category = ?")
            params.append(scope)

    # 第一趟：排名。沒有 content_text、沒有 JOIN、沒有相關子查詢。
    # 有筆記的文章另外一次撈——notes 表很小，整個拉進來當集合用比在上萬列上
    # 各跑一次子查詢便宜太多。
    noted = {r[0] for r in conn.execute("SELECT DISTINCT article_id FROM notes")}
    rows = conn.execute(
        f"""SELECT a.id, a.category, a.published_at, a.score, a.is_read,
                   a.is_kept, a.rating, a.extract_status
            FROM articles a WHERE {' AND '.join(where)}""",
        params,
    ).fetchall()

    now = datetime.now(timezone.utc)
    scored = sorted(
        ((_weight(r, now, r["id"] in noted), r) for r in rows),
        key=lambda t: t[0], reverse=True,
    )

    chosen: list[tuple[float, int, str]] = []
    held_back = 0
    taken: dict[str, int] = {}
    for weight, r in scored:
        # 手選的時候不套上限——你都自己挑了，就整理你挑的那幾篇
        if not ids and taken.get(r["category"], 0) >= per_category:
            held_back += 1
            continue
        chosen.append((weight, r["id"], r["category"]))
        taken[r["category"]] = taken.get(r["category"], 0) + 1

    # 第二趟：只對選中的這幾百篇撈標題與內文
    picks: list[Pick] = []
    if chosen:
        chosen_ids = [cid for _, cid, _ in chosen]
        detail = {
            r["id"]: r
            for r in conn.execute(
                f"""SELECT a.id, a.title, a.published_at, a.feed_summary,
                           a.content_text, a.ai_summary, s.name AS source_name
                    FROM articles a JOIN sources s ON s.key = a.source_key
                    WHERE a.id IN ({','.join('?' * len(chosen_ids))})""",
                chosen_ids,
            )
        }
        for weight, cid, category in chosen:
            r = detail.get(cid)
            if r is None:          # 兩趟之間被刪掉了，跳過就好
                continue
            body, used_summary = _body_for(r, config.BRIEF_SNIPPET_CHARS)
            picks.append(Pick(
                id=cid, category=category, title=r["title"],
                source_name=r["source_name"], published_at=r["published_at"],
                body=body, used_summary=used_summary, weight=weight,
            ))

    # 送出去的順序照領域分頁順序，AI 讀起來跟你看到的一致
    order = {c["key"]: i for i, c in enumerate(config.CATEGORIES)}
    picks.sort(key=lambda p: (order.get(p.category, 99), -p.weight))

    return Selection(scope=scope, scope_label=scope_label(scope, ids),
                     picks=picks, held_back=held_back, per_category=per_category)


def scope_label(scope: str, ids: list[int] | None = None) -> str:
    if ids:
        return f"手選 {len(ids)} 篇"
    if scope == "all":
        return "全領域"
    return config.CATEGORY_LABELS.get(scope, scope)


# ---------------------------------------------------------------------------
# 分批
# ---------------------------------------------------------------------------

def batches(selection: Selection) -> list[list[Pick]]:
    """把選中的文章切成幾批，每批不超過 BRIEF_BATCH_CHARS。

    同一個領域盡量不跨批——AI 是一個領域一個領域出卡片的，被切開會讓同一件事
    在兩批裡各生一張卡。超過 BRIEF_MAX_BATCHES 的那些這輪不送，留到下一輪。
    """
    out: list[list[Pick]] = [[]]
    size = 0
    for group in selection.by_category.values():
        block = sum(p.chars for p in group)
        if out[-1] and size + block > config.BRIEF_BATCH_CHARS:
            out.append([])
            size = 0
        out[-1].extend(group)
        size += block
    return [b for b in out if b][: config.BRIEF_MAX_BATCHES]


# ---------------------------------------------------------------------------
# 成本預估
# ---------------------------------------------------------------------------

def est_tokens(text: str) -> int:
    """粗估 token 數。

    中文一個字大約就是一個 token，英文大約 3.6 個字元一個 token。整份資料
    中英混雜，所以分開算。這只是給你按下去之前有個數量級的概念，實際花費
    以 Claude 回報的為準。
    """
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    return int(cjk * 0.95 + (len(text) - cjk) / 3.6)


def price_of(model: str) -> tuple[float, float]:
    return MODEL_PRICES.get(model.strip().lower(), _FALLBACK_PRICE)


def _calibration() -> float:
    """用你自己前幾次的實際花費，校正上面那些量測常數。

    常數是在某一個 Claude Code 版本、某一個模型上量到的，之後一定會飄。
    每整理完一輪就記下「當初估多少、實際花多少」，下次的預估乘上這個比值。
    還沒有紀錄就回 1.0，用原始公式。
    """
    history = db.meta_get(_CALIBRATION_KEY) or []
    pairs = [(p, a) for p, a in history if p and p > 0 and a and a > 0]
    if not pairs:
        return 1.0
    ratio = sum(a / p for p, a in pairs) / len(pairs)
    # 夾在合理範圍內，免得某一次異常值（例如中途失敗）把預估帶歪
    return max(0.4, min(2.5, ratio))


def record_actual(predicted: float, actual: float) -> None:
    """整理完一輪之後記一筆，讓下次估得更準。"""
    if predicted <= 0 or actual <= 0:
        return
    history = list(db.meta_get(_CALIBRATION_KEY) or [])
    history.append([round(predicted, 6), round(actual, 6)])
    db.meta_set(_CALIBRATION_KEY, history[-_CALIBRATION_WINDOW:])


def _call_cost(raw_tokens: int, *, cards: int, in_price: float,
               out_price: float) -> float:
    """一次 Claude Code 呼叫大概多少錢。公式的來由見上面那段量測註解。"""
    billed_in = raw_tokens * TOKENIZER_FACTOR + FIXED_INPUT_PER_CALL
    haiku_in = raw_tokens * TOKENIZER_FACTOR + HAIKU_SIDECAR_BASE
    thinking = max(THINKING_FLOOR, raw_tokens * THINKING_FACTOR)
    out = CARD_OUT_TOKENS * cards + thinking
    return (billed_in / 1e6 * in_price * CACHE_WRITE_MULTIPLIER
            + haiku_in / 1e6 * HAIKU_PRICE_IN
            + out / 1e6 * out_price)


def estimate(selection: Selection, *, model: str | None = None) -> dict:
    """這批送出去大概會花多少。不呼叫 AI。"""
    model = model or config.AI_MODEL
    groups = batches(selection)
    sent = [p for b in groups for p in b]
    # 超過批數上限而這輪沒送的，跟因為領域上限沒選上的，都算「留到下一輪」
    deferred = selection.held_back + (len(selection.picks) - len(sent))

    in_price, out_price = price_of(model)
    chars = sum(p.chars for p in sent)
    raw_total = 0
    cost = 0.0
    est_cards = 0

    for batch in groups:
        raw = sum(est_tokens(p.title) + est_tokens(p.body) for p in batch)
        raw += 60 * len(batch)          # 每篇的來源、日期、編號那些框架文字
        raw += est_tokens(SYSTEM) + 350  # 系統提示與最後那段指示
        cards = max(1, round(len(batch) / ARTICLES_PER_CARD))
        est_cards += cards
        raw_total += raw
        cost += _call_cost(raw, cards=cards, in_price=in_price, out_price=out_price)

    if selection.scope == "all" and groups:
        # 第二段總覽只讀第一段生出來的卡片，不重讀全文，所以便宜很多
        raw = CARD_OUT_TOKENS * est_cards + est_tokens(SYSTEM) + 250
        cost += _call_cost(raw, cards=0, in_price=in_price, out_price=out_price)
        cost += OVERVIEW_OUT_TOKENS / 1e6 * out_price

    calibration = _calibration()
    reused = sum(1 for p in sent if p.used_summary)
    return {
        "articles": len(sent),
        "deferred": deferred,
        "categories": len({p.category for p in sent}),
        "chars": chars,
        "batches": len(groups),
        "est_cards": est_cards,
        "est_cost_usd": round(cost * calibration, 4),
        "raw_cost_usd": round(cost, 4),
        "calibration": round(calibration, 3),
        "calibrated": calibration != 1.0,
        "model": model,
        # 有幾篇是直接用已經付過錢的 ai_summary，不必重送全文
        "reused_summaries": reused,
        "scope": selection.scope,
        "scope_label": selection.scope_label,
        "per_category": selection.per_category,
    }


# ---------------------------------------------------------------------------
# AI：第一段，出主題卡
# ---------------------------------------------------------------------------

SYSTEM = (
    "你在幫一位台灣的獨立開發者整理他訂閱的資訊。他很忙，沒有時間一篇一篇讀，"
    "所以你的工作是把一堆文章壓成「幾件真正發生的事」，而不是複述標題。"
    "你只能根據提供的原文整理，不可以加入原文沒有的事實或數字。"
    "每一張卡都必須附上它依據的文章編號。"
    "用繁體中文、台灣用語。不要客套開場白。"
)

CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "description": "主題卡。寧可少出也不要湊數。",
            "items": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "領域 key，只能用提示裡出現過的那幾個",
                    },
                    "title": {
                        "type": "string",
                        "description": "這件事叫什麼，一句話以內，不要照抄某一篇的標題",
                    },
                    "gist": {
                        "type": "string",
                        "description": "發生了什麼。兩到三句。有數字、公司名、人名就寫出來",
                    },
                    "why": {
                        "type": "string",
                        "description": "為什麼值得知道，一句話。想不出特別的理由就填空字串",
                    },
                    "importance": {
                        "type": "integer",
                        "description": "3=再忙也該知道，2=有空看，1=存著備查",
                    },
                    "sources": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "依據的文章編號，至少一個，只能用提示裡出現過的",
                    },
                },
                "required": ["category", "title", "gist", "why", "importance", "sources"],
            },
        }
    },
    "required": ["cards"],
}


def _prompt(batch: list[Pick], part: int, total: int) -> str:
    groups: dict[str, list[Pick]] = {}
    for p in batch:
        groups.setdefault(p.category, []).append(p)

    blocks = []
    for cat, items in groups.items():
        label = config.CATEGORY_LABELS.get(cat, cat)
        lines = [f"## {label}（category 要填 {cat}）"]
        for p in items:
            when = (p.published_at or "")[:16]
            lines.append(f"#{p.id} 〔{p.source_name}／{when}〕{p.title}")
            if p.body:
                lines.append(f"    {p.body}")
        blocks.append("\n".join(lines))

    head = (f"以下是 {len(batch)} 篇還沒整理過的文章"
            f"（第 {part}/{total} 批），依領域分組。每篇開頭的 #數字 是文章編號。")
    return head + "\n\n" + "\n\n".join(blocks) + "\n\n" + (
        "請整理成主題卡：\n"
        "- 一張卡＝一件事，不是一篇文章。同一件事被三家報導就合成一張卡，"
        "sources 填三個編號。\n"
        "- 不重要的、重複的、純粹描述漲跌或閒聊的，不要出卡。**寧可少出也不要湊數**——"
        "這一批全部都不值得出卡的話，回一個空陣列就好。\n"
        "- sources 只能填上面真的出現過的編號。想不出依據就不要出那張卡。\n"
        "- category 只能填上面標示的那幾個 key。\n"
        "- 同一批裡不要出兩張講同一件事的卡。"
    )


def validate(raw: object, allowed: dict[int, str]) -> tuple[list[dict], int]:
    """丟掉引用不到來源的卡片。回傳 (乾淨的卡片, 丟掉幾張)。

    這是整個流程裡唯一擋得住「AI 自己編一件事出來」的地方：卡片必須指到
    這一批裡真的存在的文章編號，指不到的直接丟。參考自基本面分析工具的
    digest.validate()，那邊用同一招擋掉引用不到來源的事件。
    """
    cards = (raw or {}).get("cards") if isinstance(raw, dict) else None
    clean: list[dict] = []
    dropped = 0
    for item in cards or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        refs = [i for i in (item.get("sources") or []) if isinstance(i, int) and i in allowed]
        title = (item.get("title") or "").strip()
        gist = (item.get("gist") or "").strip()
        if not refs or not title or not gist:
            dropped += 1
            continue
        category = item.get("category")
        if category not in config.CATEGORY_LABELS:
            # AI 把領域填錯了，就用第一篇來源文章自己的領域——那個一定是對的
            category = allowed[refs[0]]
        try:
            importance = max(1, min(3, int(item.get("importance") or 1)))
        except (TypeError, ValueError):
            importance = 1
        clean.append({
            "category": category,
            "title": title,
            "gist": gist,
            "why": (item.get("why") or "").strip(),
            "importance": importance,
            "sources": refs,
        })

    order = {c["key"]: i for i, c in enumerate(config.CATEGORIES)}
    clean.sort(key=lambda c: (order.get(c["category"], 99), -c["importance"]))
    return clean, dropped


# ---------------------------------------------------------------------------
# AI：第二段，跨領域總覽
# ---------------------------------------------------------------------------

def _overview_prompt(cards: list[dict]) -> str:
    lines = []
    for c in cards:
        label = config.CATEGORY_LABELS.get(c["category"], c["category"])
        lines.append(f"- 〔{label}〕{c['title']}：{c['gist']}")
    return (
        f"這是剛整理出來的 {len(cards)} 張主題卡。\n\n" + "\n".join(lines) + "\n\n"
        "請寫一段 300 字以內的總覽，讓他花三十秒就知道這一期發生了什麼：\n"
        "- 先用三到四句講完最該知道的事。\n"
        "- 如果不同領域之間有關聯（例如半導體的動作影響到某個 AI 產品、"
        "某個衝突影響到能源價格），指出來。沒有就寫「這一期沒看到明顯的跨領域關聯」，"
        "不要硬掰。\n"
        "不要分條列點，就是一段連續的文字。不要複述每一張卡。"
    )


# ---------------------------------------------------------------------------
# 落地
# ---------------------------------------------------------------------------

def mark_digested(ids: list[int], brief_id: int | None = None) -> int:
    """把這些文章蓋上「整理過」的章。

    **送進 AI 的每一篇都要蓋，不是只蓋有進卡片的那些。**
    AI 讀過但覺得不值得出卡的那些，如果不蓋章，下一輪會再被撈出來，
    再讀一次、再付一次錢，而且結論還是一樣不值得出卡。
    """
    if not ids:
        return 0
    with db.tx() as conn:
        conn.execute(
            f"UPDATE articles SET digested_at=?, digest_brief_id=? "
            f"WHERE id IN ({','.join('?' * len(ids))})",
            [db.now_iso(), brief_id, *ids],
        )
    return len(ids)


def skip_older_than(days: int, *, scope: str = "all", dry_run: bool = False) -> int:
    """把超過 N 天、還沒整理過的文章直接蓋章，不送 AI、不花錢。

    為什麼需要這個：來源開滿之後每天會進來兩三千篇，一輪整理只吃兩百篇。
    未整理的數量不是「待辦清單」，是「累積的池子」，它只會越來越大。
    選材的權重偏好新文章（這是對的——你要的是最近發生什麼），所以超過幾天的
    實際上永遠不會被選到，留在池子裡只會讓那個數字失去當訊號的意義。

    這個動作等於對那一段宣告破產。**文章本身一篇都不會刪**，檯面上照樣搜得到、
    全文照樣在，只是不會再被送去整理。

    dry_run=True 只回「會影響幾篇」，不寫入。按下去之前先看一眼比較安全——
    蓋章這件事沒有還原鈕。
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    where = ["digested_at IS NULL", "is_hidden = 0",
             "(published_at IS NULL OR published_at < ?)"]
    params: list = [cutoff]
    if scope != "all":
        where.append("category = ?")
        params.append(scope)
    clause = " AND ".join(where)

    if dry_run:
        return db.get_conn().execute(
            f"SELECT count(*) FROM articles WHERE {clause}", params).fetchone()[0]

    with db.tx() as conn:
        cur = conn.execute(
            f"UPDATE articles SET digested_at=? WHERE {clause}",
            [db.now_iso(), *params],
        )
        return cur.rowcount


def _persist(selection: Selection, sent: list[Pick], cards: list[dict],
             overview: str | None, model: str | None, cost: float) -> int:
    dates = [p.published_at for p in sent if p.published_at]
    now = db.now_iso()
    with db.tx() as conn:
        cur = conn.execute(
            """INSERT INTO briefs(scope, scope_label, covers_from, covers_to,
                   article_count, card_count, overview, model, cost_usd, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (selection.scope, selection.scope_label,
             min(dates) if dates else None, max(dates) if dates else None,
             len(sent), len(cards), overview, model, cost, now),
        )
        brief_id = cur.lastrowid
        for c in cards:
            cc = conn.execute(
                """INSERT INTO brief_cards(brief_id, category, title, gist, why,
                       importance, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (brief_id, c["category"], c["title"], c["gist"], c["why"],
                 c["importance"], now),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO card_articles(card_id, article_id) VALUES (?,?)",
                [(cc.lastrowid, aid) for aid in c["sources"]],
            )
    mark_digested([p.id for p in sent], brief_id)
    return brief_id


# ---------------------------------------------------------------------------
# 執行狀態（給 UI 輪詢用）
# ---------------------------------------------------------------------------

class BuildState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.phase = "idle"      # idle | cards | overview | done | error
        self.done = 0
        self.total = 0
        self.message = ""
        self.last_result: dict | None = None

    def snapshot(self) -> dict:
        with self.lock:
            return {"running": self.running, "phase": self.phase, "done": self.done,
                    "total": self.total, "message": self.message,
                    "last_result": self.last_result}

    def update(self, **kw) -> None:
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)


STATE = BuildState()


# ---------------------------------------------------------------------------
# 整理
# ---------------------------------------------------------------------------

def build(scope: str = "all", *, ids: list[int] | None = None,
          include_digested: bool = False) -> dict:
    """真的整理一輪。這是唯一會花錢的函式。

    任何一批失敗都不會讓整輪開天窗：那一批的卡片就是空的，但**那批文章仍然
    會蓋上整理過的章**——不然下次又會重讀一次同樣讀不出東西的東西。
    第二段（跨領域總覽）失敗也只是沒有總覽，卡片照樣留著。
    """
    selection = select(scope, ids=ids, include_digested=include_digested)
    if not selection.picks:
        STATE.update(running=False, phase="idle")
        return {"ok": False, "reason": "沒有還沒整理過的文章。先去檯面抓一輪新資料。"}

    groups = batches(selection)
    sent = [p for b in groups for p in b]
    forecast = estimate(selection)
    STATE.update(running=True, phase="cards", done=0, total=len(groups),
                 message=f"正在讀 {len(sent)} 篇（分 {len(groups)} 批）")

    cards: list[dict] = []
    cost = 0.0
    model: str | None = None
    dropped = 0
    errors: list[str] = []

    # 每批的花費上限。刻意從「這一批實際估多少」往上抓 1.6 倍當安全網，
    # 而不是把總預算平均分掉：整理一輪的錢幾乎全在卡片那幾批上，平均分下去
    # 會讓每一批都剛好卡在上限被中止（實測一批就要 $0.36，舊的算法只給 $0.125）。
    per_batch = forecast["est_cost_usd"] / max(1, len(groups))
    budget = min(config.BRIEF_MAX_BUDGET_USD,
                 max(0.75, per_batch * 1.6))

    for i, batch in enumerate(groups, 1):
        STATE.update(done=i - 1, message=f"第 {i}/{len(groups)} 批，{len(batch)} 篇")
        try:
            data, batch_cost, used = ai.call_json(
                _prompt(batch, i, len(groups)), system=SYSTEM,
                schema=CARD_SCHEMA, max_budget_usd=budget)
        except ai.AIUnavailable as e:
            errors.append(f"第 {i} 批失敗：{e}")
            continue
        batch_allowed = {p.id: p.category for p in batch}
        clean, n_dropped = validate(data, batch_allowed)
        cards.extend(clean)
        dropped += n_dropped
        cost += batch_cost
        model = used

    # 每一批都掛掉就不要留一期空的下來，也不要把文章蓋章——那是連線或登入的
    # 問題，不是「這些文章不值得整理」，蓋了章就再也撈不回來了。
    if errors and not cards and len(errors) == len(groups):
        STATE.update(running=False, phase="error", message=errors[0])
        return {"ok": False, "reason": errors[0]}

    overview = None
    if cards and selection.scope == "all":
        STATE.update(phase="overview", done=len(groups),
                     message="正在寫這一期的總覽")
        try:
            overview = ai.call_text(_overview_prompt(cards), system=SYSTEM,
                                max_budget_usd=0.15)
        except ai.AIUnavailable as e:
            errors.append(f"總覽沒寫成：{e}")

    brief_id = _persist(selection, sent, cards, overview, model, cost)
    record_actual(forecast["est_cost_usd"], cost)
    result = {
        "ok": True,
        "brief_id": brief_id,
        "cards": len(cards),
        "articles": len(sent),
        "dropped": dropped,
        "deferred": selection.held_back + (len(selection.picks) - len(sent)),
        "cost_usd": round(cost, 4),
        "est_cost_usd": forecast["est_cost_usd"],
        "model": model,
        "errors": errors,
        "scope_label": selection.scope_label,
    }
    STATE.update(running=False, phase="done", done=len(groups),
                 message=f"{len(cards)} 張卡，花了 ${cost:.4f}", last_result=result)
    return result


def run_in_background(scope: str = "all", *, ids: list[int] | None = None,
                      include_digested: bool = False) -> bool:
    """給 web UI 用。已經在整理就回 False，不排隊疊起來。"""
    if STATE.snapshot()["running"]:
        return False
    STATE.update(running=True, phase="cards", done=0, total=0, message="準備中")

    def worker() -> None:
        try:
            build(scope, ids=ids, include_digested=include_digested)
        except Exception as e:  # noqa: BLE001 - 背景執行緒，例外要留在狀態裡看得到
            traceback.print_exc()
            STATE.update(running=False, phase="error", message=str(e))

    threading.Thread(target=worker, name="newsdesk-brief", daemon=True).start()
    return True


# ---------------------------------------------------------------------------
# 讀出來（純查表，不花錢）
# ---------------------------------------------------------------------------

def recent(limit: int = 40) -> list[dict]:
    """期數清單，最新的在前。"""
    rows = db.get_conn().execute(
        """SELECT id, scope, scope_label, covers_from, covers_to, article_count,
                  card_count, model, cost_usd, created_at
           FROM briefs ORDER BY created_at DESC, id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def _cards_with_sources(where: str, params: list) -> list[dict]:
    conn = db.get_conn()
    rows = conn.execute(
        f"""SELECT c.id, c.brief_id, c.category, c.title, c.gist, c.why,
                   c.importance, c.is_kept, c.created_at, b.scope_label
            FROM brief_cards c JOIN briefs b ON b.id = c.brief_id
            WHERE {where}
            ORDER BY c.importance DESC, c.id""",
        params,
    ).fetchall()
    cards = [dict(r) for r in rows]
    if not cards:
        return []

    ids = [c["id"] for c in cards]
    src = conn.execute(
        f"""SELECT ca.card_id, a.id, a.title, a.url, a.published_at, a.is_read,
                   s.name AS source_name
            FROM card_articles ca
            JOIN articles a ON a.id = ca.article_id
            JOIN sources s ON s.key = a.source_key
            WHERE ca.card_id IN ({','.join('?' * len(ids))})
            ORDER BY (a.published_at IS NULL), a.published_at DESC""",
        ids,
    ).fetchall()
    by_card: dict[int, list[dict]] = {}
    for r in src:
        by_card.setdefault(r["card_id"], []).append(
            {k: r[k] for k in ("id", "title", "url", "published_at", "is_read", "source_name")}
        )
    for c in cards:
        c["sources"] = by_card.get(c["id"], [])

    order = {k["key"]: i for i, k in enumerate(config.CATEGORIES)}
    cards.sort(key=lambda c: (order.get(c["category"], 99), -c["importance"], -c["id"]))
    return cards


def get(brief_id: int) -> dict | None:
    """一期的完整內容：總覽 ＋ 卡片 ＋ 每張卡的來源文章。"""
    row = db.get_conn().execute("SELECT * FROM briefs WHERE id=?", (brief_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), "cards": _cards_with_sources("c.brief_id = ?", [brief_id])}


def cards(*, category: str | None = None, kept_only: bool = False,
          query: str | None = None, limit: int = 120) -> list[dict]:
    """跨期翻卡片。整理台的「依領域瀏覽」模式用這個。"""
    where = ["1=1"]
    params: list = []
    if category and category != "all":
        where.append("c.category = ?")
        params.append(category)
    if kept_only:
        where.append("c.is_kept = 1")
    if query:
        where.append("(c.title LIKE ? OR c.gist LIKE ? OR c.why LIKE ?)")
        params += [f"%{query}%"] * 3
    found = _cards_with_sources(" AND ".join(where), params)
    return found[:limit]


def set_card_kept(card_id: int, kept: bool) -> dict | None:
    with db.tx() as conn:
        conn.execute("UPDATE brief_cards SET is_kept=? WHERE id=?", (1 if kept else 0, card_id))
    row = db.get_conn().execute(
        "SELECT id, is_kept FROM brief_cards WHERE id=?", (card_id,)).fetchone()
    return dict(row) if row else None


def delete(brief_id: int) -> dict:
    """刪掉一期。

    卡片跟著刪（外鍵 CASCADE），但**文章的整理過標記不會清掉**——那些文章
    確實已經被讀過了，重新放回未整理清單只會讓你再付一次錢讀同樣的東西。
    真的想重讀，用 include_digested=True 明確指定。
    """
    with db.tx() as conn:
        conn.execute("UPDATE articles SET digest_brief_id=NULL WHERE digest_brief_id=?",
                     (brief_id,))
        cur = conn.execute("DELETE FROM briefs WHERE id=?", (brief_id,))
    return {"deleted": cur.rowcount > 0}
