# 情報桌 · newsdesk

一個跑在你自己電腦上的個人情報系統。每天打開瀏覽器，八個領域的新資訊已經
抓好、正文封存好、分類排好，等你讀。

跟 RSS 閱讀器最大的差別：**它會把整篇文章的正文抓下來存進你的硬碟。**
連結會失效、文章會下架、網站會收掉，但只要抓過一次，那份文字就永遠是你的。

---

## 60 秒上手

### Windows

```powershell
.\scripts\setup.ps1        # 建 .venv、裝套件、初始化資料庫。只要跑這一次。
.\start.cmd                # 開起來（也可以直接在檔案總管裡雙擊）
```

如果 PowerShell 說「因為這個系統上已停用指令碼執行」，用這行繞過（只影響這次）：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

### macOS / Linux

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

### 兩邊都一樣

```bash
python -m newsdesk.cli demo      # 塞示範資料，先看介面長什麼樣（不連網）
python -m newsdesk.cli demo --clear
python -m newsdesk.cli doctor    # 確認哪些來源還活著（重要，見下面）
python run.py                    # 然後按左下角「抓取新資料」
```

第一次抓會花 5–15 分鐘，因為它要一篇一篇去原站把正文抓回來，而且對每個網域
都刻意放慢。之後每次只抓新的，快很多。

---

## 先回答你問的：我要跟你拿哪些檔案？

> 「原則上我只要跟你拿 .git、.gitignore 等 git 文件 和 requirements.txt 就好？」

**不是。你要的是整個資料夾。** 這是常見的誤解，講清楚：

| 東西 | 是什麼 | 你需要嗎 |
|---|---|---|
| `.git/` | 版本歷史的資料庫。裡面存的是「每一次 commit 的快照」 | 要 |
| 工作目錄的檔案 | `newsdesk/`、`config/`、`run.py`… 也就是實際會被執行的程式碼 | 要 |
| `.gitignore` | 告訴 git 哪些檔案不要進版控 | 要（它本身也在版控裡） |
| `requirements.txt` | 相依套件清單 | 要 |

`.git/` 確實包含了所有歷史版本，理論上 `git clone ./專案 新位置` 可以從它還原出
工作目錄。但你直接拿整包最省事，解壓縮就能跑。

驗證一下拿到的東西是完整的：

```bash
cd newsdesk
git log --oneline        # 看得到完整的 commit 歷史
git status               # 應該是乾淨的（nothing to commit）
```

---

## 你會看到什麼

```
┌──────────────┬────────────────────────────────────┬─────────────────┐
│ 檢索          │ 科技 AI 金融 半導體 國際 創業 物理 遊戲│ 檢視器           │
│              │ ───────────────────────────────    │                 │
│ 搜尋全文      │ 你上次來是 3 天前，檯面上還有 84 篇   │ 來源  鉅亨網      │
│              │                                    │ 發布  今天 09:14 │
│ 未讀    84   │  ▌台積電 2 奈米製程進度          ✓  │ 封存  全文 2,140 │
│ 全部   612   │   SemiAnalysis · 2 小時前 · 已封存   │ 點開  2 次       │
│ 保留    17   │   摘要文字兩行……                    │ 讀完  還沒       │
│ 讀過   528   │                                    │                 │
│              │  ▌記憶體合約價連續三季上調        ✓  │ [標記為讀過]     │
│ 來源          │   Tom's Hardware · 5 小時前         │ [保留]          │
│ · 科技新報 12 │                                    │ [開啟原文]       │
│ · 鉅亨網    8 │   外資連續買超（淡掉了，已讀）    ✓  │ [AI 摘要這篇]    │
│ · ⚠ 財訊     │                                    │                 │
│              │                                    │ 標籤 半導體 ×    │
│ [抓取新資料]  │                                    │ 筆記 ...        │
└──────────────┴────────────────────────────────────┴─────────────────┘
```

**讀過的文章不會消失，會「歸檔」** —— 整列褪色退到背景，還找得到但不再佔用
你的注意力。未讀的左緣有一道朱紅記號，保留的右緣夾一片綠色索引標籤。

### 點開 ≠ 已讀

你特別提到這件事，所以它是系統裡最硬的一條規則：

- 點開一篇文章 → 只會把 `open_count` 加一，記下時間。**閱讀狀態完全不動。**
- 只有你按下「標記為讀過」或清單上那個打勾鈕 → 才會變成已讀。
- 重新抓取時，如果同一篇文章又出現在 feed 裡，**不會覆蓋你的已讀狀態、
  筆記、標籤、評分**。抓取只更新分數和留言數。

