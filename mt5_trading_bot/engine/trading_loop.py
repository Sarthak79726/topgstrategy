import os
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, Set
import numpy as np
import pandas as pd

from ..config import Config
from ..mt5.connection import MT5Connection, ConnectionState
from ..mt5.market_data import MT5MarketData
from ..mt5.execution import OrderExecutionManager
from ..mt5.account import AccountManager
from ..mt5.symbols import SymbolManager
from ..strategy.strategy import StrategyEngine
from ..signals.signal_generator import SignalGenerator
from ..signals.signal import Signal
from ..utils.logger import logger, log_signal_to_csv, log_trade_to_csv, LOGS_DIR
from ..utils.time_utils import timeframe_to_timedelta
from ..risk.risk_manager import RiskManager
from ..risk.position_sizing import calculate_position_size

PROCESSED_SIGNALS_PATH = LOGS_DIR / "processed_signals.json"
STATUS_FILE_PATH = LOGS_DIR / "bot_status.json"
STOP_SIGNAL_PATH = LOGS_DIR / "stop.signal"

class LiveTradingLoop:
    """
    Live / Demo / Paper Trading Runner.
    Polls MT5 for completed bars, updates StrategyEngine, and handles order execution with pre-trade risk checks.
    """

    def __init__(self, config: Config, dry_run: Optional[bool] = None):
        self.config = config
        self.dry_run = dry_run if dry_run is not None else (
            config.DRY_RUN or config.PAPER_MODE or not config.ENABLE_TRADING or config.EXECUTION_MODE.upper() == "PAPER"
        )
        if not self.dry_run:
            self.config.DRY_RUN = False
            self.config.PAPER_MODE = False
            self.config.ENABLE_TRADING = True

        self.connection = MT5Connection(
            expected_account=config.EXPECTED_MT5_ACCOUNT,
            expected_server=config.EXPECTED_MT5_SERVER,
            path=config.MT5_PATH,
            timeout=config.MT5_TIMEOUT
        )
        self.market_data = MT5MarketData(connection=self.connection)
        self.account_info = AccountManager()
        self.symbol_manager = SymbolManager(config.SYMBOL)
        self.risk_manager = RiskManager(config)

        self.execution = OrderExecutionManager(
            magic_number=config.MAGIC_NUMBER,
            dry_run=self.dry_run
        )

        self.engine = StrategyEngine(config)
        self.signal_generator = SignalGenerator(
            symbol=config.SYMBOL,
            timeframe=config.TIMEFRAME,
            default_sl_pips=config.DEFAULT_SL_PIPS,
            default_tp_pips=config.DEFAULT_TP_PIPS
        )

        self.last_closed_bar_time: Optional[pd.Timestamp] = None
        self.last_bar_index: int = 0
        self.warmup_completed: bool = False
        self.processed_signal_keys: Set[str] = self._load_persisted_signals()
        self.last_heartbeat_time: float = 0.0
        self.last_poll_log_time: float = 0.0
        self.last_status_write_time: float = 0.0
        self.start_time: float = time.time()
        self._stop_requested: bool = False
        self.tracked_positions: Dict[int, Dict[str, Any]] = {}
        self.verified_mode_str: str = "PAPER"

    def stop(self):
        """Signal the trading loop to terminate cleanly."""
        self._stop_requested = True

    def update_status_file(self, status: str = "RUNNING"):
        """Write real-time health and execution status to logs/bot_status.json."""
        now_ts = time.time()
        if status == "RUNNING" and (now_ts - self.last_status_write_time) < 3.0:
            return
        self.last_status_write_time = now_ts

        acc_info = AccountManager.get_account_info() or {}
        open_pos_list = list(self.tracked_positions.values())
        status_data = {
            "pid": os.getpid(),
            "status": status,
            "uptime_seconds": int(now_ts - self.start_time),
            "last_heartbeat": datetime.now(timezone.utc).isoformat(),
            "execution_mode": self.verified_mode_str,
            "dry_run": self.dry_run,
            "account": acc_info.get("login", self.config.EXPECTED_MT5_ACCOUNT),
            "server": acc_info.get("server", self.config.EXPECTED_MT5_SERVER),
            "company": acc_info.get("company", ""),
            "balance": acc_info.get("balance", 0.0),
            "equity": acc_info.get("equity", 0.0),
            "symbol": self.config.SYMBOL,
            "timeframe": self.config.TIMEFRAME,
            "open_positions_count": len(open_pos_list),
            "open_positions": open_pos_list,
            "trades_today": self.risk_manager.trades_today_count,
            "consecutive_losses": self.risk_manager.consecutive_losses,
            "last_closed_candle": str(self.last_closed_bar_time) if self.last_closed_bar_time else None,
            "connection_state": self.connection.state
        }
        try:
            STATUS_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = STATUS_FILE_PATH.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(status_data, f, indent=2)
            tmp_path.replace(STATUS_FILE_PATH)
        except Exception as e:
            logger.debug(f"Could not update status file: {e}")

    def _load_persisted_signals(self) -> Set[str]:
        """Load previously processed signal IDs from persistent storage."""
        if not PROCESSED_SIGNALS_PATH.exists():
            return set()
        try:
            with open(PROCESSED_SIGNALS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return set(data.keys())
                elif isinstance(data, list):
                    return set(data)
        except Exception as e:
            logger.warning(f"Failed to load processed signals store: {e}")
        return set()

    def _persist_signal(self, sig_id: str, metadata: Optional[Dict[str, Any]] = None):
        """Append signal ID to in-memory set and save to disk for restart deduplication."""
        self.processed_signal_keys.add(sig_id)
        try:
            current_store = {}
            if PROCESSED_SIGNALS_PATH.exists():
                try:
                    with open(PROCESSED_SIGNALS_PATH, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        if isinstance(loaded, dict):
                            current_store = loaded
                        elif isinstance(loaded, list):
                            current_store = {k: {} for k in loaded}
                except Exception:
                    current_store = {}

            current_store[sig_id] = metadata or {
                "recorded_at": datetime.now(timezone.utc).isoformat()
            }
            PROCESSED_SIGNALS_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(PROCESSED_SIGNALS_PATH, "w", encoding="utf-8") as f:
                json.dump(current_store, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to persist signal {sig_id}: {e}")

    def start(self, confirm_live: bool = False):
        """Start polling loop after account verification and historical warmup."""
        mode = self.config.EXECUTION_MODE.upper()
        is_paper = (mode == "PAPER" or self.dry_run or not self.config.ENABLE_TRADING)

        logger.info("## MT5 BOT INITIALIZATION")
        logger.info(f"Terminal:         {self.config.MT5_PATH or 'Auto-discovered'}")
        logger.info(f"Expected Account: {self.config.EXPECTED_MT5_ACCOUNT or 'Any logged in'}")
        logger.info(f"Expected Server:  {self.config.EXPECTED_MT5_SERVER or 'Any logged in'}")
        logger.info(f"Symbol:           {self.config.SYMBOL}")
        logger.info(f"Timeframe:        {self.config.TIMEFRAME}")
        logger.info(f"Configured Mode:  {mode}")

        if mode == "LIVE":
            if not confirm_live and not self.config.CONFIRM_LIVE:
                logger.error("🛑 LIVE TRADING BLOCKED: You must supply --confirm-live flag to execute real-money trades.")
                return

        connected = self.connection.initialize_and_verify(
            expected_account=self.config.EXPECTED_MT5_ACCOUNT,
            expected_server=self.config.EXPECTED_MT5_SERVER,
            execution_mode=mode
        )

        if not connected:
            if self.connection.state == ConnectionState.ACCOUNT_MISMATCH:
                logger.error("🛑 TRADING BLOCKED: Account/Server verification failed. Halting for safety.")
                return
            elif is_paper:
                logger.warning("MT5 terminal unavailable. Operating in offline PAPER simulation mode.")
            else:
                logger.error("🛑 MT5 terminal connection failed and mode is not PAPER. Halting.")
                return

        # Fetch verified account info
        acc_info = AccountManager.get_account_info() or {}
        trade_mode_name = acc_info.get("trade_mode_name", "DEMO")
        server_name = acc_info.get("server", self.config.EXPECTED_MT5_SERVER)
        account_num = acc_info.get("login", self.config.EXPECTED_MT5_ACCOUNT)

        if is_paper:
            self.verified_mode_str = "PAPER"
            execution_status_msg = "PAPER SIMULATION (order_send BLOCKED)"
        elif trade_mode_name == "REAL":
            self.verified_mode_str = "LIVE REAL-MONEY"
            execution_status_msg = f"LIVE REAL TRADING on {server_name} (order_send ENABLED)"
        else:
            self.verified_mode_str = "DEMO"
            execution_status_msg = f"DEMO TRADING on {server_name} (order_send ENABLED on Demo)"

        logger.info(f"Verified Account: {account_num} [{trade_mode_name}] on {server_name}")
        logger.info(f"Execution Status: {execution_status_msg}")
        logger.info(f"Balance:          ${acc_info.get('balance', 0):.2f} | Equity: ${acc_info.get('equity', 0):.2f}")

        # Resolve symbol in Market Watch
        resolved_sym = self.symbol_manager.resolve_symbol()
        if resolved_sym and resolved_sym != self.config.SYMBOL:
            logger.info(f"Using resolved symbol '{resolved_sym}' (was '{self.config.SYMBOL}')")
            self.config.SYMBOL = resolved_sym
            self.market_data.symbol = resolved_sym

        # Remove leftover stop signal from previous session if any
        if STOP_SIGNAL_PATH.exists():
            try:
                STOP_SIGNAL_PATH.unlink()
            except Exception:
                pass

        self.update_status_file(status="WARMING_UP")
        # Perform historical warmup
        self.perform_warmup()
        self.update_status_file(status="RUNNING")

        try:
            while not self._stop_requested:
                if STOP_SIGNAL_PATH.exists():
                    logger.info("🛑 Stop signal file detected (stop.signal). Stopping trading loop cleanly...")
                    self._stop_requested = True
                    break

                if self.connection.state in (ConnectionState.ACCOUNT_MISMATCH, ConnectionState.FAILED):
                    logger.error(f"🛑 Stopping trading loop safely due to connection state: {self.connection.state}")
                    break

                self.tick()
                self.update_status_file(status="RUNNING")
                time.sleep(self.config.POLL_INTERVAL_SECONDS)
        except KeyboardInterrupt:
            logger.info("Trading loop stopped by user (KeyboardInterrupt).")
        finally:
            self.update_status_file(status="STOPPED")
            self.connection.shutdown()

    def perform_warmup(self):
        """
        Historical warmup:
        Fetch historical candles, initialize StrategyEngine indicators and structure,
        record past signals to deduplication store, and transition to live.
        NEVER sends market orders during warmup!
        """
        logger.info(f"[WARMUP] Fetching historical {self.config.TIMEFRAME} bars for {self.config.SYMBOL} (count={self.config.MAX_BARS})...")
        df = self.market_data.get_rates_dataframe(
            symbol=self.config.SYMBOL,
            timeframe=self.config.TIMEFRAME,
            count=self.config.MAX_BARS
        )

        if df is None or df.empty or len(df) < 2:
            logger.warning("[WARMUP] No historical candle data returned from MT5. Warmup skipped.")
            self.warmup_completed = True
            return

        df = df.copy().reset_index(drop=True)
        df["time"] = pd.to_datetime(df["time"], utc=True)

        # Historical completed bars: df.iloc[:-1] (last candle df.iloc[-1] is the unclosed forming candle)
        completed_bars = df.iloc[:-1].copy().reset_index(drop=True)
        completed_bars["bar_index"] = np.arange(len(completed_bars))
        warmup_signals_count = 0

        self.engine = StrategyEngine(self.config)

        for i in range(2, len(completed_bars)):
            sub_df = completed_bars.iloc[:i+1]
            events = self.engine.process_bar(sub_df, i)
            sig = self.signal_generator.generate_signal(self.engine.state, events, sub_df, i, self.config.TAP_SOURCE)
            if sig:
                warmup_signals_count += 1
                sig_key = sig.signal_id
                self._persist_signal(sig_key, {
                    "source": "WARMUP",
                    "time": str(sig.timestamp),
                    "direction": sig.direction,
                    "component": sig.strategy_component
                })
                logger.debug(f"[WARMUP] Recorded past historical signal {sig.signal_id} ({sig.direction} @ {sig.entry_price:.2f})")

        active_levels = len([lv for lv in self.engine.state.levels if lv.active and not lv.deleted])
        last_closed_time = completed_bars["time"].iloc[-1]
        self.last_closed_bar_time = last_closed_time
        self.last_bar_index = len(completed_bars) - 1
        self.warmup_completed = True

        logger.info(
            f"[WARMUP] Completed initialization across {len(completed_bars)} completed bars. "
            f"Active levels: {active_levels} | Recorded {warmup_signals_count} historical signals (all skipped for live execution)."
        )
        logger.info(f"[WARMUP] Last closed candle open: {last_closed_time} UTC (Bar Index: {self.last_bar_index}). Transitioning to LIVE processing on newly closed candles...")

    def manage_open_positions(self):
        """
        Monitor open positions according to strategy, detect SL/TP closures,
        record trade outcomes in RiskManager, and update persistent tracking.
        """
        try:
            current_positions = self.execution.get_open_positions(symbol=self.config.SYMBOL)
        except Exception as e:
            logger.debug(f"[POSITIONS] Query open positions note: {e}")
            return

        curr_tickets = {p["ticket"]: p for p in current_positions}

        # Detect closed positions that were previously tracked
        closed_tickets = [t for t in list(self.tracked_positions.keys()) if t not in curr_tickets]
        for ticket in closed_tickets:
            prev_pos = self.tracked_positions[ticket]
            profit = 0.0
            close_price = 0.0
            comment = "Position closed"
            try:
                import MetaTrader5 as mt5
                deals = mt5.history_deals_get(position=ticket) if mt5 else None
                if deals and len(deals) > 0:
                    last_deal = deals[-1]
                    profit = float(getattr(last_deal, "profit", 0.0))
                    close_price = float(getattr(last_deal, "price", 0.0))
                    comment = str(getattr(last_deal, "comment", "Closed by MT5"))
            except Exception as e:
                logger.debug(f"Could not retrieve history deal for ticket {ticket}: {e}")

            logger.info(
                f"[POSITION CLOSED] Ticket #{ticket} ({prev_pos.get('type')}) closed | "
                f"Realized P/L: ${profit:+.2f} | Close Price: {close_price} | Reason: {comment}"
            )
            self.risk_manager.record_trade_result(profit)
            del self.tracked_positions[ticket]

        # Update tracked positions
        for t, pos in curr_tickets.items():
            self.tracked_positions[t] = pos

    def tick(self):
        """
        Live loop tick:
        Fetches latest bars, determines if a new candle has closed, evaluates signals
        on completed candles only, and executes approved trades.
        """
        # 1. Connection Health Check
        if not self.connection.is_connected:
            logger.warning("[MT5] Connection lost: MT5Connection is not in CONNECTED state. Attempting recovery...")
            if not self.connection.reconnect():
                logger.error("[MT5] Connection lost: Reconnection failed. Aborting tick.")
                return

        try:
            import MetaTrader5 as mt5
            mt5_online = True
        except ImportError:
            mt5 = None
            mt5_online = False

        if mt5_online and mt5 is not None:
            term_info = mt5.terminal_info()
            if term_info is not None and not getattr(term_info, "connected", True):
                logger.warning("[MT5] Connection lost: MT5 terminal disconnected from broker server. Reconnecting...")
                if not self.connection.reconnect():
                    logger.error("[MT5] Connection lost: Could not reconnect to terminal.")
                    return

        # 2. Position Management & Tracking
        self.manage_open_positions()

        # 3. Fetch Latest Rates Snapshot
        df = self.market_data.get_rates_dataframe(
            symbol=self.config.SYMBOL,
            timeframe=self.config.TIMEFRAME,
            count=self.config.MAX_BARS
        )

        if df is None or len(df) < 2:
            logger.warning(f"[POLL] Waiting for next completed candle: Market data temporarily unavailable for {self.config.SYMBOL}")
            return

        df = df.copy().reset_index(drop=True)
        df["time"] = pd.to_datetime(df["time"], utc=True)

        # MT5: df.iloc[-1] is the CURRENT FORMING (UNCLOSED) bar
        #      df.iloc[:-1] are the COMPLETED (CLOSED) bars
        forming_bar = df.iloc[-1]
        forming_bar_time = forming_bar["time"]
        completed_bars = df.iloc[:-1]
        latest_closed_bar_time = completed_bars["time"].iloc[-1]

        tf_delta = timeframe_to_timedelta(self.config.TIMEFRAME)
        forming_close_utc = forming_bar_time + tf_delta
        now = time.time()

        # Calculate seconds remaining using latest tick time from broker
        latest_tick = self.market_data.get_latest_tick(self.config.SYMBOL)
        if latest_tick and "time" in latest_tick and latest_tick["time"] > 0:
            seconds_remaining = max(0, int(forming_close_utc.timestamp() - latest_tick["time"]))
        else:
            now_utc = datetime.now(timezone.utc)
            seconds_remaining = max(0, int((forming_close_utc - now_utc).total_seconds()))

        countdown_str = f"{seconds_remaining // 60}m {seconds_remaining % 60}s" if seconds_remaining >= 60 else f"{seconds_remaining}s"

        # 4. Detect newly completed candles since self.last_closed_bar_time
        if self.last_closed_bar_time is None:
            new_bars = completed_bars.iloc[-1:]
        else:
            new_bars = completed_bars[completed_bars["time"] > self.last_closed_bar_time]

        # If no new completed candle, log structured [POLL] status every 10s
        if new_bars.empty:
            if now - self.last_poll_log_time >= 10.0:
                self.last_poll_log_time = now
                last_closed_str = self.last_closed_bar_time.strftime('%H:%M:%S UTC') if self.last_closed_bar_time else 'None'
                pos_summary = ""
                if self.tracked_positions:
                    pos_summary = f" | Open: {len(self.tracked_positions)} pos (Float: ${sum(p.get('profit', 0.0) for p in self.tracked_positions.values()):+.2f})"
                logger.info(
                    f"[POLL] Waiting for next completed candle | Symbol: {self.config.SYMBOL} ({self.config.TIMEFRAME}) | "
                    f"Forming: {forming_bar_time.strftime('%H:%M:%S UTC')} (Closes at {forming_close_utc.strftime('%H:%M:%S UTC')}, ~{countdown_str} left) | "
                    f"Last Closed: {last_closed_str} | Execution: {self.verified_mode_str}{pos_summary}"
                )
            return

        # 4. Process each newly completed candle in chronological order
        for _, bar_row in new_bars.iterrows():
            candle_open_utc = bar_row["time"]
            candle_close_utc = candle_open_utc + tf_delta

            self.last_bar_index += 1
            bar_idx = self.last_bar_index

            logger.info(
                f"[CANDLE] New completed candle detected | Symbol: {self.config.SYMBOL} ({self.config.TIMEFRAME}) | "
                f"Open: {candle_open_utc.strftime('%Y-%m-%d %H:%M:%S UTC')} | "
                f"Close: {candle_close_utc.strftime('%Y-%m-%d %H:%M:%S UTC')} | "
                f"Bar Index: {bar_idx}"
            )

            # Build sub_df with continuous chronological bar indexing
            sub_df = df[df["time"] <= candle_open_utc].copy().reset_index(drop=True)
            n_bars = len(sub_df)
            sub_df["bar_index"] = bar_idx - (n_bars - 1 - np.arange(n_bars))

            active_levels_count = len([lv for lv in self.engine.state.levels if lv.active and not lv.deleted])
            logger.info(
                f"[STRATEGY] Evaluating candle {candle_open_utc.strftime('%H:%M:%S UTC')} | "
                f"Active levels: {active_levels_count} | Trend: {self.engine.state.trend} | Phase: {self.engine.state.phase}"
            )

            events = self.engine.process_bar(sub_df, bar_idx)
            sig = self.signal_generator.generate_signal(
                self.engine.state, events, sub_df, bar_idx, self.config.TAP_SOURCE
            )

            self.last_closed_bar_time = candle_open_utc

            if sig is None or sig.direction == "NO_TRADE":
                logger.info(f"[STRATEGY] Candle {candle_open_utc.strftime('%H:%M:%S UTC')} evaluated: No trade setup detected (Direction: NO_TRADE)")
                continue

            sig_key = sig.signal_id
            if sig_key in self.processed_signal_keys:
                logger.info(f"[SIGNAL] Duplicate signal skipped: {sig_key} on candle {candle_open_utc} (already processed)")
                continue

            # Record and execute fresh live signal
            self._persist_signal(sig_key, {
                "source": "LIVE",
                "time": str(candle_open_utc),
                "direction": sig.direction,
                "component": sig.strategy_component,
                "entry": sig.entry_price
            })

            logger.info(
                f"[SIGNAL] Fresh signal detected: ID={sig.signal_id} | Direction={sig.direction} | "
                f"Strategy={sig.strategy_component} | Entry={sig.entry_price:.5f} | "
                f"SL={sig.stop_loss:.5f} | TP={sig.take_profit:.5f} | Candle Open: {candle_open_utc}"
            )

            self._handle_signal(sig)

    def _handle_signal(self, sig: Signal):
        """Handle pre-trade risk checks and order execution."""
        # Log signal to CSV
        log_signal_to_csv({
            "timestamp": str(sig.timestamp),
            "symbol": sig.symbol,
            "timeframe": sig.timeframe,
            "signal_id": sig.signal_id,
            "direction": sig.direction,
            "entry": sig.entry_price,
            "stop_loss": sig.stop_loss,
            "take_profit": sig.take_profit,
            "strategy_component": sig.strategy_component,
            "reason": sig.reason
        })

        equity = AccountManager.get_equity()
        balance = AccountManager.get_balance()
        open_positions = self.execution.get_open_positions(symbol=sig.symbol)
        pip_size = self.symbol_manager.get_pip_size(sig.symbol)

        volume = calculate_position_size(
            equity=equity,
            risk_percent=self.config.RISK_PERCENT,
            entry_price=sig.entry_price,
            stop_loss=sig.stop_loss,
            pip_size=pip_size,
            symbol_manager=self.symbol_manager
        )

        # Comprehensive Pre-Trade Risk Checks
        risk_passed, risk_msg, meta = self.risk_manager.validate_pre_order(
            symbol=sig.symbol,
            order_type=sig.direction,
            volume=volume,
            price=sig.entry_price,
            sl=sig.stop_loss,
            tp=sig.take_profit,
            equity=equity,
            balance=balance,
            open_positions=open_positions
        )

        if not risk_passed:
            logger.warning(f"[RISK] Validation failed: {risk_msg}")
            logger.warning(f"[ORDER] Request rejected: Pre-trade risk check failed: {risk_msg}")
            return

        logger.info(
            f"[RISK] Validation passed: All pre-trade criteria met "
            f"(Spread: {meta.get('spread_pips', 0):.1f} pips, Free Margin: ${meta.get('free_margin', equity):.2f})"
        )

        is_paper = (
            self.config.EXECUTION_MODE.upper() == "PAPER"
            or self.dry_run
            or self.config.PAPER_MODE
            or not self.config.ENABLE_TRADING
        )

        if is_paper:
            risk_amount = equity * (self.config.RISK_PERCENT / 100.0)
            acc_info = AccountManager.get_account_info() or {}
            acc_num = acc_info.get("login", self.config.EXPECTED_MT5_ACCOUNT)
            acc_srv = acc_info.get("company", self.config.EXPECTED_MT5_SERVER)

            logger.info("")
            logger.info("==================================================================")
            logger.info("[PAPER / SIMULATED TRADE]")
            logger.info(f"Account:         {acc_num}")
            logger.info(f"Server:          {acc_srv}")
            logger.info(f"Symbol:          {sig.symbol}")
            logger.info(f"Timeframe:       {sig.timeframe}")
            logger.info(f"Signal:          {sig.direction}")
            logger.info(f"Entry:           {sig.entry_price:.5f}")
            logger.info(f"Stop Loss:       {sig.stop_loss:.5f}")
            logger.info(f"Take Profit:     {sig.take_profit:.5f}")
            logger.info(f"Lot Size:        {volume:.2f}")
            logger.info(f"Risk:            ${risk_amount:.2f} ({self.config.RISK_PERCENT}%)")
            logger.info("Order execution: SIMULATED - PAPER MODE")
            logger.info("==================================================================")
            logger.info("")

            log_trade_to_csv({
                "timestamp": str(sig.timestamp),
                "ticket": 9999000 + sig.bar_index,
                "symbol": sig.symbol,
                "order_type": sig.direction,
                "volume": volume,
                "price": sig.entry_price,
                "sl": sig.stop_loss,
                "tp": sig.take_profit,
                "retcode": 10009,
                "result_comment": "SIMULATED_PAPER"
            })
            return

        # LIVE OR DEMO MT5 EXECUTION
        order_mode_str = "demo" if "DEMO" in self.verified_mode_str.upper() else "live"
        logger.info(
            f"[ORDER] Submitting {order_mode_str} order: {sig.direction} {volume} Lots on {sig.symbol} "
            f"(Entry: {sig.entry_price:.5f}, SL: {sig.stop_loss:.5f}, TP: {sig.take_profit:.5f})"
        )
        res = self.execution.send_order(
            symbol=sig.symbol,
            order_type=sig.direction,
            volume=volume,
            price=sig.entry_price,
            sl=sig.stop_loss,
            tp=sig.take_profit,
            comment=f"Bot_{sig.strategy_component}"
        )
        if not res:
            logger.error("[ORDER] Request rejected: Order execution failed or rejected by MT5.")
        else:
            ticket = res.get("ticket", 0)
            if ticket and ticket != 99999999:
                self.tracked_positions[ticket] = {
                    "ticket": ticket,
                    "symbol": sig.symbol,
                    "type": sig.direction,
                    "volume": volume,
                    "price_open": res.get("price", sig.entry_price),
                    "sl": sig.stop_loss,
                    "tp": sig.take_profit,
                    "profit": 0.0,
                    "magic": self.config.MAGIC_NUMBER,
                    "time": int(time.time())
                }
                logger.info(f"[POSITION] Added position #{ticket} to active strategy tracking.")
