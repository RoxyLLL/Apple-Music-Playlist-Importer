#!/usr/bin/env python3
"""
Executable entry point for Apple Music Playlist Importer.
When double-clicked (no CLI arguments), launches the desktop Web UI automatically.
When run with CLI arguments, delegates to the CLI commands.
"""

import os
import sys
from pathlib import Path

# Ensure stdout and stderr exist even in --noconsole mode
if sys.stdin is None:
    try:
        sys.stdin = open(os.devnull, "r", encoding="utf-8")
    except Exception:
        pass
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Ensure correct path
if getattr(sys, "frozen", False):
    app_root = Path(sys._MEIPASS)
else:
    app_root = Path(__file__).parent

sys.path.insert(0, str(app_root))

from applemusic.cli import app, start_web

def _find_available_port(start_port: int = 8000, max_attempts: int = 20) -> int:
    import socket
    for p in range(start_port, start_port + max_attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start_port


if __name__ == "__main__":
    if len(sys.argv) <= 1:
        # Double clicked: directly start the desktop GUI app window!
        port = _find_available_port(8000)
        try:
            start_web(host="127.0.0.1", port=port, open_browser=True, app_mode=True)
        except Exception as err:
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, f"启动本地界面失败: {err}", "Apple Music Importer 错误", 0x10)
            except Exception:
                pass
    else:
        # CLI invocation: run typer CLI
        app()
