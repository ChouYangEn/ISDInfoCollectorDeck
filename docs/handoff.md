# 交接文件：情報桌的下一步

> 最後更新：2026-10-13（逐則星等評分與「今天沒空看」，見 D14）。
> 寫給之後接手這個專案的人，包括之後的 Claude 工作階段。這份記錄**做了哪些決定、
> 為什麼、做到哪裡了、接下來做什麼、怎麼驗收**。
>
> 這個 repo 是公開的，所以使用者的個人狀況、收益目標、興趣檔都不寫在這裡。
> 興趣檔在本機的 `data/profile.md`（不進版控）。

---

## 一句話

情報桌的下一步不是收更多，也不是做影片，而是**每天早上推一則簡報到 Telegram**：
成長類給導讀、大事只講影響、其餘一句話帶過。

**情報桌本身只是一組 CLI 服務**：整理資料、產出簡報內容、收回饋。排程、送訊息、
跟使用者互動全部在 MyFirstTelegramClawBot 那邊（它拿著 bot token、它有排程器、
它有按鈕與表單）。這是 D11 的決定，取代原本「情報桌自己送 Telegram＋Windows 排程器」
的第一版。

---

## 為什麼要轉向

**上一版的失敗模式。** 來源全開之後每天兩三千篇，未讀數大到讓人直接關掉，工具就
不再被打開。整理台要手動按、要開著程式、要用訂閱額度；額度被其他專案用完的時候，
它就不會被執行。定時抓取的排程也從來沒有設定過，所以 9/15 之後就沒有新資料。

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
- **成長類要細節。** 心理學、創業思維、人生選擇、成功者的經驗與書：要給足夠的重點，
  讓他決定要不要讀全文。這是最優先的。
- **大事濃縮。** 發生什麼、對他有什麼影響、他可以做什麼，一兩句就夠。
- **快訊一句話。** 戰爭、科技、遊戲；論文要整理成「最近在研究哪幾類」。看不看都無所謂。
- **金融不在這裡整理**，另一個專案負責。
- **擔心推薦系統越推越窄**：少看的題材出現率越來越低，最後就再也不出現。見 D10。
- **每天有一段約 20 分鐘可以聽的時間**，語音版可以接受（P2）。
- **長期：** 從累積的回饋看出哪些方向值得專精。

---

## 決策紀錄

