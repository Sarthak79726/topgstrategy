import os
import sys
import time
import json
from pathlib import Path
from .utils.logger import LOGS_DIR, logger
from .status import is_pid_running

LOCK_FILE_PATH = LOGS_DIR / "bot.lock"
STOP_SIGNAL_PATH = LOGS_DIR / "stop.signal"
STARTUP_LOG = LOGS_DIR / "startup.log"


def stop_bot():
    print("=" * 66)
    print("      TopGStrategy MT5 Automated Trading Bot - Stopper            ")
    print("=" * 66)

    if not LOCK_FILE_PATH.exists():
        print("[INFO] No active lock file found. Bot does not appear to be running.")
        if STOP_SIGNAL_PATH.exists():
            try:
                STOP_SIGNAL_PATH.unlink()
            except Exception:
                pass
        return

    pid = None
    try:
        with open(LOCK_FILE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        pid = data.get("pid")
    except Exception:
        pass

    if not pid or not is_pid_running(pid):
        print(f"[INFO] Bot process (PID {pid}) is not running. Removing stale lock file.")
        if LOCK_FILE_PATH.exists():
            try:
                LOCK_FILE_PATH.unlink()
            except Exception:
                pass
        return

    print(f"Active bot process detected: PID {pid}")
    print("Sending graceful termination signal...")
    try:
        STOP_SIGNAL_PATH.write_text("stop\n", encoding="utf-8")
        with open(STARTUP_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().isoformat()}] Shutdown signal sent to PID {pid}\n")
    except Exception as e:
        print(f"Error creating stop signal: {e}")

    # Wait up to 10 seconds for graceful exit
    stopped = False
    for i in range(10):
        time.sleep(1.0)
        if not is_pid_running(pid):
            stopped = True
            break
        print(f"  Waiting for PID {pid} to terminate... ({i + 1}/10s)")

    if stopped:
        print(f"[SUCCESS] Bot process (PID {pid}) terminated gracefully.")
    else:
        print(f"[WARNING] Process did not exit within 10s. Forcibly terminating PID {pid}...")
        if sys.platform == "win32":
            os.system(f"taskkill /PID {pid} /T /F >nul 2>&1")
        else:
            try:
                os.kill(pid, 9)
            except Exception:
                pass
        time.sleep(1.0)
        if not is_pid_running(pid):
            print(f"[SUCCESS] Bot process (PID {pid}) terminated.")

    if LOCK_FILE_PATH.exists():
        try:
            LOCK_FILE_PATH.unlink()
        except Exception:
            pass
    if STOP_SIGNAL_PATH.exists():
        try:
            STOP_SIGNAL_PATH.unlink()
        except Exception:
            pass

    print("=" * 66)


if __name__ == "__main__":
    from datetime import datetime
    stop_bot()
