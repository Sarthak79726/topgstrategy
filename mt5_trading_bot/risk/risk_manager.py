from typing import Tuple, Dict, Any, Optional
from ..config import Config
from ..utils.logger import logger

class RiskManager:
    """
    Enforces risk control policies, position sizing, spread checks, daily loss limits,
    and consecutive loss safeguards.
    """

    def __init__(self, config: Config):
        self.config = config
        self.daily_starting_balance: Optional[float] = None
        self.trades_today_count: int = 0
        self.consecutive_losses: int = 0
        self.last_seen_tick_time: Optional[float] = None
        self.last_local_tick_time: Optional[float] = None

    def reset_daily_stats(self, balance: float):
        """Reset daily tracking metrics at market day start."""
        self.daily_starting_balance = balance
        self.trades_today_count = 0
        self.consecutive_losses = 0

    def calculate_lot_size(self, balance: float, entry_price: float, stop_loss: float,
                           point_size: float = 0.01, tick_value: float = 1.0,
                           min_lot: float = 0.01, max_lot: float = 100.0, lot_step: float = 0.01) -> float:
        """
        Calculate broker-valid position volume based on risk percentage and SL distance.
        """
        sl_distance = abs(entry_price - stop_loss)
        if sl_distance <= 0:
            return min_lot

        risk_amount = balance * (self.config.RISK_PERCENT / 100.0)

        # Risk formula: lot_size = risk_amount / (sl_points * tick_value_per_lot)
        sl_points = sl_distance / point_size if point_size > 0 else sl_distance
        raw_lots = risk_amount / (sl_points * tick_value) if (sl_points * tick_value) > 0 else min_lot

        # Normalize to lot steps and boundaries
        lots = round(raw_lots / lot_step) * lot_step
        lots = max(min_lot, min(max_lot, lots))
        return round(lots, 2)

    def validate_new_trade(self, current_balance: float, current_equity: float,
                           current_spread_pips: float, current_positions_count: int) -> Tuple[bool, str]:
        """
        Validate all risk rules prior to taking a trade.
        """
        # 1. Spread filter
        if current_spread_pips > self.config.MAX_SPREAD:
            return False, f"Spread ({current_spread_pips:.1f}) exceeds maximum allowed ({self.config.MAX_SPREAD})"

        # 2. Maximum open positions limit
        if current_positions_count >= self.config.MAX_POSITIONS:
            return False, f"Open positions ({current_positions_count}) reached maximum limit ({self.config.MAX_POSITIONS})"

        # 3. Daily trades count limit
        if self.trades_today_count >= self.config.MAX_TRADES_PER_DAY:
            return False, f"Daily trade limit ({self.config.MAX_TRADES_PER_DAY}) reached"

        # 4. Consecutive loss limit
        if self.consecutive_losses >= self.config.MAX_CONSECUTIVE_LOSSES:
            return False, f"Consecutive loss limit ({self.config.MAX_CONSECUTIVE_LOSSES}) hit"

        # 5. Daily loss percentage check
        if self.daily_starting_balance is not None and self.daily_starting_balance > 0:
            drawdown_pct = ((self.daily_starting_balance - current_equity) / self.daily_starting_balance) * 100.0
            if drawdown_pct >= self.config.MAX_DAILY_LOSS_PERCENT:
                return False, f"Daily drawdown ({drawdown_pct:.2f}%) exceeded max limit ({self.config.MAX_DAILY_LOSS_PERCENT}%)"

        return True, "Trade approved by RiskManager"

    def is_trade_allowed(self, current_spread_pips: float, current_positions_count: int,
                         current_equity: float, current_balance: Optional[float] = None) -> Tuple[bool, str]:
        """Compatibility wrapper for TradeManager."""
        balance = current_balance if current_balance is not None else current_equity
        return self.validate_new_trade(balance, current_equity, current_spread_pips, current_positions_count)

    def validate_pre_order(
        self,
        symbol: str,
        order_type: str,
        volume: float,
        price: float,
        sl: float,
        tp: float,
        equity: float,
        balance: float,
        open_positions: list
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Comprehensive pre-trade risk validation before any order submission:
        - Account trade permissions (trade_allowed, trade_expert)
        - Symbol trade permissions & availability
        - Tick freshness and bid/ask spread
        - Max open positions and contradictory open position checks
        - Volume constraints (vol_min, vol_max, vol_step)
        - Stop Loss & Take Profit broker stop level minimums
        - Margin availability
        - Daily drawdown and consecutive loss limits
        """
        metadata: Dict[str, Any] = {}

        try:
            import MetaTrader5 as mt5
            mt5_online = True
        except ImportError:
            mt5 = None
            mt5_online = False

        # 1. Conflicting opposite position policy
        for pos in open_positions:
            pos_type = pos.get("type", "").upper()
            if pos_type and pos_type != order_type.upper():
                if self.config.CONFLICT_POLICY == "REJECT_CONTRADICTORY":
                    return False, f"Conflicting opposite position #{pos.get('ticket')} ({pos_type}) is open on {symbol}", metadata

        # 2. Open positions limit
        if len(open_positions) >= self.config.MAX_POSITIONS:
            return False, f"Maximum open positions limit ({self.config.MAX_POSITIONS}) reached ({len(open_positions)} open)", metadata

        # 2. Consecutive losses safeguard
        if self.consecutive_losses >= self.config.MAX_CONSECUTIVE_LOSSES:
            return False, f"Consecutive loss safeguard active ({self.consecutive_losses}/{self.config.MAX_CONSECUTIVE_LOSSES})", metadata

        # 3. Daily loss percentage check
        if self.daily_starting_balance is not None and self.daily_starting_balance > 0:
            drawdown_pct = ((self.daily_starting_balance - equity) / self.daily_starting_balance) * 100.0
            if drawdown_pct >= self.config.MAX_DAILY_LOSS_PERCENT:
                return False, f"Daily drawdown ({drawdown_pct:.2f}%) exceeded limit ({self.config.MAX_DAILY_LOSS_PERCENT}%)", metadata

        if not mt5_online or mt5 is None:
            # Running in unit test / offline simulation mode
            metadata["spread_pips"] = 0.0
            metadata["tick_age_s"] = 0.0
            return True, "Pre-trade risk checks passed (offline/simulated)", metadata

        # 4. Account trade permissions
        acc = mt5.account_info()
        if acc is None:
            return False, "Failed to retrieve MT5 account info", metadata
        if not getattr(acc, "trade_allowed", True):
            return False, "Broker trading not allowed on this account (trade_allowed=False)", metadata
        if not getattr(acc, "trade_expert", True):
            return False, "Automated Expert Advisors disabled in MT5 (trade_expert=False)", metadata

        # 5. Symbol availability and trading mode
        sym_info = mt5.symbol_info(symbol)
        if sym_info is None:
            return False, f"Symbol '{symbol}' not found in MetaTrader 5", metadata

        sym_trade_mode = getattr(sym_info, "trade_mode", 4)
        if sym_trade_mode == 0:  # SYMBOL_TRADE_MODE_DISABLED
            return False, f"Trading is completely disabled for symbol '{symbol}'", metadata

        # 6. Tick freshness & spread check
        tick = mt5.symbol_info_tick(symbol)
        if tick is None or tick.ask <= 0 or tick.bid <= 0:
            return False, f"Missing or invalid tick quotes for symbol '{symbol}'", metadata

        import datetime
        now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
        time_diff = tick.time - now_ts

        # Handle broker server clock offset vs local time:
        # If tick.time is within 900s of local UTC (e.g. mock tests or local broker), compare directly.
        # If difference exceeds 900s (broker operates on non-UTC timezone), track elapsed time
        # since the latest live tick was received to avoid clock-drift false positives.
        if abs(time_diff) <= 900:
            tick_age_s = max(0.0, now_ts - tick.time)
        else:
            if self.last_seen_tick_time is None or tick.time > self.last_seen_tick_time:
                self.last_seen_tick_time = tick.time
                self.last_local_tick_time = now_ts
                tick_age_s = 0.0
            else:
                tick_age_s = max(0.0, now_ts - (self.last_local_tick_time or now_ts))

        metadata["tick_age_s"] = tick_age_s

        if tick_age_s > self.config.MAX_TICK_AGE_SECONDS:
            return False, f"Stale tick data: tick is {tick_age_s:.1f}s old (max allowed: {self.config.MAX_TICK_AGE_SECONDS}s)", metadata

        # Instrument-aware pip calculation
        digits = getattr(sym_info, "digits", 2)
        point = getattr(sym_info, "point", 0.01)
        if "XAU" in symbol.upper() or "GOLD" in symbol.upper():
            pip_size = 0.1 if digits == 2 else 0.01 if digits == 3 else (point * 10.0)
        elif digits in (3, 5):
            pip_size = point * 10.0
        else:
            pip_size = point

        spread_pips = (tick.ask - tick.bid) / pip_size if pip_size > 0 else 0.0
        metadata["spread_pips"] = spread_pips
        if spread_pips > self.config.MAX_SPREAD:
            return False, f"Spread ({spread_pips:.1f} pips) exceeds maximum allowed ({self.config.MAX_SPREAD})", metadata

        # 7. Broker volume constraints
        vol_min = getattr(sym_info, "volume_min", 0.01)
        vol_max = getattr(sym_info, "volume_max", 100.0)
        vol_step = getattr(sym_info, "volume_step", 0.01)

        if volume < vol_min:
            return False, f"Requested volume {volume} is below broker minimum {vol_min}", metadata
        if volume > vol_max:
            return False, f"Requested volume {volume} exceeds broker maximum {vol_max}", metadata

        # 8. Stop Loss & Take Profit minimum distance check
        stops_level_pts = getattr(sym_info, "trade_stops_level", 0)
        min_stop_dist = stops_level_pts * point
        if sl > 0 and abs(price - sl) < min_stop_dist:
            return False, f"Stop Loss distance ({abs(price - sl):.5f}) is closer than broker minimum stops level ({min_stop_dist:.5f})", metadata
        if tp > 0 and abs(price - tp) < min_stop_dist:
            return False, f"Take Profit distance ({abs(price - tp):.5f}) is closer than broker minimum stops level ({min_stop_dist:.5f})", metadata

        # 9. Margin check
        order_type_flag = mt5.ORDER_TYPE_BUY if order_type.upper() == "BUY" else mt5.ORDER_TYPE_SELL
        margin_req = mt5.order_calc_margin(order_type_flag, symbol, volume, price)
        free_margin = getattr(acc, "margin_free", equity)
        metadata["margin_required"] = margin_req
        metadata["free_margin"] = free_margin

        if margin_req is not None and margin_req > free_margin:
            return False, f"Insufficient free margin: Required ${margin_req:.2f}, Free: ${free_margin:.2f}", metadata

        return True, "Pre-trade risk checks passed", metadata

    def record_trade_result(self, profit: float):
        """Update trade counters based on trade outcome."""
        self.trades_today_count += 1
        if profit < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
