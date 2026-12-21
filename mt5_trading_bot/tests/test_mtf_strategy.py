import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from mt5_trading_bot.config import Config
from mt5_trading_bot.engine.trading_loop import LiveTradingLoop
from mt5_trading_bot.mt5.connection import ConnectionState
from mt5_trading_bot.signals.signal_generator import SignalGenerator
from mt5_trading_bot.strategy.bos_choch import StructureEvent
from mt5_trading_bot.strategy.state import Level


def _make_mtf_config():
    return Config(
        SYMBOL="XAUUSD",
        TIMEFRAME="M5",
        EXECUTION_TIMEFRAME="M5",
        LEVEL_TIMEFRAMES=["H4", "H1", "M15", "M5"],
        EXECUTION_MODE="DEMO",
        EXPECTED_MT5_ACCOUNT=8642637,
        EXPECTED_MT5_SERVER="EasyTradingOnlineLtd-Demo",
        MAX_BARS=100,
        STOP_ON_TAP=True,
        STOP_ISS_34_BY_WICK_TAP=True,
        ENABLE_ISS=True,
        TAP_SOURCE="TapByWick",
        ZONE_BODY_PCT=1.0,
        DEFAULT_SL_PIPS=50.0,
        DEFAULT_TP_PIPS=150.0,
    )


