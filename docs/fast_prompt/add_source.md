# 快速接入：新增一個資訊來源

> **怎麼用**：在 Claude Code 裡貼上網址，同時 `@docs/fast_prompt/add_source.md`。
>
> ```
> https://www.example.com/some-article  @docs/fast_prompt/add_source.md
> ```
>
> 可以一次貼好幾個，也可以只給首頁網址。剩下的照這份文件做完。

---

## 你的任務

把使用者給的網址變成 `config/sources.yaml` 裡一筆**已驗證可用**的來源，
並且實際抓一輪確認有東西進來。

**不要問使用者「這是什麼分類」「要不要抓全文」這種你自己查得出來的問題。**
自己判斷、寫下來、最後在回報裡說明你為什麼這樣判斷。真的有兩種合理解讀
才問（例如同一個站有「全站」與「某分類」兩個 feed，不知道要哪個）。

---

## 步驟 1 · 判斷來源型態（kind）

| 給的網址長這樣 | kind | url 欄位要填 |
|---|---|---|
| 一般網站、部落格、新聞站 | `rss` | feed 的完整網址（**不是**首頁網址） |
| `reddit.com/r/某某` | `reddit` | 只填版名，例如 `LocalLLaMA` |
| `news.ycombinator.com` | `hackernews` | `frontpage` |
| 找不到 feed，或內容在付費牆後面 | `manual` | 要點開的網址（左欄會列成書籤，程式不去抓） |

---

## 步驟 2 · 找出 feed 網址，並且真的連連看

**不要用猜的，也不要憑印象填。** 這個專案裡曾經有 8 個來源是憑印象填的，
後來全部 404。一律實測。

### 2a. 找候選網址

依序試，第一個成功的就用：

1. 首頁 HTML 裡的 `<link rel="alternate" type="application/rss+xml" href="...">`
   —— 這是最可靠的來源，站方自己宣告的。
2. 常見路徑：`/feed`、`/feed/`、`/rss`、`/rss.xml`、`/atom.xml`、`/index.xml`、
   `/feed/rss`、`/rss/all.xml`
3. 站上的「RSS 訂閱」頁面（常在頁尾）。注意：**那個頁面本身通常是 HTML，
   不是 feed**，要從裡面挑出真正的 feed 連結。風傳媒、商業周刊都是這樣。
4. WordPress 站：`/?feed=rss2`
5. Medium 上的出版品：`https://medium.com/feed/出版品名稱`

### 2b. 驗證（一定要跑）

把候選網址填進去跑這段。可以一次驗好幾個：

```python
import datetime, requests, feedparser
from dateutil import parser as dp

UA = 'newsdesk/1.0 (personal reading archive; single user; contact: local)'
NOW = datetime.datetime.now(datetime.timezone.utc)

CANDIDATES = [
    'https://example.com/feed/',
    'https://example.com/rss.xml',
]

for url in CANDIDATES:
    try:
        r = requests.get(url, headers={'User-Agent': UA}, timeout=25)
    except Exception as e:
        print(f'{type(e).__name__:20} {url}')
        continue
    p = feedparser.parse(r.content)
    newest = None
    for e in p.entries:
        raw = e.get('published') or e.get('updated')
        if not raw:
            continue
        try:
            d = dp.parse(raw)
        except Exception:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        newest = d if newest is None or d > newest else newest
    age = f'{(NOW - newest).days}d' if newest else '無日期'
    print(f'{r.status_code:<4} ver={p.version or "-":<7} n={len(p.entries):<4} '
          f'newest={age:<8} {url}')
    if p.entries:
        print(f'      標題範例：{p.entries[0].get("title", "")[:60]}')
```

用 `.venv\Scripts\python.exe` 跑（Windows）或 `.venv/bin/python`（macOS / Linux）。

### 2c. 怎麼讀結果

| 看到 | 意思 | 怎麼辦 |
|---|---|---|
| `200 ver=rss20 n=20` | 正常的 feed | ✅ 用這個 |
| `200 ver=atom10 n=25` | 正常的 Atom feed | ✅ 用這個 |
| `404` | 網址錯或已經搬家 | 換下一個候選 |
| `403` | 對方擋機器人 | 試別的網域（例：`physics.aps.org` 擋，`feeds.aps.org` 不擋） |
| `200 ver=- n=0` | **回的是 HTML，不是 feed** | 這通常是「RSS 訂閱說明頁」，進去挑真正的連結 |
| `200 ver=rss20 n=0` | 合法但目前是空的 | 不是壞掉。arXiv 週末不出刊就長這樣，可以收 |

---

## 步驟 3 · 判斷值不值得收

看 `newest`（最新一篇多舊）：

| newest | 判斷 |
|---|---|
| ≤ 14 天 | 正常收 |
| 15 ～ 120 天 | 低產量但還活著（例如 Y Combinator Blog）。收，在 `note` 註明更新慢 |
| > 180 天 | 停更了。**不要收成 rss**，改 `kind: manual` 或直接不加，並在回報裡說明 |
| `無日期` | feed 沒給日期。可以收，但要知道 `MAX_ARTICLE_AGE_DAYS` 對它無效，整份會被吃進來一次 |

> 為什麼在意這個：`NEWSDESK_MAX_ARTICLE_AGE_DAYS` 預設 14 天，比這更舊的
> 文章不會收。所以一個三個月沒更新的 feed 加進去也是永遠 0 筆，只會在
> 左欄多一列看起來像壞掉的東西。

