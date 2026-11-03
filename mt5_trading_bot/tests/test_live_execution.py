import pytest
import os
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
import numpy as np
from datetime import datetime, timezone, timedelta

from mt5_trading_bot.config import Config
from mt5_trading_bot.mt5.connection import MT5Connection, ConnectionState
from mt5_trading_bot.mt5.execution import OrderExecutionManager
from mt5_trading_bot.signals.signal import Signal
from mt5_trading_bot.engine.trading_loop import LiveTradingLoop

@pytest.fixture
def live_config():
    return Config(
        SYMBOL="XAUUSD",
        TIMEFRAME="M5",
        EXECUTION_MODE="DEMO",
        EXPECTED_MT5_ACCOUNT=5056283582,
        EXPECTED_MT5_SERVER="MetaQuotes-Demo",
        MAX_SPREAD=30.0,
        MAX_POSITIONS=1,
        MAX_TICK_AGE_SECONDS=60.0,
        CONFLICT_POLICY="REJECT_CONTRADICTORY",
        POLL_INTERVAL_SECONDS=1,
        MAX_BARS=100
    )

def _generate_synthetic_candles(start_time, count=30, freq_minutes=5):
    """Generate synthetic OHLCV dataframe with valid M5 bars."""
    timestamps = [start_time + timedelta(minutes=i * freq_minutes) for i in range(count)]
    data = []
    base_price = 2000.0
    for i, ts in enumerate(timestamps):
        data.append({
            "time": ts,
            "open": base_price + (i % 3) * 0.5,
            "high": base_price + 2.0 + (i % 3) * 0.5,
            "low": base_price - 2.0 + (i % 3) * 0.5,
            "close": base_price + 0.2 + (i % 3) * 0.5,
            "volume": 100 + i,
            "bar_index": i
        })
    return pd.DataFrame(data)

def test_warmup_followed_by_continued_polling(live_config, tmp_path):
    """1. Test successful warmup followed by continued polling."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df_warmup = _generate_synthetic_candles(start_t, count=30)

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_warmup):
            loop.perform_warmup()

        assert loop.warmup_completed is True
        assert loop.last_bar_index == 28  # 29 completed bars (0..28), 1 forming bar (29)
        assert loop.last_closed_bar_time == df_warmup["time"].iloc[-2]

        # Tick with same data (no new closed candle yet)
        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_warmup), \
             patch.object(loop.engine, "process_bar") as mock_pb:
            loop.tick()
            # Must not process any candle since no new candle has closed
            mock_pb.assert_not_called()

def test_no_repeated_processing_of_same_candle(live_config, tmp_path):
    """2. Test that the bot does not repeatedly evaluate the same candle."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df = _generate_synthetic_candles(start_t, count=20)
        loop.last_closed_bar_time = df["time"].iloc[-2]
        loop.last_bar_index = 18

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df), \
             patch.object(loop.engine, "process_bar") as mock_pb:
            # Poll 1
            loop.tick()
            mock_pb.assert_not_called()

            # Poll 2
            loop.tick()
            mock_pb.assert_not_called()

def test_correct_detection_of_newly_completed_candle(live_config, tmp_path):
    """3. Test correct detection of a newly completed candle."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df_old = _generate_synthetic_candles(start_t, count=20)

        loop.last_closed_bar_time = df_old["time"].iloc[-2]
        loop.last_bar_index = 18

        # Advance by 1 bar: now bar 19 is closed, and bar 20 is forming
        df_new = _generate_synthetic_candles(start_t, count=21)
        expected_closed_time = df_new["time"].iloc[-2]

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_new), \
             patch.object(loop.engine, "process_bar", return_value=[]) as mock_pb:
            loop.tick()
            mock_pb.assert_called_once()
            assert loop.last_closed_bar_time == expected_closed_time
            assert loop.last_bar_index == 19

def test_first_candle_after_warmup_boundary(live_config, tmp_path):
    """4. Correct handling of the first candle after warmup without skipping or replaying."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df_warmup = _generate_synthetic_candles(start_t, count=25)

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_warmup):
            loop.perform_warmup()

        warmup_last_closed = loop.last_closed_bar_time
        assert warmup_last_closed == df_warmup["time"].iloc[-2]

        # First live tick immediately after warmup with identical snapshot: must not re-process
        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_warmup), \
             patch.object(loop.engine, "process_bar") as mock_pb:
            loop.tick()
            mock_pb.assert_not_called()

        # Next live tick when a new candle closes: must process immediately
        df_next = _generate_synthetic_candles(start_t, count=26)
        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_next), \
             patch.object(loop.engine, "process_bar", return_value=[]) as mock_pb:
            loop.tick()
            mock_pb.assert_called_once()
            assert loop.last_closed_bar_time == df_next["time"].iloc[-2]