| # | 決定 | 理由 | 放棄的做法 |
|---|---|---|---|
| D1 | 系統的工作改成「每天推少量重要的」。成功的定義是「每天願意看、願意聽」，不是覆蓋率 | 上一版覆蓋越多，越沒人用 | 讓 AI 摘要全部文章 |
| D2 | 一則簡報五段、名額固定：成長・導讀 2 篇（3 個重點＋一個「問自己」）、大事最多 4 件（發生什麼 → 對你的影響）、快訊最多 5 則、論文歸納成 3–5 個研究方向、探索 1 則。**大事只寫得出「知道就好」的自動降成快訊**。金融移出 | 使用者看過樣本後的回饋：成長要細節、大事要濃縮、快訊可以多一點 | 每個領域各出幾張卡 |
| D3 | 交付走 Telegram，用現有的 **MyFirstTelegramClawBot**：沒填 `.env` 就讀它的 `config.json`（`bot_token`／`machine_owner_id`），跟 CloudServicesPlatform 同一個做法。情報桌**只送不收** | 使用者已經有這個 bot，通知也本來就關著；token 只存一份。收訊息是 ClawBot 的事，兩邊同時 `getUpdates` 會互相打斷 | 另開新 bot、LINE（LINE Notify 已在 2025 年 3 月停止）、Email |
| D4 | **跑在使用者自己的電腦上**：Windows 排程器 `Newsdesk-Daily` 每天 06:30 跑 `scripts\daily.ps1`，錯過的時段開機後補跑 | 程式本來就在這台電腦上，訂閱登入也在這裡；不需要另開私人 repo 或雲端服務 | 私人 repo＋GitHub Actions（原本的 D4）。這個 repo 是公開的，Actions 紀錄誰都看得到，所以真的要上雲端時一定要用私人 repo |
| D5 | AI 走現有的 Claude Code 訂閱（`newsdesk/vendor/claude_subscription.py`，來自 ClaudeLogin），模型固定 `claude-sonnet-5`（`NEWSDESK_DAILY_MODEL`），每則簡報有花費上限 | 使用者的決定：整理資料用 Sonnet 就夠，不另外申請 API key | API key＋Console 每月上限（原本的 D5） |
| D6 | 選材改成兩段式漏斗：先把當天所有標題交給模型，合併成事件、依興趣檔分段挑選，只對挑中的幾篇讀內文 | 先便宜地看全部，再花錢細讀少數 | 沿用 `_weight()` 抽樣 |
| D7 | 來源：停用 `yahoo_tw`、`itchio_new`、整個 `finance` 類、`guardian_world`、`aljazeera`、`npr_world`；國際留中央社、風傳媒、BBC。**arXiv 保留**，拿來做「論文最近在研究什麼」 | 四個來源佔 59%，而且跟使用者要的內容無關；論文是使用者看過樣本後說想要的 | 全部保留，再靠 AI 過濾 |
| D8 | 個人化訊號之後來自 Telegram 回饋（👍／👎、`/missed` 回報漏掉的大事）。**但 ClawBot 自己在收訊息**，情報桌不能再 `getUpdates`。P3 要在兩條路之間選：在 ClawBot 加一個轉交回饋的指令，或另開一個只給情報桌的 bot | 使用者不會打開 UI 評分；按一下是唯一實際的回饋方式 | 在本機 UI 評分 |
| D9 | 分支二（對外內容、影片）暫停。重啟條件見關卡 C1；重啟的話，優先做「自己作品的開發日誌」，不做全自動 AI 主播 | 見下方「分支二」 | 自動生成新聞影片上傳 |
| D11 | **交付解耦（2026-10-03，取代 D3／D4 的做法）**：情報桌不碰 Telegram，只提供 CLI：`daily --json`（產出內容與編號）、`daily-items`（有哪幾則、哪些還沒回饋）、`feedback`（收回饋，也吃 stdin 的一包 JSON）。ClawBot 用它自己的 routine（`/routine_add 06:30 /news_daily`）呼叫，拿到 JSON 自己決定怎麼送、怎麼問 | 每個專案都自己放一份 bot token、自己寫一個收發器，東西會散得到處都是、也沒人管得動。token 只存一份、互動只有一個地方做；ClawBot 本來就是「一直開著的 agent host」，排程、按鈕、表單、AI 助理都已經有了 | 情報桌自己送（原本的 D3）、Windows 工作排程器 `Newsdesk-Daily`（原本的 D4）。另一條沒選的是讓情報桌推進 ClawBot 的本機 HTTP 入口（127.0.0.1:8765）——那是給「隨時會發生的事件」用的，每日簡報的時間是排程決定的，拉比推簡單 |
| D12 | **回饋分四個軸，不是一個 👍／👎**：想多看（like）／沒興趣（topic）／不夠重要（importance）／沒寫好（craft）。整則簡報另有一個整體評價，再加「漏掉了」與自由文字。**craft 完全不影響選材**，只進品質報表 | 「題材我最愛但摘要寫得很爛」如果只能按 👎，系統會從此不再推他最愛的題材——這正是 D10 要防的收窄，而且是自己造成的。使用者明確說過：文章寫得好不好見仁見智，先收集、不要劇烈改動 | 單一的 👍／👎；也沒有做分數模型或訓練（使用者說過推薦系統先不要做那麼複雜） |
| D13 | **回饋怎麼生效**：淡化＝超過時間窗就不出現在 prompt 裡（負面 30 天、正面 60 天），不是算權重；進 prompt 時明寫「傾向參考、不是硬規則、名額照舊填滿」；唯一的硬數字是來源配額（四週沒拿過 👍 又三個以上負評 → 配額降到三分之一，**不停用**）；探索那一則不受任何回饋影響，並優先挑最近沒出現過的來源 | 真正決定選材的是興趣檔（`data/profile.md`）這份自然語言，所以回饋的長期產物是「興趣檔的下一版」，不是權重。寫死會收窄，完全不用又學不到東西 | 照點擊率／分數排序；永久封殺某個題材或來源 |
| D14 | **逐則星等評分（2026-10-13）**：每一則「喜歡」「有用」各 1～5 顆星，加上可選的 ✂ 寫得不好與一句留言；評過可以再打開、再改，最後一次為準（整筆換掉，不跟上一次合併）。星星存在 `daily_ratings`，同時**換算成 D12 的軸**：喜歡 4–5 → like、1–2 → topic、3 或沒給 → 兩個都拿掉；有用 1–2 → importance、3–5 或沒給 → 拿掉；✂ → craft、沒勾 → 拿掉。「今天沒空看」只記時間（`daily_skips`），**沒有任何訊號**：等於沒有回覆，不進選材、不進報表、也不算回饋過，只留著之後看哪幾天忙 | 擁有者覺得一則一個單選太慢、評完也看不出哪些評過了（Telegram 那邊改成總表＋逐則評分）。星星比較好按，但它只是「輸入」：換算成軸之後，挑選、降配額、報表仍然只有一條路，D12（craft 不進選材）、D13（淡化、傾向不是規則）原封不動。**3 顆星是普通、不給方向**——只有兩端是有意義的表態，中間也算方向的話，隨手按的 3 顆星會慢慢把題材推來推去（D10 要防的）。有用只在低分時有作用，因為 importance 本來就只有負向；高分的「有用」先存著，之後分析用。沒空看不當負評：沒看就不知道好不好，當成訊號只會把忙的那幾天的題材壓下去 | 把星星加權成分數（D13 已經放棄分數模型）；原始星星用 `rate_like` 之類的軸塞進 `daily_feedback`（每一支讀它的查詢都得記得濾掉，漏一次就污染選材）；把「沒空看」當成整天的負評 |
| D10 | **對抗「越推越窄」**：各段名額固定，少看的那一類也不會消失；每天一則「探索」刻意往外挑；之後加回饋時，👎 會隨時間淡化、不會永久封殺（要封殺得明講）；興趣檔（明說的目標）優先於點擊（行為）；每月列一次「最近被壓下去的主題」 | 使用者點出推薦系統最大的缺點：少看的題材會越來越少出現，最後完全消失 | 純粹照點擊率排序 |

