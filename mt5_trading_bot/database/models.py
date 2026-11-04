import json
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from sqlalchemy import (
    Column, Integer, BigInteger, String, Float, Boolean,
    DateTime, ForeignKey, Text, Index, UniqueConstraint
)
from sqlalchemy.orm import relationship

from .session import Base


def utcnow():
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


class Account(Base):
    """
    MT5 Account entity tracking balance, equity, and broker metadata.
    Passwords are never stored in the database.
    """
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    account_identifier = Column(String(64), unique=True, index=True, nullable=False)
    broker = Column(String(128), nullable=False, default="MetaQuotes-Demo")
    currency = Column(String(16), nullable=False, default="USD")
    balance = Column(Float, nullable=False, default=0.0)
    equity = Column(Float, nullable=False, default=0.0)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "account_identifier": self.account_identifier,
            "broker": self.broker,
            "currency": self.currency,
            "balance": self.balance,
            "equity": self.equity,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }


class Signal(Base):
    """
    Pine Script indicator signal records with idempotency enforcement.
    """
    __tablename__ = "signals"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    signal_uuid = Column(String(128), unique=True, index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    direction = Column(String(16), nullable=False)  # BUY or SELL
    strategy_component = Column(String(64), nullable=False)  # e.g. OB, FVG, TJL, QML
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    risk_percentage = Column(Float, nullable=False, default=1.0)
    status = Column(String(32), nullable=False, default="SIGNAL_GENERATED", index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    # Relationships
    trades = relationship("Trade", back_populates="signal", cascade="all, delete-orphan")
    execution_events = relationship("ExecutionEvent", back_populates="signal", cascade="all, delete-orphan")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "signal_uuid": self.signal_uuid,
            "symbol": self.symbol,
            "direction": self.direction,
            "strategy_component": self.strategy_component,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "risk_percentage": self.risk_percentage,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }


class Trade(Base):
    """
    Executed MT5 market orders and positions with ticket deduplication.
    """
    __tablename__ = "trades"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    signal_id = Column(Integer, ForeignKey("signals.id", ondelete="SET NULL"), nullable=True, index=True)
    mt5_ticket = Column(BigInteger, unique=True, index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    direction = Column(String(16), nullable=False)  # BUY or SELL
    volume = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=True)
    profit = Column(Float, nullable=False, default=0.0)
    status = Column(String(32), nullable=False, default="EXECUTED", index=True)
    opened_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationship
    signal = relationship("Signal", back_populates="trades")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "signal_id": self.signal_id,
            "mt5_ticket": self.mt5_ticket,
            "symbol": self.symbol,
            "direction": self.direction,
            "volume": self.volume,
            "entry_price": self.entry_price,
            "exit_price": self.exit_price,
            "profit": self.profit,
            "status": self.status,
            "opened_at": self.opened_at.isoformat() if self.opened_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None
        }


class ExecutionEvent(Base):
    """
    Audit log of order routing, risk validation transitions, and MT5 return codes.
    """
    __tablename__ = "execution_events"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    signal_id = Column(Integer, ForeignKey("signals.id", ondelete="CASCADE"), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    message = Column(Text, nullable=False)
    mt5_retcode = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    # Relationship
    signal = relationship("Signal", back_populates="execution_events")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "signal_id": self.signal_id,
            "event_type": self.event_type,
            "message": self.message,
            "mt5_retcode": self.mt5_retcode,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }


class StrategyConfig(Base):
    """
    Dynamic strategy parameters and toggle controls.
    """
    __tablename__ = "strategy_config"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    strategy_name = Column(String(64), unique=True, index=True, nullable=False)
    enabled = Column(Boolean, default=True, nullable=False)
    configuration_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "strategy_name": self.strategy_name,
            "enabled": self.enabled,
            "configuration": json.loads(self.configuration_json) if self.configuration_json else {},
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }


class RiskConfig(Base):
    """
    Configurable risk parameters for pre-trade validation.
    """
    __tablename__ = "risk_config"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    risk_percentage = Column(Float, nullable=False, default=1.0)
    max_daily_drawdown = Column(Float, nullable=False, default=5.0)
    max_open_positions = Column(Integer, nullable=False, default=1)
    max_spread = Column(Float, nullable=False, default=30.0)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "risk_percentage": self.risk_percentage,
            "max_daily_drawdown": self.max_daily_drawdown,
            "max_open_positions": self.max_open_positions,
            "max_spread": self.max_spread,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }


class BotStatus(Base):
    """
    Worker lifecycle status, heartbeat, and connection states.
    """
    __tablename__ = "bot_status"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    process_status = Column(String(32), nullable=False, default="STOPPED", index=True)
    trading_mode = Column(String(32), nullable=False, default="DEMO")
    mt5_connected = Column(Boolean, nullable=False, default=False)
    last_heartbeat = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "process_status": self.process_status,
            "trading_mode": self.trading_mode,
            "mt5_connected": self.mt5_connected,
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }

