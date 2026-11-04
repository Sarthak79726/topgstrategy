import os
import sys
import json
import time
import signal
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from ..utils.logger import logger, LOGS_DIR
from ..database.session import SessionLocal
from ..database.repository import ExecutionEventRepository, BotStatusRepository

LOCK_FILE_PATH = LOGS_DIR / "bot.lock"
STATUS_FILE_PATH = LOGS_DIR / "bot_status.json"
STOP_SIGNAL_PATH = LOGS_DIR / "stop.signal"
PAUSE_SIGNAL_PATH = LOGS_DIR / "pause.signal"


def is_pid_alive(pid: Optional[int]) -> bool:
    """
    Check if a process with the given PID is actively executing on the OS.
    Uses Windows native OpenProcess and GetExitCodeProcess for 100% accuracy,
    with POSIX os.kill(pid, 0) fallback.
    """
    if not pid or pid <= 0:
        return False

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            SYNCHRONIZE = 0x00100000

            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
            if not handle:
                return False

            exit_code = wintypes.DWORD()
            STILL_ACTIVE = 259
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                is_active = (exit_code.value == STILL_ACTIVE)
            else:
                is_active = True

            kernel32.CloseHandle(handle)
            return is_active
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ProcessLookupError):
            return False


class BotProcessManager:
    """
    Decoupled remote management service for the MT5 Trading Worker.
    Provides safe lifecycle control (start, stop, pause, resume) without MT5 IPC contention.
    """

    def __init__(self, session_factory=None):
        self.session_factory = session_factory if session_factory is not None else SessionLocal

    def get_worker_pid(self) -> Optional[int]:
        """Retrieve recorded worker PID from lockfile or status file."""
        if LOCK_FILE_PATH.exists():
            try:
                with open(LOCK_FILE_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    pid = data.get("pid")
                    if pid and is_pid_alive(pid):
                        return pid
            except Exception:
                pass

        if STATUS_FILE_PATH.exists():
            try:
                with open(STATUS_FILE_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    pid = data.get("pid")
                    if pid and is_pid_alive(pid):
                        return pid
            except Exception:
                pass

        return None

    def is_worker_alive(self) -> bool:
        """Check if trading worker process is actively running."""
        pid = self.get_worker_pid()
        return is_pid_alive(pid)

    def get_status(self) -> Dict[str, Any]:
        """
        Get comprehensive worker process and state telemetry.
        Reads atomically from status files and database.
        """
        status_data = {}
        if STATUS_FILE_PATH.exists():
            try:
                with open(STATUS_FILE_PATH, "r", encoding="utf-8") as f:
                    status_data = json.load(f)
            except Exception:
                pass

        pid = self.get_worker_pid()
        if not pid and status_data:
            pid = status_data.get("pid")
        alive = is_pid_alive(pid)

        # Determine effective operational status
        is_paused = PAUSE_SIGNAL_PATH.exists()
        is_stopping = STOP_SIGNAL_PATH.exists()

        if not alive:
            effective_status = "STOPPED" if status_data.get("status") == "STOPPED" else "OFFLINE"
        elif is_stopping:
            effective_status = "STOPPING"
        elif is_paused:
            effective_status = "PAUSED"
        else:
            effective_status = status_data.get("status", "RUNNING")

        return {
            "status": effective_status,
            "pid": pid if alive else None,
            "is_alive": alive,
            "execution_mode": status_data.get("execution_mode", "UNKNOWN"),
            "dry_run": status_data.get("dry_run", True),
            "account": status_data.get("account", 0),
            "server": status_data.get("server", ""),
            "uptime_seconds": status_data.get("uptime_seconds", 0) if alive else 0,
            "last_heartbeat": status_data.get("last_heartbeat"),
            "open_positions": status_data.get("open_positions_count", 0) if alive else 0,
            "is_paused": is_paused,
            "stop_requested": is_stopping
        }

    def start_worker(self, mode: str = "DEMO", confirm_live: bool = False) -> Dict[str, Any]:
        """
        Start the trading worker in a detached, independent background process.
        Enforces single-instance lock and live execution safety gates.
        """
        # 1. Enforce single-instance lock
        if self.is_worker_alive():
            pid = self.get_worker_pid()
            raise RuntimeError(f"Trading worker is already running with PID {pid}")

        # 2. Safety gate: LIVE execution requires explicit confirmation
        mode_upper = mode.upper()
        if mode_upper == "LIVE" and not confirm_live:
            raise ValueError("Explicit confirmation flag (confirm_live=True) is required to start REAL LIVE TRADING.")

        # 3. Clean up stale IPC signal files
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

        # 4. Prepare command and detached execution flags
        python_exe = sys.executable
        project_root = Path(__file__).resolve().parent.parent.parent
        cmd = [python_exe, "-m", "mt5_trading_bot.watchdog", "--mode", mode_upper]
        if confirm_live and mode_upper == "LIVE":
            cmd.append("--confirm-live")

        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        worker_log_path = LOGS_DIR / "worker.log"
        log_file = open(worker_log_path, "a", encoding="utf-8")

        creationflags = 0
        if sys.platform == "win32":
            # DETACHED_PROCESS (0x00000008) + CREATE_NEW_PROCESS_GROUP (0x00000200)
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000008

        proc = subprocess.Popen(
            cmd,
            cwd=str(project_root),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=False if sys.platform == "win32" else True
        )

        logger.info(f"[PROCESS MANAGER] Spawned trading worker PID {proc.pid} in {mode_upper} mode.")

        # 5. Record event in database
        if self.session_factory is not False:
            try:
                with self.session_factory() as db:
                    ExecutionEventRepository(db).log_event(
                        signal_id=None,
                        event_type="WORKER_STARTED",
                        message=f"Trading worker spawned with PID {proc.pid} in {mode_upper} mode."
                    )
                    BotStatusRepository(db).update_status(
                        pid=proc.pid,
                        status="RUNNING",
                        execution_mode=mode_upper,
                        dry_run=(mode_upper != "LIVE")
                    )
            except Exception as e:
                logger.debug(f"[DATABASE] Worker start log note: {e}")

        return {
            "status": "STARTED",
            "pid": proc.pid,
            "mode": mode_upper,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def stop_worker(self, timeout_seconds: float = 5.0) -> Dict[str, Any]:
        """
        Request graceful shutdown of the trading worker via IPC stop signal.
        Escalates to process termination if timeout expires.
        """
        pid = self.get_worker_pid()
        if not pid or not is_pid_alive(pid):
            # Clean up residual signals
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
            return {"status": "STOPPED", "message": "Worker is not currently running."}

        # 1. Create stop signal file
        try:
            STOP_SIGNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(STOP_SIGNAL_PATH, "w", encoding="utf-8") as f:
                f.write(f"STOP {datetime.now(timezone.utc).isoformat()}\n")
        except Exception as e:
            logger.error(f"[PROCESS MANAGER] Failed to write stop.signal: {e}")

        # 2. Wait bounded time for worker to exit cleanly
        start_wait = time.time()
        stopped_cleanly = False
        while time.time() - start_wait < timeout_seconds:
            if not is_pid_alive(pid):
                stopped_cleanly = True
                break
            time.sleep(0.5)

        # 3. Escalate to process termination if still alive
        if not stopped_cleanly and is_pid_alive(pid):
            logger.warning(f"[PROCESS MANAGER] Worker PID {pid} did not exit within {timeout_seconds}s. Terminating.")
            if sys.platform == "win32":
                try:
                    import ctypes
                    kernel32 = ctypes.windll.kernel32
                    PROCESS_TERMINATE = 0x0001
                    handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
                    if handle:
                        kernel32.TerminateProcess(handle, 1)
                        kernel32.CloseHandle(handle)
                except Exception as e:
                    logger.debug(f"[PROCESS MANAGER] Terminate error: {e}")
            else:
                try:
                    os.kill(pid, signal.SIGTERM)
                except Exception:
                    pass

        # 4. Clean up signal files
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

        # 5. Record event in database
        if self.session_factory is not False:
            try:
                with self.session_factory() as db:
                    ExecutionEventRepository(db).log_event(
                        signal_id=None,
                        event_type="WORKER_STOPPED",
                        message=f"Trading worker PID {pid} stopped by remote operator."
                    )
                    BotStatusRepository(db).update_status(
                        pid=pid,
                        status="STOPPED",
                        execution_mode="STOPPED",
                        dry_run=True
                    )
            except Exception as e:
                logger.debug(f"[DATABASE] Worker stop log note: {e}")

        return {
            "status": "STOPPED",
            "pid": pid,
            "stopped_cleanly": stopped_cleanly,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def pause_worker(self) -> Dict[str, Any]:
        """
        Pause trading operations: open positions are tracked, but new orders are suspended.
        """
        pid = self.get_worker_pid()
        if not pid or not is_pid_alive(pid):
            raise RuntimeError("Cannot pause trading: Worker process is not currently running.")

        try:
            PAUSE_SIGNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(PAUSE_SIGNAL_PATH, "w", encoding="utf-8") as f:
                f.write(f"PAUSED {datetime.now(timezone.utc).isoformat()}\n")
        except Exception as e:
            logger.error(f"[PROCESS MANAGER] Failed to write pause.signal: {e}")

        if self.session_factory is not False:
            try:
                with self.session_factory() as db:
                    ExecutionEventRepository(db).log_event(
                        signal_id=None,
                        event_type="WORKER_PAUSED",
                        message=f"Trading operations paused for PID {pid}."
                    )
                    BotStatusRepository(db).update_status(
                        pid=pid,
                        status="PAUSED",
                        execution_mode="PAUSED",
                        dry_run=True
                    )
            except Exception as e:
                logger.debug(f"[DATABASE] Worker pause log note: {e}")

        return {
            "status": "PAUSED",
            "pid": pid,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def resume_worker(self) -> Dict[str, Any]:
        """
        Resume trading operations from paused state.
        """
        pid = self.get_worker_pid()
        if not pid or not is_pid_alive(pid):
            raise RuntimeError("Cannot resume trading: Worker process is not currently running.")

        if PAUSE_SIGNAL_PATH.exists():
            try:
                PAUSE_SIGNAL_PATH.unlink()
            except Exception as e:
                logger.error(f"[PROCESS MANAGER] Failed to unlink pause.signal: {e}")

        if self.session_factory is not False:
            try:
                with self.session_factory() as db:
                    ExecutionEventRepository(db).log_event(
                        signal_id=None,
                        event_type="WORKER_RESUMED",
                        message=f"Trading operations resumed for PID {pid}."
                    )
                    BotStatusRepository(db).update_status(
                        pid=pid,
                        status="RUNNING",
                        execution_mode="RUNNING",
                        dry_run=False
                    )
            except Exception as e:
                logger.debug(f"[DATABASE] Worker resume log note: {e}")

        return {
            "status": "RUNNING",
            "pid": pid,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    def get_health(self) -> Dict[str, Any]:
        """
        Evaluate worker health including process vitality and heartbeat freshness.
        """
        st = self.get_status()
        alive = st["is_alive"]
        last_hb = st.get("last_heartbeat")

        hb_fresh = True
        heartbeat_age_seconds = None
        if last_hb:
            try:
                hb_dt = datetime.fromisoformat(last_hb)
                now_dt = datetime.now(timezone.utc)
                heartbeat_age_seconds = round((now_dt - hb_dt).total_seconds(), 1)
                # If heartbeat older than 45 seconds while alive, flag as degraded
                if alive and heartbeat_age_seconds > 45.0:
                    hb_fresh = False
            except Exception:
                pass

        if not alive:
            health_status = "OFFLINE"
        elif not hb_fresh:
            health_status = "STALE_HEARTBEAT"
        elif st.get("is_paused"):
            health_status = "PAUSED"
        else:
            health_status = "HEALTHY"

        return {
            "health": health_status,
            "worker_alive": alive,
            "pid": st.get("pid"),
            "status": st.get("status"),
            "heartbeat_age_seconds": heartbeat_age_seconds,
            "last_heartbeat": last_hb,
            "is_paused": st.get("is_paused"),
            "uptime_seconds": st.get("uptime_seconds")
        }


# Singleton instance
bot_process_manager = BotProcessManager()
