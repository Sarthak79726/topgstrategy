import os
import sys
import time
import json
import signal
import traceback
import argparse
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

from .config import Config
from .mt5.connection import MT5Connection, ConnectionState
from .mt5.discovery import resolve_mt5_executable, is_terminal_running
from .mt5.account import AccountManager
from .engine.trading_loop import LiveTradingLoop
from .utils.logger import logger, LOGS_DIR

LOCK_FILE_PATH = LOGS_DIR / "bot.lock"
STOP_SIGNAL_PATH = LOGS_DIR / "stop.signal"
PAUSE_SIGNAL_PATH = LOGS_DIR / "pause.signal"
STATUS_FILE_PATH = LOGS_DIR / "bot_status.json"
MUTEX_NAME = "Local\\TopGStrategy_MT5_Bot_Mutex"


class SingleInstanceLock:
    """
    Guarantees that only a single instance of the trading bot runs at any time
    using Windows named kernel mutex and a PID lockfile with process verification.
    """

    def __init__(self, mutex_name: str = MUTEX_NAME, lock_file: Path = LOCK_FILE_PATH):
        self.mutex_name = mutex_name
        self.lock_file = lock_file
        self.mutex_handle = None
        self.is_locked = False

    def acquire(self) -> bool:
        """Attempt to acquire named mutex and create lockfile. Returns True if acquired."""
        # 1. Windows Named Kernel Mutex
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.windll.kernel32
                kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
                kernel32.CreateMutexW.restype = wintypes.HANDLE

                handle = kernel32.CreateMutexW(None, True, self.mutex_name)
                last_error = kernel32.GetLastError()
                ERROR_ALREADY_EXISTS = 183

                if last_error == ERROR_ALREADY_EXISTS or not handle:
                    if handle:
                        kernel32.CloseHandle(handle)
                    logger.warning("[MUTEX] Another TopGStrategy bot instance is already active (Named Mutex held).")
                    return False

                self.mutex_handle = handle
            except Exception as e:
                logger.warning(f"[MUTEX] Mutex creation fallback: {e}")

        # 2. File Lock with PID validation
        if self.lock_file.exists():
            try:
                with open(self.lock_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                prev_pid = data.get("pid")
                if prev_pid and self._is_pid_alive(prev_pid):
                    logger.warning(f"[LOCK] Bot process is already running with PID {prev_pid}.")
                    self._release_mutex()
                    return False
                else:
                    logger.info(f"[LOCK] Stale lockfile detected (PID {prev_pid} is no longer running). Overriding.")
            except Exception:
                pass

        # Write current PID and start time
        try:
            self.lock_file.parent.mkdir(parents=True, exist_ok=True)
            lock_data = {
                "pid": os.getpid(),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "python": sys.executable,
                "cmd": sys.argv
            }
            with open(self.lock_file, "w", encoding="utf-8") as f:
                json.dump(lock_data, f, indent=2)
        except Exception as e:
            logger.error(f"[LOCK] Failed to write lockfile: {e}")

        self.is_locked = True
        return True

    def _is_pid_alive(self, pid: int) -> bool:
        """Check if process with given PID is currently active."""
        if pid <= 0:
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
                pass
        else:
            try:
                os.kill(pid, 0)
                return True
            except (OSError, ProcessLookupError):
                return False
        return False

    def _release_mutex(self):
        if self.mutex_handle and sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self.mutex_handle)
            except Exception:
                pass
            self.mutex_handle = None

    def release(self):
        """Release mutex and remove lockfile cleanly."""
        self._release_mutex()
        if self.lock_file.exists():
            try:
                self.lock_file.unlink()
            except Exception as e:
                logger.debug(f"[LOCK] Error removing lockfile: {e}")
        self.is_locked = False


