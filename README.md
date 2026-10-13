# 情報桌 · newsdesk

一個跑在你自己電腦上的個人情報系統。十一個領域的新資訊自動抓好、正文封存好、
分類排好。打開瀏覽器有兩個分頁：

1. **整理台** —— 按一次「整理」，它會把還沒整理過的文章讀過一輪，壓成幾張
   主題卡（一張卡＝一件事，不是一篇文章），依領域排好，附上它是從哪幾篇整理
   出來的。給你三十秒內掌握「最近到底發生了什麼」。
2. **檯面** —— 一篇一篇讀的介面。搜尋、篩選、封存全文、寫筆記、貼標籤。

不想打開也可以：**每天早上會自動收到一則簡報**（見「每日簡報」）。訊息由旁邊的
`MyFirstTelegramClawBot` 送、回饋也由它收；情報桌只負責整理資料與提供 CLI。

跟 RSS 閱讀器最大的差別有兩個：

**它會把整篇文章的正文抓下來存進你的硬碟。** 連結會失效、文章會下架、網站
會收掉，但只要抓過一次，那份文字就永遠是你的。

**同一篇文章只會被 AI 讀一次。** 整理過的文章會被蓋章，下一輪不會再被撈出來
重讀、重付一次錢。整理永遠是你按下去才發生，不會自己跑。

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

最上面是兩個大分頁。預設開在整理台 —— 沒時間的時候該看的是那一個。

### 整理台

```
┌ 整理台 │ 檯面 ────────────────────────────────────────────────────┐
├──────────────┬────────────────────────────────┬─────────────────┤
│ 整理          │ 這一期 依領域瀏覽 釘住的  [搜尋]  │ 這張卡           │
│ 範圍 [全領域▾]│ ────────────────────────────── │                 │
│ ┌──────────┐ │ 全領域 · 12 張卡，從 86 篇整理   │ 領域  科技新知    │
│ │送 86 篇  │ │                                │ 份量  再忙也該知道│
│ │分 2 批   │ │ ▏這一期最核心的訊號是：AI 寫程式 │ 出自  今天 09:14 │
│ │估 $0.71  │ │ ▏的能力跨過一個門檻，開始反過來 │                 │
│ └──────────┘ │ ▏改變整個軟體業的決策邏輯……     │ [釘住]           │
│  [ 整理 ]     │                                │                 │
│              │ 科技新知                        │ 發生了什麼        │
│ 還沒整理      │ ▌ 記憶體合約價連三季上調         │ Shopify 2020 年 │
│ 科技新知  43 │   誰在漲、為什麼 · 來源 4 篇      │ 全押 React …    │
│ 學術突破  18 │ ▌ Shopify 拋棄 React Native      │                 │
│ 戰爭快訊   7 │   AI 讓原生開發重新划算 · 來源 1 │ 為什麼值得知道    │
│ 穿搭與美妝 0 │                                │ 跨平台的最大誘因 │
│ 清掉舊帳…     │ 學術突破                        │ 已經不成立了     │
│              │ ▌ 四色定理有了新的獨立證明        │                 │
│ 期數          │   來源 2 篇                     │ 從這幾篇整理出來  │
│▸9/14 全領域   │                                │ · Shopify 工程部 │
│ 9/07 戰爭快訊 │                                │   落格 · 2 天前  │
└──────────────┴────────────────────────────────┴─────────────────┘
```

左緣的 **▌** 是重要度：長的是「再忙也該知道」，短的是「存著備查」。
右欄那幾篇來源文章可以點，會直接跳到檯面打開原文 —— 卡片不是終點。

### 檯面