這條規則有測試守著（`tests/test_smoke.py` 的「點開兩次不會自動標成已讀」）。

---

## 資料放哪裡

全部在 `data/newsdesk.db` 一個 SQLite 檔案裡。文章全文、你的筆記、標籤、
評分、閱讀紀錄都在裡面。

- **備份** = 複製這個檔案。或者把 `NEWSDESK_DATA_DIR` 指到 Dropbox / iCloud
  目錄，就自動有雲端備份。
- **搬家** = 複製這個檔案到新電腦的 `data/`。
- **這個檔案不會進 git**（`.gitignore` 擋掉了）。你的閱讀紀錄是隱私，
  程式碼才需要版控。

```bash
python -m newsdesk.cli stats     # 看存了多少、佔多少空間
python -m newsdesk.cli export    # 全部倒成 JSON
```

粗估：一篇文章連全文大約 5–15 KB。一天 200 篇、存兩年 ≈ 1–2 GB。

---

## 來源設定

**重要：RSS 網址會改、會停。** `config/sources.default.yaml` 裡有 56 個來源
（8 個分類，其中 9 個是沒有 feed 的書籤）。這份清單已經逐條實測過一次，
但網址隨時可能再變。所以第一件事是：

```bash
python -m newsdesk.cli doctor
```

它會一個一個連連看，印出哪些正常、哪些死了、死在哪裡。壞掉的處理方式：

1. 去那個網站首頁找找新的 RSS 網址（通常在頁尾，或試 `/feed`、`/rss`、`/rss.xml`）
2. 填回設定檔
3. 真的找不到 → 改成 `kind: manual` 當書籤留著（左欄會列在最下面，點了直接開原站）

> **`ok — 0 筆` 不等於壞掉。** arXiv 週末不出刊、低產量的部落格好幾週沒新文章，
> 都會回一份合法但空的 feed。真正要修的是標紅的那些。

### 最快的加法：貼網址給 Claude Code

```
https://www.economist.com/  @docs/fast_prompt/add_source.md
```

[`docs/fast_prompt/add_source.md`](docs/fast_prompt/add_source.md) 是一份完整的
作業程序：找 feed 網址 → 實際連線驗證 → 判斷新鮮度 → 決定分類與 full_text →
寫進設定檔 → 實跑一輪確認。一次貼好幾個網址也可以。

要自己改設定，先複製一份（程式優先讀 `sources.yaml`，沒有才讀 `.default.yaml`）：

```bash
cp config/sources.default.yaml config/sources.yaml
```

加一筆就是這樣：

```yaml
  - key: my_new_source          # 小寫英數底線，全域唯一
    name: 某某雜誌
    category: finance           # tech/ai/finance/chips/world/startup/science/gaming
    kind: rss                   # rss | reddit | hackernews | manual
    url: https://example.com/feed
    home_url: https://example.com/
    lang: zh-TW
    full_text: true             # false = 只留摘要不抓正文
```

之後你要傳更多 magazine 連結給我，就是往這個檔案加。

**從設定檔刪掉來源不會刪掉文章。** 它只會被標成停用，你已經抓下來的東西
一篇都不會少。這是刻意的：抓回來的內容是你的資產。

### 目前的分類

科技 · AI 發展 · 金融財經 · 半導體 · 國際快訊 · 創業思維 · 物理與數學 · 遊戲產業

要增減分類改 `newsdesk/config.py` 的 `CATEGORIES`，順序就是分頁順序。

---

## Discord / Threads / IG —— 這幾個做不到，說清楚為什麼

你提到想接 Discord、Threads、IG。我沒有做，不是偷懶，是這三個平台的限制不同：

| 平台 | 狀況 |
|---|---|
| **Discord** | 技術上做得到，但需要你在那個伺服器有「管理伺服器」權限才能加 bot。你只是一般成員的伺服器抓不了。用帳號 token 去抓（self-bot）違反服務條款而且會被停權，我不會寫這個。 |
| **Threads** | Meta 的 Threads API 只能讀**你自己**的貼文，不能讀別人的動態。想看別人的內容只能自己開 app。 |
| **Instagram** | 同上，Graph API 只開放商業帳號讀自己的資料。 |

Reddit 反而是最友善的，公開 JSON 端點免金鑰，已經接好了（r/gamedev、
r/IndieDev、r/MachineLearning、r/LocalLLaMA、r/startups、r/Entrepreneur）。

