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
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import config, db

# 每百萬 token 的美金單價 (輸入, 輸出)。
# 只拿來做「按下去之前的預估」，實際花費以 Claude 回報的為準（會存進 briefs.cost_usd）。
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

# 每批預估的輸出 token。卡片是結構化 JSON，長度相當穩定。
_OUT_TOKENS_PER_BATCH = 1800
_OUT_TOKENS_OVERVIEW = 900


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

def _weight(row: sqlite3.Row, now: datetime) -> float:
    """這篇這輪值不值得送。分數高的先送。

    前三項是「你本人標記過」的訊號，刻意給最重的權重：你按過保留、給過分、
    寫過筆記的東西，比任何演算法猜的都準。
    """
    w = 0.0
    if row["is_kept"]:
        w += 50
    w += 12 * (row["rating"] or 0)
    if row["note_count"]:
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
    """
    per_category = per_category or config.BRIEF_PER_CATEGORY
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

    rows = db.get_conn().execute(
        f"""SELECT a.id, a.category, a.title, a.published_at, a.feed_summary,
                   a.content_text, a.ai_summary, a.score, a.is_read, a.is_kept,
                   a.rating, a.extract_status, s.name AS source_name,
                   (SELECT count(*) FROM notes n WHERE n.article_id = a.id) AS note_count
            FROM articles a JOIN sources s ON s.key = a.source_key
            WHERE {' AND '.join(where)}""",
        params,
    ).fetchall()

    now = datetime.now(timezone.utc)
    scored = sorted(
        ((_weight(r, now), r) for r in rows), key=lambda t: t[0], reverse=True
    )

    picks: list[Pick] = []
    held_back = 0
    taken: dict[str, int] = {}
    for weight, r in scored:
        # 手選的時候不套上限——你都自己挑了，就整理你挑的那幾篇
        if not ids and taken.get(r["category"], 0) >= per_category:
            held_back += 1
            continue
        body, used_summary = _body_for(r, config.BRIEF_SNIPPET_CHARS)
        picks.append(Pick(
            id=r["id"], category=r["category"], title=r["title"],
            source_name=r["source_name"], published_at=r["published_at"],
            body=body, used_summary=used_summary, weight=weight,
        ))
        taken[r["category"]] = taken.get(r["category"], 0) + 1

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


def estimate(selection: Selection, *, model: str | None = None) -> dict:
    """這批送出去大概會花多少。不呼叫 AI。"""
    model = model or config.AI_MODEL
    groups = batches(selection)
    sent = [p for b in groups for p in b]
    # 超過批數上限而這輪沒送的，跟因為領域上限沒選上的，都算「留到下一輪」
    deferred = selection.held_back + (len(selection.picks) - len(sent))

    chars = sum(p.chars for p in sent)
    in_tokens = sum(est_tokens(p.title) + est_tokens(p.body) for p in sent)
    in_tokens += 400 * len(groups)          # 每批的系統提示與指示
    out_tokens = _OUT_TOKENS_PER_BATCH * len(groups)
    if selection.scope == "all" and len(groups) >= 1:
        # 第二段總覽只讀第一段生出來的卡片，不重讀全文，所以很便宜
        in_tokens += _OUT_TOKENS_PER_BATCH * len(groups)
        out_tokens += _OUT_TOKENS_OVERVIEW

    in_price, out_price = price_of(model)
    cost = in_tokens / 1e6 * in_price + out_tokens / 1e6 * out_price

    reused = sum(1 for p in sent if p.used_summary)
    return {
        "articles": len(sent),
        "deferred": deferred,
        "categories": len({p.category for p in sent}),
        "chars": chars,
        "batches": len(groups),
        "input_tokens": in_tokens,
        "output_tokens": out_tokens,
        "est_cost_usd": round(cost, 4),
        "model": model,
        # 有幾篇是直接用已經付過錢的 ai_summary，不必重送全文
        "reused_summaries": reused,
        "scope": selection.scope,
        "scope_label": selection.scope_label,
        "per_category": selection.per_category,
    }
