import os
import json
import pytest
from pathlib import Path

from mt5_trading_bot.backend.app import create_app
from mt5_trading_bot.backend.state_sync import StateSyncService
from mt5_trading_bot.backend.routers import telemetry


@pytest.fixture
def test_env(tmp_path):
    """Fixture providing isolated mock state files and StateSyncService."""
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Populate mock status file
    status_file = logs_dir / "bot_status.json"
    status_content = {
        "pid": 99999,
        "status": "RUNNING",
        "uptime_seconds": 1200,
        "last_heartbeat": "2026-11-03T20:00:00.000000+00:00",
        "execution_mode": "DEMO",
        "dry_run": False,
        "account": 5056283582,
        "server": "MetaQuotes-Demo",
        "company": "MetaQuotes Ltd.",
        "balance": 10500.25,
        "equity": 10750.50,
        "margin": 250.0,
        "free_margin": 10500.50,
        "floating_pnl": 250.25,
        "symbol": "XAUUSD",
        "timeframe": "M5",
        "open_positions_count": 1,
        "open_positions": [
            {
                "ticket": 7891011,
                "symbol": "XAUUSD",
                "type": "BUY",
                "volume": 0.10,
                "price_open": 2730.00,
                "price_current": 2732.50,
                "sl": 2725.00,
                "tp": 2740.00,
                "profit": 250.0,
                "magic": 26091901,
                "time": 1730660000
            }
        ],
        "trades_today": 2,
        "consecutive_losses": 0,
        "connection_state": "CONNECTED"
    }
    with open(status_file, "w", encoding="utf-8") as f:
        json.dump(status_content, f)

    # 2. Populate mock market_state.json
    market_file = logs_dir / "market_state.json"
    market_content = {
        "trend": "BULLISH",
        "current_price": 2732.50,
        "ema132": 2728.00,
        "ema_status": "ABOVE",
        "active_levels": [
            {"txt": "OB", "top": 2731.50, "bot": 2729.00, "dir": 1},
            {"txt": "FVG", "top": 2725.00, "bot": 2723.00, "dir": 1}
        ],
        "rates": [
            {"time": "2026-11-03 19:50:00", "open": 2728.0, "high": 2731.0, "low": 2727.5, "close": 2730.5},
            {"time": "2026-11-03 19:55:00", "open": 2730.5, "high": 2733.0, "low": 2730.0, "close": 2732.5}
        ],
        "updated_at": "2026-11-03T20:00:00.000000+00:00"
    }
    with open(market_file, "w", encoding="utf-8") as f:
        json.dump(market_content, f)

    # 3. Populate mock signals.csv
    signals_csv = logs_dir / "signals.csv"
    with open(signals_csv, "w", encoding="utf-8") as f:
        f.write("timestamp,symbol,timeframe,signal_id,direction,entry,stop_loss,take_profit,strategy_component,reason\n")
        f.write("2026-11-03T19:55:00,XAUUSD,M5,SIG_001,BUY,2730.50,2725.50,2740.50,OB_RETEST,OrderBlockTap\n")

    # 4. Populate mock trades.csv
    trades_csv = logs_dir / "trades.csv"
    with open(trades_csv, "w", encoding="utf-8") as f:
        f.write("timestamp,ticket,symbol,order_type,volume,price,sl,tp,retcode,result_comment\n")
        f.write("2026-11-03T19:55:02,7891011,XAUUSD,BUY,0.10,2730.50,2725.50,2740.50,10009,TRADE_SUCCESS\n")

    # Inject into telemetry state_sync
    from mt5_trading_bot.backend import state_sync as sync_module
    original_service = sync_module.state_sync
    mock_service = StateSyncService(logs_dir=logs_dir, session_factory=False)
    sync_module.state_sync = mock_service
    telemetry.state_sync = mock_service

    yield mock_service

    # Restore original
    sync_module.state_sync = original_service
    telemetry.state_sync = original_service


