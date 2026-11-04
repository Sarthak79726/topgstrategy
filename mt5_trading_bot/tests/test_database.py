import os
import json
import pytest
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mt5_trading_bot.database.session import Base
from mt5_trading_bot.database.models import Account, Signal, Trade, ExecutionEvent, RiskConfig, BotStatus
from mt5_trading_bot.database.repository import (
    SignalRepository, TradeRepository, AccountRepository,
    RiskConfigRepository, BotStatusRepository, ExecutionEventRepository
)
from mt5_trading_bot.database.csv_exporter import CSVDataSync
from mt5_trading_bot.backend.routers import telemetry


@pytest.fixture
def db_session(tmp_path):
    """Provide an isolated in-memory or SQLite database session for unit testing."""
    db_file = tmp_path / "test_trading.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        test_engine.dispose()


def test_account_repository(db_session):
    """Test account upsert and retrieval without password exposure."""
    repo = AccountRepository(db_session)
    acc = repo.upsert("5056283582", "MetaQuotes-Demo", "USD", 10000.0, 10500.0)

    assert acc.id is not None
    assert acc.account_identifier == "5056283582"
    assert acc.balance == 10000.0
    assert acc.equity == 10500.0

    # Upsert existing account updates balance
    updated = repo.upsert("5056283582", "MetaQuotes-Demo", "USD", 10200.0, 10800.0)
    assert updated.id == acc.id
    assert updated.balance == 10200.0


def test_signal_repository_deduplication(db_session):
    """Test signal creation, idempotency, and status updates."""
    repo = SignalRepository(db_session)

    sig1 = repo.create_or_get(
        signal_uuid="SIG_EURUSD_001",
        symbol="EURUSD",
        direction="BUY",
        strategy_component="OB_RETEST",
        entry_price=1.0850,
        stop_loss=1.0820,
        take_profit=1.0910,
        risk_percentage=1.0
    )
    assert sig1.id is not None
    assert sig1.status == "SIGNAL_GENERATED"

    # Idempotent call with duplicate UUID returns existing record
    sig2 = repo.create_or_get(
        signal_uuid="SIG_EURUSD_001",
        symbol="EURUSD",
        direction="BUY",
        strategy_component="OB_RETEST",
        entry_price=1.0850,
        stop_loss=1.0820,
        take_profit=1.0910
    )
    assert sig2.id == sig1.id

    # Update status
    updated = repo.update_status("SIG_EURUSD_001", "RISK_APPROVED")
    assert updated.status == "RISK_APPROVED"


def test_trade_repository_lifecycle(db_session):
    """Test trade creation, ticket deduplication, and closure recording."""
    trade_repo = TradeRepository(db_session)
    sig_repo = SignalRepository(db_session)

    sig = sig_repo.create_or_get(
        signal_uuid="SIG_XAUUSD_002",
        symbol="XAUUSD",
        direction="SELL",
        strategy_component="FVG_TAP",
        entry_price=2740.0,
        stop_loss=2745.0,
        take_profit=2730.0
    )

    trade = trade_repo.create_or_update(
        mt5_ticket=1234567,
        symbol="XAUUSD",
        direction="SELL",
        volume=0.25,
        entry_price=2740.0,
        status="EXECUTED",
        signal_id=sig.id
    )
    assert trade.id is not None
    assert trade.mt5_ticket == 1234567
    assert trade.signal_id == sig.id

    # Duplicate ticket updates without inserting second row
    trade_dup = trade_repo.create_or_update(
        mt5_ticket=1234567,
        symbol="XAUUSD",
        direction="SELL",
        volume=0.25,
        entry_price=2740.0,
        profit=50.0
    )
    assert trade_dup.id == trade.id
    assert trade_dup.profit == 50.0

    # Record position closure
    closed = trade_repo.record_close(1234567, exit_price=2730.0, profit=250.0)
    assert closed.status == "CLOSED"
    assert closed.exit_price == 2730.0
    assert closed.closed_at is not None


