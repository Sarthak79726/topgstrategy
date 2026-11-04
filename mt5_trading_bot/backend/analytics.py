from typing import Dict, Any, List
from datetime import datetime, timezone
import math

from ..database.session import SessionLocal
from ..database.models import Trade


class PerformanceAnalyticsEngine:
    """
    Computes rigorous algorithmic performance analytics from actual historical trade records.
    Never fabricates metrics.
    """

    def __init__(self, session_factory=None):
        self.session_factory = session_factory if session_factory is not None else SessionLocal

    def calculate_metrics(self) -> Dict[str, Any]:
        """Compute performance analytics across all closed trades in the database."""
        trades: List[Trade] = []
        if self.session_factory is not False:
            try:
                with self.session_factory() as db:
                    trades = db.query(Trade).order_by(Trade.opened_at).all()
            except Exception:
                trades = []

        total_trades = len(trades)
        closed_trades = [t for t in trades if t.status == "CLOSED" or t.exit_price is not None]
        closed_count = len(closed_trades)

        if closed_count == 0:
            return {
                "total_trades": total_trades,
                "closed_trades": 0,
                "winning_trades": 0,
                "losing_trades": 0,
                "win_rate": 0.0,
                "total_profit": 0.0,
                "gross_profit": 0.0,
                "gross_loss": 0.0,
                "profit_factor": 0.0,
                "average_trade": 0.0,
                "average_win": 0.0,
                "average_loss": 0.0,
                "risk_reward_ratio": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "max_drawdown_pct": 0.0
            }

        profits = [t.profit for t in closed_trades]
        winning = [p for p in profits if p > 0]
        losing = [p for p in profits if p < 0]

        win_count = len(winning)
        loss_count = len(losing)
        win_rate = round((win_count / closed_count) * 100.0, 2) if closed_count > 0 else 0.0

        gross_profit = round(sum(winning), 2)
        gross_loss = round(abs(sum(losing)), 2)
        total_profit = round(gross_profit - gross_loss, 2)

        profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (round(gross_profit, 2) if gross_profit > 0 else 0.0)

        avg_win = round(gross_profit / win_count, 2) if win_count > 0 else 0.0
        avg_loss = round(gross_loss / loss_count, 2) if loss_count > 0 else 0.0
        rr_ratio = round(avg_win / avg_loss, 2) if avg_loss > 0 else (avg_win if avg_win > 0 else 0.0)

        # Mathematical Expectancy = (Win% * AvgWin) - (Loss% * AvgLoss)
        win_pct = win_count / closed_count if closed_count > 0 else 0.0
        loss_pct = loss_count / closed_count if closed_count > 0 else 0.0
        expectancy = round((win_pct * avg_win) - (loss_pct * avg_loss), 2)

        # Maximum Drawdown calculation over equity curve
        peak = 0.0
        running_equity = 0.0
        max_dd = 0.0
        for p in profits:
            running_equity += p
            if running_equity > peak:
                peak = running_equity
            dd = peak - running_equity
            if dd > max_dd:
                max_dd = dd

        max_dd_pct = round((max_dd / peak) * 100.0, 2) if peak > 0 else 0.0

        return {
            "total_trades": total_trades,
            "closed_trades": closed_count,
            "winning_trades": win_count,
            "losing_trades": loss_count,
            "win_rate": win_rate,
            "total_profit": total_profit,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "profit_factor": profit_factor,
            "average_trade": round(total_profit / closed_count, 2) if closed_count > 0 else 0.0,
            "average_win": avg_win,
            "average_loss": avg_loss,
            "risk_reward_ratio": rr_ratio,
            "expectancy": expectancy,
            "max_drawdown": round(max_dd, 2),
            "max_drawdown_pct": max_dd_pct
        }


analytics_engine = PerformanceAnalyticsEngine()

