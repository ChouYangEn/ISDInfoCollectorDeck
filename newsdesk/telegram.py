"""把訊息送到 Telegram。只用 Bot API 的幾個端點，不另外裝套件。

    configured()    token 與 chat id 都有設
    send(text)      送一則 HTML 格式的訊息；太長會在段落之間拆成好幾則
    me()            這個 bot 是誰（檢查 token 用）
    recent_chats()  最近傳訊息給 bot 的聊天室（找 chat id 用）
"""

from __future__ import annotations

import requests

from . import config

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4096          # Telegram 單則訊息的字元上限


class TelegramError(RuntimeError):
    pass


def configured() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)


def _call(method: str, **payload) -> object:
    if not config.TELEGRAM_BOT_TOKEN:
        raise TelegramError("還沒設定 TELEGRAM_BOT_TOKEN（寫在 .env）")
    url = API.format(token=config.TELEGRAM_BOT_TOKEN, method=method)
    try:
        resp = requests.post(url, json=payload, timeout=config.HTTP_TIMEOUT)
    except requests.RequestException as e:
        # 例外訊息裡常常帶著完整網址，而網址裡就是 token，不能原樣印出來
        raise TelegramError(f"連不上 Telegram：{type(e).__name__}") from None
    try:
        data = resp.json()
    except ValueError:
        raise TelegramError(f"Telegram 回了看不懂的東西（HTTP {resp.status_code}）") from None
    if not data.get("ok"):
        raise TelegramError(f"Telegram 拒絕了：{data.get('description', resp.status_code)}")
    return data.get("result")


def split(text: str, limit: int = LIMIT) -> list[str]:
    """在段落（空行）之間切開，每一則都不超過上限。

    切在空行上是為了不把 HTML 標籤從中間切斷：簡報裡每個標籤都在同一段裡開、
    同一段裡關。單一段落本身就超過上限的（實務上不會發生）才硬切。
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


def send(text: str, *, chat_id: str | None = None) -> int:
    """送一則 HTML 訊息，回傳實際送出幾則（太長會拆開）。"""
    target = chat_id or config.TELEGRAM_CHAT_ID
    if not target:
        raise TelegramError("還沒設定 TELEGRAM_CHAT_ID（寫在 .env）")
    parts = split(text)
    for part in parts:
        _call("sendMessage", chat_id=target, text=part, parse_mode="HTML",
              link_preview_options={"is_disabled": True})
    return len(parts)


def me() -> dict:
    return _call("getMe")


def recent_chats() -> list[dict]:
    """最近傳訊息給 bot 的聊天室。

    不帶 offset 呼叫 getUpdates，所以不會把更新標成「已處理」。但如果這個 bot 同時
    被別的程式用 long polling 收訊息，兩邊會互相打斷（Telegram 回 409）——那就別用
    這個，直接去那個程式裡找 chat id。
    """
    updates = _call("getUpdates", limit=100, timeout=0) or []
    chats: dict = {}
    for u in updates:
        msg = u.get("message") or u.get("edited_message") or u.get("channel_post") or {}
        chat = msg.get("chat")
        if not chat:
            continue
        person = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
        chats[chat["id"]] = {
            "id": chat["id"],
            "type": chat.get("type"),
            "name": chat.get("title") or person or chat.get("username") or "",
        }
    return list(chats.values())