```
┌ 整理台 │ 檯面 ────────────────────────────────────────────────────┐
├──────────────┬────────────────────────────────┬─────────────────┤
│ 檢索          │ 科技 學術 創業 心智 戰爭 AI 半導體│ 檢視器           │
│              │ ───────────────────────────────│                 │
│ 搜尋全文      │ 你上次來是 3 天前，檯面上還有 84 │ 來源  鉅亨網      │
│              │                                │ 發布  今天 09:14 │
│ 未讀    84   │  ▌台積電 2 奈米製程進度      ✓  │ 封存  全文 2,140 │
│ 全部   612   │   SemiAnalysis · 2 小時前        │ 點開  2 次       │
│ 保留    17   │   摘要文字兩行……                 │ 讀完  還沒       │
│ 讀過   528   │                                │                 │
│              │  ▌記憶體合約價連續三季上調    ✓  │ [標記為讀過]     │
│ 來源          │   Tom's Hardware · 5 小時前     │ [保留]          │
│ · 科技新報 12 │                                │ [開啟原文]       │
│ · 鉅亨網    8 │   外資連續買超（淡掉了，已讀）✓  │ [AI 摘要這篇]    │
│ · ⚠ 財訊     │                                │                 │
│              │                                │ 標籤 半導體 ×    │
│ [抓取新資料]  │                                │ 筆記 ...        │
└──────────────┴────────────────────────────────┴─────────────────┘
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

**重要：RSS 網址會改、會停。** `config/sources.default.yaml` 裡有 89 個來源
（11 個分類，其中 11 個是沒有 feed 的書籤、6 個是預設關掉的備選）。
每一條都實際連過線才寫進去 —— 連不上的不是拿掉就是降級成 `manual` 書籤，
不留看起來有、其實抓不到的東西。但網址隨時可能再變，所以第一件事是：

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

排在前面的五個是「就算再忙也想知道」的那幾類，分頁順序＝注意力順序：

**科技新知 · 學術突破 · 創業思維 · 心智與人生 · 戰爭快訊**

後面依序是：AI 發展 · 半導體 · 金融財經 · 國際快訊 · 遊戲產業 · 穿搭與美妝

幾個要說明的：

- **學術突破** 原本叫「物理與數學」。範圍擴大成各領域的重大研究突破
  （ScienceDaily、Science 期刊新聞、Scientific American、MIT News、Nautilus），
  但 `science` 這個 key 沒有改 —— 改 key 等於換一個新分類，已經抓下來的
  文章會全部對不上。
- **心智與人生** 是幸福研究、心理學實證、思維方法、頂尖高校的社會調查
  （Harvard Gazette、柏克萊 Greater Good、APS、Psyche、Aeon、Farnam Street、
  Knowledge at Wharton…）。這一類的共同點是「不會過期」，晚三天讀沒有損失。
- **戰爭快訊** 跟「國際快訊」分開：國際快訊是整個世界在發生什麼，這一類只看
  武裝衝突本身。Lowy Interpreter 放在這裡是因為它是唯一有亞太與台海視角的。
- **穿搭與美妝** 挑的是平價實穿與有實證基礎的保養，不是時裝週。韓系那塊要
  誠實說：內容幾乎都在 Instagram 與 Naver，兩個都抓不到（理由見上面那節），
  所以只有 r/AsianBeauty 加一個 Musinsa 書籤。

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

## 整理台：同一篇只會被讀一次

整理台是你按下去才會發生的事。它不會自己跑，不會在背景偷偷花你的額度。

### 按下去之前先看要花多少

「整理」鈕正上方永遠有一行：

```
這次送 86 篇，分 2 批，估 $0.71
另外 214 篇留到下一輪　·　12 篇直接用已有的摘要，不重送全文
```

整理一輪要多少錢跟你送幾篇強相關（實測一批 48 篇約 $0.36），所以這行在按下去
之前就要看得到。想省一點就把範圍從「全領域」改成單一領域，或者把
`NEWSDESK_BRIEF_PER_CATEGORY` 調小。

金額是預估。跑完之後程式會記下「當初估多少、實際花多少」，下一次的預估會用
最近五次的比值自我校正 —— 所以用得越久越準，也不怕 Claude Code 改版之後
公式失真。

### 「不重複整理」是怎麼保證的

`articles` 表有一個 `digested_at` 欄位。規則只有一條，但要講清楚它的邊界：

> **凡是送進 AI 的那一批，全部蓋章 —— 不管它最後有沒有被寫進任何一張卡片。**

AI 讀過、但判斷不值得出卡的那些文章，如果不蓋章，下一輪會再被撈出來、再讀
一次、再付一次錢，而且結論還是一樣不值得出卡。這是最容易漏掉、也最燒額度的
地方，所以它有測試守著（`tests/test_smoke.py` 的「送進去的每一篇都蓋章」）。

跟已讀狀態完全無關。你有沒有讀過、有沒有標記已讀，都不影響它有沒有被整理過。

要重讀已經整理過的，得明確指定：

```bash
python -m newsdesk.cli brief --redo
```

**卡片一旦寫進資料庫就是純資料。** 之後怎麼翻、怎麼分組、怎麼搜尋、怎麼釘，
都只是查表，不會再呼叫一次 AI。會花錢的只有「吃新文章」那一步。

### 「還沒整理」是一個池子，不是待辦清單

這件事要先講清楚，不然你會一直覺得自己欠系統一堆帳。

來源全開之後，**每天會進來兩三千篇**（實測 2026-09-07 到 09-14 這一週，
16,300 篇）。一輪整理吃兩百篇。兩個數字差一個量級，而且差距只會擴大。

所以「還沒整理 16,331」不是待辦事項，是**累積的池子**。整理台的工作不是把
池子清空，是每次從裡面撈出最值得知道的那一層 —— 挑的依據是權重，不是時間
順序，所以你保留過、評過分、寫過筆記的永遠排在最前面。

這代表兩件事：

- 那個數字會一直很大，而且越來越大。**這是正常的，不用管它。**
- 超過幾天的文章實際上永遠不會被選到（新鮮度是權重的一部分）。它們留在池子
  裡不花你任何錢，只是讓數字難看。

想讓數字回到有意義的範圍，就對舊的那一段宣告破產：

```bash
python -m newsdesk.cli skip-old --days 5 --dry-run   # 先看會影響幾篇
python -m newsdesk.cli skip-old --days 5             # 真的蓋章
```

介面上是左欄的「把舊的那一段標成已整理…」，會先問你天數、再告訴你會影響
幾篇、確認之後才動手。

它直接蓋章，**不送 AI、不花任何費用，文章一篇都不會刪**，檯面上照樣搜得到、
全文照樣在，只是不會再被送去整理。這個動作沒有還原鈕。

天數怎麼挑：拿你自己的數字算。以上面那個一天兩三千篇的速率來說，
`--days 5` 會蓋掉九千多篇，`--days 30` 只蓋得到四十篇 —— 後者完全沒用，
因為整個資料庫都是最近兩週的。

### 卡片是怎麼來的，以及它為什麼不會憑空生出東西

```
按下整理
  ↓
