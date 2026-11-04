from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import desc, select

from .models import Account, Signal, Trade, ExecutionEvent, StrategyConfig, RiskConfig, BotStatus, utcnow


class SignalRepository:
    """Repository handling strategy signal records with idempotency deduplication."""

    def __init__(self, db: Session):
        self.db = db

    def get_by_uuid(self, signal_uuid: str) -> Optional[Signal]:
        return self.db.execute(
            select(Signal).where(Signal.signal_uuid == signal_uuid)
        ).scalar_one_or_none()

    def get_recent(self, limit: int = 50) -> List[Signal]:
        return list(self.db.execute(
            select(Signal).order_by(desc(Signal.created_at)).limit(limit)
        ).scalars().all())

    def create_or_get(
        self,
        signal_uuid: str,
        symbol: str,
        direction: str,
        strategy_component: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        risk_percentage: float = 1.0,
        status: str = "SIGNAL_GENERATED",
        created_at: Optional[datetime] = None
    ) -> Signal:
        existing = self.get_by_uuid(signal_uuid)
        if existing:
            return existing

        signal = Signal(
            signal_uuid=signal_uuid,
            symbol=symbol,
            direction=direction,
            strategy_component=strategy_component,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            risk_percentage=risk_percentage,
            status=status,
            created_at=created_at or utcnow()
        )
        self.db.add(signal)
        self.db.commit()
        self.db.refresh(signal)
        return signal

    def update_status(self, signal_uuid: str, status: str) -> Optional[Signal]:
        signal = self.get_by_uuid(signal_uuid)
        if signal:
            signal.status = status
            self.db.commit()
            self.db.refresh(signal)
        return signal


class TradeRepository:
    """Repository managing executed trades and position records."""

    def __init__(self, db: Session):
        self.db = db

    def get_by_ticket(self, mt5_ticket: int) -> Optional[Trade]:
        return self.db.execute(
            select(Trade).where(Trade.mt5_ticket == mt5_ticket)
        ).scalar_one_or_none()

    def get_recent(self, limit: int = 50) -> List[Trade]:
        return list(self.db.execute(
            select(Trade).order_by(desc(Trade.opened_at)).limit(limit)
        ).scalars().all())

    def create_or_update(
        self,
        mt5_ticket: int,
        symbol: str,
        direction: str,
        volume: float,
        entry_price: float,
        exit_price: Optional[float] = None,
        profit: float = 0.0,
        status: str = "EXECUTED",
        signal_id: Optional[int] = None,
        opened_at: Optional[datetime] = None,
        closed_at: Optional[datetime] = None
    ) -> Trade:
        trade = self.get_by_ticket(mt5_ticket)
        if trade:
            trade.exit_price = exit_price if exit_price is not None else trade.exit_price
            trade.profit = profit
            trade.status = status
            if closed_at:
                trade.closed_at = closed_at
        else:
            trade = Trade(
                signal_id=signal_id,
                mt5_ticket=mt5_ticket,
                symbol=symbol,
                direction=direction,
                volume=volume,
                entry_price=entry_price,
                exit_price=exit_price,
                profit=profit,
                status=status,
                opened_at=opened_at or utcnow(),
                closed_at=closed_at
            )
            self.db.add(trade)

        self.db.commit()
        self.db.refresh(trade)
        return trade

    def record_close(self, mt5_ticket: int, exit_price: float, profit: float, closed_at: Optional[datetime] = None) -> Optional[Trade]:
        trade = self.get_by_ticket(mt5_ticket)
        if trade:
            trade.exit_price = exit_price
            trade.profit = profit
            trade.status = "CLOSED"
            trade.closed_at = closed_at or utcnow()
            self.db.commit()
            self.db.refresh(trade)
        return trade


