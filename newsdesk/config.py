"""集中管理路徑與環境變數，其他模組一律從這裡拿設定，不要自己讀 os.environ。"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent


def _load_dotenv(path: Path) -> None:
    """把專案根目錄的 .env 讀進 os.environ。

    為什麼要自己做：Windows 沒有 `set -a && . ./.env` 這種一行搞定的寫法，
    要嘛每開一個 PowerShell 就手動 $env:X=...，要嘛設成系統環境變數（改一次
    要重開所有終端機）。兩個都很煩，乾脆讓程式自己讀。

    刻意不裝 python-dotenv —— 格式就這麼簡單，少一個相依套件少一個會壞的東西。
    支援：KEY=value、# 註解、空行、值兩側的單／雙引號、行首的 export。
    不支援：變數展開（${FOO}）、跨行的值。

    已經存在的環境變數優先，不覆蓋。這樣你臨時想換一個值，
    直接在那個終端機 $env:NEWSDESK_PORT=5222 就會蓋過 .env。
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


# 一定要在下面所有 os.environ.get 之前跑，不然 .env 裡的設定會讀不到
_load_dotenv(PROJECT_ROOT / ".env")

# 資料放哪裡。預設專案底下的 data/，可以用環境變數搬到別的地方
# （例如放進 Dropbox / iCloud 目錄就有雲端備份）
DATA_DIR = Path(os.environ.get("NEWSDESK_DATA_DIR", PROJECT_ROOT / "data"))
DB_PATH = DATA_DIR / "newsdesk.db"

# 來源設定檔。使用者自己編輯的那份優先，沒有的話用內建預設那份。
SOURCES_USER = PROJECT_ROOT / "config" / "sources.yaml"
SOURCES_DEFAULT = PROJECT_ROOT / "config" / "sources.default.yaml"

# --- 伺服器 ---
HOST = os.environ.get("NEWSDESK_HOST", "127.0.0.1")
PORT = int(os.environ.get("NEWSDESK_PORT", "5111"))

# --- AI ---
# 透過官方 Claude Code CLI 呼叫 Claude（newsdesk/vendor/claude_subscription.py），
# 預設走「訂閱額度」而不是另外申請、按量計費的 API key：
#   subscription（預設）：用 Claude Code 的登入方式（訂閱 OAuth 或 setup-token）
#   apikey ：改用 ANTHROPIC_API_KEY 按量計費（仍需要本機裝好官方 Claude Code）
#   auto   ：完全照 Claude Code 既有設定，不覆寫任何憑證環境變數
#   off（或空字串）：整個關掉 AI 功能，不管本機有沒有裝 Claude Code
AI_AUTH = os.environ.get("NEWSDESK_AI_AUTH", "subscription").strip().lower()
AI_ENABLED = AI_AUTH not in ("", "off", "false", "0")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
AI_MODEL = os.environ.get("NEWSDESK_AI_MODEL", "claude-sonnet-4-6").strip()
AI_MAX_BUDGET_USD = float(os.environ.get("NEWSDESK_AI_MAX_BUDGET_USD", "0.50"))

# --- 抓取行為 ---
AUTO_FETCH_MINUTES = int(os.environ.get("NEWSDESK_AUTO_FETCH_MINUTES", "60"))
CRAWL_DELAY = float(os.environ.get("NEWSDESK_CRAWL_DELAY", "1.5"))
MAX_WORKERS = int(os.environ.get("NEWSDESK_MAX_WORKERS", "6"))
HTTP_TIMEOUT = int(os.environ.get("NEWSDESK_HTTP_TIMEOUT", "20"))

# 一次抓取最多對幾篇文章做全文擷取。設太大第一次跑會很久，也比較容易被擋。
MAX_EXTRACT_PER_RUN = int(os.environ.get("NEWSDESK_MAX_EXTRACT_PER_RUN", "120"))

# 幾天前的文章就不要再抓進來了（避免第一次跑把整個 feed 的歷史全吃進來）
MAX_ARTICLE_AGE_DAYS = int(os.environ.get("NEWSDESK_MAX_ARTICLE_AGE_DAYS", "14"))

# 這是本機個人工具，User-Agent 誠實寫出來是誰在抓，方便對方站方辨識。
USER_AGENT = os.environ.get(
    "NEWSDESK_USER_AGENT",
    "newsdesk/1.0 (personal reading archive; single user; contact: local)",
)