CrazyGames、Poki、DIGITIMES 這類沒有公開 API 或有付費牆的，我用
`kind: manual` 留成書籤 —— 誠實顯示「這個要你自己點開看」，而不是假裝有資料。

---

## 全文抓不到的時候

不是每篇都抓得到，介面上會誠實標示：

| 狀態 | 意思 | 你看到什麼 |
|---|---|---|
| `ok` | 正文抓到了 | 「已封存全文 2,140 字」 |
| `blocked` | robots.txt 不允許，或付費牆 / 擋爬蟲 | 「對方擋住了」+ 原文連結 |
| `failed` | 連不上、逾時、萃取不出東西 | 「沒抓到全文」+ 原文連結 |
| `skipped` | 設定成不抓，或本來就不適合（arXiv PDF、YouTube） | 「只留摘要」 |

抓不到原站正文時，會退而存下 feed 自帶的摘要，總比什麼都沒有好。

**這支程式怎麼當一個有禮貌的抓取者：**

- 抓全文前先讀對方的 `robots.txt`，不允許就跳過，不硬幹
- 同一個網域兩次請求至少間隔 1.5 秒（`NEWSDESK_CRAWL_DELAY`）
- User-Agent 誠實寫明是個人閱讀工具，不偽裝成瀏覽器
- RSS 用 ETag / If-Modified-Since 條件式請求，沒更新就完全不下載
- 被擋就記錄下來，不會重試到把人家打爆

這是給一個人看的工具。這些限制讓它可以長期跑而不變成別人眼中的問題。

---

## AI 功能（選用）

不裝也一樣可以用整個系統，只是少三個功能。開啟方式跟按量計費的 API key 無關 ——
**走的是本機官方 Claude Code CLI**（透過 vendor 進來的
[`newsdesk/vendor/claude_subscription.py`](newsdesk/vendor/claude_subscription.py)），
預設用你**已經在付的 Claude 訂閱額度**，不用另外申請 API key：

```bash
# 1. 裝官方 Claude Code（還沒裝的話）
irm https://claude.ai/install.ps1 | iex
# 2. 登入（會開瀏覽器）
claude
# 3. 啟動情報桌，AI 功能自動偵測到就會開
python run.py
```

啟動時終端機會印出「AI 摘要：開啟／關閉」告訴你目前狀態。

| 功能 | 在哪裡 | 做什麼 |
|---|---|---|
| **整理成簡報** | 檯面右上角 | 讀你所有未讀的東西，寫成「重點 / 跨領域訊號 / 建議優先讀」三段。訊號那段會找不同分類之間的關聯 —— 這就是你說的跨界。 |
| **AI 摘要這篇** | 檢視器 | 單篇 120 字摘要，存進資料庫，之後不用重算 |
| **二次加工** | `POST /api/synthesize` | 拿你**保留過、寫過筆記**的文章，回答你提的問題。有筆記的權重更高。 |

簡報裡的 `#編號` 可以直接點，跳到那篇文章。

換模型：`export NEWSDESK_AI_MODEL=claude-haiku-4-5-20251001`（便宜快）。

**登入方式**（`NEWSDESK_AI_AUTH`）：`subscription`（預設，用訂閱額度）／
`apikey`（改用 `ANTHROPIC_API_KEY` 按量計費，仍需裝官方 Claude Code）／
`auto`（完全照 Claude Code 既有設定）／`off`（整個關掉）。
每次呼叫的花費上限見 `NEWSDESK_AI_MAX_BUDGET_USD`（預設 $0.50）。

---

## 每天自動抓

程式開著的時候每 60 分鐘自動抓一次（改 `NEWSDESK_AUTO_FETCH_MINUTES`，設 0 關掉）。

但你說「不一定每天看」，所以更可靠的做法是讓它在背景固定跑，不用開瀏覽器：

**Windows（工作排程器）**

```powershell
.\scripts\schedule.ps1                    # 每天 07:00 與 19:00 各抓一次
.\scripts\schedule.ps1 -At 08:30,21:00    # 自己指定時間，逗號分隔
.\scripts\schedule.ps1 -Action status     # 看排程現在長怎樣、上次跑得如何
.\scripts\schedule.ps1 -Action remove     # 取消
```

不需要系統管理員權限。已經開了 `StartWhenAvailable`，所以**電腦關機或休眠
而錯過的時段，開機後會自動補跑** —— 筆電特別需要這個。抓取記錄在
`data\fetch.log`。