class BotSupervisor:
    """
    Lifecycle supervisor and crash recovery guardian.
    
    Responsibilities:
    1. Single-instance acquisition.
    2. MT5 terminal auto-launch if not running.
    3. Account & server pre-flight verification.
    4. Supervised trading loop execution with crash recovery and bounded backoff.
    5. Clean background shutdown via signals or stop.signal.
    """

    def __init__(self, config: Config, dry_run: Optional[bool] = None, confirm_live: bool = False):
        self.config = config
        self.dry_run = dry_run
        self.confirm_live = confirm_live
        self.lock = SingleInstanceLock()
        self.active_loop: Optional[LiveTradingLoop] = None
        self._stop_requested = False
        self.recent_crash_timestamps = []
        self.max_crashes_window_seconds = 600  # 10 minutes
        self.max_crashes_in_window = 5

    def _signal_handler(self, signum, frame):
        logger.info(f"[SUPERVISOR] Received termination signal ({signum}). Initiating graceful shutdown...")
        self.stop()

    def stop(self):
        """Signal supervisor and active trading loop to stop."""
        self._stop_requested = True
        if self.active_loop:
            self.active_loop.stop()

    def ensure_mt5_terminal(self) -> bool:
        """Verify MT5 process is running; if not, launch it and wait for readiness."""
        if is_terminal_running():
            logger.info("[SUPERVISOR] MetaTrader 5 terminal process is already running.")
            return True

        resolved_path, status_code, _ = resolve_mt5_executable(self.config.MT5_PATH)
        if status_code in ("INVALID_PATH", "NOT_FOUND") or not resolved_path:
            logger.error(f"[SUPERVISOR] Cannot launch MT5: Executable not found ({self.config.MT5_PATH}).")
            return False

        logger.info(f"[SUPERVISOR] MetaTrader 5 is not running. Launching terminal: {resolved_path}")
        try:
            subprocess.Popen([resolved_path], cwd=str(Path(resolved_path).parent))
            # Wait with bounded timeout up to 30 seconds
            for wait_sec in range(1, 31):
                time.sleep(1.0)
                if is_terminal_running():
                    logger.info(f"[SUPERVISOR] MetaTrader 5 process detected after {wait_sec}s. Allowing 5s for IPC initialization...")
                    time.sleep(5.0)
                    return True
            logger.error("[SUPERVISOR] MetaTrader 5 process failed to appear within 30 seconds.")
            return False
        except Exception as e:
            logger.error(f"[SUPERVISOR] Error launching MetaTrader 5: {e}")
            return False

    def preflight_verification(self) -> bool:
        """
        Verify MT5 IPC connectivity, broker server connection, and account identity
        before committing to live/demo execution.
        """
        mode = self.config.EXECUTION_MODE.upper()
        is_paper = (mode == "PAPER" or self.dry_run or not self.config.ENABLE_TRADING)

        logger.info("[SUPERVISOR] Running pre-flight verification...")

        conn = MT5Connection(
            expected_account=self.config.EXPECTED_MT5_ACCOUNT,
            expected_server=self.config.EXPECTED_MT5_SERVER,
            path=self.config.MT5_PATH,
            timeout=self.config.MT5_TIMEOUT
        )

        # Try initializing with retries
        if not conn.initialize(retries=3, retry_delay=3.0, auto_start=True):
            if is_paper:
                logger.warning("[SUPERVISOR] MT5 IPC unavailable. Proceeding safely in simulated PAPER mode.")
                return True
            logger.error("[SUPERVISOR] MT5 terminal initialization failed during pre-flight checks.")
            return False

        # Verify account identity
        if not conn.verify_account(self.config.EXPECTED_MT5_ACCOUNT, self.config.EXPECTED_MT5_SERVER, mode):
            logger.error("[SUPERVISOR] Pre-flight account verification FAILED. Aborting startup for safety.")
            conn.shutdown()
            return False

        acc_info = AccountManager.get_account_info() or {}
        logger.info(
            f"[SUPERVISOR] Pre-flight verification PASSED: Account {acc_info.get('login')} "
            f"({acc_info.get('trade_mode_name')}) on {acc_info.get('server')} | "
            f"Balance: ${acc_info.get('balance', 0):.2f}"
        )
        conn.shutdown()
        return True

    def run(self):
        """Main supervisor loop with crash protection and graceful shutdown."""
        # 1. Acquire single-instance lock
        if not self.lock.acquire():
            logger.warning("[SUPERVISOR] Startup aborted: Another bot instance is currently active.")
            sys.exit(0)

        # 2. Register signal handlers
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, self._signal_handler)

        logger.info("==================================================================")
        logger.info("   TopGStrategy MT5 Automated Trading Bot - Supervisor Started   ")
        logger.info(f"   PID: {os.getpid()} | Mode: {self.config.EXECUTION_MODE} | Time: {datetime.now(timezone.utc).isoformat()}")
        logger.info("==================================================================")

        try:
            # Clean up leftover stop signal
            if STOP_SIGNAL_PATH.exists():
                try:
                    STOP_SIGNAL_PATH.unlink()
                except Exception:
                    pass

            if PAUSE_SIGNAL_PATH.exists():
                try:
                    PAUSE_SIGNAL_PATH.unlink()
                except Exception:
                    pass

            # 3. Ensure MT5 is running
            if not self.ensure_mt5_terminal():
                mode = self.config.EXECUTION_MODE.upper()
                if mode != "PAPER" and not self.dry_run:
                    logger.error("[SUPERVISOR] Could not ensure MT5 is running. Halting startup.")
                    return

            # 4. Pre-flight verification
            if not self.preflight_verification():
                logger.error("[SUPERVISOR] Pre-flight verification failed. Halting startup.")
                return

            # 5. Supervised Execution Loop with Crash Recovery
            backoff_delays = [5, 10, 20, 30]
            consecutive_failures = 0

            while not self._stop_requested:
                if STOP_SIGNAL_PATH.exists():
                    logger.info("[SUPERVISOR] Stop signal file detected. Shutting down cleanly...")
                    break

                try:
                    logger.info("[SUPERVISOR] Initializing LiveTradingLoop instance...")
                    self.active_loop = LiveTradingLoop(self.config, dry_run=self.dry_run)
                    consecutive_failures = 0

                    # Run trading loop
                    self.active_loop.start(confirm_live=self.confirm_live)

                    # Normal exit or stopped
                    if self._stop_requested or self.active_loop._stop_requested:
                        logger.info("[SUPERVISOR] Trading loop exited on request.")
                        break

                    # If trading loop exited without stop requested, check why
                    if self.active_loop.connection.state in (ConnectionState.ACCOUNT_MISMATCH, ConnectionState.FAILED):
                        logger.error(f"[SUPERVISOR] Trading loop halted due to connection state: {self.active_loop.connection.state}. Halting supervisor.")
                        break

                except Exception as exc:
                    now = time.time()
                    self.recent_crash_timestamps.append(now)
                    # Filter timestamps to window
                    self.recent_crash_timestamps = [t for t in self.recent_crash_timestamps if now - t <= self.max_crashes_window_seconds]

                    consecutive_failures += 1
                    err_trace = traceback.format_exc()
                    logger.error(f"[SUPERVISOR] Unhandled exception in trading loop: {exc}\n{err_trace}")

                    # Check crash limit
                    if len(self.recent_crash_timestamps) >= self.max_crashes_in_window:
                        logger.critical(
                            f"[SUPERVISOR] CRASH LIMIT EXCEEDED: {len(self.recent_crash_timestamps)} crashes within "
                            f"{self.max_crashes_window_seconds // 60} minutes. Halting permanently to protect account."
                        )
                        break

                    delay = backoff_delays[min(consecutive_failures - 1, len(backoff_delays) - 1)]
                    logger.warning(
                        f"[SUPERVISOR] Recoverable error encountered. Pausing {delay}s before restart "
                        f"(Consecutive crash #{consecutive_failures})..."
                    )

                    # Update status to RECOVERING
                    try:
                        status_data = {
                            "pid": os.getpid(),
                            "status": "RECOVERING",
                            "last_error": str(exc),
                            "restarting_in_seconds": delay,
                            "last_heartbeat": datetime.now(timezone.utc).isoformat()
                        }
                        with open(STATUS_FILE_PATH, "w", encoding="utf-8") as f:
                            json.dump(status_data, f, indent=2)
                    except Exception:
                        pass

                    # Bounded delay with stop checking
                    for _ in range(delay):
                        if self._stop_requested or STOP_SIGNAL_PATH.exists():
                            break
                        time.sleep(1.0)

                    # Ensure MT5 terminal is still alive before restarting loop
                    self.ensure_mt5_terminal()

        finally:
            logger.info("[SUPERVISOR] Cleaning up resources...")
            if self.active_loop:
                try:
                    self.active_loop.stop()
                    self.active_loop.connection.shutdown()
                except Exception:
                    pass

            # Update status to STOPPED
            try:
                status_data = {
                    "pid": os.getpid(),
                    "status": "STOPPED",
                    "stopped_at": datetime.now(timezone.utc).isoformat()
                }
                with open(STATUS_FILE_PATH, "w", encoding="utf-8") as f:
                    json.dump(status_data, f, indent=2)
            except Exception:
                pass

            if STOP_SIGNAL_PATH.exists():
                try:
                    STOP_SIGNAL_PATH.unlink()
                except Exception:
                    pass

            if PAUSE_SIGNAL_PATH.exists():
                try:
                    PAUSE_SIGNAL_PATH.unlink()
                except Exception:
                    pass

            self.lock.release()
            logger.info("[SUPERVISOR] Shutdown complete. Goodbye.")


