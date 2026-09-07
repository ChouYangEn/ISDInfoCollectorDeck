"""終端機輸出的相容層。所有進入點（run.py、cli.py、測試）開頭都先呼叫 setup()。

為什麼需要這個檔案：

1. 編碼。
   繁體中文版 Windows 的主控台預設是 cp950。程式印中文沒問題，但只要出現
   一個 cp950 沒有的字元（✓、✗、→、—、⚠），Python 就丟 UnicodeEncodeError
   直接中斷 —— 不是印成亂碼，是整支程式當場死掉。
   這裡把 stdout/stderr 強制轉成 UTF-8，並且 errors="replace"，
   萬一還有漏網之魚也只會印成問號，不會把程式打斷。

2. 顏色。
   ANSI 色碼在 Windows Terminal、PowerShell 7 上沒問題，但舊的 conhost
   要先開 ENABLE_VIRTUAL_TERMINAL_PROCESSING 才認得，否則會直接把
   「\033[32m」這串字印出來，畫面反而更難看。
   開得起來就用彩色，開不起來就整組色碼換成空字串。
   輸出被導到檔案時（cron/工作排程器的 log）也一律不上色。

macOS / Linux 上這支檔案幾乎不做事，只是確保編碼是 UTF-8。
"""

from __future__ import annotations

import os
import sys

# 這些常數會在 setup() 裡依環境決定要不要清空。
# 匯入時先給預設值，讓 `from .console import GREEN` 在 setup() 之前也不會炸。
GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
DIM = "\033[2m"
BOLD = "\033[1m"
OFF = "\033[0m"

_done = False


def setup() -> None:
    """把終端機調成能安全輸出 UTF-8 的狀態。重複呼叫沒有副作用。"""
    global _done
    if _done:
        return
    _done = True

    _force_utf8()
    if not _colour_supported():
        _disable_colour()


def _force_utf8() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        # reconfigure 是 3.7+ 的 TextIOWrapper 方法。被重導到非文字物件
        # （例如 pytest 的 capture）時就沒有這個方法，跳過即可。
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _colour_supported() -> bool:
    # 有些工具鏈會設 NO_COLOR，尊重它
    if os.environ.get("NO_COLOR"):
        return False
    if not (getattr(sys.stdout, "isatty", None) and sys.stdout.isatty()):
        return False   # 導到檔案（例如排程的 fetch.log），色碼只會變垃圾
    if sys.platform != "win32":
        return True
    return _enable_windows_vt()


def _enable_windows_vt() -> bool:
    """對舊版 conhost 開啟 ANSI 支援。開不起來回 False。"""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)          # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        return bool(kernel32.SetConsoleMode(
            handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING))
    except Exception:
        return False


def _disable_colour() -> None:
    global GREEN, RED, YELLOW, DIM, BOLD, OFF
    GREEN = RED = YELLOW = DIM = BOLD = OFF = ""


__all__ = ["setup", "GREEN", "RED", "YELLOW", "DIM", "BOLD", "OFF"]
