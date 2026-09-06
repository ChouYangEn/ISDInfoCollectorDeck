#!/usr/bin/env bash
# 給 cron 用的抓取腳本。
#
#   crontab -e
#   0 7,19 * * * /你的路徑/newsdesk/scripts/fetch.sh
#
# 這樣就算你好幾天沒開瀏覽器，資料還是每天都有抓下來。

set -euo pipefail
cd "$(dirname "$0")/.."

# 有 .env 就載進來（cron 的環境變數很乾淨，什麼都沒有）
if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

mkdir -p data
exec python3 -m newsdesk.cli fetch >> data/fetch.log 2>&1