def test_execution_event_audit_trail(db_session):
    """Test logging and retrieval of execution lifecycle audit events."""
    sig_repo = SignalRepository(db_session)
    event_repo = ExecutionEventRepository(db_session)

    sig = sig_repo.create_or_get(
        signal_uuid="SIG_AUDUSD_003",
        symbol="AUDUSD",
        direction="BUY",
        strategy_component="TJL_BREAK",
        entry_price=0.6650,
        stop_loss=0.6620,
        take_profit=0.6710
    )

    ev1 = event_repo.log_event(sig.id, "SIGNAL_GENERATED", "Signal emitted by TJL strategy")
    ev2 = event_repo.log_event(sig.id, "RISK_APPROVED", "Pre-trade risk criteria met")
    ev3 = event_repo.log_event(sig.id, "ORDER_SUBMITTED", "Order sent to MT5 IPC", mt5_retcode=10009)

    events = event_repo.get_events_for_signal(sig.id)
    assert len(events) == 3
    assert events[0].event_type == "SIGNAL_GENERATED"
    assert events[2].mt5_retcode == 10009


def test_risk_config_repository(db_session):
    """Test dynamic risk parameters retrieval and updates."""
    repo = RiskConfigRepository(db_session)
    config = repo.get_config()
    assert config.risk_percentage == 1.0
    assert config.max_spread == 30.0

    updated = repo.update_config(risk_percentage=2.5, max_spread=20.0)
    assert updated.risk_percentage == 2.5
    assert updated.max_spread == 20.0


def test_bot_status_heartbeat(db_session):
    """Test bot worker heartbeat tracking."""
    repo = BotStatusRepository(db_session)
    status = repo.record_heartbeat("RUNNING", "LIVE", True)

    assert status.process_status == "RUNNING"
    assert status.trading_mode == "LIVE"
    assert status.mt5_connected is True
    assert status.last_heartbeat is not None


def test_csv_sync_import_and_export(tmp_path, db_session):
    """Test bidirectional CSV backfilling and exporting."""
    logs_dir = tmp_path / "csv_test_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    sig_csv = logs_dir / "signals.csv"
    with open(sig_csv, "w", encoding="utf-8") as f:
        f.write("timestamp,symbol,timeframe,signal_id,direction,entry,stop_loss,take_profit,strategy_component,reason\n")
        f.write("2026-11-03T20:00:00,XAUUSD,M5,SIG_CSV_01,BUY,2735.0,2730.0,2745.0,OB,OrderBlockTap\n")

    trade_csv = logs_dir / "trades.csv"
    with open(trade_csv, "w", encoding="utf-8") as f:
        f.write("timestamp,ticket,symbol,order_type,volume,price,sl,tp,retcode,result_comment\n")
        f.write("2026-11-03T20:00:02,8888001,XAUUSD,BUY,0.15,2735.0,2730.0,2745.0,10009,SIMULATED\n")

    sync = CSVDataSync(logs_dir=logs_dir)
    res = sync.import_existing_csvs(db_session)
    assert res["signals"] == 1
    assert res["trades"] == 1

    # Verify queryable from DB
    sig_repo = SignalRepository(db_session)
    assert sig_repo.get_by_uuid("SIG_CSV_01") is not None

    trade_repo = TradeRepository(db_session)
    assert trade_repo.get_by_ticket(8888001) is not None

    # Test export
    out_sig = sync.export_signals_csv(db_session, logs_dir / "export_test_signals.csv")
    assert out_sig.exists()
    assert "SIG_CSV_01" in out_sig.read_text(encoding="utf-8")

    out_trades = sync.export_trades_csv(db_session, logs_dir / "export_test_trades.csv")
    assert out_trades.exists()
    assert "8888001" in out_trades.read_text(encoding="utf-8")


def test_api_risk_config_endpoints():
    """Test /api/risk/config GET and PUT endpoints."""
    cfg = telemetry.get_risk_config()
    assert "risk_percentage" in cfg
    assert "max_daily_drawdown" in cfg

    updated = telemetry.update_risk_config(
        telemetry.RiskConfigUpdate(risk_percentage=1.5, max_spread=25.0)
    )
    assert updated["risk_percentage"] == 1.5
    assert updated["max_spread"] == 25.0


def test_api_export_endpoints():
    """Test file generation for /api/export/signals and /api/export/trades."""
    sig_file_resp = telemetry.export_signals()
    assert sig_file_resp.media_type == "text/csv"
    assert sig_file_resp.filename == "signals_export.csv"

    trades_file_resp = telemetry.export_trades()
    assert trades_file_resp.media_type == "text/csv"
    assert trades_file_resp.filename == "trades_export.csv"

