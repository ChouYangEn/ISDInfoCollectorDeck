# Changelog

格式參考 [Keep a Changelog 1.1.0](https://keepachangelog.com/zh-TW/1.1.0/)，版號遵循 [SemVer 2.0.0](https://semver.org/lang/zh-TW/)。
規則全文：全域 `knowledge/conventions/versioning.md`。小改動只動版本號與這份檔案、不打 tag；只有 release 才打 annotated tag `vX.Y.Z`。

## [Unreleased]

## [1.0.0] - 2026-11-12

### Added
- 導入版本號系統（版本來源：`VERSION`；既有 tag `v1` 視為 1.0.0（不重打 tag））。以 1.0.0 作為基準版本；此前的歷史不逐版回溯，見 `git log`（共 74 個 commit，第一個在 2026-09-05）。

## 導入前的近期歷史（自 git log 擷取，僅供參考，非正式版本）

- 2026-10-13 docs(feedback): 記下星等評分的換算規則（D14）與給 ClawBot 的 JSON 約定
- 2026-10-13 feat(cli): daily-items 畫出星等；feedback 加 --like／--useful／--craft／--skip
- 2026-10-13 feat(feedback): 逐則星等評分（喜歡／有用）、今天沒空看，評過可以再改
- 2026-10-13 chore(gitignore): 忽略 _inbox/ 工作單佇列
- 2026-10-04 docs(env): .env.example 不再教人填 Telegram 設定
- 2026-10-04 docs(handoff): 排程已切到 ClawBot，Windows 的 Newsdesk-Daily 已移除
- 2026-10-04 feat(feedback): vote_options 帶上 axis
- 2026-10-03 feat(daily): JSON 也給純文字版的分段
- 2026-10-03 docs: 記下交付解耦與回饋設計（D11–D13）
- 2026-10-03 feat(daily): 回饋進挑選——傾向而非規則
- 2026-10-03 feat(feedback): 分軸的回饋，以及給挑選用的淡化訊號
- 2026-10-03 refactor(daily): 簡報只產出內容，不再自己送 Telegram
- 2026-09-22 docs(readme): 補上每日簡報
- 2026-09-22 docs: CLAUDE.md 拿掉「私人 repo」，補上每日簡報會真的送出的提醒
- 2026-09-22 docs(handoff): 依使用者回饋修訂決策，記下第一版已上線
