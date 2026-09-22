# CLAUDE.md

情報桌（newsdesk）：跑在本機的個人情報系統。接下來的方向、決策與任務清單在
[docs/handoff.md](docs/handoff.md)，動手前先讀。

- **這個 repo 是公開的。** 不要把個人資料、閱讀紀錄、興趣檔、收益目標、金鑰寫進
  repo。那些放在本機的 `data/`（興趣檔是 `data/profile.md`）與 `.env`。
- 每日簡報（`newsdesk/daily.py`）會真的呼叫 Claude、真的送 Telegram。試的時候用
  `python -m newsdesk.cli daily --dry-run`；測試已經把 Telegram 與 AI 都關掉了。
- `data/` 是使用者的私人資料（SQLite），不進版控。分析時用唯讀連線
  （`sqlite3.connect("file:...?mode=ro", uri=True)`）。
- commit 要小、單一目的，只在使用者要求時才 commit。
- 文件、註解、commit 訊息用繁體中文，跟現有的程式碼一致。