def test_no_execution_of_historical_signals(live_config, tmp_path):
    """5. Historical signals recorded during warmup must be skipped for live execution."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df_warmup = _generate_synthetic_candles(start_t, count=20)

        # Mock signal generation on warmup bars
        dummy_sig = Signal(
            symbol="XAUUSD", timeframe="M5", bar_index=10,
            direction="BUY", entry_price=2000.0, stop_loss=1990.0, take_profit=2020.0,
            strategy_component="BUY TJL1_TAP", timestamp=str(df_warmup["time"].iloc[10])
        )

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df_warmup), \
             patch.object(loop.signal_generator, "generate_signal", return_value=dummy_sig), \
             patch.object(loop.execution, "send_order") as mock_order:
            loop.perform_warmup()
            # send_order MUST NEVER be called during warmup
            mock_order.assert_not_called()

        # Signal must be persisted in deduplication store
        assert dummy_sig.signal_id in loop.processed_signal_keys

def test_duplicate_signal_prevention_in_live_tick(live_config, tmp_path):
    """6. Prevent duplicate execution of an already processed signal."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        start_t = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
        df = _generate_synthetic_candles(start_t, count=20)
        loop.last_closed_bar_time = df["time"].iloc[-3]
        loop.last_bar_index = 17

        sig = Signal(
            symbol="XAUUSD", timeframe="M5", bar_index=18,
            direction="BUY", entry_price=2000.0, stop_loss=1990.0, take_profit=2020.0,
            strategy_component="BUY TJL1_TAP", timestamp=str(df["time"].iloc[-2])
        )
        # Pre-seed deduplication store
        loop.processed_signal_keys.add(sig.signal_id)

        with patch.object(loop.market_data, "get_rates_dataframe", return_value=df), \
             patch.object(loop.engine, "process_bar", return_value=[]), \
             patch.object(loop.signal_generator, "generate_signal", return_value=sig), \
             patch.object(loop, "_handle_signal") as mock_handle:
            loop.tick()
            mock_handle.assert_not_called()

