import pytest
import os
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
from datetime import datetime, timezone, timedelta

from mt5_trading_bot.config import Config
from mt5_trading_bot.mt5.connection import MT5Connection, ConnectionState
from mt5_trading_bot.risk.risk_manager import RiskManager
from mt5_trading_bot.signals.signal import Signal
from mt5_trading_bot.engine.trading_loop import LiveTradingLoop

@pytest.fixture
def base_config():
    return Config(
        SYMBOL="XAUUSD",
        TIMEFRAME="M5",
        EXECUTION_MODE="DEMO",
        EXPECTED_MT5_ACCOUNT=123456,
        EXPECTED_MT5_SERVER="MetaQuotes-Demo",
        MAX_SPREAD=30.0,
        MAX_POSITIONS=1,
        MAX_TICK_AGE_SECONDS=60.0,
        CONFLICT_POLICY="REJECT_CONTRADICTORY"
    )

def test_demo_live_account_mismatch(base_config):
    """Test that configuring LIVE mode on a DEMO account (or vice-versa) fails closed."""
    conn = MT5Connection(
        expected_account=123456,
        expected_server="MetaQuotes-Demo"
    )
    conn.state = ConnectionState.CONNECTED

    # Mock MT5 account_info as DEMO (trade_mode = 0)
    mock_demo_acc = MagicMock()
    mock_demo_acc.login = 123456
    mock_demo_acc.server = "MetaQuotes-Demo"
    mock_demo_acc.company = "MetaQuotes Ltd"
    mock_demo_acc.balance = 5000.0
    mock_demo_acc.equity = 5000.0
    mock_demo_acc.trade_mode = 0  # DEMO

    with patch("mt5_trading_bot.mt5.connection.mt5") as mock_mt5:
        mock_mt5.account_info.return_value = mock_demo_acc

        # 1. LIVE mode on DEMO account -> Must fail closed
        assert conn.verify_account(123456, "MetaQuotes-Demo", execution_mode="LIVE") is False
        assert conn.state == ConnectionState.ACCOUNT_MISMATCH
        assert conn.last_error_details["code"] == -6

        # 2. DEMO mode on DEMO account -> Must pass
        conn.state = ConnectionState.CONNECTED
        assert conn.verify_account(123456, "MetaQuotes-Demo", execution_mode="DEMO") is True
        assert conn.state == ConnectionState.CONNECTED

        # 3. DEMO mode on REAL account -> Must fail closed
        mock_real_acc = MagicMock()
        mock_real_acc.login = 123456
        mock_real_acc.server = "MetaQuotes-Real"
        mock_real_acc.company = "MetaQuotes Ltd"
        mock_real_acc.balance = 10000.0
        mock_real_acc.equity = 10000.0
        mock_real_acc.trade_mode = 2  # REAL MONEY
        mock_mt5.account_info.return_value = mock_real_acc

        conn.state = ConnectionState.CONNECTED
        assert conn.verify_account(123456, "MetaQuotes-Real", execution_mode="DEMO") is False
        assert conn.state == ConnectionState.ACCOUNT_MISMATCH
        assert conn.last_error_details["code"] == -7

def test_historical_warmup_no_orders(base_config, tmp_path):
    """Verify that historical warmup initializes indicators and state without executing market orders."""
    base_config.EXECUTION_MODE = "PAPER"
    signals_file = tmp_path / "processed_signals.json"

    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(base_config, dry_run=True)

        # Generate synthetic historical DataFrame (50 bars)
        dates = pd.date_range(end=pd.Timestamp.now(tz="UTC"), periods=50, freq="5min")
        df = pd.DataFrame({
            "time": dates,
            "open": [2000.0] * 50,
            "high": [2005.0] * 50,
            "low": [1995.0] * 50,
            "close": [2002.0] * 50,
            "volume": [100] * 50
        })

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df):
            loop.perform_warmup()

        assert loop.warmup_completed is True
        assert loop.last_closed_bar_time is not None
        # Assert no orders were submitted to execution manager
        assert len(loop.execution.get_open_positions()) == 0

def test_restart_deduplication(base_config, tmp_path):
    """Verify that previously persisted signal IDs are loaded on restart to prevent duplicate execution."""
    signals_file = tmp_path / "processed_signals.json"
    dummy_signals = {
        "XAUUSD_M5_2026-10-22 14:00:00_BUY_BUY TJL1_TAP": {
            "recorded_at": "2026-10-22T14:00:00Z"
        }
    }
    with open(signals_file, "w", encoding="utf-8") as f:
        json.dump(dummy_signals, f)

    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(base_config, dry_run=True)
        assert "XAUUSD_M5_2026-10-22 14:00:00_BUY_BUY TJL1_TAP" in loop.processed_signal_keys

def test_stale_tick_and_spread_checks(base_config):
    """Verify that stale tick data or wide spreads are rejected by pre-trade risk checks."""
    rm = RiskManager(base_config)

    with patch("MetaTrader5.symbol_info_tick") as mock_tick, \
         patch("MetaTrader5.symbol_info") as mock_sym, \
         patch("MetaTrader5.account_info") as mock_acc:

        # Mock healthy account
        acc = MagicMock()
        acc.trade_allowed = True
        acc.trade_expert = True
        acc.margin_free = 10000.0
        mock_acc.return_value = acc

        # Mock symbol
        sym = MagicMock()
        sym.trade_mode = 4  # FULL
        sym.point = 0.01
        sym.digits = 2
        sym.volume_min = 0.01
        sym.volume_max = 100.0
        sym.volume_step = 0.01
        sym.trade_stops_level = 10
        mock_sym.return_value = sym

        # 1. Stale tick test: tick is 120s old (limit is 60s)
        old_time = (datetime.now(timezone.utc) - timedelta(seconds=120)).timestamp()
        tick = MagicMock()
        tick.time = old_time
        tick.ask = 2001.0
        tick.bid = 2000.5
        mock_tick.return_value = tick

        ok, msg, _ = rm.validate_pre_order(
            symbol="XAUUSD", order_type="BUY", volume=0.1, price=2001.0,
            sl=1990.0, tp=2020.0, equity=5000.0, balance=5000.0, open_positions=[]
        )
        assert ok is False
        assert "Stale tick data" in msg

        # 2. Wide spread test: tick is fresh, but spread is 50 pips (limit is 30)
        fresh_time = datetime.now(timezone.utc).timestamp()
        tick.time = fresh_time
        tick.ask = 2005.0
        tick.bid = 2000.0  # 5.0 diff / 0.1 pip = 50 pips
        mock_tick.return_value = tick

        ok, msg, _ = rm.validate_pre_order(
            symbol="XAUUSD", order_type="BUY", volume=0.1, price=2005.0,
            sl=1990.0, tp=2020.0, equity=5000.0, balance=5000.0, open_positions=[]
        )
        assert ok is False
        assert "Spread" in msg and "exceeds maximum allowed" in msg

def test_conflicting_positions(base_config):
    """Verify that conflicting opposite positions are blocked under REJECT_CONTRADICTORY policy."""
    rm = RiskManager(base_config)
    open_positions = [{"ticket": 12345, "type": "SELL", "volume": 0.1}]

    ok, msg, _ = rm.validate_pre_order(
        symbol="XAUUSD", order_type="BUY", volume=0.1, price=2000.0,
        sl=1990.0, tp=2020.0, equity=5000.0, balance=5000.0, open_positions=open_positions
    )
    assert ok is False
    assert "Conflicting opposite position" in msg
