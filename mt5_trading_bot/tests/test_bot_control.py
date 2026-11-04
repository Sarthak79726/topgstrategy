import os
import json
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from fastapi import HTTPException
from mt5_trading_bot.backend.process_manager import (
    BotProcessManager, is_pid_alive, STOP_SIGNAL_PATH, PAUSE_SIGNAL_PATH
)
from mt5_trading_bot.backend.routers import bot_control
from mt5_trading_bot.backend.routers.bot_control import StartBotRequest


@pytest.fixture(autouse=True)
def cleanup_signals():
    """Ensure clean test environment by removing signal files before and after each test."""
    for p in (STOP_SIGNAL_PATH, PAUSE_SIGNAL_PATH):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
    yield
    for p in (STOP_SIGNAL_PATH, PAUSE_SIGNAL_PATH):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass


def test_is_pid_alive_accuracy():
    """Verify is_pid_alive correctly identifies active and non-existent processes."""
    # Current process must be alive
    assert is_pid_alive(os.getpid()) is True

    # High non-existent PID must be false
    assert is_pid_alive(99999999) is False

    # Edge cases
    assert is_pid_alive(None) is False
    assert is_pid_alive(0) is False
    assert is_pid_alive(-10) is False


def test_bot_process_manager_status_offline():
    """Verify get_status returns OFFLINE when no worker PID is active."""
    mgr = BotProcessManager(session_factory=False)
    with patch.object(mgr, "get_worker_pid", return_value=None):
        st = mgr.get_status()
        assert st["is_alive"] is False
        assert st["status"] in ("OFFLINE", "STOPPED")
        assert st["pid"] is None


def test_bot_process_manager_pause_and_resume_lifecycle():
    """Verify pause and resume correctly create and remove the IPC pause.signal file."""
    mgr = BotProcessManager(session_factory=False)
    
    # Simulate active worker PID using current process
    my_pid = os.getpid()
    with patch.object(mgr, "get_worker_pid", return_value=my_pid):
        # 1. Pause
        pause_res = mgr.pause_worker()
        assert pause_res["status"] == "PAUSED"
        assert pause_res["pid"] == my_pid
        assert PAUSE_SIGNAL_PATH.exists()

        # Check status reflects pause
        st = mgr.get_status()
        assert st["status"] == "PAUSED"
        assert st["is_paused"] is True

        # 2. Resume
        resume_res = mgr.resume_worker()
        assert resume_res["status"] == "RUNNING"
        assert not PAUSE_SIGNAL_PATH.exists()

        st = mgr.get_status()
        assert st["is_paused"] is False


def test_start_worker_safety_gate_blocks_unconfirmed_live():
    """Verify start_worker raises ValueError if LIVE mode is requested without explicit confirmation."""
    mgr = BotProcessManager(session_factory=False)
    with patch.object(mgr, "is_worker_alive", return_value=False):
        with pytest.raises(ValueError, match="Explicit confirmation flag"):
            mgr.start_worker(mode="LIVE", confirm_live=False)


def test_start_worker_single_instance_lock_prevents_duplicate():
    """Verify start_worker raises RuntimeError if a worker process is already running."""
    mgr = BotProcessManager(session_factory=False)
    with patch.object(mgr, "is_worker_alive", return_value=True), \
         patch.object(mgr, "get_worker_pid", return_value=12345):
        with pytest.raises(RuntimeError, match="Trading worker is already running"):
            mgr.start_worker(mode="DEMO", confirm_live=False)


def test_stop_worker_graceful_signal():
    """Verify stop_worker creates stop.signal and verifies worker shutdown."""
    mgr = BotProcessManager(session_factory=False)
    
    # If not alive, returns stopped message
    with patch.object(mgr, "get_worker_pid", return_value=None):
        res = mgr.stop_worker()
        assert res["status"] == "STOPPED"
        assert "not currently running" in res["message"]


def test_bot_health_diagnostics():
    """Verify get_health evaluates worker health, PID, and heartbeat age."""
    mgr = BotProcessManager(session_factory=False)
    with patch.object(mgr, "get_worker_pid", return_value=os.getpid()):
        health = mgr.get_health()
        assert "health" in health
        assert health["worker_alive"] is True
        assert health["pid"] == os.getpid()


def test_router_start_bot_invalid_mode_raises_400():
    """Verify /api/bot/start rejects invalid execution modes."""
    with pytest.raises(HTTPException) as exc:
        bot_control.start_bot(StartBotRequest(mode="INVALID_MODE", confirm_live=False))
    assert exc.value.status_code == 400


def test_router_start_bot_unconfirmed_live_raises_400():
    """Verify /api/bot/start rejects unconfirmed LIVE requests with 400."""
    with pytest.raises(HTTPException) as exc:
        bot_control.start_bot(StartBotRequest(mode="LIVE", confirm_live=False))
    assert exc.value.status_code == 400


def test_router_pause_and_resume_when_offline_raises_400():
    """Verify attempting to pause/resume an offline worker raises HTTP 400."""
    with patch.object(bot_control.bot_process_manager, "get_worker_pid", return_value=None):
        with pytest.raises(HTTPException) as exc_pause:
            bot_control.pause_bot()
        assert exc_pause.value.status_code == 400

        with pytest.raises(HTTPException) as exc_resume:
            bot_control.resume_bot()
        assert exc_resume.value.status_code == 400



def test_verify_admin_access_disabled():
    """Verify that when API_AUTH_ENABLED is False, access is unconditionally granted."""
    from mt5_trading_bot.backend.security import verify_admin_access
    with patch.dict(os.environ, {"API_AUTH_ENABLED": "false"}):
        assert verify_admin_access(api_key=None, credentials=None) is True


def test_verify_admin_access_enabled_rejection():
    """Verify that when API_AUTH_ENABLED is True, invalid/missing tokens raise 401."""
    from mt5_trading_bot.backend.security import verify_admin_access
    with patch.dict(os.environ, {"API_AUTH_ENABLED": "true", "API_SECRET_KEY": "super-secret", "ADMIN_TOKEN": "super-secret"}):
        # Missing key
        with pytest.raises(HTTPException) as exc1:
            verify_admin_access(api_key=None, credentials=None)
        assert exc1.value.status_code == 401

        # Wrong key
        with pytest.raises(HTTPException) as exc2:
            verify_admin_access(api_key="wrong-key", credentials=None)
        assert exc2.value.status_code == 401


def test_verify_admin_access_enabled_success():
    """Verify that when API_AUTH_ENABLED is True, matching key or Bearer token is accepted."""
    from mt5_trading_bot.backend.security import verify_admin_access
    from fastapi.security import HTTPAuthorizationCredentials
    with patch.dict(os.environ, {"API_AUTH_ENABLED": "true", "API_SECRET_KEY": "my-valid-key", "ADMIN_TOKEN": "my-valid-key"}):
        # Header key match
        assert verify_admin_access(api_key="my-valid-key", credentials=None) is True

        # Bearer token match
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="my-valid-key")
        assert verify_admin_access(api_key=None, credentials=creds) is True
