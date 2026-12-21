import os
import json
import csv
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from ..config import Config
from ..utils.logger import LOGS_DIR
from ..database.session import SessionLocal
from ..database.models import Account, Signal, Trade, ExecutionEvent, RiskConfig, BotStatus
from ..database.repository import (
    SignalRepository, TradeRepository, AccountRepository,
    RiskConfigRepository, BotStatusRepository, ExecutionEventRepository
)
from ..database.csv_exporter import CSVDataSync

STATUS_FILE_PATH = LOGS_DIR / "bot_status.json"
MARKET_STATE_PATH = LOGS_DIR / "market_state.json"
SIGNALS_CSV_PATH = LOGS_DIR / "signals.csv"
TRADES_CSV_PATH = LOGS_DIR / "trades.csv"


class StateSyncService:
    """
    Controlled State Synchronization & Database Access Interface.
    Integrates persistent PostgreSQL/SQLAlchemy data models with file-based worker telemetry,
    ensuring zero MT5 IPC contention.
    """

    def __init__(self, logs_dir: Optional[Path] = None, session_factory=None):
        self.logs_dir = logs_dir or LOGS_DIR
        self.status_file = self.logs_dir / "bot_status.json"
        self.market_state_file = self.logs_dir / "market_state.json"
        self.signals_csv = self.logs_dir / "signals.csv"
        self.trades_csv = self.logs_dir / "trades.csv"
        self.session_factory = session_factory if session_factory is not None else SessionLocal
        self.csv_sync = CSVDataSync(logs_dir=self.logs_dir)

    def _get_db(self):
        if self.session_factory is False:
            return None
        try:
            return self.session_factory()
        except Exception:
            return None

    def _read_json_safe(self, path: Path) -> Optional[Dict[str, Any]]:
        """Safely read JSON file with handling for concurrency or incomplete writes."""
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def get_status(self) -> Dict[str, Any]:
        """
        Produce real-time account status and worker telemetry.
        Preserves backward-compatible structure for the existing web dashboard.
        """
        cfg = Config()
        status_data = self._read_json_safe(self.status_file) or {}

        # Signal and trade counts from DB or CSV fallback
        signal_count = 0
        trade_count = 0

        db = self._get_db()
        if db:
            try:
                signal_count = db.query(Signal).count()
                trade_count = db.query(Trade).count()
            except Exception:
                pass
            finally:
                db.close()

        if signal_count == 0 and self.signals_csv.exists():
            try:
                with open(self.signals_csv, mode="r", encoding="utf-8") as f:
                    signal_count = max(0, sum(1 for _ in f) - 1)
            except Exception:
                pass

        if trade_count == 0 and self.trades_csv.exists():
            try:
                with open(self.trades_csv, mode="r", encoding="utf-8") as f:
                    trade_count = max(0, sum(1 for _ in f) - 1)
            except Exception:
                pass

        # Execution mode calculation
        exec_mode = status_data.get("execution_mode", cfg.EXECUTION_MODE).upper()
        dry_run = status_data.get("dry_run", cfg.DRY_RUN)
        is_live = (exec_mode == "LIVE" or (cfg.ENABLE_TRADING and not cfg.PAPER_MODE and not cfg.DRY_RUN)) and not dry_run

        balance = float(status_data.get("balance", 0.0))
        equity = float(status_data.get("equity", balance))
        margin = float(status_data.get("margin", 0.0))
        free_margin = float(status_data.get("free_margin", equity))
        floating_pnl = float(status_data.get("floating_pnl", 0.0))

        open_positions = status_data.get("open_positions", [])
        if not floating_pnl and open_positions:
            floating_pnl = sum(float(p.get("profit", 0.0)) for p in open_positions)

        # Upsert account in DB if account data exists
        acc_num = status_data.get("account", cfg.EXPECTED_MT5_ACCOUNT or 0)
        broker_name = status_data.get("company", cfg.EXPECTED_MT5_SERVER or "MetaQuotes")
        if acc_num:
            db_acc = self._get_db()
            if db_acc:
                try:
                    AccountRepository(db_acc).upsert(
                        account_identifier=str(acc_num),
                        broker=broker_name,
                        currency="USD",
                        balance=balance,
                        equity=equity
                    )
                except Exception:
                    pass
                finally:
                    db_acc.close()

        return {
            "is_live": is_live,
            "mode": "REAL LIVE TRADING" if is_live else ("DEMO TRADING" if "DEMO" in exec_mode else "DRY-RUN / PAPER"),
            "account": acc_num,
            "company": broker_name,
            "balance": balance,
            "equity": equity,
            "margin": margin,
            "free_margin": free_margin,
            "floating_pnl": floating_pnl,
            "open_positions": int(status_data.get("open_positions_count", len(open_positions))),
            "symbol": status_data.get("symbol", cfg.SYMBOL),
            "timeframe": status_data.get("timeframe", cfg.TIMEFRAME),
            "risk_percent": float(cfg.RISK_PERCENT),
            "total_signals": signal_count,
            "total_trades": trade_count,
            "bot_status": status_data.get("status", "OFFLINE"),
            "connection_state": status_data.get("connection_state", "DISCONNECTED"),
            "last_heartbeat": status_data.get("last_heartbeat"),
            "uptime_seconds": status_data.get("uptime_seconds", 0)
        }

    def get_positions(self) -> List[Dict[str, Any]]:
        """
        Return currently active open positions reported by the trading worker.
        """
        status_data = self._read_json_safe(self.status_file) or {}
        raw_positions = status_data.get("open_positions", [])
        formatted: List[Dict[str, Any]] = []

        for p in raw_positions:
            formatted.append({
                "ticket": int(p.get("ticket", 0)),
                "symbol": str(p.get("symbol", "XAUUSD")),
                "type": str(p.get("type", "BUY")).upper(),
                "volume": float(p.get("volume", 0.0)),
                "price_open": float(p.get("price_open", p.get("price", 0.0))),
                "price_current": float(p.get("price_current", p.get("price_open", 0.0))),
                "sl": float(p.get("sl", 0.0)),
                "tp": float(p.get("tp", 0.0)),
                "profit": float(p.get("profit", 0.0)),
                "time": int(p.get("time", 0))
            })

        return formatted

    def get_signals(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Return recent strategy signals from PostgreSQL database with CSV fallback.
        """
        db = self._get_db()
        if db:
            try:
                db_signals = SignalRepository(db).get_recent(limit=limit)
                if db_signals:
                    return [
                        {
                            "timestamp": s.created_at.isoformat() if s.created_at else "",
                            "symbol": s.symbol,
                            "timeframe": "M5",
                            "signal_id": s.signal_uuid,
                            "direction": s.direction,
                            "entry": str(s.entry_price),
                            "stop_loss": str(s.stop_loss),
                            "take_profit": str(s.take_profit),
                            "strategy_component": s.strategy_component,
                            "status": s.status,
                            "reason": s.strategy_component
                        }
                        for s in db_signals
                    ]
            except Exception:
                pass
            finally:
                db.close()

        # Fallback to CSV
        signals: List[Dict[str, Any]] = []
        if self.signals_csv.exists():
            try:
                with open(self.signals_csv, mode="r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        signals.append(row)
            except Exception:
                pass
        return signals[-limit:]

    def get_trades(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Return recent trade executions from PostgreSQL database with CSV fallback.
        """
        db = self._get_db()
        if db:
            try:
                db_trades = TradeRepository(db).get_recent(limit=limit)
                if db_trades:
                    return [
                        {
                            "timestamp": t.opened_at.isoformat() if t.opened_at else "",
                            "ticket": str(t.mt5_ticket),
                            "symbol": t.symbol,
                            "order_type": t.direction,
                            "volume": str(t.volume),
                            "price": str(t.entry_price),
                            "exit_price": str(t.exit_price) if t.exit_price else "",
                            "sl": "",
                            "tp": "",
                            "profit": str(t.profit),
                            "status": t.status
                        }
                        for t in db_trades
                    ]
            except Exception:
                pass
            finally:
                db.close()

        # Fallback to CSV
        trades: List[Dict[str, Any]] = []
        if self.trades_csv.exists():
            try:
                with open(self.trades_csv, mode="r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        trades.append(row)
            except Exception:
                pass
        return trades[-limit:]

    def get_rates(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Return recent OHLC rates from the synchronized market state.
        """
        market_state = self._read_json_safe(self.market_state_file) or {}
        rates = market_state.get("rates", [])
        if isinstance(rates, list):
            return rates[-limit:]
        return []

    def get_levels(self) -> Dict[str, Any]:
        """
        Return active market structure, EMA, and SMC levels from synchronized state.
        """
        market_state = self._read_json_safe(self.market_state_file) or {}
        active_levels = market_state.get("active_levels", [])

        return {
            "trend": market_state.get("trend", "NEUTRAL"),
            "current_price": float(market_state.get("current_price", 0.0)),
            "ema132": float(market_state.get("ema132", 0.0)),
            "ema_status": market_state.get("ema_status", "NEUTRAL"),
            "active_levels": active_levels,
            "timeframes": market_state.get("timeframes", {})
        }

    def get_risk_config(self) -> Dict[str, Any]:
        """Fetch current risk controls from DB or application config."""
        cfg = Config()
        db = self._get_db()
        if db:
            try:
                db_cfg = RiskConfigRepository(db).get_config()
                return db_cfg.to_dict()
            except Exception:
                pass
            finally:
                db.close()

        return {
            "risk_percentage": cfg.RISK_PERCENT,
            "max_daily_drawdown": cfg.MAX_DAILY_LOSS_PERCENT,
            "max_open_positions": cfg.MAX_POSITIONS,
            "max_spread": cfg.MAX_SPREAD,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }

    def update_risk_config(
        self,
        risk_percentage: Optional[float] = None,
        max_daily_drawdown: Optional[float] = None,
        max_open_positions: Optional[int] = None,
        max_spread: Optional[float] = None
    ) -> Dict[str, Any]:
        """Update risk controls in database."""
        db = self._get_db()
        if db:
            try:
                updated = RiskConfigRepository(db).update_config(
                    risk_percentage=risk_percentage,
                    max_daily_drawdown=max_daily_drawdown,
                    max_open_positions=max_open_positions,
                    max_spread=max_spread
                )
                return updated.to_dict()
            finally:
                db.close()
        return {}

    def export_signals_csv(self, target_path: Optional[Path] = None) -> Path:
        """Export all database signals to CSV for download."""
        db = self._get_db()
        if db:
            try:
                return self.csv_sync.export_signals_csv(db, target_path)
            finally:
                db.close()
        return self.logs_dir / "signals_export.csv"

    def export_trades_csv(self, target_path: Optional[Path] = None) -> Path:
        """Export all database trades to CSV for download."""
        db = self._get_db()
        if db:
            try:
                return self.csv_sync.export_trades_csv(db, target_path)
            finally:
                db.close()
        return self.logs_dir / "trades_export.csv"


# Global singleton instance
state_sync = StateSyncService()
