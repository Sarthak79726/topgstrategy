import json
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from mt5_trading_bot.backend.websocket.hub import WebSocketHub
from mt5_trading_bot.backend.analytics import PerformanceAnalyticsEngine
from mt5_trading_bot.database.models import Base, Trade, Signal


def run_coro(coro):
    """Synchronously advance a pure async coroutine to completion without loopback sockets."""
    try:
        coro.send(None)
    except StopIteration as e:
        return e.value


class MockWebSocket:
    def __init__(self, should_fail_send=False):
        self.accepted = False
        self.sent_messages = []
        self.closed = False
        self.should_fail_send = should_fail_send

    async def accept(self):
        self.accepted = True

    async def send_text(self, text: str):
        if self.should_fail_send:
            raise RuntimeError("Connection dropped by peer")
        self.sent_messages.append(text)

    async def close(self):
        self.closed = True


@pytest.fixture
def test_db_sessionmaker(tmp_path):
    db_file = tmp_path / "test_analytics.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return Session


def test_websocket_hub_connect_and_disconnect():
    hub = WebSocketHub()
    ws1 = MockWebSocket()
    ws2 = MockWebSocket()

    # Connect ws1 to market
    run_coro(hub.connect(ws1, "market"))
    assert ws1.accepted is True
    assert ws1 in hub._channels["market"]
    assert len(hub._channels["market"]) == 1

    # Connect ws2 to account
    run_coro(hub.connect(ws2, "account"))
    assert ws2.accepted is True
    assert ws2 in hub._channels["account"]
    assert len(hub._channels["account"]) == 1

    # Disconnect ws1
    hub.disconnect(ws1, "market")
    assert ws1 not in hub._channels["market"]
    assert len(hub._channels["market"]) == 0
    assert len(hub._channels["account"]) == 1


def test_websocket_hub_broadcast_channel_isolation():
    hub = WebSocketHub()
    ws_market = MockWebSocket()
    ws_account = MockWebSocket()

    run_coro(hub.connect(ws_market, "market"))
    run_coro(hub.connect(ws_account, "account"))

    msg = {"type": "TICK", "price": 2730.5}
    run_coro(hub.broadcast("market", msg))

    # Market received json payload as text
    assert len(ws_market.sent_messages) == 1
    assert json.loads(ws_market.sent_messages[0]) == msg

    # Account received nothing
    assert len(ws_account.sent_messages) == 0


def test_websocket_hub_handles_broken_socket():
    hub = WebSocketHub()
    ws_broken = MockWebSocket(should_fail_send=True)

    run_coro(hub.connect(ws_broken, "executions"))
    assert ws_broken in hub._channels["executions"]

    # Broadcast catches error and disconnects the dead client
    run_coro(hub.broadcast("executions", {"type": "FILL"}))
    assert ws_broken not in hub._channels["executions"]


def test_websocket_hub_helper_broadcasters():
    hub = WebSocketHub()
    ws_market = MockWebSocket()
    ws_account = MockWebSocket()
    ws_exec = MockWebSocket()
    ws_sig = MockWebSocket()

    run_coro(hub.connect(ws_market, "market"))
    run_coro(hub.connect(ws_account, "account"))
    run_coro(hub.connect(ws_exec, "executions"))
    run_coro(hub.connect(ws_sig, "signals"))

    run_coro(hub.broadcast_market({"close": 2735.0}))
    assert len(ws_market.sent_messages) == 1
    assert json.loads(ws_market.sent_messages[0])["type"] == "MARKET_UPDATE"

    run_coro(hub.broadcast_account({"balance": 10000.0}))
    assert len(ws_account.sent_messages) == 1
    assert json.loads(ws_account.sent_messages[0])["type"] == "ACCOUNT_UPDATE"

    run_coro(hub.broadcast_execution({"event": "FILL"}))
    assert len(ws_exec.sent_messages) == 1
    assert json.loads(ws_exec.sent_messages[0])["type"] == "EXECUTION_EVENT"

    run_coro(hub.broadcast_signal({"direction": "BUY"}))
    assert len(ws_sig.sent_messages) == 1
    assert json.loads(ws_sig.sent_messages[0])["type"] == "SIGNAL_GENERATED"


def test_analytics_engine_empty_db():
    engine = PerformanceAnalyticsEngine(session_factory=False)
    metrics = engine.calculate_metrics()

    assert metrics["total_trades"] == 0
    assert metrics["closed_trades"] == 0
    assert metrics["win_rate"] == 0.0
    assert metrics["profit_factor"] == 0.0
    assert metrics["expectancy"] == 0.0
    assert metrics["max_drawdown"] == 0.0


def test_analytics_engine_with_sample_trades(test_db_sessionmaker):
    # Seed trades in in-memory test database
    with test_db_sessionmaker() as db:
        sig = Signal(
            signal_uuid="test-uuid-sig-1",
            symbol="XAUUSD",
            direction="BUY",
            strategy_component="OB_RETEST",
            entry_price=2700.0,
            stop_loss=2690.0,
            take_profit=2720.0
        )
        db.add(sig)
        db.commit()

        trades = [
            Trade(signal_id=sig.id, mt5_ticket=1, symbol="XAUUSD", direction="BUY", volume=0.1, entry_price=2700.0, exit_price=2720.0, profit=200.0, status="CLOSED"),
            Trade(signal_id=sig.id, mt5_ticket=2, symbol="XAUUSD", direction="BUY", volume=0.1, entry_price=2710.0, exit_price=2700.0, profit=-100.0, status="CLOSED"),
            Trade(signal_id=sig.id, mt5_ticket=3, symbol="XAUUSD", direction="BUY", volume=0.1, entry_price=2705.0, exit_price=2735.0, profit=300.0, status="CLOSED"),
            Trade(signal_id=sig.id, mt5_ticket=4, symbol="XAUUSD", direction="BUY", volume=0.1, entry_price=2720.0, exit_price=2715.0, profit=-50.0, status="CLOSED"),
        ]
        db.add_all(trades)
        db.commit()

    engine = PerformanceAnalyticsEngine(session_factory=test_db_sessionmaker)
    metrics = engine.calculate_metrics()

    # Calculations:
    # 4 closed trades: 2 wins (200, 300 = 500 gross win), 2 losses (-100, -50 = 150 gross loss)
    # Win rate = 2/4 = 50.0%
    # Total profit = 500 - 150 = 350.0
    # Profit factor = 500 / 150 = 3.33
    # Average win = 250.0, Average loss = 75.0, R:R = 250 / 75 = 3.33
    # Expectancy = (0.5 * 250) - (0.5 * 75) = 125 - 37.5 = 87.5
    # Max DD over equity curve = 100.0

    assert metrics["total_trades"] == 4
    assert metrics["closed_trades"] == 4
    assert metrics["winning_trades"] == 2
    assert metrics["losing_trades"] == 2
    assert metrics["win_rate"] == 50.0
    assert metrics["gross_profit"] == 500.0
    assert metrics["gross_loss"] == 150.0
    assert metrics["total_profit"] == 350.0
    assert metrics["profit_factor"] == 3.33
    assert metrics["average_win"] == 250.0
    assert metrics["average_loss"] == 75.0
    assert metrics["expectancy"] == 87.5
    assert metrics["max_drawdown"] == 100.0
