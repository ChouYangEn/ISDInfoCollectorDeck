# 交接文件：情報桌的下一步

> 最後更新：2026-09-22。寫給之後接手這個專案的人，包括之後的 Claude 工作階段。
> 這份記錄**做了哪些決定、為什麼、接下來做什麼、怎麼驗收**。
>
> 這個 repo 是公開的，所以使用者的個人狀況、收益目標、興趣檔都不寫在這裡。
> 那些放在使用者的私人筆記與私人 repo。

---

## 一句話

情報桌的下一步不是收更多，也不是做影片，而是**每天早上推 5–8 件真正值得知道的事到
Telegram：一則文字，加一段約 10 分鐘的語音**。而且不依賴使用者的電腦，也不吃
Claude 訂閱額度。

---

## 為什麼要轉向

**上一版的失敗模式。** 來源全開之後每天兩三千篇，未讀數大到讓人直接關掉，工具就
不再被打開。整理台要手動按、要開著電腦、要用訂閱額度；額度被其他專案用完的時候，
它就永遠不會被執行。

**流量集中在少數來源。** 2026-09-08 到 09-14 一週共 13,118 篇，四個來源佔 59%：

| 來源 | 篇數 | 佔比 |
|---|---|---|
| Yahoo 奇摩新聞（`yahoo_tw`） | 3,511 | 27% |
| itch.io 最新上架（`itchio_new`） | 1,961 | 15% |
| Yahoo Finance（`yahoo_finance`） | 1,195 | 9% |
| 鉅亨網 頭條（`cnyes`） | 1,031 | 8% |