def _make_trending_with_choch(start_time: datetime, step_minutes: int, count: int, base: float = 3600.0):
    """Build deterministic OHLC candles that create shifts, retracements, BOS, and CHOCH levels."""
    rows = []
    price = base
    for i in range(count):
        ts = start_time + timedelta(minutes=i * step_minutes)
        cycle = i % 10
        if cycle < 4:
            o = price
            c = price + 4.0
            h = c + 1.0
            l = o - 1.0
        elif cycle == 4:
            o = price
            c = price - 3.0
            h = o + 1.0
            l = c - 1.0
        elif cycle < 8:
            o = price
            c = price - 5.0
            h = o + 1.0
            l = c - 1.0
        else:
            o = price
            c = price + 4.0
            h = c + 1.0
            l = o - 1.0
        price = c
        rows.append({
            "time": ts,
            "open": round(o, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "close": round(c, 2),
            "volume": 100 + i,
        })
    return pd.DataFrame(rows)


def test_mtf_warmup_builds_independent_engines_without_orders(tmp_path):
    cfg = _make_mtf_config()
    signals_file = tmp_path / "processed_signals.json"
    market_file = tmp_path / "market_state.json"
    status_file = tmp_path / "bot_status.json"

    start = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
    dfs = {
        "H4": _make_trending_with_choch(start, 240, 35, 3500.0),
        "H1": _make_trending_with_choch(start, 60, 45, 3550.0),
        "M15": _make_trending_with_choch(start, 15, 55, 3600.0),
        "M5": _make_trending_with_choch(start, 5, 65, 3620.0),
    }

    with patch("mt5_trading_bot.engine.trading_loop.PROCESSED_SIGNALS_PATH", signals_file), \
         patch("mt5_trading_bot.engine.trading_loop.MARKET_STATE_PATH", market_file), \
         patch("mt5_trading_bot.engine.trading_loop.STATUS_FILE_PATH", status_file):
        loop = LiveTradingLoop(cfg, dry_run=True)
        loop.connection.state = ConnectionState.CONNECTED

        with patch.object(
            loop.market_data,
            "get_rates_dataframe",
            side_effect=lambda symbol, timeframe, count: dfs[timeframe],
        ), patch.object(loop.execution, "send_order") as mock_send:
            loop.perform_warmup()
            loop.update_status_file("RUNNING")
            mock_send.assert_not_called()

        assert list(loop.engines.keys()) == ["H4", "H1", "M15", "M5"]
        assert loop.warmup_completed is True
        for tf in ("H4", "H1", "M15", "M5"):
            eng = loop.engines[tf]
            assert len(eng.state.levels) > 0
            assert all(lv.bornTime is not None for lv in eng.state.levels)

        mkt = json.loads(market_file.read_text(encoding="utf-8"))
        assert set(mkt["timeframes"].keys()) == {"H4", "H1", "M15", "M5"}
        for tf in ("H4", "H1", "M15", "M5"):
            assert "trend" in mkt["timeframes"][tf]
            assert "phase" in mkt["timeframes"][tf]
            assert "active_levels" in mkt["timeframes"][tf]

        st = json.loads(status_file.read_text(encoding="utf-8"))
        assert st["execution_timeframe"] == "M5"
        assert st["level_timeframes"] == ["H4", "H1", "M15", "M5"]
        assert set(st["timeframes"].keys()) == {"H4", "H1", "M15", "M5"}


def test_m5_tap_on_htf_level_deactivates_and_prevents_duplicate_triggers():
    cfg = _make_mtf_config()
    loop_engines = {
        "H4": __import__("mt5_trading_bot.strategy.strategy", fromlist=["StrategyEngine"]).StrategyEngine(cfg, timeframe="H4"),
        "H1": __import__("mt5_trading_bot.strategy.strategy", fromlist=["StrategyEngine"]).StrategyEngine(cfg, timeframe="H1"),
        "M15": __import__("mt5_trading_bot.strategy.strategy", fromlist=["StrategyEngine"]).StrategyEngine(cfg, timeframe="M15"),
        "M5": __import__("mt5_trading_bot.strategy.strategy", fromlist=["StrategyEngine"]).StrategyEngine(cfg, timeframe="M5"),
    }

    # H1 level born when the 10:00-11:00 H1 bar closed (bornTime = 11:00 UTC)
    h1_born_close = pd.Timestamp("2026-12-18 11:00:00+00:00")
    h1_level = Level(
        left=10, right=10, top=3660.0, bot=3655.0, col="orange", txt="SELL TJL2",
        kind=2, dir=-1, active=True, deleted=False, bornBar=10, bornTime=h1_born_close,
    )
    loop_engines["H1"].state.trend = -1
    loop_engines["H1"].state.levels.append(h1_level)

    # Identical level name on M5 too: H1 must win priority AND signal_ids must differ by TF prefix
    m5_level = Level(
        left=5, right=5, top=3660.0, bot=3655.0, col="orange", txt="SELL TJL2",
        kind=2, dir=-1, active=True, deleted=False, bornBar=5, bornTime=pd.Timestamp("2026-12-18 10:50:00+00:00"),
    )
    loop_engines["M5"].state.trend = -1
    loop_engines["M5"].state.levels.append(m5_level)

    sig_gen = SignalGenerator(symbol="XAUUSD", timeframe="M5", default_sl_pips=50.0, default_tp_pips=150.0)

    # 1. Exact M5 bar closing at 11:00 (open=10:55) must NOT tap the H1 level born at 11:00
    m5_same_bar = pd.DataFrame([{
        "time": pd.Timestamp("2026-12-18 10:55:00+00:00"),
        "open": 3654.0, "high": 3658.0, "low": 3653.0, "close": 3654.5,
    }])
    # Temporarily disable M5 level to verify H1 bornTime guard directly
    m5_level.active = False
    sig_same = sig_gen.generate_mtf_signal(
        loop_engines, {"H4": [], "H1": [], "M15": [], "M5": []}, m5_same_bar, m5_bar_index=20
    )
    assert sig_same is None
    assert h1_level.active is True

    # 2. Next M5 bar (open=11:00, close=11:05) taps H1 zone -> emits single H1-tagged SELL and deactivates level
    m5_tap_bar = pd.DataFrame([{
        "time": pd.Timestamp("2026-12-18 11:00:00+00:00"),
        "open": 3654.5, "high": 3659.0, "low": 3654.0, "close": 3656.0,
    }])
    sig_tap = sig_gen.generate_mtf_signal(
        loop_engines, {"H4": [], "H1": [], "M15": [], "M5": []}, m5_tap_bar, m5_bar_index=21
    )
    assert sig_tap is not None
    assert sig_tap.direction == "SELL"
    assert sig_tap.source_timeframe == "H1"
    assert sig_tap.signal_id.startswith("H1_SELL TJL2_TAP_")
    assert sig_tap.stop_loss == pytest.approx(3660.0 + 1.0)  # max(3660, 3659) + 10 pips * 0.1
    assert sig_tap.take_profit == pytest.approx(3656.0 - 15.0)  # 150 pips * 0.1
    assert h1_level.active is False

    # 3. Subsequent M5 candle still inside the same zone must NOT re-trigger
    m5_next_bar = pd.DataFrame([{
        "time": pd.Timestamp("2026-12-18 11:05:00+00:00"),
        "open": 3656.0, "high": 3658.5, "low": 3654.5, "close": 3655.5,
    }])
    sig_dup = sig_gen.generate_mtf_signal(
        loop_engines, {"H4": [], "H1": [], "M15": [], "M5": []}, m5_next_bar, m5_bar_index=22
    )
    assert sig_dup is None


def test_iss4_priority_higher_timeframe_first():
    cfg = _make_mtf_config()
    from mt5_trading_bot.strategy.strategy import StrategyEngine
    engines = {tf: StrategyEngine(cfg, timeframe=tf) for tf in ("H4", "H1", "M15", "M5")}
    sig_gen = SignalGenerator(symbol="XAUUSD", timeframe="M5", default_sl_pips=50.0, default_tp_pips=150.0)

    df_m5 = pd.DataFrame([{
        "time": pd.Timestamp("2026-12-18 12:00:00+00:00"),
        "open": 3640.0, "high": 3645.0, "low": 3638.0, "close": 3644.0,
    }])
    events = {
        "H4": [],
        "H1": [StructureEvent(type="BULL_ISS4_CONFIRMED", bar_index=50, price=3644.0)],
        "M15": [],
        "M5": [StructureEvent(type="BEAR_ISS4_CONFIRMED", bar_index=100, price=3644.0)],
    }
    sig = sig_gen.generate_mtf_signal(engines, events, df_m5, m5_bar_index=100)
    assert sig is not None
    assert sig.direction == "BUY"
    assert sig.source_timeframe == "H1"
    assert sig.signal_id.startswith("H1_BULL_ISS4_CONFIRMED_")