① 程式選材（不花錢）
   只撈沒整理過的 → 每領域上限，依權重挑（保留 +50、每顆星 +12、有筆記 +30、
   未讀 +10、熱度、新鮮度）→ 有 ai_summary 的用摘要、沒有的截斷 600 字 → 分批
  ↓
② AI 第一段：出主題卡
   用 json_schema 強制每張卡附上它依據的文章編號
  ↓
③ 程式驗證
   卡片指不到這批裡真的存在的編號 → 整張丟掉
   領域填錯 → 用第一篇來源文章自己的領域修正
  ↓
④ AI 第二段：跨領域總覽
   只讀第一段生出來的卡片標題與摘要，不重讀全文，所以很便宜
  ↓
⑤ 落地：寫進 briefs / brief_cards / card_articles，並替送出去的每一篇蓋章
```

第三步是唯一擋得住「AI 自己編一件事」的地方。整理完會告訴你丟掉了幾張。

任何一批失敗都不會開天窗：那批的卡片是空的，但那批文章照樣蓋章。只有**全部
批次都失敗**才會中止，而且那種情況下**不蓋章** —— 那是連線或登入的問題，
不是「這些文章不值得整理」，蓋了章就再也撈不回來了。

---

## AI 功能（選用）

不裝也一樣可以用整個系統，只是少了整理台跟另外兩個功能。開啟方式跟按量計費
的 API key 無關 —— **走的是本機官方 Claude Code CLI**（透過 vendor 進來的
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
| **整理** | 整理台左欄 | 把還沒整理過的文章壓成主題卡＋跨領域總覽。見上一節。 |
| **AI 摘要這篇** | 檯面的檢視器 | 單篇 120 字摘要，存進資料庫，之後不用重算。**整理的時候會直接拿這份摘要用，不重送全文** —— 這筆錢只付一次。 |
| **二次加工** | `POST /api/synthesize` | 拿你**保留過、寫過筆記**的文章，回答你提的問題。有筆記的權重更高。 |

換模型：`NEWSDESK_AI_MODEL=claude-sonnet-5`。順帶一提，預設的
`claude-sonnet-4-6` 是 $3／$15（每百萬 token 輸入／輸出），而
`claude-sonnet-5` 是 $2／$10 —— 又新又便宜，值得換。

**登入方式**（`NEWSDESK_AI_AUTH`）：`subscription`（預設，用訂閱額度）／
`apikey`（改用 `ANTHROPIC_API_KEY` 按量計費，仍需裝官方 Claude Code）／
`auto`（完全照 Claude Code 既有設定）／`off`（整個關掉）。

花費上限有兩個，刻意分開：`NEWSDESK_AI_MAX_BUDGET_USD`（預設 $0.50）管單篇
摘要那種小呼叫，`NEWSDESK_BRIEF_MAX_BUDGET_USD`（預設 $3.00）管整理一輪。
拿同一個數字管兩件事，不是摘要浪費就是整理跑到一半被砍掉。

---

## 每日簡報（Telegram）

每天早上推一則簡報到 Telegram，不用打開任何東西。一則五段，名額固定：

| 段落 | 份量 | 內容 |
|---|---|---|
| 成長・導讀 | 2 篇 | 3 個重點＋一個「問自己」，讓你決定要不要讀全文 |
| 大事 | 最多 4 件 | 發生什麼 → 對你的影響。只寫得出「知道就好」的自動降成快訊 |
| 快訊 | 最多 5 則 | 一句話；另外把 arXiv 論文歸納成「最近在研究哪幾類」 |
| 探索 | 1 則 | 刻意挑你平常不會點的，避免越推越窄 |

**怎麼挑的：** 先把過去一天的全部標題（成長類是一週）一次交給 Claude 分段挑選，
再只讀挑中那幾篇的內文寫稿。AI 只能引用真的存在的文章編號，指不到的一律丟掉。
推過的不會再推（成長類 30 天、其他 3 天）。

**興趣檔：** `data/profile.md`，一頁文字寫你要什麼、不要什麼。每次都會讀，隨時可以改；
不進版控。沒有這個檔就用程式裡的通用版。

**誰負責送：** 情報桌**不碰 Telegram**，它只產出內容與編號，印成一行 JSON。排程、送訊息、
收回饋都在 `MyFirstTelegramClawBot`（那邊拿著 bot token、有自己的排程器與按鈕）。
token 只存一份，互動只有一個地方做。見 [docs/handoff.md](docs/handoff.md) 的 D11。

**AI：** 走本機 Claude Code 的訂閱（見「AI 功能」），模型固定 `claude-sonnet-5`。
一則約 US$0.23 的等值額度（2026-09 實測）。

```powershell
python -m newsdesk.cli daily --dry-run   # 先看看今天會長怎樣：只印出來，不記錄
python -m newsdesk.cli daily             # 產生並記錄（不送訊息）
python -m newsdesk.cli daily --json --once-per-day   # bot 用的：今天跑過就空操作
```

每天的簡報也存一份在 `data/daily/YYYY-MM-DD.txt`。

### 回饋

看完之後一則一則評：**喜歡**、**有用**各 1～5 顆星，可以再勾 ✂ 寫得不好、寫一句留言。
評過的可以再打開、再改，最後一次為準。整天沒空看就按「今天沒空看」——只記下來，
不當成任何回饋（沒看就不知道好不好）。

星星會換算成**四個分開的軸**，挑選看的是軸（只有一個 👍／👎 的話，「題材喜歡但寫得爛」
會讓系統從此不再推你最愛的題材）：

| 軸 | 什麼時候 | 會怎樣 |
|---|---|---|
| 👍 想多看 | 喜歡 4–5 星 | 進挑選的正面例子（60 天內） |
| 🚫 沒興趣 | 喜歡 1–2 星 | 進負面例子（30 天內）；來源長期沒 👍 又多次被嫌 → 配額降三分之一 |
| 🥱 不重要 | 有用 1–2 星 | 題材對，這件事不值得佔名額：只調整「什麼算大事」的判準 |
| ✂️ 沒寫好 | 勾了 ✂ | 選得對，寫得爛：**完全不影響選材**，只進品質報表 |

喜歡 3 星是「普通」，不留任何傾向。舊的單選（`--vote good`／`no-interest`／
`unimportant`／`bad-writing`）照樣能用，直接記一個軸。

另外有整則簡報的評價（🔥／😐／🗑）、回報「這個你漏了」、以及自由文字（不當場解析，
累積起來給人看、或拿去改興趣檔）。淡化就是「超過時間窗就不出現在 prompt 裡」，
不是算權重；探索那一則永遠不受回饋影響。

```powershell
python -m newsdesk.cli daily-items --pending           # 今天哪幾則還沒回饋
python -m newsdesk.cli feedback --item 3 --like 4 --useful 2         # 再評一次就整筆換掉
python -m newsdesk.cli feedback --item 3 --like 5 --craft --note "摘要太長"
python -m newsdesk.cli feedback --skip                 # 今天沒空看
python -m newsdesk.cli feedback --item 3 --vote no-interest           # 舊的單選
python -m newsdesk.cli feedback --overall ok --note "今天普通" --missed "台積電法說會"
python -m newsdesk.cli feedback-report                 # 來源體檢、寫得不好的清單、留言
```

給程式吃的 JSON 格式（`daily-items --json`、`feedback --stdin --json`）寫在
[docs/handoff.md](docs/handoff.md) 的「現在的架構」。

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
| `NEWSDESK_AI_MODEL` | `claude-sonnet-4-6` | `claude-sonnet-5` 又新又便宜，值得換 |
| `NEWSDESK_AI_MAX_BUDGET_USD` | `0.50` | 單篇摘要那種小呼叫的上限（美金） |
| `NEWSDESK_BRIEF_MAX_BUDGET_USD` | `3.00` | 整理一輪的硬上限（美金） |
| `NEWSDESK_BRIEF_PER_CATEGORY` | `25` | 一輪整理每個領域最多送幾篇。**這是最有效的省錢旋鈕** |
| `NEWSDESK_BRIEF_SNIPPET_CHARS` | `600` | 每篇送多少字給 AI。有 `ai_summary` 的不吃這個上限 |
| `NEWSDESK_BRIEF_BATCH_CHARS` | `40000` | 一批最多幾個字元 |
| `NEWSDESK_BRIEF_MAX_BATCHES` | `4` | 一輪最多幾批，超過的留到下一輪 |
| `NEWSDESK_DAILY_MODEL` | `claude-sonnet-5` | 每日簡報用的模型 |
| `NEWSDESK_DAILY_MAX_BUDGET_USD` | `1.00` | 一則簡報的花費上限（挑選、寫稿各一半） |
| `NEWSDESK_DAILY_WINDOW_HOURS` | `26` | 大事、快訊往回看幾小時 |
| `NEWSDESK_DAILY_GROWTH_DAYS` | `7` | 成長類往回看幾天 |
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
python -m newsdesk.cli fetch             # 抓一輪（排程用）
python -m newsdesk.cli fetch --source technews --source cnyes   # 只抓指定來源
python -m newsdesk.cli fetch --no-extract # 只抓標題不抓全文（快）
python -m newsdesk.cli stats             # 存了多少

# 整理台
python -m newsdesk.cli brief --dry-run   # 只印預估：這次會送幾篇、大概花多少
python -m newsdesk.cli brief             # 真的整理一輪（會花錢）
python -m newsdesk.cli brief --scope war # 只整理戰爭快訊
python -m newsdesk.cli brief --redo      # 連已經整理過的也重讀
python -m newsdesk.cli cards             # 在終端機翻卡片
python -m newsdesk.cli cards --category mind --query 幸福
python -m newsdesk.cli skip-old --days 5 --dry-run  # 先看會影響幾篇
python -m newsdesk.cli skip-old --days 5  # 真的蓋章，不送 AI、不花錢

# 每日簡報
python -m newsdesk.cli daily --dry-run   # 只印出來，不記錄（還是會呼叫 AI）
python -m newsdesk.cli daily             # 產生今天的簡報（不送訊息）
python -m newsdesk.cli daily --json --once-per-day  # bot 用的格式
python -m newsdesk.cli daily --at 2026-09-15T07:00 --no-fetch --dry-run  # 重播舊資料

# 回饋
python -m newsdesk.cli daily-items --pending   # 今天哪幾則還沒回饋
python -m newsdesk.cli feedback --item 3 --like 4 --useful 2   # 星等；再評一次整筆換掉
python -m newsdesk.cli feedback --skip         # 今天沒空看（不算回饋）
python -m newsdesk.cli feedback-report

python -m newsdesk.cli export            # 全部倒成 JSON
python -m newsdesk.cli demo              # 塞示範資料看介面（含一期假的整理結果）
python -m newsdesk.cli reindex           # 重建全文搜尋索引
```