# --- 整理台 ---
# 「整理」會花錢，所以省錢的邏輯全部放在程式這一側，AI 只拿到篩過的東西。
# 每個領域一次最多送幾篇。挑的依據是權重（保留／評分／筆記／未讀／熱度／新鮮度），
# 不是單純照時間。設大一點涵蓋更完整，但每一輪都更貴。
BRIEF_PER_CATEGORY = int(os.environ.get("NEWSDESK_BRIEF_PER_CATEGORY", "25"))
# 每篇文章送多少字給 AI。整篇全文丟過去沒有必要——判斷「這件事是什麼、
# 重不重要」通常前幾段就夠了。已經有 ai_summary 的會直接用摘要，不吃這個上限。
BRIEF_SNIPPET_CHARS = int(os.environ.get("NEWSDESK_BRIEF_SNIPPET_CHARS", "600"))
# 一批最多幾個字元，以及最多分幾批。超過批數上限的那些這輪不送，留到下一輪。
BRIEF_BATCH_CHARS = int(os.environ.get("NEWSDESK_BRIEF_BATCH_CHARS", "40000"))
BRIEF_MAX_BATCHES = int(os.environ.get("NEWSDESK_BRIEF_MAX_BATCHES", "4"))
# 一輪整理的花費硬上限（美金）。超過就中止，剩下的留到下一輪。
# 刻意跟 AI_MAX_BUDGET_USD 分開：單篇摘要花幾分錢，整理一輪是幾毛到一塊多，
# 拿同一個數字管兩件事，不是摘要浪費就是整理跑到一半被砍掉。
BRIEF_MAX_BUDGET_USD = float(os.environ.get("NEWSDESK_BRIEF_MAX_BUDGET_USD", "3.00"))

# --- 每日簡報 ---
# 每天早上推到 Telegram 的那一則（newsdesk/daily.py）。模型刻意跟上面的
# AI_MODEL 分開：這件事每天都會跑，整理資料用 Sonnet 就夠，越省越好。
DAILY_MODEL = os.environ.get("NEWSDESK_DAILY_MODEL", "claude-sonnet-5").strip()
# 產生一則簡報的花費上限（美金）。走訂閱額度時是「等值」金額，一樣會擋。
# 會分給兩段呼叫（挑選、寫稿）各一半。
DAILY_MAX_BUDGET_USD = float(os.environ.get("NEWSDESK_DAILY_MAX_BUDGET_USD", "1.00"))
# 大事、快訊、論文往回看幾小時；成長類是長青內容，往回看幾天。
DAILY_WINDOW_HOURS = int(os.environ.get("NEWSDESK_DAILY_WINDOW_HOURS", "26"))
DAILY_GROWTH_DAYS = int(os.environ.get("NEWSDESK_DAILY_GROWTH_DAYS", "7"))
# 興趣檔是個人的東西，放在 data/（不進版控）。沒有這個檔就用 daily.py 裡的通用版。
PROFILE_PATH = DATA_DIR / "profile.md"
# 每天的簡報也存一份在這裡，方便回頭翻
DAILY_ARCHIVE_DIR = DATA_DIR / "daily"

# --- Telegram ---
# 用現有的 bot 就可以。.env 裡的這兩個優先。
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
# 上面沒填的話，改讀 MyFirstTelegramClawBot 的 config.json（bot_token／machine_owner_id），
# 跟 CloudServicesPlatform 同一個做法：token 只存一份；情報桌只送不收，不會跟 ClawBot
# 搶訊息。預設找放在本專案旁邊的那個資料夾；設成空字串就不讀。
TELEGRAM_CLAWBOT_CONFIG = os.environ.get(
    "NEWSDESK_TELEGRAM_CLAWBOT_CONFIG",
    str(PROJECT_ROOT.parent / "MyFirstTelegramClawBot" / "config.json"),
).strip()

# --- 選用整合 ---
DISCORD_BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "").strip()

# 分類的顯示名稱與排序。要加分類就改這裡，順序就是分頁順序。
#
# 前五個是刻意排在前面的：這幾類是「就算沒時間也想知道」的東西，
# 分頁順序＝注意力順序，整理台的卡片也照這個順序分組。
# key 一旦用過就不要改（改了等於換一個新分類，舊文章會對不上）；
# 顯示名稱隨時可以改，例如 science 原本叫「物理與數學」，
# 現在擴大成整個學術圈的重大突破，就只改 label、不動 key。
CATEGORIES = [
    {"key": "tech", "label": "科技新知"},
    {"key": "science", "label": "學術突破"},
    {"key": "startup", "label": "創業思維"},
    {"key": "mind", "label": "心智與人生"},
    {"key": "war", "label": "戰爭快訊"},
    {"key": "ai", "label": "AI 發展"},
    {"key": "chips", "label": "半導體"},
    {"key": "finance", "label": "金融財經"},
    {"key": "world", "label": "國際快訊"},
    {"key": "gaming", "label": "遊戲產業"},
    {"key": "style", "label": "穿搭與美妝"},
]
CATEGORY_LABELS = {c["key"]: c["label"] for c in CATEGORIES}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
