#!/usr/bin/env python3
"""啟動情報桌。

    python run.py

然後打開 http://127.0.0.1:5111
"""

from __future__ import annotations

import sys
import webbrowser
from threading import Timer

from newsdesk import ai, config, console, scheduler
from newsdesk.web import create_app


def _ai_status() -> str:
    if ai.available():
        return f"開啟（{config.AI_AUTH}／{config.AI_MODEL}）"
    if config.AI_ENABLED:
        return "關閉（找不到官方 Claude Code，見 README「AI 功能」）"
    return "關閉（NEWSDESK_AI_AUTH=off）"


def main() -> int:
    console.setup()
    app = create_app()
    url = f"http://{config.HOST}:{config.PORT}"

    scheduler.start()

    print()
    print("  情報桌已啟動")
    print(f"  → {url}")
    print()
    print(f"  資料存在：{config.DB_PATH}")
    print(f"  AI 摘要：{_ai_status()}")
    print("  結束請按 Ctrl+C")
    print()

    if "--no-browser" not in sys.argv:
        Timer(1.2, lambda: webbrowser.open(url)).start()

    try:
        # debug=False：開著 reloader 會讓背景排程 thread 跑兩份
        app.run(host=config.HOST, port=config.PORT, debug=False, threaded=True)
    except KeyboardInterrupt:
        pass
    finally:
        scheduler.stop()
        print("\n  收工。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