**整理台的選材不看重要性。** 沒有個人訊號（保留、評分、筆記）的時候，
[`_weight()`](../newsdesk/briefs.py#L145-L172) 只剩「有全文 +5」「HN／Reddit 分數」
「以天為單位的新鮮度」三項，同分時照寫入順序。拿 2026-09-15 的資料模擬按下「整理」：

- 國際：選中的 25 篇全部同分（29.0），16 篇是 Yahoo 奇摩、8 篇是風傳媒
- 科技：25 篇全是 Hacker News，因為只有它有投票分數
- 遊戲：25 篇全是巴哈姆特。GamesIndustry.biz、Game Developer 的全文抓取成功率只有
  35%、26%，拿不到 +5，排不進來

決定一篇文章會不會被整理的，是「網站讓不讓抓全文、有沒有投票分數」，不是事情重不
重要。一輪 200 篇（約 US$1.5）也只看得到一天流量的一成。

---

## 使用者要的是什麼

- **推播，不是收集。** 沒時間、也不想主動讀或追資訊，只要把重要的講給他聽。
- **內容的優先順序：**
  1. 成長：心理學、創業思維、人生選擇、成功者的經驗與書。拿來當判斷依據與能量來源。
  2. 大事別漏。
  3. 一點好奇心：對工程師有影響的科技、遊戲、科學。
- **金融不在這裡整理**，另一個專案負責。
- **每天有一段約 20 分鐘可以聽的時間**，所以要有語音版。
- **長期目標：** 從累積的 👍 看出哪些方向值得專精。

---

## 決策紀錄

| # | 決定 | 理由 | 放棄的做法 |
|---|---|---|---|
| D1 | 系統的工作改成「每天推少量重要的」。成功的定義是「每天願意看、願意聽」，不是覆蓋率 | 上一版覆蓋越多，越沒人用 | 讓 AI 摘要全部文章 |
| D2 | 每天最多 8 則：成長 1–2、大事 3–5、好奇心 1–2；金融移出 | 讀得完才算整理過 | 每個領域各出幾張卡 |
| D3 | 交付走 Telegram：一則文字（1 分鐘看完）＋一段語音 mp3（約 10 分鐘） | 使用者每天會看手機，通勤能聽 | LINE（LINE Notify 已在 2025 年 3 月停止，官方帳號設定較重）、Email、給自己看的影片 |
| D4 | 每日工作跑在**私人 repo** 的 GitHub Actions 排程 | 使用者的電腦效能不夠、不常開；公開 repo 的 Actions 紀錄與 artifacts 任何人都看得到，會洩漏閱讀偏好 | 本機工作排程器、這個公開 repo。備案：家裡 24 小時開著的機器跑 Docker＋cron |
| D5 | AI 用官方 `anthropic` Python SDK＋API key，Console 設每月上限；不走 vendor 進來的 Claude Code 訂閱路徑 | 訂閱額度常被其他專案用完；CI 上不該登入個人訂閱 | [`newsdesk/vendor/claude_subscription.py`](../newsdesk/vendor/claude_subscription.py) |
| D6 | 選材改成兩段式漏斗：先把當天所有標題交給模型，合併成事件，依興趣檔與回饋打分，只對前 8 則讀全文 | 先便宜地看全部，再花錢細讀少數 | 沿用 `_weight()` 抽樣 |
| D7 | 來源：停用 `yahoo_tw`、`itchio_new` 與整個 `finance` 類；國際保留中央社、風傳媒，加一個英文來源；補成長類來源 | 四個來源佔 59%，而且跟使用者要的內容無關 | 全部保留，再靠 AI 過濾 |
| D8 | 個人化訊號只來自 Telegram 按鈕（👍、👎、🎧 聽了），另加 `/missed` 回報漏掉的大事 | 使用者不會打開 UI 評分；按一下是唯一實際的回饋方式 | 在本機 UI 評分 |
| D9 | 分支二（對外內容、影片）暫停。重啟條件見關卡 C1；重啟的話，優先做「自己作品的開發日誌」，不做全自動 AI 主播 | 見下方「分支二」 | 自動生成新聞影片上傳 |

### 待使用者決定

- 推播時間（建議 07:00 以前）
- 私人 repo：另開一個（例如 `newsdesk-daily`），或把這個 repo 改成私人
- 語音：Azure 的台灣中文聲音（曉臻 `zh-TW-HsiaoChenNeural`、曉雨 `zh-TW-HsiaoYuNeural`、
  雲哲 `zh-TW-YunJheNeural`）與語速
- 模型與每月預算上限（對照表見下方「成本估算」）
- 2–3 篇「這種就對了」的文章，當興趣檔的範例

---

## 新架構：每日推播

```
私人 repo（例如 newsdesk-daily）· GitHub Actions
  排程：每天 06:17（台灣時間，UTC 22:17）跑主流程；18:17 只收回饋
        避開整點：GitHub 的排程在整點最容易延遲
  │
  ├─ 1. collect_feedback  Telegram getUpdates → state/feedback.jsonl
  ├─ 2. fetch             抓過去 26 小時的標題＋摘要（沿用 newsdesk.fetchers，不用 SQLite）
  ├─ 3. triage            全部標題 → Claude（structured output）→ 事件、分道、分數
  ├─ 4. read              只對選中的 ≤ 8 則抓全文（沿用 newsdesk.extract）
  ├─ 5. write             Claude → (a) Telegram 文字版 (b) 口語語音稿
  ├─ 6. tts               Azure Speech（zh-TW）→ mp3
  ├─ 7. send              sendMessage（附 👍／👎 按鈕）＋ sendAudio（附「🎧 聽了」按鈕）
  └─ 8. log               state/runs.jsonl：篇數、選了什麼、token、成本
```

**重用現有程式碼。** `newsdesk/fetchers/*` 只依賴 `sources.Source`、`http`、`config`。
`sources.load_yaml()` 不碰資料庫，碰資料庫的是 `sync_to_db()` 和它後面的函式。`config`
匯入時只讀 `.env`，不建目錄。所以私人 repo 的 workflow 可以把這個公開 repo 當第二個
checkout，加進 `PYTHONPATH` 直接 import：不需要打包，也不需要 SQLite。

**來源清單。** 共用這個 repo 的 `config/sources.default.yaml`。「哪個來源屬於哪一道
（成長／大事／好奇心）」的對照表放在私人 repo，因為它本身就是興趣檔的一部分。
沒列在對照表裡的來源，每日推播不會用。

**狀態存哪裡。** 私人 repo 裡一條獨立的 orphan branch（例如 `state`），workflow 每天
commit 一次。主線歷史不會被 bot 的 commit 洗版。

**本機情報桌**保留當作全文封存與深讀工具，但不是每日推播的依賴。

---

## 任務清單

每一項都是一個或幾個小 commit（使用者的固定要求：commit 要小、單一目的，只在使用者
要求時才 commit）。標「使用者」的是使用者自己做，其餘是 Claude 做。

### P0 定案與清理（2026-09-22 至 09-28）

- [ ] 使用者：回覆「待使用者決定」的五項
- [ ] 使用者：用 @BotFather 建 Telegram bot。token 直接存進私人 repo 的 Secrets，
      不要貼在對話或任何 repo 裡
- [ ] 使用者：在 Anthropic Console 建 API key，並設每月上限
- [ ] 使用者：在 Azure 建 Speech 資源，選免費方案 F0
- [ ] 使用者：建私人 repo
- [ ] `config/sources.default.yaml`：停用 `yahoo_tw`、`itchio_new` 與 `finance` 類；
      國際保留 `cna_world`、`storm`，加一個英文來源（本機情報桌也會受益）
- [ ] 在私人 repo 寫興趣檔第一版（要什麼、不要什麼、範例文章、技能與目標）與分道對照表

**G0（09-28）：** 帳號、金鑰、私人 repo、興趣檔都就緒。

### P1 每日文字簡報（09-29 至 10-12）

- [ ] T1.1 私人 repo 骨架：workflow（`schedule`＋`workflow_dispatch`）、checkout 兩個 repo、安裝相依
- [ ] T1.2 fetch：抓 26 小時內的標題與摘要，依對照表分道
- [ ] T1.3 triage：一次送全部標題，用 structured output 回傳事件（標題、文章 id、分道、
      重要度、跟使用者的關係），並套用每日上限
- [ ] T1.4 write：Telegram 文字版（HTML parse mode；單則最多 4,096 字元，超過就拆）
- [ ] T1.5 send：`sendMessage`
- [ ] T1.6 log 與預算防護：把 usage 換算成美元記下來；超過每日上限就不再呼叫，改送一則
      「今天超過預算」
- [ ] T1.7 `dry_run`：只輸出到 job summary、不送 Telegram；另存「固定一天」的標題快照，
      改 prompt 前後各跑一次比較

**G1（10-12）：** 連續 7 天、07:00 前自動送達；每則有來源連結；每天 ≤ US$0.3；完全不需要開電腦。

### P2 語音版（10-13 至 11-02）

- [ ] T2.1 語音稿：口語、長度約 10 分鐘、段落之間有轉場，不是照唸文字版
- [ ] T2.2 Azure TTS：用 SSML 指定聲音與語速 → mp3。字數跟長度的比例在這一步實測校正。
      10 分鐘約 5 MB，遠低於 Telegram bot 的 50 MB 上限
- [ ] T2.3 `sendAudio`＋「🎧 聽了」按鈕

**G2（11-02）：** 試聽兩週，每週至少 3 天按了「🎧 聽了」。沒過就關掉語音、只留文字
（省錢，不算失敗）。

### P3 回饋與來源調校（10-20 至 11-08，和試聽期重疊）

- [ ] T3.1 每則附 inline 按鈕 👍／👎（`callback_data` 帶項目 id）
- [ ] T3.2 collect_feedback：每天兩次 `getUpdates`（Telegram 只保留 24 小時），寫進 state 分支
- [ ] T3.3 回饋進 triage：最近的 👍／👎 當範例，並調整來源權重
- [ ] T3.4 `/missed <描述>`：回報「別處聽到、簡報沒講」的大事
- [ ] T3.5 來源體檢：四週沒拿過 👍 的來源降級。補成長類來源，照
      [docs/fast_prompt/add_source.md](fast_prompt/add_source.md) 實際連線驗證。候選有
      商業周刊、天下、遠見、經理人、換日線、閱讀前哨站；其中幾個已知沒有公開 feed，
      驗證不過就留書籤

**G3（11-08）：** 評過的項目裡 👍 至少佔三分之一；最近兩週 `/missed` 為 0。沒過就調
興趣檔與來源，再跑兩週。

### P4 週報：成長與機會（11-09 至 2027-01-04）

- [ ] T4.1 每週日：本週 👍 回顧，加上反覆出現的主題
- [ ] T4.2 機會雷達：把本週的訊號對照興趣檔裡的技能與目標，列出「需求在變大、而且
      使用者有優勢」的方向
- [ ] T4.3 每月一次：從一個月的 👍 看「實際在意的是什麼」

**G4（2027-01-04）：** 使用者說得出一個「因為簡報而做的決定或改變的想法」，或是「停掉
會想念」。沒過就降成只收週報，或停掉。

### 之後再說

- 本機整理台的選材改用同一套標題分流，取代 `_weight()`
- 按鈕即時回應：加一個 Cloudflare Worker 當 webhook。目前用 `getUpdates` 輪詢，按下按鈕
  會轉圈幾秒才停

---

## 關卡總表

| 關卡 | 日期 | 過關條件 | 怎麼量 | 沒過就 |
|---|---|---|---|---|
| G0 | 2026-09-28 | 帳號、金鑰、私人 repo、興趣檔就緒 | 清單 | 延一週 |
| G1 | 2026-10-12 | 連續 7 天自動送達、每天 ≤ US$0.3、不用開電腦 | `runs.jsonl` | 只修穩定性，不加功能 |
| G2 | 2026-11-02 | 兩週內每週至少 3 天按「🎧 聽了」 | `feedback.jsonl` | 關掉語音 |
| G3 | 2026-11-08 | 👍 ≥ 1/3、兩週內 `/missed` 為 0 | `feedback.jsonl`、`missed.jsonl` | 調興趣檔與來源，再跑兩週 |
| G4 | 2027-01-04 | 影響過一個決定，或停掉會想念 | 使用者自評 | 降成週報，或停掉 |
| C1 | 2027-01-11 | G1–G4 全過，而且使用者主動想做分支二 | 使用者自評 | 不重啟 |
| G5 | 2027-02-15 | 4 集準時做完（每週 ≤ 2 小時）、平均觀看比例 ≥ 35%、曝光點閱率 ≥ 4%（參考值） | YouTube 數據分析 | 停，或只當興趣 |
| G6 | 2027-04-12 | 用 12 週的趨勢往後推，12 個月內能不能到使用者設定的收益門檻（記在私人筆記） | YouTube 數據分析＋試算 | 停，或只當興趣 |

---

## 測試方式（給實作的人）

- **單元測試**沿用 [`tests/test_smoke.py`](../tests/test_smoke.py) 的風格，不連網：
  假 feed 走完 fetch → triage（用假的 Claude client）→ 組 Telegram payload；另外測
  預算防護，以及訊息超過 4,096 字元時的拆分。
- **固定一天重播：** 存一天的標題快照，改 prompt 或模型前後各跑一次，人工比較選出來的前 8 則。
- **`dry_run`：** `workflow_dispatch` 帶 `dry_run=true`，結果寫進 job summary（私人 repo 才能這樣做）。
- **成本：** 每次執行把 `usage` 換算成美元寫進 `runs.jsonl`；Console 的每月上限是第二道保險。

---

## 成本估算

假設精簡來源後每天 600–900 個標題、每個約 45 token。triage 約 4 萬 input＋3 千 output
token；write 約 2 萬 input＋5 千 output token。以 900 個標題估：

| 模型 | 每天 | 每月 | 走 Batch API（半價） |
|---|---|---|---|
| 全部 `claude-opus-5`（$5／$25） | 約 US$0.50 | 約 US$15 | 約 US$7.5 |
| 全部 `claude-sonnet-5`（$2／$10） | 約 US$0.20 | 約 US$6 | 約 US$3 |
| triage 用 `claude-haiku-4-5`（$1／$5），write 用 `claude-sonnet-5` | 約 US$0.15 | 約 US$4.5 | 約 US$2.3 |

價格是每百萬 token 的輸入／輸出。模型由使用者決定（專案目前的預設是 Sonnet 系列）。
實際數字以 `runs.jsonl` 的紀錄為準。

其他：Azure 語音的免費方案每月 50 萬字，每天一段 10 分鐘的語音遠低於這個量；Telegram
免費；GitHub Actions 在私人 repo 的免費額度內（每天約 5 分鐘）。

---

## 分支二：為什麼暫停

- **AI 整理新聞已經是免費的大宗商品。** Artifact 2024 年收掉（理由是市場不夠大）；
  Huxe 2026 年 5 月關閉；ChatGPT Pulse 2026 年 6 月退場；Gemini Daily Brief 2026 年 9 月
  在美國免費開放。
- **YouTube 2026-07-16 的政策：** 用 AI 或模板很容易做出來、每集差異很小的內容不能營利；
  AI 角色談財經、法律、醫療被特別點名。2026 年初一次下架十幾個大型 AI 頻道，合計
  47 億次觀看。
- **錢：** 台灣中文頻道的 RPM 約 US$0.8–3；HeyGen 這類 AI 主播每分鐘 US$1–5。台灣做
  起來的例子（曼報、敏迪選讀）都是個人觀點加上多年累積，沒有一個靠 AI 量產。
- **新聞不會複利。** 新聞的半衰期以天計（見 [reading_method.md](reading_method.md)），
  舊的新聞影片不會持續帶來觀看。會複利的是長青內容和個人品牌。
- **如果重啟，建議做使用者自己作品（遊戲、side project）的開發日誌。** 反正要做，
  內容是副產品；不會過期；同時在幫產品打廣告；別人取代不了。
- **工具能做什麼、不能做什麼：** AI 可以寫稿初稿、配音、做畫面（自己的截圖、圖表）、
  上字幕；觀點、聲音或臉、最後的事實確認要人來。全自動上傳的，正好是 YouTube 不給營利的那一種。
- **著作權：** 資料庫裡是私人閱讀副本。對外只能發自己寫的文字，加上原文連結。單純
  傳達事實的新聞不受保護（著作權法第 9 條），但評論、分析、照片、影片畫面受保護。

---

## 風險與已知限制

- Telegram 的更新只保留 24 小時，所以回饋一天收兩次。
- 沒有常駐伺服器，按鈕按下去會轉圈幾秒才停；真的困擾再加 webhook。
- GitHub 的排程可能延遲。公開 repo 60 天沒有 commit 會自動停用排程；私人 repo 不受這條影響。
- 有些網站擋全文抓取。細讀時抓不到，就用 feed 摘要，並在訊息上標示。
- 推給自己看屬於私人使用；如果之後要分享給別人，只能用自己寫的文字。
- 本機整理台仍然走訂閱額度；每日推播不走。

---

## 參考

- [docs/reading_method.md](reading_method.md)：半衰期、回饋迴路。這次的設計沿用它的原則。
- [README](../README.md)：整理台與抓取流程。
- 市場、政策與工具資料（2026-09 查證）：
  - [YouTube 2026-07 的營利政策（TechCrunch）](https://techcrunch.com/2026/07/20/youtube-clarifies-policies-around-ai-slop-and-upsetting-videos/)
  - [YouTube 下架大型 AI 頻道（科技新報）](https://technews.tw/2026/02/02/youtube-has-a-big-incentive-to-nuke-ai-spam/)
  - [ChatGPT Pulse 退場](https://justinmckelvey.com/blog/chatgpt-pulse)
  - [Huxe 關閉](https://www.tryjunco.com/blog/2026-06-29-huxe-alternative)
  - [Gemini Daily Brief 免費開放](https://www.androidheadlines.com/2026/09/google-gemini-daily-brief-free-us-rollout.html)
  - [Artifact 收掉（TechCrunch）](https://techcrunch.com/2024/01/12/instagram-co-founders-news-aggregation-startup-artifact-to-shut-down)
  - [台灣 YouTube RPM](https://gooptions.cc/youtube%E5%A6%82%E4%BD%95%E8%B3%BA%E9%8C%A2/)
  - [HeyGen API 價格](https://www.g2.com/articles/heygen-api-pricing)
  - [曼報的訂閱與贊助數字](https://manny-li.com/sponsor/)
  - [敏迪選讀（嘖嘖）](https://www.zeczec.com/projects/mindynews)
  - [著作權法第 9 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?Pcode=J0070017&FLNO=9)
  - [Azure 語音價格（免費方案每月 50 萬字）](https://azure.microsoft.com/en-us/pricing/details/speech/)
  - [Telegram Bot API（getUpdates 保留 24 小時、sendAudio 50 MB）](https://core.telegram.org/bots/api)
  - [GitHub 排程在公開 repo 60 天沒活動會停用](https://cronuru.com/guides/github-actions-scheduled-workflows)
