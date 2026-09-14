"""呼叫 Claude 做兩件事：

1. digest()    「我這幾天沒看，到底發生了什麼」——把未讀的東西整理成一段話。
2. summarize() 單篇文章的重點摘要，存回資料庫，之後不用重算。

呼叫方式是透過官方 Claude Code CLI（newsdesk/vendor/claude_subscription.py，
vendor 自 ClaudeLogin 專案），預設用「訂閱額度」而非另外申請、按量計費的
API key —— 見 config.AI_AUTH。本機沒裝 Claude Code、或明確設
NEWSDESK_AI_AUTH=off 時，這兩個功能會回一個明確的「用不了」訊息，
而不是靜靜壞掉。
"""

from __future__ import annotations

import json

from . import config, db
from .vendor import claude_subscription as cs


class AIUnavailable(RuntimeError):
    pass


def available() -> bool:
    if not config.AI_ENABLED:
        return False
    try:
        cs.find_claude_binary()
    except cs.ClaudeNotFoundError:
        return False
    return True


def _guard() -> None:
    """AI 用不了的時候丟一個講得清楚的錯，而不是靜靜壞掉。"""
    if available():
        return
    if config.AI_ENABLED:
        raise AIUnavailable(
            "找不到官方 Claude Code 執行檔。先安裝並登入："
            "irm https://claude.ai/install.ps1 | iex，再執行 `claude` 登入。"
        )
    raise AIUnavailable(
        "AI 功能已關閉（NEWSDESK_AI_AUTH=off）。要開啟就設成 subscription"
        "（用 Claude Code 訂閱）或 apikey（用 ANTHROPIC_API_KEY 按量計費），再重開程式。"
    )


def _invoke(prompt: str, *, system: str | None, max_budget_usd: float | None,
            json_schema: dict | None = None, timeout: int = 300):
    _guard()
    kwargs: dict = {
        "model": config.AI_MODEL,
        "auth": config.AI_AUTH,
        "max_budget_usd": max_budget_usd if max_budget_usd is not None else config.AI_MAX_BUDGET_USD,
        "timeout": timeout,
    }
    if system:
        kwargs["system"] = system
    if json_schema is not None:
        kwargs["json_schema"] = json_schema

    try:
        return cs.ask(prompt, **kwargs)
    except cs.ClaudeNotFoundError as e:
        raise AIUnavailable(f"找不到官方 Claude Code 執行檔：{e}") from e
    except cs.ClaudeAuthError as e:
        raise AIUnavailable(f"Claude 認證失敗，請重新登入 Claude Code，或檢查 ANTHROPIC_API_KEY：{e}") from e
    except cs.ClaudeError as e:
        raise AIUnavailable(f"呼叫 Claude 失敗：{e}") from e


def call_text(prompt: str, *, system: str | None = None,
          max_budget_usd: float | None = None) -> str:
    result = _invoke(prompt, system=system, max_budget_usd=max_budget_usd)
    if not result.text.strip():
        raise AIUnavailable("Claude 回了空的內容")
    return result.text.strip()


def call_json(prompt: str, *, system: str | None = None, schema: dict,
              max_budget_usd: float | None = None,
              timeout: int = 300) -> tuple[object, float, str]:
    """要 Claude 照 schema 吐結構化資料。回傳 (資料, 花費美金, 實際用的模型)。

    整理台用這個而不是純文字，是為了「引用」這件事：卡片必須附上它依據的
    文章編號，程式才驗證得了。純文字回來還要自己解析，AI 也比較容易偷懶不附。
    """
    result = _invoke(prompt, system=system, max_budget_usd=max_budget_usd,
                     json_schema=schema, timeout=timeout)
    try:
        data = result.data
    except ValueError as e:
        raise AIUnavailable(f"Claude 回的不是合法 JSON：{e}") from e
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise AIUnavailable(f"Claude 回的不是合法 JSON：{e}") from e
    cost = float(getattr(result, "cost_usd", 0.0) or 0.0)
    return data, cost, getattr(result, "model", config.AI_MODEL) or config.AI_MODEL


