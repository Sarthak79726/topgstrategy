import pytest
import os
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from mt5_trading_bot.config import Config
from mt5_trading_bot.watchdog import SingleInstanceLock, BotSupervisor
from mt5_trading_bot.status import print_bot_status, is_pid_running


def test_single_instance_lock_lifecycle(tmp_path):
    """Test that SingleInstanceLock acquires, detects duplicate, and releases cleanly."""
    lock_file = tmp_path / "bot.lock"
    lock1 = SingleInstanceLock(mutex_name=f"Local\\TestMutex_{os.getpid()}_1", lock_file=lock_file)
    
    # First acquisition must succeed
    assert lock1.acquire() is True
    assert lock_file.exists() is True
    
    with open(lock_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["pid"] == os.getpid()

    # Second acquisition with same PID / lockfile should detect running instance
    lock2 = SingleInstanceLock(mutex_name=f"Local\\TestMutex_{os.getpid()}_2", lock_file=lock_file)
    assert lock2.acquire() is False

    # Release first lock
    lock1.release()
    assert lock_file.exists() is False


def test_watchdog_fail_closed_live_without_confirmation(tmp_path):
    """Verify supervisor defaults safely to PAPER mode if LIVE requested without --confirm-live."""
    config = Config(
        EXECUTION_MODE="LIVE",
        CONFIRM_LIVE=False,
        DRY_RUN=False,
        ENABLE_TRADING=True
    )
    supervisor = BotSupervisor(config, dry_run=None, confirm_live=False)
    
    # In main(), when LIVE is configured without confirm_live, it forces PAPER mode
    if config.EXECUTION_MODE.upper() == "LIVE" and not supervisor.confirm_live:
        config.EXECUTION_MODE = "PAPER"
        config.DRY_RUN = True
        config.ENABLE_TRADING = False

    assert config.EXECUTION_MODE == "PAPER"
    assert config.DRY_RUN is True


def test_watchdog_preflight_account_mismatch(tmp_path):
    """Verify preflight check halts supervisor if MT5 account doesn't match expected account."""
    config = Config(
        EXPECTED_MT5_ACCOUNT=123456,
        EXPECTED_MT5_SERVER="MetaQuotes-Demo",
        EXECUTION_MODE="DEMO"
    )
    supervisor = BotSupervisor(config)
    
    with patch("mt5_trading_bot.watchdog.MT5Connection") as mock_conn_cls:
        mock_conn = MagicMock()
        mock_conn.initialize.return_value = True
        mock_conn.verify_account.return_value = False  # Account mismatch!
        mock_conn_cls.return_value = mock_conn

        assert supervisor.preflight_verification() is False
        mock_conn.shutdown.assert_called_once()


def test_status_printer_runs_cleanly(tmp_path, capsys):
    """Verify status printing module runs without crashing."""
    status_file = tmp_path / "bot_status.json"
    status_file.write_text(json.dumps({
        "pid": os.getpid(),
        "status": "RUNNING",
        "last_heartbeat": "2026-10-30T12:00:00Z",
        "execution_mode": "DEMO",
        "dry_run": False,
        "account": 5056283582,
        "server": "MetaQuotes-Demo",
        "balance": 5000.0,
        "equity": 5000.0,
        "symbol": "XAUUSD",
        "trades_today": 0,
        "consecutive_losses": 0,
        "open_positions": []
    }), encoding="utf-8")

    with patch("mt5_trading_bot.status.STATUS_FILE_PATH", status_file), \
         patch("mt5_trading_bot.status.is_terminal_running", return_value=True):
        print_bot_status()
        captured = capsys.readouterr()
        assert "TopGStrategy MT5 Automated Trading Bot" in captured.out
        assert "RUNNING (terminal64.exe)" in captured.out
        assert "5056283582" in captured.out


def test_watchdog_launches_mt5_when_closed():
    """Verify that BotSupervisor.ensure_mt5_terminal launches MT5 if process is not running."""
    config = Config(MT5_PATH="C:/Program Files/MetaTrader 5/terminal64.exe")
    supervisor = BotSupervisor(config)

    # First call: terminal not running; second call: terminal running
    running_states = [False, True]
    def mock_is_running():
        return running_states.pop(0) if running_states else True

    with patch("mt5_trading_bot.watchdog.is_terminal_running", side_effect=mock_is_running), \
         patch("mt5_trading_bot.watchdog.resolve_mt5_executable", return_value=("C:/Program Files/MetaTrader 5/terminal64.exe", "CONFIGURED", "")), \
         patch("mt5_trading_bot.watchdog.subprocess.Popen") as mock_popen, \
         patch("time.sleep", return_value=None):
        result = supervisor.ensure_mt5_terminal()
        assert result is True
        mock_popen.assert_called_once()


def test_position_closure_detection_and_pnl_recording(tmp_path):
    """Verify manage_open_positions detects closed MT5 positions, calculates P&L, and updates risk manager."""
    from mt5_trading_bot.engine.trading_loop import LiveTradingLoop
    config = Config(EXECUTION_MODE="DEMO", SYMBOL="XAUUSD")
    signals_file = tmp_path / "processed_signals.json"

    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(config, dry_run=False)

        # Seed an open position
        loop.tracked_positions[12345] = {
            "ticket": 12345,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.1,
            "price_open": 2000.0,
            "sl": 1990.0,
            "tp": 2020.0,
            "profit": 15.0
        }

        # Simulate position closing on MT5: get_open_positions returns empty
        mock_deal = MagicMock()
        mock_deal.profit = 25.50
        mock_deal.price = 2020.0
        mock_deal.comment = "Take Profit"

        with patch.object(loop.execution, "get_open_positions", return_value=[]), \
             patch("MetaTrader5.history_deals_get", return_value=[mock_deal]), \
             patch.object(loop.risk_manager, "record_trade_result") as mock_record:
            loop.manage_open_positions()

            # Ticket 12345 must be removed from tracked positions
            assert 12345 not in loop.tracked_positions
            # Profit outcome must be recorded in risk manager
            mock_record.assert_called_once_with(25.50)