---

## 步驟 4 · 決定欄位

```yaml
  - key: my_source        # 必填。小寫英數與底線，全域唯一。
                          # 改 key 等於換一個新來源，舊文章會留著但變孤兒，所以一開始就取好。
    name: 顯示名稱          # 左欄看到的名字。中文站用中文，英文站用原名。
    category: tech        # 見下表。填不在表裡的會被設定檔驗證擋下來。
    kind: rss
    url: https://example.com/feed/
    home_url: https://example.com/   # 選填，UI 會連過去
    lang: zh-TW           # zh-TW 或 en。AI 摘要會參考。
    full_text: true       # 見下方說明
    note: 給自己看的備註     # 選填但強烈建議：寫下你為什麼選這個網址
```

### category 只能是這八個

| key | 顯示 |
|---|---|
| `tech` | 科技 |
| `ai` | AI 發展 |
| `finance` | 金融財經 |
| `chips` | 半導體 |
| `world` | 國際快訊 |
| `startup` | 創業思維 |
| `science` | 物理與數學 |
| `gaming` | 遊戲產業 |

要新增分類得改 `newsdesk/config.py` 的 `CATEGORIES`，順序就是分頁順序。
**除非使用者明講，否則不要自己加分類** —— 選一個最接近的就好。

### full_text 怎麼決定

| 情況 | full_text | 為什麼 |
|---|---|---|
| 一般新聞站、部落格 | `true` | feed 通常只有摘要，要去原站抓正文才有東西可讀可搜 |
| arXiv 之類的論文 feed | `false` | 摘要就夠了，正文是 PDF 抓不到 |
| Reddit | `false` | 貼文內容 feed 已經給了 |
| 已知有付費牆 | `true` + note 註明 | 抓得到前段也好過沒有 |

---

## 步驟 5 · 寫進設定檔

程式優先讀 `config/sources.yaml`，沒有才讀 `config/sources.default.yaml`。

**不要改 `sources.default.yaml`**（那是出廠設定）。第一次的話先複製：

```powershell
Copy-Item config\sources.default.yaml config\sources.yaml   # PowerShell
```
```bash
cp config/sources.default.yaml config/sources.yaml           # bash
```

然後把新來源插進**對應分類那一段的結尾**，不要隨便丟在檔案最後 ——
這個檔案是照分類分區塊的，順序就是左欄的顯示順序。

---

## 步驟 6 · 實際抓一輪確認

```powershell
.venv\Scripts\python.exe -m newsdesk.cli fetch --source 你的key
.venv\Scripts\python.exe -m newsdesk.cli stats
```

`fetch` 要看到「來源：1 成功／0 失敗」而且「新文章：N 篇」N > 0。

如果 N = 0 但來源成功，去確認是不是所有文章都超過 14 天 —— 回到步驟 3 重新判斷。

改完整份設定檔也可以全部測一遍：

```powershell
.venv\Scripts\python.exe -m newsdesk.cli doctor
```

> `doctor` 顯示 `ok — 0 筆` 不是壞掉，那是合法但目前空的 feed。
> 真正要修的是標紅的那些。

---

## 步驟 7 · 回報格式

做完之後，用這個格式回報，不要只說「加好了」：

```
已加入 2 個來源：

  key            分類    kind   驗證結果
  ─────────────────────────────────────────────────
  economist      world   rss    200 / 20 筆 / 最新 0 天前 / 實抓 12 篇
  某某雜誌        finance manual —— 全站沒有公開 feed，列成書籤

判斷說明：
  - economist：首頁的 <link rel=alternate> 直接給了 feed，用那個。
    full_text: true，因為 feed 只有兩行摘要。
  - 某某雜誌：試過 /feed /rss /rss.xml 全部 404，首頁也沒有宣告 feed，
    改成 manual 書籤。

檔案：config/sources.yaml（第 118-127 行）
```

---

## 常見狀況速查

| 狀況 | 處理 |
|---|---|
| 網址是一篇文章，不是首頁 | 自己往上找到網站根目錄，再從那裡找 feed |
| 同一站有全站與分類 feed | 分類 feed 通常更好（雜訊少）。真的不確定就問使用者 |
| feed 一次吐 800 筆 | 正常，抓取器只取前 40 筆，14 天以外的也會被濾掉 |
| 中國／台灣媒體常常沒有 RSS | 不要硬湊。列成 `manual` 書籤是體面的答案 |
| 想加 Discord / Threads / IG | 做不到，原因見 README 的「Discord / Threads / IG」那節 |
| Reddit 一直 429 | 未登入的 Reddit 以 IP 限流。subreddit 不要超過 2～3 個 |

---

## 絕對不要做的事

- **不要沒驗證就寫進設定檔。** 憑印象填的網址有很高機率是 404。
- **不要改 `config/sources.default.yaml`。** 使用者的設定放 `sources.yaml`。
- **不要為了讓 doctor 全綠而把來源設成 `enabled: false` 就當作做完了。**
  要嘛找到能用的網址，要嘛誠實回報找不到。
- **不要新增 `newsdesk/config.py` 裡沒有的 category。** 設定檔的驗證會擋，
  而且分頁列也不會出現。
- **不要動 `key` 已經存在的來源**（除非使用者要求）。改 key 會讓舊文章變孤兒。