想手動抓一輪：

```powershell
.\scripts\fetch.ps1                       # 印在畫面上，同時寫 log
.\scripts\fetch.ps1 -Source technews,cnyes # 只抓指定來源（逗號分隔）
```

**macOS / Linux（cron）**

```bash
crontab -e
# 每天早上 7:00 和晚上 7:00 各抓一次
0 7,19 * * * cd /你的路徑/newsdesk && .venv/bin/python -m newsdesk.cli fetch >> data/fetch.log 2>&1
```

這樣不管你幾天沒看，東西都在，回來的時候「你上次來是 N 天前」那句話會告訴你
累積了多少。

---

## 環境變數

複製 `.env.example` 成 `.env` 填寫，**程式啟動時會自己讀**，不用 export，
也不用設系統環境變數。

```powershell
Copy-Item .env.example .env      # PowerShell
```
```bash
cp .env.example .env             # bash
```

已存在的環境變數優先，所以臨時想換一個值可以直接覆蓋：

```powershell
$env:NEWSDESK_PORT = "5222"; python run.py      # PowerShell
```
```bash
NEWSDESK_PORT=5222 python run.py                # bash
```

| 變數 | 預設 | 說明 |
|---|---|---|
| `NEWSDESK_AI_AUTH` | `subscription` | `subscription`／`apikey`／`auto`／`off`，見上方「AI 功能」 |
| `ANTHROPIC_API_KEY` | 無 | 只有 `NEWSDESK_AI_AUTH=apikey` 才需要 |
| `NEWSDESK_AI_MODEL` | `claude-sonnet-4-6` | |
| `NEWSDESK_AI_MAX_BUDGET_USD` | `0.50` | 單次呼叫花費上限（美金） |
| `NEWSDESK_PORT` | `5111` | |
| `NEWSDESK_DATA_DIR` | `./data` | 指到雲端同步目錄就有自動備份 |
| `NEWSDESK_AUTO_FETCH_MINUTES` | `60` | 0 = 關掉自動抓取 |
| `NEWSDESK_CRAWL_DELAY` | `1.5` | 同網域請求間隔（秒）。調小會比較容易被擋 |
| `NEWSDESK_MAX_WORKERS` | `6` | 同時幾條連線 |
| `NEWSDESK_MAX_EXTRACT_PER_RUN` | `120` | 一輪最多抓幾篇全文 |
| `NEWSDESK_MAX_ARTICLE_AGE_DAYS` | `14` | 比這更舊的不收，避免第一次跑吃進整個歷史 |

---

## 命令列

```bash
python -m newsdesk.cli doctor            # 測每個來源還活著沒 ← 改完設定先跑這個
python -m newsdesk.cli fetch             # 抓一輪（cron 用）
python -m newsdesk.cli fetch --source technews --source cnyes   # 只抓指定來源
python -m newsdesk.cli fetch --no-extract # 只抓標題不抓全文（快）
python -m newsdesk.cli stats             # 存了多少
python -m newsdesk.cli digest            # 在終端機印出 AI 簡報
python -m newsdesk.cli export            # 全部倒成 JSON
python -m newsdesk.cli demo              # 塞示範資料看介面
python -m newsdesk.cli reindex           # 重建全文搜尋索引
```

## 鍵盤

| 鍵 | 動作 |
|---|---|
| `/` | 跳到搜尋框 |
| `Esc` | 從閱讀視圖回清單 |
| `Cmd/Ctrl + Enter` | 在筆記框裡存筆記 |

---

## 專案結構

