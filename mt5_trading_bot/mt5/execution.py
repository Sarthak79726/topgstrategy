from typing import Optional, Dict, Any, List
try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    mt5 = None
    MT5_AVAILABLE = False

from ..utils.logger import logger, log_trade_to_csv

class OrderExecutionManager:
    """Handles MT5 trade execution, position management, SL/TP modification, and closing."""

    def __init__(self, magic_number: int = 26091901, dry_run: bool = True):
        self.magic_number = magic_number
        self.dry_run = dry_run

    def send_order(self, symbol: str, order_type: str, volume: float, price: float,
                   sl: Optional[float] = None, tp: Optional[float] = None,
                   comment: str = "JaduTona Bot") -> Optional[Dict[str, Any]]:
        """Send market or pending order to MT5 and validate response retcode."""
        if self.dry_run:
            logger.info(f"[DRY RUN] order_send() BLOCKED for safety: {symbol} {order_type} Vol={volume} Price={price} SL={sl} TP={tp}")
            return {
                "retcode": 10009, # TRADE_RETCODE_DONE
                "ticket": 99999999,
                "deal": 99999999,
                "volume": volume,
                "price": price,
                "comment": "SKIPPED - DRY RUN"
            }

        if not MT5_AVAILABLE:
            logger.warning("[PAPER/OFFLINE] Order placement simulated.")
            return {
                "retcode": 10009, # TRADE_RETCODE_DONE
                "ticket": 12345678,
                "deal": 12345678,
                "volume": volume,
                "price": price,
                "comment": "Paper Trading Success"
            }

        type_flag = mt5.ORDER_TYPE_BUY if order_type.upper() == "BUY" else mt5.ORDER_TYPE_SELL

        # Get current tick for accurate price if needed
        tick = mt5.symbol_info_tick(symbol)
        if tick is not None:
            price = tick.ask if order_type.upper() == "BUY" else tick.bid

        # Determine dynamic filling mode based on broker symbol info
        # MT5 symbol filling_mode bitmask: bit 0 (0x01) = FOK, bit 1 (0x02) = IOC
        filling_type = mt5.ORDER_FILLING_IOC
        sym_info = mt5.symbol_info(symbol)
        if sym_info is not None:
            filling_flags = getattr(sym_info, "filling_mode", 0)
            if filling_flags & 2:
                filling_type = mt5.ORDER_FILLING_IOC
            elif filling_flags & 1:
                filling_type = mt5.ORDER_FILLING_FOK
            else:
                filling_type = getattr(mt5, "ORDER_FILLING_RETURN", 2)

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": type_flag,
            "price": price,
            "magic": self.magic_number,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_type,
        }
        if sl is not None and sl > 0:
            request["sl"] = float(sl)
        if tp is not None and tp > 0:
            request["tp"] = float(tp)

        # 1. Pre-flight order parameter validation via mt5.order_check()
        check_result = mt5.order_check(request)
        if check_result is None or check_result.retcode != 0:
            err_code = getattr(check_result, "retcode", -1) if check_result else mt5.last_error()[0]
            err_comment = getattr(check_result, "comment", "Unknown order_check rejection") if check_result else mt5.last_error()[1]
            logger.error(f"[RISK] Validation failed: MT5 order_check rejected order: retcode={err_code} ({err_comment})")
            logger.error(f"[ORDER] Request rejected: Pre-flight order_check failed (retcode={err_code}: {err_comment})")
            return None

        logger.info(f"[ORDER] Pre-flight check passed. Submitting order: {symbol} {order_type} Vol={volume} Price={price} SL={sl} TP={tp} FillingMode={filling_type}")
        result = mt5.order_send(request)

        # Fallback retry if broker rejected filling mode (10030: Unsupported filling mode)
        if result is not None and result.retcode == 10030:
            for alt_fill in [mt5.ORDER_FILLING_FOK, mt5.ORDER_FILLING_IOC, getattr(mt5, "ORDER_FILLING_RETURN", 2)]:
                if alt_fill != filling_type:
                    logger.warning(f"[ORDER] Retrying with alternative filling mode: {alt_fill}...")
                    request["type_filling"] = alt_fill
                    result = mt5.order_send(request)
                    if result is not None and result.retcode in (mt5.TRADE_RETCODE_DONE, 10008, 10009):
                        break

        if result is None:
            err = mt5.last_error()
            logger.error(f"[ORDER] Request rejected: mt5.order_send returned None. Error: {err}")
            return None

        trade_log = {
            "timestamp": result.request.time if hasattr(result, "request") else "",
            "symbol": symbol,
            "ticket": result.order,
            "order_type": order_type,
            "volume": result.volume,
            "price": result.price,
            "sl": sl or 0.0,
            "tp": tp or 0.0,
            "retcode": result.retcode,
            "result_comment": f"{result.comment} [{comment}]" if comment else result.comment,
        }
        log_trade_to_csv(trade_log)

        if result.retcode not in (mt5.TRADE_RETCODE_DONE, 10008, 10009):
            logger.error(f"[ORDER] Request rejected: Broker retcode {result.retcode}: {result.comment}")
            return None

        logger.info(f"[ORDER] Order accepted: Ticket #{result.order}, retcode={result.retcode} ({result.comment})")
        if getattr(result, "deal", 0) > 0:
            logger.info(f"[DEAL] Execution confirmed: Ticket={result.order}, Deal={result.deal}, Price={result.price}, Vol={result.volume}")
        else:
            logger.info(f"[DEAL] Execution confirmed: Order #{result.order} placed successfully (Pending deal fill)")

        return {
            "retcode": result.retcode,
            "ticket": result.order,
            "deal": result.deal,
            "volume": result.volume,
            "price": result.price,
            "comment": result.comment
        }

    def get_open_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Fetch active positions filtered by magic number and optional symbol."""
        if not MT5_AVAILABLE:
            return []

        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        if positions is None:
            return []

        result = []
        for pos in positions:
            if pos.magic == self.magic_number:
                result.append({
                    "ticket": pos.ticket,
                    "symbol": pos.symbol,
                    "type": "BUY" if pos.type == mt5.ORDER_TYPE_BUY else "SELL",
                    "volume": pos.volume,
                    "price_open": pos.price_open,
                    "sl": pos.sl,
                    "tp": pos.tp,
                    "profit": pos.profit,
                    "magic": pos.magic,
                    "time": pos.time
                })
        return result

    def close_position(self, ticket: int) -> bool:
        """Close an open position by ticket."""
        if self.dry_run:
            logger.info(f"[DRY RUN] close_position() BLOCKED for safety: Ticket {ticket}")
            return True

        if not MT5_AVAILABLE:
            return True

        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            logger.warning(f"Position ticket {ticket} not found for closure.")
            return False

        pos = positions[0]
        close_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
        tick = mt5.symbol_info_tick(pos.symbol)
        price = tick.bid if pos.type == mt5.ORDER_TYPE_BUY else tick.ask

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": pos.ticket,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": close_type,
            "price": price,
            "magic": self.magic_number,
            "comment": "Close Position",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"Closed position ticket {ticket} successfully.")
            return True
        else:
            logger.error(f"Failed to close position ticket {ticket}: {result.comment if result else mt5.last_error()}")
            return False
