# CLAUDE.md

情報桌（newsdesk）：跑在本機的個人情報系統。接下來的方向、決策與任務清單在
[docs/handoff.md](docs/handoff.md)，動手前先讀。

- **這個 repo 是公開的。** 不要把個人資料、閱讀紀錄、興趣檔、收益目標、API 金鑰寫進
  repo。那些放在私人 repo（每日推播）或本機的 `data/`、`.env`。
- `data/` 是使用者的私人資料（SQLite），不進版控。分析時用唯讀連線
  （`sqlite3.connect("file:...?mode=ro", uri=True)`）。
- commit 要小、單一目的，只在使用者要求時才 commit。
- 文件、註解、commit 訊息用繁體中文，跟現有的程式碼一致。
