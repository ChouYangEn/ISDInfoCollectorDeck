"""把訊息送到 Telegram。只用 Bot API 的幾個端點，不另外裝套件。

    configured()    token 與 chat id 都拿得到
    credentials()   (token, chat id)：.env 優先，沒填就讀 ClawBot 的 config.json
    send(text)      送一則 HTML 格式的訊息；太長會在段落之間拆成好幾則
    me()            這個 bot 是誰（檢查 token 用）
    recent_chats()  最近傳訊息給 bot 的聊天室（找 chat id 用）

情報桌只送、不收：共用 ClawBot 的時候，收訊息（getUpdates）是 ClawBot 的事，
兩邊同時收會互相打斷。
"""

from __future__ import annotations

import json
from pathlib import Path

import requests

from . import config

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4096          # Telegram 單則訊息的字元上限


class TelegramError(RuntimeError):
    pass


def credentials() -> tuple[str, str]:
    """(token, chat id)。.env 優先；沒填的那個改讀 ClawBot 的 config.json。"""
    token, chat = config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID
    if (not token or not chat) and config.TELEGRAM_CLAWBOT_CONFIG:
        try:
            data = json.loads(Path(config.TELEGRAM_CLAWBOT_CONFIG).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            token = token or str(data.get("bot_token") or "").strip()
            chat = chat or str(data.get("machine_owner_id") or "").strip()
    return token, chat


def credentials_source() -> str:
    """設定是從哪裡來的，給 telegram-check 顯示用。"""
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        return ".env"
    return f"ClawBot 設定檔 {config.TELEGRAM_CLAWBOT_CONFIG}" if configured() else "（沒有）"


def configured() -> bool:
    return all(credentials())


def _call(method: str, **payload) -> object:
    token = credentials()[0]
    if not token:
        raise TelegramError("還沒設定 Telegram：在 .env 填 TELEGRAM_BOT_TOKEN，"
                            "或讓 MyFirstTelegramClawBot 的 config.json 放在本專案旁邊")
    url = API.format(token=token, method=method)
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
    target = chat_id or credentials()[1]
    if not target:
        raise TelegramError("還沒設定 TELEGRAM_CHAT_ID（寫在 .env，或由 ClawBot 設定檔提供）")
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
    被別的程式用 long polling 收訊息（例如共用 ClawBot），兩邊會互相打斷（Telegram
    回 409）——那就別用這個；共用 ClawBot 時 chat id 本來就會從它的設定檔讀到。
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