### 還沒決定的

- 語音版用什麼聲音、什麼服務（P2 再說；候選是 Azure 的台灣中文聲音，免費方案每月 50 萬字）
- 回饋走 ClawBot 還是另開一個 bot（P3，見 D8）

---

## 現在的架構（第一版，已上線）

```
ClawBot 的 routine，每天 06:30（＋12:00 補跑，--once-per-day 讓跑過的那天是空操作）
  └─ /news_daily → JobRunner → python -m newsdesk.cli daily --json --once-per-day
       ├─ 1. fetch      抓一輪新標題（不抓全文，快）
       ├─ 2. candidates 從資料庫撈候選：大事／快訊／論文看 26 小時、成長類看 7 天；
       │                只收啟用中的來源；推過的不再撈（成長 30 天、其他 3 天）；
       │                同一來源同一類最多 20 則，論文最多 120 篇
       ├─ 3. triage     全部標題一次交給 Claude（structured output），分段挑選。
       │                prompt 帶上淡化過的回饋傾向（D13）
       ├─ 4. read       只對挑中的幾篇讀內文；成長類沒封存全文就當場抓一次
       ├─ 5. compose    Claude 寫成簡報（成長的 3 個重點與問自己、大事的影響）
       ├─ 6. record     編號寫進 daily_items／daily_positions；全文存 data\daily\YYYY-MM-DD.txt
       └─ 7. 回一行 JSON：{ok, day, blocks, items, cost_usd}
  └─ ClawBot 把 blocks 一則一則送出，每則掛上回饋按鈕
       └─ 使用者按按鈕／打 /news_fb／跟 agent 說 → newsdesk.cli feedback --json
```

程式在 [newsdesk/daily.py](../newsdesk/daily.py)、[newsdesk/feedback.py](../newsdesk/feedback.py)。
AI 只能引用這一批裡真的存在的文章編號，指不到的、放錯段的、重複的一律丟掉。
AI 失敗時 `ok=false` 帶一句原因，由 ClawBot 決定怎麼告訴使用者——情報桌不會自己發訊息。

常用指令：

```powershell
python -m newsdesk.cli daily --dry-run        # 只印出來，不記錄（還是會呼叫 AI）
python -m newsdesk.cli daily --json           # bot 吃的格式（最後一行是 JSON）
python -m newsdesk.cli daily-items --pending   # 今天哪幾則還沒回饋
python -m newsdesk.cli feedback --item 3 --like 4 --useful 2   # 星等（D14）
python -m newsdesk.cli feedback --item 3 --vote no-interest    # 舊的單選
python -m newsdesk.cli feedback --skip         # 今天沒空看
python -m newsdesk.cli feedback-report         # 來源體檢、寫得不好的清單、留言
```

回饋的四個軸與選項文案都由情報桌定義（`feedback.VOTES`／`OVERALL`），`daily-items`
的輸出裡就有 `vote_options`：介面端照著畫按鈕就好，文案不用在兩邊各維護一份。

