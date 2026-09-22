"""呼叫 Claude 的傳輸層，加上兩個單篇層級的功能。

    call_text() / call_json()   怎麼呼叫 Claude。整理台（briefs.py）也走這裡。
    summarize_article()         單篇摘要，存回資料庫，之後不用重算。
    synthesize()                拿你保留過、寫過筆記的文章回答你提的問題。

「把一批文章整理成重點」這件事搬去 briefs.py 了。舊的 build_digest() 每次都
撈全部未讀重送一遍，同一篇只要你沒手動標已讀就會一輪一輪重複付錢；
整理台改成只吃沒整理過的，而且讀過就蓋章。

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
            json_schema: dict | None = None, timeout: int = 300,
            model: str | None = None):
    _guard()
    kwargs: dict = {
        "model": model or config.AI_MODEL,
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
              timeout: int = 300, model: str | None = None) -> tuple[object, float, str]:
    """要 Claude 照 schema 吐結構化資料。回傳 (資料, 花費美金, 實際用的模型)。

    整理台用這個而不是純文字，是為了「引用」這件事：卡片必須附上它依據的
    文章編號，程式才驗證得了。純文字回來還要自己解析，AI 也比較容易偷懶不附。

    model 不給就用 config.AI_MODEL；每日簡報會指定自己的模型（見 config.DAILY_MODEL）。
    """
    result = _invoke(prompt, system=system, max_budget_usd=max_budget_usd,
                     json_schema=schema, timeout=timeout, model=model)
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
    return data, cost, _model_used(result) or model or config.AI_MODEL


def _model_used(result) -> str | None:
    """實際用的是哪個模型。

    ClaudeResult 沒有 model 欄位，只有 model_usage（各模型的用量）。以前這裡讀不到就
    退回 config.AI_MODEL，結果指定了別的模型也照樣顯示預設值。Claude Code 偶爾會順手
    叫小模型做雜事，所以取花費（沒有就取輸出 token）最多的那個。
    """
    usage = getattr(result, "model_usage", None) or {}
    if not isinstance(usage, dict) or not usage:
        return None

    def weight(name: str) -> float:
        u = usage.get(name)
        if not isinstance(u, dict):
            return 0.0
        return float(u.get("costUSD") or u.get("outputTokens") or 0)

    return max(usage, key=weight)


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


READER_SYSTEM = (
    "你在幫一位台灣的獨立開發者整理他訂閱的資訊。他關心科技、學術突破、創業、"
    "人生與心理、戰爭局勢、AI、半導體、金融與遊戲產業，而且會跨領域找關聯。"
    "你的工作不是複述標題，是告訴他「這裡面真正重要的是什麼」。"
    "用繁體中文、台灣用語。不要客套開場白，直接進入內容。"
)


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
    body = call_text(prompt, system=READER_SYSTEM)
    return {"ok": True, "body": body, "source_count": len(rows), "model": config.AI_MODEL}