```
newsdesk/
├── start.cmd                 Windows 雙擊啟動器
├── run.py                    啟動入口
├── requirements.txt
├── .gitattributes            釘住換行：.ps1/.cmd 用 CRLF、.sh 用 LF
├── config/
│   ├── sources.default.yaml  出廠來源清單（56 個，8 分類）
│   └── sources.yaml          你自己的版本（複製上面那份來改）
├── docs/
│   ├── fast_prompt/
│   │   └── add_source.md     貼網址 + @ 這份，就能接入新來源
│   └── reading_method.md     怎麼用這套東西讀，而不只是囤積
├── scripts/                  Windows 用（PowerShell）
│   ├── setup.ps1             建 .venv、裝套件、初始化
│   ├── start.ps1             啟動
│   ├── fetch.ps1             抓一輪並寫 log（排程器叫這支）
│   ├── schedule.ps1          註冊／查詢／取消工作排程器的定時工作
│   └── _common.ps1           共用：找 Python、讀 .env、參數處理
├── newsdesk/
│   ├── config.py             所有路徑與環境變數集中在這（含 .env 讀取）
│   ├── console.py            終端機相容層（UTF-8 輸出、Windows ANSI）
│   ├── db.py                 SQLite schema + FTS5 全文索引
│   ├── sources.py            YAML 載入、驗證、同步進 DB
│   ├── http.py               限速、robots.txt、誠實 User-Agent
│   ├── fetchers/
│   │   ├── base.py           共用結構、時間正規化
│   │   ├── rss.py            RSS/Atom（含條件式請求）
│   │   ├── reddit.py         公開 Atom feed（JSON 端點已被 Reddit 鎖掉）
│   │   └── hackernews.py     Algolia 官方搜尋 API
│   ├── extract.py            trafilatura 正文萃取與封存
│   ├── store.py              文章／筆記／標籤讀寫
│   ├── pipeline.py           兩階段抓取流程
│   ├── scheduler.py          背景自動抓取
│   ├── ai.py                 Claude 簡報／摘要／二次加工
│   ├── vendor/
│   │   └── claude_subscription.py  vendor 自 ClaudeLogin，經官方 Claude Code CLI 呼叫 Claude
│   ├── web.py                Flask + JSON API
│   ├── cli.py                命令列
│   ├── demo.py               示範資料
│   ├── templates/index.html
│   └── static/{app.css,app.js}
├── tests/
│   ├── test_smoke.py         61 項後端測試（不連網）
│   └── render_test.mjs       36 項前端渲染測試（jsdom）
└── data/                     ← 你的資料，不進版控
```

---

## 測試

```bash
python -m tests.test_smoke     # 61 項，不連網，用假 feed 走完整條路徑

# 前端（要另開終端機跑 python run.py）
npm install jsdom && node tests/render_test.mjs   # 36 項
```

Windows 上用 venv 的 Python：

```powershell
.venv\Scripts\python.exe -m tests.test_smoke
```

> 這兩支測試都會印 ✓／✗。繁體中文版 Windows 的主控台是 cp950，印不出這些
> 字元 —— `newsdesk/console.py` 會先把輸出轉成 UTF-8，不然程式會直接
> 丟 UnicodeEncodeError 中斷。

---

## 為什麼是這些技術選擇

| 決定 | 理由 |
|---|---|
| SQLite 而不是 Postgres | 一個檔案 = 一份完整備份。個人工具不需要跑一個資料庫伺服器。 |
| 沒有前端框架 | 沒有 build step。要改介面就直接改 `app.js`，存檔重整就好。 |
| 沒有 APScheduler / Celery | 一條 daemon thread 就夠了。少一個相依套件就少一個會壞的東西。 |
| FTS5 用「一般」表而非 contentless | contentless 表不支援 DELETE，舊版 SQLite 會直接報錯。多佔一點空間換可靠。 |
| 全文存進 DB 而不是散檔案 | 備份、搜尋、匯出都只需要處理一個檔案。 |
| 抓取分兩階段 | 掃 feed 快、抓全文慢。中斷了下次從 `pending` 接著做，不用重頭來。 |
| 自己解析 .env 而不裝 python-dotenv | 格式就 20 行程式碼的事。Windows 沒有 `set -a` 的等價寫法，讓程式自己讀最省事。 |
| PowerShell 而不是 .sh | 這台機器是 Windows，沒有 cron 也沒有內建 bash。原本的 `fetch.sh` 連跑都跑不起來。 |

---

## 接下來可以長成什麼

你提到的方向，目前的資料結構都留好了位置：

- **接大腦做整合分析** —— `POST /api/synthesize` 已經是雛形。`articles` 有
  `rating` 欄位、`notes` 表、`article_tags` 表，都是給未來的 AI 當權重用的。
- **更多雜誌來源** —— 往 `config/sources.yaml` 加就好，不用改程式。
- **跨領域關聯** —— FTS5 索引已經建好，可以先用關鍵字撈出跨分類的候選，
  再丟給 AI 做關聯分析。
- **每日自動簡報寄信** —— `digests` 表已經在存歷史簡報，加個 SMTP 就行。

---

## 授權

自己用的東西，沒有授權條款。抓取的內容版權屬於原作者，這是私人閱讀副本，
不要拿去公開散布。
