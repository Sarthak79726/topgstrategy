import csv
from pathlib import Path
from typing import Optional, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from .models import Signal, Trade, utcnow
from .repository import SignalRepository, TradeRepository
from ..utils.logger import LOGS_DIR


class CSVDataSync:
    """
    Manages dual-persistence between CSV auditing logs and SQLAlchemy PostgreSQL database.
    Provides import/migration and export capabilities.
    """

    def __init__(self, logs_dir: Optional[Path] = None):
        self.logs_dir = logs_dir or LOGS_DIR
        self.signals_csv = self.logs_dir / "signals.csv"
        self.trades_csv = self.logs_dir / "trades.csv"

    def import_existing_csvs(self, db: Session) -> Dict[str, int]:
        """
        Backfill historical CSV signal and trade logs into the database with deduplication.
        """
        imported = {"signals": 0, "trades": 0}
        sig_repo = SignalRepository(db)
        trade_repo = TradeRepository(db)

        # 1. Backfill signals
        if self.signals_csv.exists():
            try:
                with open(self.signals_csv, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        sig_id = row.get("signal_id")
                        if not sig_id:
                            continue
                        if not sig_repo.get_by_uuid(sig_id):
                            sig_repo.create_or_get(
                                signal_uuid=sig_id,
                                symbol=row.get("symbol", "XAUUSD"),
                                direction=row.get("direction", "BUY"),
                                strategy_component=row.get("strategy_component", row.get("reason", "Level Retest")),
                                entry_price=float(row.get("entry", 0.0)),
                                stop_loss=float(row.get("stop_loss", 0.0)),
                                take_profit=float(row.get("take_profit", 0.0)),
                                risk_percentage=1.0,
                                status="SIGNAL_GENERATED"
                            )
                            imported["signals"] += 1
            except Exception:
                pass

        # 2. Backfill trades
        if self.trades_csv.exists():
            try:
                with open(self.trades_csv, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        raw_ticket = row.get("ticket")
                        if not raw_ticket:
                            continue
                        try:
                            ticket = int(raw_ticket)
                        except ValueError:
                            continue

                        if not trade_repo.get_by_ticket(ticket):
                            trade_repo.create_or_update(
                                mt5_ticket=ticket,
                                symbol=row.get("symbol", "XAUUSD"),
                                direction=row.get("order_type", "BUY"),
                                volume=float(row.get("volume", 0.01)),
                                entry_price=float(row.get("price", 0.0)),
                                status="EXECUTED"
                            )
                            imported["trades"] += 1
            except Exception:
                pass

        return imported

    def export_signals_csv(self, db: Session, target_path: Optional[Path] = None) -> Path:
        """Export all database signals to CSV for download and audit."""
        out_path = target_path or (self.logs_dir / "signals_export.csv")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        signals = db.query(Signal).order_by(Signal.created_at).all()

        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "signal_uuid", "symbol", "direction",
                "strategy_component", "entry_price", "stop_loss",
                "take_profit", "risk_percentage", "status", "created_at"
            ])
            for s in signals:
                writer.writerow([
                    s.id, s.signal_uuid, s.symbol, s.direction,
                    s.strategy_component, s.entry_price, s.stop_loss,
                    s.take_profit, s.risk_percentage, s.status,
                    s.created_at.isoformat() if s.created_at else ""
                ])
        return out_path

    def export_trades_csv(self, db: Session, target_path: Optional[Path] = None) -> Path:
        """Export all database trades to CSV for download and audit."""
        out_path = target_path or (self.logs_dir / "trades_export.csv")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        trades = db.query(Trade).order_by(Trade.opened_at).all()

        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "signal_id", "mt5_ticket", "symbol", "direction",
                "volume", "entry_price", "exit_price", "profit",
                "status", "opened_at", "closed_at"
            ])
            for t in trades:
                writer.writerow([
                    t.id, t.signal_id, t.mt5_ticket, t.symbol, t.direction,
                    t.volume, t.entry_price, t.exit_price, t.profit,
                    t.status, t.opened_at.isoformat() if t.opened_at else "",
                    t.closed_at.isoformat() if t.closed_at else ""
                ])
        return out_path
