#!/usr/bin/env python3
"""啟動情報桌。

    python run.py

然後打開 http://127.0.0.1:5111
"""

from __future__ import annotations

import sys
import webbrowser
from threading import Timer

from newsdesk import config, console, scheduler
from newsdesk.web import create_app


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
    print(f"  AI 摘要：{'開啟（' + config.AI_MODEL + '）' if config.AI_ENABLED else '關閉（沒設 ANTHROPIC_API_KEY）'}")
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