def main():
    parser = argparse.ArgumentParser(description="TopGStrategy Automated MT5 Bot - Background Watchdog & Supervisor")
    parser.add_argument("--mode", choices=["PAPER", "DEMO", "LIVE", "paper", "demo", "live"],
                        help="Override EXECUTION_MODE (PAPER, DEMO, or LIVE).")
    parser.add_argument("--dry-run", action="store_true", default=None,
                        help="Force safe dry-run simulation mode (order_send blocked).")
    parser.add_argument("--confirm-live", action="store_true", default=False,
                        help="Explicit confirmation flag required for live real-money execution.")

    args = parser.parse_args()
    config = Config()

    if args.mode:
        config.EXECUTION_MODE = args.mode.upper()

    # Fail closed: If LIVE is specified without --confirm-live, default to PAPER
    if config.EXECUTION_MODE.upper() == "LIVE" and not args.confirm_live and not config.CONFIRM_LIVE:
        logger.warning("🛑 LIVE mode configured without --confirm-live. Safely defaulting to PAPER mode.")
        config.EXECUTION_MODE = "PAPER"
        config.PAPER_MODE = True
        config.DRY_RUN = True
        config.ENABLE_TRADING = False

    supervisor = BotSupervisor(config, dry_run=args.dry_run, confirm_live=args.confirm_live)
    supervisor.run()


if __name__ == "__main__":
    main()