def test_get_status_endpoint(test_env):
    """Verify /api/status endpoint response schema and values."""
    data = telemetry.get_status()

    assert data["account"] == 5056283582
    assert data["company"] == "MetaQuotes Ltd."
    assert data["balance"] == 10500.25
    assert data["equity"] == 10750.50
    assert data["margin"] == 250.0
    assert data["free_margin"] == 10500.50
    assert data["floating_pnl"] == 250.25
    assert data["open_positions"] == 1
    assert data["symbol"] == "XAUUSD"
    assert data["total_signals"] == 1
    assert data["total_trades"] == 1
    assert data["bot_status"] == "RUNNING"
    assert data["connection_state"] == "CONNECTED"


def test_get_account_alias(test_env):
    """Verify /api/account matches /api/status."""
    assert telemetry.get_account() == telemetry.get_status()


def test_get_positions_endpoint(test_env):
    """Verify /api/positions parses active position list."""
    positions = telemetry.get_positions()
    assert len(positions) == 1
    pos = positions[0]
    assert pos["ticket"] == 7891011
    assert pos["symbol"] == "XAUUSD"
    assert pos["type"] == "BUY"
    assert pos["volume"] == 0.10
    assert pos["profit"] == 250.0


def test_get_signals_endpoint(test_env):
    """Verify /api/signals reads and limits CSV signals."""
    signals = telemetry.get_signals(limit=50)
    assert len(signals) == 1
    sig = signals[0]
    assert sig["signal_id"] == "SIG_001"
    assert sig["direction"] == "BUY"
    assert float(sig["entry"]) == 2730.50


def test_get_trades_endpoint(test_env):
    """Verify /api/trades reads and limits CSV trades."""
    trades = telemetry.get_trades(limit=50)
    assert len(trades) == 1
    tr = trades[0]
    assert tr["ticket"] == "7891011"
    assert tr["order_type"] == "BUY"


def test_get_rates_endpoint(test_env):
    """Verify /api/rates returns synced rate bars."""
    rates = telemetry.get_rates(limit=50)
    assert len(rates) == 2
    assert rates[1]["close"] == 2732.5


def test_get_levels_endpoint(test_env):
    """Verify /api/levels returns active structure levels."""
    levels = telemetry.get_levels()
    assert levels["trend"] == "BULLISH"
    assert levels["current_price"] == 2732.50
    assert levels["ema132"] == 2728.00
    assert levels["ema_status"] == "ABOVE"
    assert len(levels["active_levels"]) == 2
    assert levels["active_levels"][0]["txt"] == "OB"


def test_health_check_endpoint(test_env):
    """Verify /api/health returns healthy operational status."""
    data = telemetry.health_check()
    assert data["status"] == "healthy"
    assert data["worker_status"] == "RUNNING"
    assert data["connection_state"] == "CONNECTED"


def test_openapi_schema_generation():
    """Verify OpenAPI schema is generated properly with all required REST routes."""
    app = create_app()
    schema = app.openapi()
    assert schema["info"]["title"] == "JaduTona Algo — Algorithmic Trading Platform API"
    assert "/api/status" in schema["paths"]
    assert "/api/positions" in schema["paths"]
    assert "/api/signals" in schema["paths"]
    assert "/api/trades" in schema["paths"]
    assert "/api/rates" in schema["paths"]
    assert "/api/levels" in schema["paths"]
    assert "/api/health" in schema["paths"]


def test_static_dashboard_files_exist():
    """Verify the static dashboard files are present for FastAPI mounting."""
    web_dir = Path(__file__).resolve().parent.parent / "web"
    assert (web_dir / "index.html").exists()
    assert (web_dir / "styles.css").exists()
    assert (web_dir / "app.js").exists()


def test_state_sync_fallback_when_files_missing(tmp_path):
    """Verify StateSyncService provides graceful fallbacks with zero exceptions when files are absent."""
    empty_dir = tmp_path / "empty_logs"
    empty_dir.mkdir(parents=True, exist_ok=True)
    service = StateSyncService(logs_dir=empty_dir, session_factory=False)

    status = service.get_status()
    assert status["balance"] == 0.0
    assert status["open_positions"] == 0
    assert status["bot_status"] == "OFFLINE"
    assert status["total_signals"] == 0
    assert status["total_trades"] == 0

    assert service.get_positions() == []
    assert service.get_signals() == []
    assert service.get_trades() == []
    assert service.get_rates() == []

    levels = service.get_levels()
    assert levels["trend"] == "NEUTRAL"
    assert levels["active_levels"] == []