`brief --dry-run` 是刻意放的：整理一輪要一兩塊美金，在終端機也應該能先問
「這次會花多少」再決定。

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
│   ├── sources.default.yaml  出廠來源清單（89 個，11 分類）
│   └── sources.yaml          你自己的版本（複製上面那份來改）
├── docs/
│   ├── fast_prompt/
│   │   └── add_source.md     貼網址 + @ 這份，就能接入新來源
│   ├── handoff.md            交接文件：方向、決策、進度與關卡
│   └── reading_method.md     怎麼用這套東西讀，而不只是囤積
├── scripts/                  Windows 用（PowerShell）
│   ├── setup.ps1             建 .venv、裝套件、初始化
│   ├── start.ps1             啟動
│   ├── fetch.ps1             抓一輪並寫 log（排程器叫這支）
│   ├── daily.ps1             產生每日簡報並送出、寫 log（排程器叫這支）
│   ├── schedule.ps1          註冊／查詢／取消工作排程器的定時工作
│   └── _common.ps1           共用：找 Python、讀 .env、參數處理
├── newsdesk/
│   ├── config.py             所有路徑與環境變數集中在這（含 .env 讀取、CATEGORIES）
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
│   ├── ai.py                 呼叫 Claude 的傳輸層＋單篇摘要／二次加工
│   ├── briefs.py             整理台：選材、成本預估、兩段式整理、引用驗證
│   ├── daily.py              每日簡報：候選、兩段式挑選與寫稿、組成訊息（不送訊息）
│   ├── feedback.py           回饋：星等換算成四個軸、淡化、來源體檢
│   ├── vendor/
│   │   └── claude_subscription.py  vendor 自 ClaudeLogin，經官方 Claude Code CLI 呼叫 Claude
│   ├── web.py                Flask + JSON API
│   ├── cli.py                命令列
│   ├── demo.py               示範資料
│   ├── templates/index.html
│   └── static/{app.css,app.js}
├── tests/
│   ├── test_smoke.py         115 項後端測試（不連網、不花錢）
│   └── render_test.mjs       49 項前端渲染測試（jsdom）
└── data/                     ← 你的資料，不進版控
```

---

## 測試

```bash
python -m tests.test_smoke     # 115 項，不連網、不花錢，用假 feed 走完整條路徑

