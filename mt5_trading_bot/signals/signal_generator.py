from typing import Optional, List, Set, Dict, Any
import pandas as pd
from .signal import Signal
from ..strategy.state import StrategyState, Level
from ..strategy.bos_choch import StructureEvent
from ..strategy.candles import is_tapped
from ..utils.logger import logger, log_signal_to_csv
from ..utils.time_utils import timeframe_to_timedelta

class SignalGenerator:
    """Evaluates strategy state and structure events to produce validated trading Signals."""

    def __init__(self, symbol: str = "XAUUSD", timeframe: str = "M5",
                 default_sl_pips: float = 50.0, default_tp_pips: float = 150.0,
                 pip_size: float = 0.1):
        self.symbol = symbol
        self.timeframe = timeframe
        self.default_sl_pips = default_sl_pips
        self.default_tp_pips = default_tp_pips
        self.pip_size = pip_size
        self.processed_signal_ids: Set[str] = set()

    def generate_mtf_signal(
        self,
        mtf_engines: Dict[str, Any],
        mtf_events: Dict[str, List[StructureEvent]],
        m5_df: pd.DataFrame,
        m5_bar_index: int,
        tap_source: str = "TapByWick",
        level_timeframes: Optional[List[str]] = None,
        execution_tf: str = "M5",
        stop_on_tap: bool = True,
        stop_iss_34_by_wick_tap: bool = True,
    ) -> Optional[Signal]:
        """Evaluate MTF engines in priority order (H4 -> H1 -> M15 -> M5) on a newly closed M5 bar."""
        exec_engine = mtf_engines.get(execution_tf)
        exec_state = exec_engine.state if exec_engine is not None else StrategyState()
        exec_events = mtf_events.get(execution_tf, [])
        return self.generate_signal(
            exec_state,
            exec_events,
            m5_df,
            m5_bar_index,
            tap_source=tap_source,
            mtf_engines=mtf_engines,
            mtf_events=mtf_events,
            level_timeframes=level_timeframes,
            execution_tf=execution_tf,
            stop_on_tap=stop_on_tap,
            stop_iss_34_by_wick_tap=stop_iss_34_by_wick_tap,
        )

    def generate_signal(
        self,
        state: StrategyState,
        events: List[StructureEvent],
        df: pd.DataFrame,
        bar_index: int,
        tap_source: str = "TapByWick",
        *,
        mtf_engines: Optional[Dict[str, Any]] = None,
        mtf_events: Optional[Dict[str, List[StructureEvent]]] = None,
        level_timeframes: Optional[List[str]] = None,
        execution_tf: str = "M5",
        stop_on_tap: bool = True,
        stop_iss_34_by_wick_tap: bool = True,
    ) -> Optional[Signal]:
        """Generate actionable Signal for current closed M5 bar if setup conditions align."""
        if len(df) == 0:
            return None

        curr = df.iloc[-1]
        r_close = float(curr["close"])
        r_high = float(curr["high"])
        r_low = float(curr["low"])

        has_time = "time" in df.columns and pd.notna(curr["time"])
        exec_delta = timeframe_to_timedelta(execution_tf or self.timeframe)
        m5_open_time = pd.to_datetime(curr["time"], utc=True) if has_time else None
        m5_close_time = (m5_open_time + exec_delta) if m5_open_time is not None else None

        direction = "NO_TRADE"
        reason = ""
        component = ""
        sl_price = 0.0
        tp_price = 0.0
        source_tf: Optional[str] = None
        source_state = state
        tapped_level: Optional[Level] = None

        is_mtf = bool(mtf_engines)
        tf_order = [t.upper() for t in (level_timeframes or list((mtf_engines or {}).keys()))] if is_mtf else [execution_tf]

        # Priority 1: Check Structure Events (ISS4 Confirmed) in priority order
        for tf in tf_order:
            tf_evs = (mtf_events or {}).get(tf, []) if is_mtf else events
            tf_eng = (mtf_engines or {}).get(tf) if is_mtf else None
            tf_state = tf_eng.state if tf_eng is not None else state
            for ev in tf_evs:
                if ev.type == "BULL_ISS4_CONFIRMED":
                    direction = "BUY"
                    component = "BULL_ISS4_CONFIRMED"
                    source_tf = tf if is_mtf else None
                    source_state = tf_state
                    reason = f"[{tf}] Bullish ISS 4 state pattern confirmed" if is_mtf else "Bullish ISS 4 state pattern confirmed"
                    sl_price = r_low - (self.default_sl_pips * self.pip_size)
                    tp_price = r_close + (self.default_tp_pips * self.pip_size)
                    break
                elif ev.type == "BEAR_ISS4_CONFIRMED":
                    direction = "SELL"
                    component = "BEAR_ISS4_CONFIRMED"
                    source_tf = tf if is_mtf else None
                    source_state = tf_state
                    reason = f"[{tf}] Bearish ISS 4 state pattern confirmed" if is_mtf else "Bearish ISS 4 state pattern confirmed"
                    sl_price = r_high + (self.default_sl_pips * self.pip_size)
                    tp_price = r_close - (self.default_tp_pips * self.pip_size)
                    break
            if direction != "NO_TRADE":
                break

        # Priority 2: Check Active Level Taps across timeframes (H4 -> H1 -> M15 -> M5)
        if direction == "NO_TRADE":
            for tf in tf_order:
                tf_eng = (mtf_engines or {}).get(tf) if is_mtf else None
                tf_state = tf_eng.state if tf_eng is not None else state
                is_exec_tf = (not is_mtf) or (tf == execution_tf)

                for lv in tf_state.levels:
                    if lv.deleted:
                        continue

                    # Prevent tapping a level on the same bar/moment it was born
                    born_time = getattr(lv, "bornTime", None)
                    if born_time is not None and m5_close_time is not None:
                        born_ts = pd.to_datetime(born_time, utc=True)
                        if m5_close_time <= born_ts:
                            continue
                        if is_exec_tf and bar_index <= lv.bornBar:
                            continue
                    elif is_exec_tf and bar_index <= lv.bornBar:
                        continue

                    # Level must be active, OR just tapped on this execution-TF bar by update_levels()
                    if not lv.active and not (is_exec_tf and getattr(lv, "tappedBar", None) == bar_index):
                        continue

                    tapped = (is_exec_tf and getattr(lv, "tappedBar", None) == bar_index) or is_tapped(
                        r_close, r_high, r_low, lv.top, lv.bot, tap_source
                    )
                    if not tapped:
                        continue

                    # Alignment check against the level's own timeframe trend
                    if lv.dir == 1 and tf_state.trend >= 0:
                        direction = "BUY"
                        component = f"{lv.txt}_TAP"
                        source_tf = tf if is_mtf else None
                        source_state = tf_state
                        tapped_level = lv
                        reason = (
                            f"[{tf}] Price tapped bullish level '{lv.txt}' aligned with {tf} trend"
                            if is_mtf
                            else f"Price tapped bullish level '{lv.txt}' aligned with trend"
                        )
                        sl_price = min(lv.bot, r_low) - (10.0 * self.pip_size)
                        tp_price = r_close + (self.default_tp_pips * self.pip_size)
                        break
                    elif lv.dir == -1 and tf_state.trend <= 0:
                        direction = "SELL"
                        component = f"{lv.txt}_TAP"
                        source_tf = tf if is_mtf else None
                        source_state = tf_state
                        tapped_level = lv
                        reason = (
                            f"[{tf}] Price tapped bearish level '{lv.txt}' aligned with {tf} trend"
                            if is_mtf
                            else f"Price tapped bearish level '{lv.txt}' aligned with trend"
                        )
                        sl_price = max(lv.top, r_high) + (10.0 * self.pip_size)
                        tp_price = r_close - (self.default_tp_pips * self.pip_size)
                        break
                if direction != "NO_TRADE":
                    break

        if direction == "NO_TRADE":
            return None

        # Deactivate tapped HTF/LTF level immediately so subsequent M5 candles inside the zone cannot re-fire
        if tapped_level is not None:
            iss_wick_level = tapped_level.kind in (30, 31, 32, 33, 34, 35)
            if iss_wick_level:
                if stop_iss_34_by_wick_tap and getattr(tapped_level, "stopReady", False):
                    tapped_level.tapped = True
                    tapped_level.tappedBar = tapped_level.tappedBar or bar_index
                    tapped_level.active = False
            elif stop_on_tap:
                tapped_level.tapped = True
                tapped_level.tappedBar = tapped_level.tappedBar or bar_index
                tapped_level.active = False

        bar_time = str(curr["time"]) if has_time else None
        effective_source_tf = source_tf or self.timeframe
        meta: Dict[str, Any] = {
            "trend": source_state.trend,
            "phase": source_state.phase,
            "source_timeframe": effective_source_tf,
            "execution_timeframe": execution_tf if is_mtf else self.timeframe,
        }
        if tapped_level is not None and getattr(tapped_level, "bornTime", None) is not None:
            meta["level_born_time"] = str(tapped_level.bornTime)

        sig_kwargs: Dict[str, Any] = {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "bar_index": bar_index,
            "direction": direction,
            "entry_price": r_close,
            "stop_loss": sl_price,
            "take_profit": tp_price,
            "strategy_component": component,
            "reason": reason,
            "confidence_metadata": meta,
            "source_timeframe": source_tf,
        }
        if bar_time:
            sig_kwargs["timestamp"] = bar_time

        sig = Signal(**sig_kwargs)

        # Duplicate signal prevention
        if sig.signal_id in self.processed_signal_ids:
            return None

        self.processed_signal_ids.add(sig.signal_id)
        logger.info(
            f"Signal Generated: {sig.direction} on {sig.symbol} ({sig.timeframe}, source={effective_source_tf}) "
            f"via {sig.strategy_component} @ {sig.entry_price}"
        )
        log_signal_to_csv({
            "timestamp": sig.timestamp,
            "symbol": sig.symbol,
            "timeframe": f"{sig.timeframe} ({effective_source_tf})" if source_tf else sig.timeframe,
            "signal_id": sig.signal_id,
            "direction": sig.direction,
            "entry": sig.entry_price,
            "stop_loss": sig.stop_loss,
            "take_profit": sig.take_profit,
            "strategy_component": sig.strategy_component,
            "reason": sig.reason,
        })

        return sig