class ExecutionEventRepository:
    """Audit log repository for trade execution lifecycle transitions."""

    def __init__(self, db: Session):
        self.db = db

    def log_event(
        self,
        signal_id: Optional[int],
        event_type: str,
        message: str,
        mt5_retcode: Optional[int] = None
    ) -> ExecutionEvent:
        event = ExecutionEvent(
            signal_id=signal_id,
            event_type=event_type,
            message=message,
            mt5_retcode=mt5_retcode,
            created_at=utcnow()
        )
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        return event

    def get_events_for_signal(self, signal_id: int) -> List[ExecutionEvent]:
        return list(self.db.execute(
            select(ExecutionEvent)
            .where(ExecutionEvent.signal_id == signal_id)
            .order_by(ExecutionEvent.created_at)
        ).scalars().all())


class AccountRepository:
    """Repository managing MT5 account telemetry."""

    def __init__(self, db: Session):
        self.db = db

    def get_by_identifier(self, account_identifier: str) -> Optional[Account]:
        return self.db.execute(
            select(Account).where(Account.account_identifier == str(account_identifier))
        ).scalar_one_or_none()

    def upsert(
        self,
        account_identifier: str,
        broker: str,
        currency: str,
        balance: float,
        equity: float
    ) -> Account:
        acc = self.get_by_identifier(account_identifier)
        if acc:
            acc.broker = broker
            acc.currency = currency
            acc.balance = balance
            acc.equity = equity
            acc.updated_at = utcnow()
        else:
            acc = Account(
                account_identifier=str(account_identifier),
                broker=broker,
                currency=currency,
                balance=balance,
                equity=equity,
                updated_at=utcnow()
            )
            self.db.add(acc)

        self.db.commit()
        self.db.refresh(acc)
        return acc


class RiskConfigRepository:
    """Repository managing dynamic risk controls."""

    def __init__(self, db: Session):
        self.db = db

    def get_config(self) -> RiskConfig:
        config = self.db.execute(select(RiskConfig)).scalar_one_or_none()
        if not config:
            config = RiskConfig(
                risk_percentage=1.0,
                max_daily_drawdown=5.0,
                max_open_positions=1,
                max_spread=30.0,
                updated_at=utcnow()
            )
            self.db.add(config)
            self.db.commit()
            self.db.refresh(config)
        return config

    def update_config(
        self,
        risk_percentage: Optional[float] = None,
        max_daily_drawdown: Optional[float] = None,
        max_open_positions: Optional[int] = None,
        max_spread: Optional[float] = None
    ) -> RiskConfig:
        cfg = self.get_config()
        if risk_percentage is not None:
            cfg.risk_percentage = risk_percentage
        if max_daily_drawdown is not None:
            cfg.max_daily_drawdown = max_daily_drawdown
        if max_open_positions is not None:
            cfg.max_open_positions = max_open_positions
        if max_spread is not None:
            cfg.max_spread = max_spread
        cfg.updated_at = utcnow()

        self.db.commit()
        self.db.refresh(cfg)
        return cfg


class BotStatusRepository:
    """Repository managing worker heartbeat and process lifecycle status."""

    def __init__(self, db: Session):
        self.db = db

    def get_status(self) -> BotStatus:
        status = self.db.execute(select(BotStatus)).scalar_one_or_none()
        if not status:
            status = BotStatus(
                process_status="STOPPED",
                trading_mode="DEMO",
                mt5_connected=False,
                last_heartbeat=utcnow(),
                updated_at=utcnow()
            )
            self.db.add(status)
            self.db.commit()
            self.db.refresh(status)
        return status

    def record_heartbeat(
        self,
        process_status: str,
        trading_mode: str,
        mt5_connected: bool
    ) -> BotStatus:
        status = self.get_status()
        status.process_status = process_status
        status.trading_mode = trading_mode
        status.mt5_connected = mt5_connected
        status.last_heartbeat = utcnow()
        status.updated_at = utcnow()

        self.db.commit()
        self.db.refresh(status)
        return status

