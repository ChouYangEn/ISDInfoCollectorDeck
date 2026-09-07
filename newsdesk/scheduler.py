"""背景自動抓取。

刻意不用 APScheduler / celery —— 這是本機單人工具，一條 daemon thread 就夠了，
少一個相依套件就少一個會壞的東西。

行為：程式開著的時候，每 AUTO_FETCH_MINUTES 分鐘抓一次。
設成 0 就完全關掉，只有你按「重新抓取」才會動。

如果你想要「電腦開著就抓，不用開瀏覽器」，排一個系統層級的定時工作更可靠
（Windows 用 scripts\schedule.ps1 註冊工作排程器），README 有寫。
"""

from __future__ import annotations

import threading
import time
import traceback

from . import config, db, pipeline

_thread: threading.Thread | None = None
_stop = threading.Event()


def _loop() -> None:
    interval = config.AUTO_FETCH_MINUTES * 60

    # 啟動後先等一下再抓第一次，讓網頁先開起來，不要一開就卡住
    if _stop.wait(20):
        return

    while not _stop.is_set():
        try:
            last = db.meta_get("last_fetch_at")
            should_fetch = True
            if last:
                from dateutil import parser as dp
                from datetime import datetime, timezone
                try:
                    elapsed = (datetime.now(timezone.utc) - dp.isoparse(last)).total_seconds()
                    should_fetch = elapsed >= interval
                except (ValueError, TypeError):
                    should_fetch = True

            if should_fetch and not pipeline.STATE.snapshot()["running"]:
                print(f"[排程] 開始自動抓取（每 {config.AUTO_FETCH_MINUTES} 分鐘）")
                report = pipeline.run()
                print(f"[排程] 完成：新文章 {report.new_articles} 篇，"
                      f"封存全文 {report.extracted} 篇，"
                      f"{report.sources_failed} 個來源失敗")
        except Exception:
            traceback.print_exc()

        # 每分鐘醒來看一次，這樣關閉程式時可以馬上退出
        _stop.wait(60)


def start() -> bool:
    global _thread
    if config.AUTO_FETCH_MINUTES <= 0:
        print("[排程] NEWSDESK_AUTO_FETCH_MINUTES=0，自動抓取關閉，只在你手動觸發時抓")
        return False
    if _thread and _thread.is_alive():
        return False
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="newsdesk-scheduler", daemon=True)
    _thread.start()
    print(f"[排程] 自動抓取已啟動，每 {config.AUTO_FETCH_MINUTES} 分鐘一次")
    return True


def stop() -> None:
    _stop.set()