# 前端（要另開終端機跑 python run.py）
npm install jsdom && node tests/render_test.mjs   # 49 項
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

> **方向已經調整：** 下一步改成「每天推少量重要的東西到 Telegram」。決策、任務與
> 關卡見 [docs/handoff.md](docs/handoff.md)。下面是調整前的想法，留著當參考。

- **手選幾篇來整理** —— 後端已經做好了（`POST /api/briefs/build` 吃一個 `ids`
  陣列，選材時不套每領域上限），介面上還沒有勾選框。想「針對這幾篇深入整理一下」
  的時候會用到。
- **卡片再往上壓一層** —— 現在卡片是從文章壓出來的，但卡片本身也能再壓。
  「這一季的科技新知發生了什麼」＝讀十期的卡片、出一張季度卡。因為卡片很短，
  這一層會非常便宜。
- **釘住的卡片餵給 synthesize** —— `brief_cards.is_kept` 已經在存了，
  `POST /api/synthesize` 現在只吃文章與筆記，把釘住的卡片也算進去是很自然的下一步。
- **更多來源** —— 往 `config/sources.yaml` 加就好，不用改程式。

---

## 授權

自己用的東西，沒有授權條款。抓取的內容版權屬於原作者，這是私人閱讀副本，
不要拿去公開散布。
