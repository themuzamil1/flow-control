#!/usr/bin/env python3
"""Starts Flow Control if it is not running, then opens its window.

    pythonw launch.py               # the desktop icon
    pythonw launch.py --background  # Windows sign-in: start it, open no window
"""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
FLOW = APP.parent
PORT = int(os.environ.get("FLOW_CONTROL_CONSOLE_PORT") or 8700)
URL = f"http://127.0.0.1:{PORT}/"
STATE = Path(
    os.environ.get("FLOW_CONTROL_STATE")
    or (Path.home() / ".flow-control")
)
LOG = STATE / "flow-control.log"
CHROME = [
    os.environ.get("FLOW_MCP_CHROME") or "",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]
NO_WINDOW = 0x08000000  # its console stays hidden, and so do the tools it runs
NEW_GROUP = 0x00000200


def running():
    try:
        with urllib.request.urlopen(URL, timeout=2) as res:
            return b"Flow Control" in res.read(2000)
    except OSError:
        return False


def start():
    STATE.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 1_000_000:
        LOG.replace(LOG.with_suffix(".old.log"))
    python = Path(sys.executable).with_name("python.exe")
    with open(LOG, "a", encoding="utf-8") as log:
        subprocess.Popen([str(python), str(FLOW / "console.py")], cwd=str(FLOW), stdin=subprocess.DEVNULL, stdout=log,
                         stderr=subprocess.STDOUT, creationflags=NO_WINDOW | NEW_GROUP, close_fds=True,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    for _ in range(40):
        if running():
            return True
        time.sleep(0.5)
    return False


def complain(text):
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "Flow Control", 0x10)


def open_window():
    chrome = next((c for c in CHROME if c and os.path.exists(c)), None)
    if not chrome:
        return complain(f"Google Chrome was not found. Open {URL} in your browser.")
    profile = STATE / "control-window"  # its own window, apart from everyday Chrome and every Flow account
    subprocess.Popen([chrome, f"--app={URL}", f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--window-size=1440,920"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def main():
    if not running() and not start():
        return complain(f"Flow Control could not start. Details are in {LOG}") or 1
    if "--background" not in sys.argv:
        open_window()
    return 0


if __name__ == "__main__":
    sys.exit(main())