# ---------------------------------------------------------------------------
# 錯過了什麼
# ---------------------------------------------------------------------------

DIGEST_SYSTEM = (
    "你在幫一位台灣的獨立開發者兼投資人整理他訂閱的資訊。他關心科技、AI、"
    "半導體、金融、國際局勢、創業與遊戲產業，而且會跨領域找關聯。"
    "你的工作不是複述標題，是告訴他「這批東西裡真正重要的是什麼」。"
    "用繁體中文、台灣用語。不要客套開場白，直接進入內容。"
)


def build_digest(category: str | None = None, limit: int = 60,
                 save: bool = True) -> dict:
    """把未讀文章整理成一段簡報。"""
    conn = db.get_conn()
    where = ["a.is_read = 0", "a.is_hidden = 0"]
    params: list = []
    if category and category != "all":
        where.append("a.category = ?")
        params.append(category)

    rows = conn.execute(
        f"""SELECT a.id, a.title, a.category, a.published_at, a.feed_summary,
                   a.content_text, a.score, s.name AS source_name
            FROM articles a JOIN sources s ON s.key = a.source_key
            WHERE {' AND '.join(where)}
            ORDER BY (a.published_at IS NULL), a.published_at DESC
            LIMIT ?""",
        params + [limit],
    ).fetchall()

    if not rows:
        return {"ok": False, "reason": "沒有未讀的文章可以整理。"}

    lines = []
    for r in rows:
        blurb = (r["content_text"] or r["feed_summary"] or "")[:400]
        cat = config.CATEGORY_LABELS.get(r["category"], r["category"])
        score = f" [{r['score']}分]" if r["score"] else ""
        lines.append(
            f"- #{r['id']} 〔{cat}／{r['source_name']}{score}〕{r['title']}\n  {blurb}"
        )

    covers_from = min((r["published_at"] for r in rows if r["published_at"]), default=None)
    covers_to = max((r["published_at"] for r in rows if r["published_at"]), default=None)
    scope = config.CATEGORY_LABELS.get(category, "全部領域") if category and category != "all" else "全部領域"

    prompt = (
        f"以下是 {len(rows)} 篇他還沒讀的文章（範圍：{scope}）。\n\n"
        f"{chr(10).join(lines)}\n\n"
        "請寫一份簡報，結構如下，總長度控制在 600 字以內：\n\n"
        "**這批東西的重點**\n"
        "三到五句話講完這段期間最值得知道的事。有具體數字、公司名、"
        "法案名就寫出來，不要寫「多家公司」這種空話。\n\n"
        "**跨領域的訊號**\n"
        "如果不同分類的文章之間有關聯（例如半導體的動作影響到某個 AI 產品、"
        "某個政策影響到遊戲產業），指出來。沒有明顯關聯就寫「這批沒看到明顯的跨領域關聯」，"
        "不要硬掰。\n\n"
        "**建議優先讀**\n"
        "列出 3 到 5 篇最該花時間讀的，格式是「#編號 標題 — 一句話說為什麼」。"
        "編號要用上面給你的那個編號。"
    )

    body = call_text(prompt, system=DIGEST_SYSTEM)

    record = {
        "ok": True,
        "body": body,
        "article_count": len(rows),
        "category": category,
        "covers_from": covers_from,
        "covers_to": covers_to,
        "model": config.AI_MODEL,
        "created_at": db.now_iso(),
    }

    if save:
        with db.tx() as conn2:
            cur = conn2.execute(
                """INSERT INTO digests(category, covers_from, covers_to,
                       article_count, body, model, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (category, covers_from, covers_to, len(rows), body,
                 config.AI_MODEL, record["created_at"]),
            )
            record["id"] = cur.lastrowid

    return record


def latest_digest(category: str | None = None) -> dict | None:
    conn = db.get_conn()
    if category and category != "all":
        row = conn.execute(
            "SELECT * FROM digests WHERE category=? ORDER BY created_at DESC LIMIT 1",
            (category,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM digests WHERE category IS NULL ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# 單篇摘要
# ---------------------------------------------------------------------------

def summarize_article(article_id: int, force: bool = False) -> dict:
    conn = db.get_conn()
    row = conn.execute(
        """SELECT a.id, a.title, a.content_text, a.feed_summary, a.ai_summary,
                  a.category, s.name AS source_name
           FROM articles a JOIN sources s ON s.key=a.source_key WHERE a.id=?""",
        (article_id,),
    ).fetchone()
    if row is None:
        raise ValueError("找不到這篇文章")

    if row["ai_summary"] and not force:
        return {"ok": True, "summary": row["ai_summary"], "cached": True}

    text = row["content_text"] or row["feed_summary"]
    if not text or len(text) < 150:
        return {"ok": False, "reason": "這篇沒有封存到足夠的內文，摘要不了。"}

    prompt = (
        f"文章標題：{row['title']}\n"
        f"來源：{row['source_name']}\n\n"
        f"內文：\n{text[:14000]}\n\n"
        "用繁體中文寫 120 字以內的摘要。只講這篇實際說了什麼，"
        "包含關鍵數字與名字。不要寫「這篇文章討論了…」這種開場，直接講結論。"
    )
    summary = call_text(prompt, max_budget_usd=0.15)

    with db.tx() as conn2:
        conn2.execute(
            "UPDATE articles SET ai_summary=?, ai_summary_at=? WHERE id=?",
            (summary, db.now_iso(), article_id),
        )
    return {"ok": True, "summary": summary, "cached": False}


# ---------------------------------------------------------------------------
# 從筆記與保留文章做二次加工
# ---------------------------------------------------------------------------

def synthesize(question: str, *, limit: int = 40) -> dict:
    """拿你保留的文章 + 你寫的筆記，回答一個你自己提的問題。

    這就是你說的「二次三次加工」。你標記過、寫過想法的東西，
    在這裡會被當成比較重要的材料。
    """
    conn = db.get_conn()
    rows = conn.execute(
        """SELECT a.id, a.title, a.category, a.published_at, a.content_text,
                  a.feed_summary, s.name AS source_name,
                  (SELECT group_concat(n.body, ' ⏐ ') FROM notes n WHERE n.article_id=a.id) AS my_notes
           FROM articles a JOIN sources s ON s.key=a.source_key
           WHERE a.is_hidden=0 AND (a.is_kept=1 OR a.id IN (SELECT article_id FROM notes))
           ORDER BY a.is_kept DESC, (a.published_at IS NULL), a.published_at DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()

    if not rows:
        return {"ok": False, "reason": "還沒有保留任何文章或寫過筆記，沒有材料可以加工。"}

    blocks = []
    for r in rows:
        cat = config.CATEGORY_LABELS.get(r["category"], r["category"])
        body = (r["content_text"] or r["feed_summary"] or "")[:1500]
        note = f"\n  【我的筆記】{r['my_notes']}" if r["my_notes"] else ""
        blocks.append(
            f"- #{r['id']} 〔{cat}／{r['source_name']}／{r['published_at'] or '無日期'}〕"
            f"{r['title']}\n  {body}{note}"
        )

    prompt = (
        f"這是他保留下來、或寫過筆記的資料（共 {len(rows)} 筆）。"
        "有【我的筆記】的那幾筆代表他本人特別在意，請給予更高權重。\n\n"
        f"{chr(10).join(blocks)}\n\n"
        f"他的問題是：{question}\n\n"
        "用繁體中文回答。引用時標上 #編號。"
        "如果材料不足以回答，直接說哪裡不足、還缺什麼樣的資料，不要硬湊。"
    )
    body = call_text(prompt, system=DIGEST_SYSTEM)
    return {"ok": True, "body": body, "source_count": len(rows), "model": config.AI_MODEL}