給 ClawBot 的約定（`--json`，印一行 JSON；欄位只加不改，舊的 `votes` 照樣收）：

```jsonc
// daily-items --day 2026-10-13 --json
{"ok": true, "day": "2026-10-13",
 "items": [{"position": 3, "section": "quick", "title": "…", "article_ids": [812],
            "feedback": [{"axis": "like", "value": "good", "note": ""}],   // 換算之後的軸
            "rating": {"like": 4, "useful": 2, "craft": false, "note": "",   // 沒評過是 null
                       "at": "2026-10-13T00:12:34+00:00"},                  // 最後一次評的時間
            "answered": true}],          // 評過星等，或按過舊的 👍／🚫
 "pending": [1, 2], "overall": null, "notes": [], "missed": [],
 "skipped_at": null,                     // 最後一次按「今天沒空看」的時間
 "vote_options": [...], "overall_options": [...]}

// feedback --stdin --json 收的一包（每個欄位都可以省略）
{"day": "2026-10-13",
 "ratings": [{"item": 3, "like": 4, "useful": 2, "craft": false, "note": ""}],
 "skip": true,
 "votes": [{"item": 5, "vote": "good", "note": ""}],
 "overall": "ok", "note": "…", "missed": ["…"]}
// 回 {ok, day, saved, unknown, pending, items}；items 的樣子同上。
// like／useful 只收 1～5 的整數或 null；四樣（星星、craft=true、留言）都沒給、或值不合格，
// 回 {"ok": false, "reason": "…"}，整包一筆都不寫。同一包裡 votes 先寫、ratings 後寫。
```

---

## 做到哪裡了

### P0 定案與清理 —— 完成（2026-09-22）

- [x] 停用十個大量或不需要的來源（D7）
- [x] 興趣檔第一版：`data/profile.md`（不進版控）
- [x] Telegram：沿用 ClawBot，不用新建 bot
- [x] AI：沿用訂閱，不用申請 API key

### P1 每日文字簡報 —— 建置完成，驗證中

- [x] 候選、兩段式挑選與寫稿、Telegram 送出、紀錄（`daily.py`、`telegram.py`、`cli daily`）
- [x] 排程：`scripts\daily.ps1`、`schedule.ps1 -Job daily`，已註冊每天 06:30
- [x] 測試：`tests/test_smoke.py` 的「每日簡報」一段，不連網、不花錢（全套 115 項）
- [x] 第一則真的簡報已送出（9/22，534 篇候選，US$0.23）
- [ ] 連跑 7 天，不加功能，只修穩定性

**G1（9/29）：** 連續 7 天、早上自動送達；每則有來源連結；每天 ≤ US$0.30（訂閱的等值金額）。

試跑時修掉的問題（都有對應的 commit）：成長導讀的重點對不上編號而遺失；顯示的模型
一律是預設值；大事挑進選舉民調與媒體糾紛；戰爭兩個通訊社佔掉大事兩成的候選；
大事的影響寫「知道就好，但……」躲過降級規則。

### P2 語音版（9/30 至 10/20）

- [ ] 語音稿：口語、約 10 分鐘，不是照唸文字版
- [ ] 文字轉語音（候選：Azure 台灣中文聲音）→ mp3，用 Telegram `sendAudio` 送
- [ ] 「聽了沒」的紀錄方式要跟 P3 的回饋一起決定（ClawBot 在收訊息，見 D8）

**G2（10/20）：** 試聽兩週，每週至少 3 天有聽。沒過就關掉語音、只留文字（省錢，不算失敗）。

### P3 回饋與來源調校（10/7 至 10/26，和試聽期重疊）

- [x] 決定回饋走 ClawBot，不另開 bot（D8 → D11）
- [x] 四個軸的回饋對回編號；回報漏掉的、自由文字（D12）
- [x] 回饋進挑選：淡化的傾向、來源降配額、探索不受影響（D13）
- [x] ClawBot 那邊的 `/news_daily`、`/news_fb`、`/news_report` 與回饋面板
      （已併進它的 `master-init`）
- [x] 切換排程：Windows 的 `Newsdesk-Daily` 已移除（2026-10-04），改成 ClawBot 的
      `/routine_add 06:30 /news_daily quiet` ＋ 12:00 補跑
- [x] 逐則星等評分（喜歡／有用）、評過可以再改、今天沒空看：情報桌這邊的資料與 CLI（D14）
- [ ] ClawBot 的 `/news_fb` 改成總表（1～N＋今天沒空看）＋逐則評分，接上 `ratings`／`skip`
- [ ] 來源體檢：四週沒拿過 👍 的來源降級；補成長類來源（照
      [docs/fast_prompt/add_source.md](fast_prompt/add_source.md) 實際連線驗證；候選有
      商業周刊、天下、遠見、經理人、換日線、閱讀前哨站，幾個已知沒有公開 feed）

