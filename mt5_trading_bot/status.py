import os
import sys
import json
from pathlib import Path
from datetime import datetime, timezone

from .utils.logger import LOGS_DIR, BOT_LOG_PATH
from .mt5.discovery import is_terminal_running

LOCK_FILE_PATH = LOGS_DIR / "bot.lock"
STATUS_FILE_PATH = LOGS_DIR / "bot_status.json"


def is_pid_running(pid: int) -> bool:
    """Check if process with given PID is alive."""
    if not pid or pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            SYNCHRONIZE = 0x00100000
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False


def print_bot_status():
    """Print comprehensive status of MT5 terminal, bot process, and open positions."""
    print("=" * 66)
    print("      TopGStrategy MT5 Automated Trading Bot - System Status      ")
    print("=" * 66)

    # 1. MT5 Terminal Status
    mt5_running = is_terminal_running()
    print(f"MetaTrader 5 Terminal:   {'RUNNING (terminal64.exe)' if mt5_running else 'NOT RUNNING'}")

    # 2. Lock & Process Status
    bot_pid = None
    bot_running = False
    lock_info = {}

    if LOCK_FILE_PATH.exists():
        try:
            with open(LOCK_FILE_PATH, "r", encoding="utf-8") as f:
                lock_info = json.load(f)
            bot_pid = lock_info.get("pid")
            bot_running = is_pid_running(bot_pid) if bot_pid else False
        except Exception:
            pass

    status_str = f"RUNNING (PID {bot_pid})" if bot_running else "STOPPED"
    print(f"Python Bot Process:      {status_str}")

    # 3. Status JSON Information
    status_data = {}
    if STATUS_FILE_PATH.exists():
        try:
            with open(STATUS_FILE_PATH, "r", encoding="utf-8") as f:
                status_data = json.load(f)
        except Exception:
            pass

    if status_data:
        hb = status_data.get("last_heartbeat", "N/A")
        print(f"Last Bot Heartbeat:      {hb}")
        print(f"Execution Mode:          {status_data.get('execution_mode', 'N/A')} (Dry-Run: {status_data.get('dry_run', False)})")
        print(f"Connected Account:       {status_data.get('account', 'N/A')} on {status_data.get('server', 'N/A')}")
        if status_data.get("company"):
            print(f"Broker / Company:        {status_data.get('company')}")
        print(f"Account Balance:         ${status_data.get('balance', 0.0):.2f}")
        print(f"Account Equity:          ${status_data.get('equity', 0.0):.2f}")
        print(f"Monitored Symbol:        {status_data.get('symbol', 'N/A')} ({status_data.get('timeframe', 'M5')})")
        print(f"Trades Today:            {status_data.get('trades_today', 0)}")
        print(f"Consecutive Losses:      {status_data.get('consecutive_losses', 0)}")

        open_positions = status_data.get("open_positions", [])
        print(f"Open Positions Count:    {len(open_positions)}")
        if open_positions:
            print("-" * 66)
            print("Active Positions:")
            for p in open_positions:
                ticket = p.get("ticket")
                p_type = p.get("type")
                vol = p.get("volume")
                open_p = p.get("price_open")
                sl = p.get("sl")
                tp = p.get("tp")
                profit = p.get("profit", 0.0)
                print(f"  #{ticket}: {p_type} {vol} Lots @ {open_p} | SL: {sl} | TP: {tp} | Profit: ${profit:+.2f}")
    else:
        print("Bot Status File:         No status recorded yet.")

    print("=" * 66)

    # 4. Recent Log Lines
    if BOT_LOG_PATH.exists():
        print("Recent Activity (Last 5 Log Lines):")
        try:
            with open(BOT_LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
                for line in lines[-5:]:
                    print("  " + line.strip())
        except Exception as e:
            print(f"  Error reading log: {e}")
    print("=" * 66)


if __name__ == "__main__":
    print_bot_status()