def test_risk_check_rejection_blocks_order(live_config, tmp_path):
    """7. Test that pre-trade risk check rejection blocks order submission."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=False)
        loop.verified_mode_str = "DEMO"

        sig = Signal(
            symbol="XAUUSD", timeframe="M5", bar_index=10,
            direction="BUY", entry_price=2000.0, stop_loss=1990.0, take_profit=2020.0,
            strategy_component="BUY TJL1_TAP"
        )

        with patch.object(loop.risk_manager, "validate_pre_order", return_value=(False, "Excessive spread", {})), \
             patch.object(loop.execution, "send_order") as mock_send:
            loop._handle_signal(sig)
            mock_send.assert_not_called()

def test_mt5_order_send_rejection_retcode():
    """8. Test handling of MT5 order_send returning a rejection retcode."""
    mgr = OrderExecutionManager(magic_number=1111, dry_run=False)

    mock_check_ok = MagicMock()
    mock_check_ok.retcode = 0

    mock_result_rejected = MagicMock()
    mock_result_rejected.retcode = 10013  # TRADE_RETCODE_INVALID
    mock_result_rejected.comment = "Invalid volume"
    mock_result_rejected.order = 0
    mock_result_rejected.deal = 0
    mock_result_rejected.volume = 0.0
    mock_result_rejected.price = 0.0

    with patch("mt5_trading_bot.mt5.execution.MT5_AVAILABLE", True), \
         patch("mt5_trading_bot.mt5.execution.mt5") as mock_mt5:
        mock_mt5.order_check.return_value = mock_check_ok
        mock_mt5.order_send.return_value = mock_result_rejected
        mock_mt5.symbol_info_tick.return_value = MagicMock(ask=2000.5, bid=2000.0)
        mock_mt5.symbol_info.return_value = MagicMock(filling_mode=2)
        mock_mt5.ORDER_TYPE_BUY = 0
        mock_mt5.TRADE_ACTION_DEAL = 1
        mock_mt5.ORDER_TIME_GTC = 0
        mock_mt5.ORDER_FILLING_IOC = 1
        mock_mt5.TRADE_RETCODE_DONE = 10009

        res = mgr.send_order("XAUUSD", "BUY", volume=0.1, price=2000.0, sl=1990.0, tp=2020.0)
        assert res is None

def test_successful_mocked_order_submission_and_execution_confirmation():
    """9. Test successful mocked order submission and execution confirmation."""
    mgr = OrderExecutionManager(magic_number=1111, dry_run=False)

    mock_check_ok = MagicMock()
    mock_check_ok.retcode = 0

    mock_result_done = MagicMock()
    mock_result_done.retcode = 10009  # TRADE_RETCODE_DONE
    mock_result_done.comment = "Request completed"
    mock_result_done.order = 888777
    mock_result_done.deal = 999888
    mock_result_done.volume = 0.1
    mock_result_done.price = 2000.5

    with patch("mt5_trading_bot.mt5.execution.MT5_AVAILABLE", True), \
         patch("mt5_trading_bot.mt5.execution.mt5") as mock_mt5:
        mock_mt5.order_check.return_value = mock_check_ok
        mock_mt5.order_send.return_value = mock_result_done
        mock_mt5.symbol_info_tick.return_value = MagicMock(ask=2000.5, bid=2000.0)
        mock_mt5.symbol_info.return_value = MagicMock(filling_mode=2)
        mock_mt5.ORDER_TYPE_BUY = 0
        mock_mt5.TRADE_ACTION_DEAL = 1
        mock_mt5.ORDER_TIME_GTC = 0
        mock_mt5.ORDER_FILLING_IOC = 1
        mock_mt5.TRADE_RETCODE_DONE = 10009

        res = mgr.send_order("XAUUSD", "BUY", volume=0.1, price=2000.0, sl=1990.0, tp=2020.0)
        assert res is not None
        assert res["retcode"] == 10009
        assert res["ticket"] == 888777
        assert res["deal"] == 999888
        assert res["volume"] == 0.1

def test_connection_loss_and_recovery(live_config, tmp_path):
    """10. Test connection loss detection and automatic reconnection in trading loop."""
    signals_file = tmp_path / "processed_signals.json"
    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file):
        loop = LiveTradingLoop(live_config, dry_run=True)
        loop.connection.state = ConnectionState.DISCONNECTED

        with patch.object(loop.connection, "reconnect", return_value=True) as mock_rec, \
             patch.object(loop.market_data, "get_rates_dataframe", return_value=None):
            loop.tick()
            mock_rec.assert_called_once()

def test_account_server_mismatch_blocks_execution(live_config):
    """11. Test account/server mismatch blocking execution safely."""
    conn = MT5Connection(expected_account=5056283582, expected_server="MetaQuotes-Demo")
    conn.state = ConnectionState.CONNECTED

    # Mock different account
    mock_acc = MagicMock()
    mock_acc.login = 99999999
    mock_acc.server = "MetaQuotes-Demo"
    mock_acc.company = "MetaQuotes Ltd"
    mock_acc.balance = 5000.0
    mock_acc.equity = 5000.0
    mock_acc.trade_mode = 0

    with patch("mt5_trading_bot.mt5.connection.mt5") as mock_mt5:
        mock_mt5.account_info.return_value = mock_acc
        assert conn.verify_account(5056283582, "MetaQuotes-Demo", "DEMO") is False
        assert conn.state == ConnectionState.ACCOUNT_MISMATCH