**G3（10/26）：** 評過的項目裡 👍 至少三分之一；最近兩週沒有漏掉的大事。

### P4 週報：成長與機會（10/27 至 12/22）

- [ ] 每週日：本週 👍 回顧，加上反覆出現的主題
- [ ] 機會雷達：把本週的訊號對照興趣檔裡的技能與目標
- [ ] 每月一次：「實際在意的是什麼」，以及「最近被壓下去的主題」（D10）

**G4（12/22）：** 使用者說得出一個「因為簡報而做的決定或改變的想法」，或是「停掉會想念」。

### 之後再說

- 本機整理台的選材改用同一套標題分流，取代 `_weight()`
- 電腦常常不在早上開著的話，才把每日簡報搬上雲端（一定要用私人 repo，見 D4）

---

## 關卡總表

| 關卡 | 日期 | 過關條件 | 怎麼量 | 沒過就 |
|---|---|---|---|---|
| G0 | 2026-09-22 | 已完成 | — | — |
| G1 | 2026-09-29 | 連續 7 天早上自動送達、每天 ≤ US$0.30 | `meta.daily_runs`、ClawBot 的 `data/jobs` log | 只修穩定性，不加功能 |
| G2 | 2026-10-20 | 兩週內每週至少 3 天有聽 | 回饋紀錄 | 關掉語音 |
| G3 | 2026-10-26 | 👍 ≥ 1/3、兩週內沒漏大事 | 回饋紀錄 | 調興趣檔與來源，再跑兩週 |
| G4 | 2026-12-22 | 影響過一個決定，或停掉會想念 | 使用者自評 | 降成週報，或停掉 |
| C1 | 2027-01-04 | G1–G4 全過，而且使用者主動想做分支二 | 使用者自評 | 不重啟 |
| G5 | 2027-02-08 | 4 集準時做完（每週 ≤ 2 小時）、平均觀看比例 ≥ 35%、曝光點閱率 ≥ 4%（參考值） | YouTube 數據分析 | 停，或只當興趣 |
| G6 | 2027-04-05 | 用 12 週的趨勢往後推，12 個月內能不能到使用者設定的收益門檻（記在私人筆記） | YouTube 數據分析＋試算 | 停，或只當興趣 |

---

## 成本

走訂閱額度，不是按量付費；下面是 Claude Code 回報的等值金額。

| 日期 | 候選 | 挑選 | 寫稿 | 合計 | 備註 |
|---|---|---|---|---|---|
| 9/22 第一次試跑 | 712 | — | — | $0.33 | 還沒有來源上限 |
| 9/22 第二次試跑 | 531 | $0.19 | $0.08 | $0.28 | 加了來源上限 |
| 9/22 第一則真的送出 | 534 | $0.17 | $0.06 | $0.23 | 標題照來源分組 |

大約每月 US$7 的等值額度。挑選那一段佔七成，要再省就從那裡下手：
換更小的模型做挑選、或再壓低送出的標題數。每次執行的花費記在 `meta.daily_runs`。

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

- **ClawBot 要開著。** 這是 D11 換來的代價：Windows 工作排程器「錯過的時段開機後會補跑」，
  ClawBot 的 routine 是比對「現在幾點幾分」，06:30 沒開就不會補。所以排兩個時段
  （06:30、12:00）＋`--once-per-day`：跑過的那天第二次是空操作、不花錢。
- **訂閱額度用完**時簡報產生不了；`ok=false` 帶原因，由 ClawBot 告訴使用者，不會默默少一天。
- **舊的簡報沒有 `daily_positions`**（這張表是 2026-10-03 才加的），所以 10/3 之前那幾天
  `daily-items` 查不到標題、不能回饋。不補舊資料：回饋本來就是當天的事。
- 有些網站擋全文抓取。成長類抓不到全文時只能用 feed 摘要，重點會比較少。
- 論文的篇數是 AI 估的，顯示成「約 N 篇」。
- 推給自己看屬於私人使用；如果之後要分享給別人，只能用自己寫的文字。

---

## 參考

- [docs/reading_method.md](reading_method.md)：半衰期、回饋迴路。這次的設計沿用它的原則。
- [README](../README.md)：整理台、抓取流程與每日簡報的用法。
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
