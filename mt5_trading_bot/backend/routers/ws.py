import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from ..websocket.hub import ws_hub
from ..state_sync import state_sync
from ...utils.logger import logger

router = APIRouter(prefix="/ws", tags=["Real-Time WebSockets"])


@router.websocket("/market")
async def ws_market_endpoint(websocket: WebSocket):
    """
    Real-time market data stream emitting rates, ticks, EMA 132, and active SMC levels.
    """
    await ws_hub.connect(websocket, "market")
    try:
        # 1. Send initial snapshot upon attachment
        snapshot = {
            "levels": state_sync.get_levels(),
            "rates": state_sync.get_rates(limit=50)
        }
        await websocket.send_json({"type": "INITIAL_MARKET_SNAPSHOT", "data": snapshot})

        # 2. Keepalive listener loop
        while True:
            # Receive client ping or heartbeat
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket, "market")
    except Exception as e:
        logger.debug(f"[WS-MARKET] Connection closed note: {e}")
        ws_hub.disconnect(websocket, "market")


@router.websocket("/account")
async def ws_account_endpoint(websocket: WebSocket):
    """
    Real-time account telemetry stream emitting balance, equity, margin, P&L, and open positions.
    """
    await ws_hub.connect(websocket, "account")
    try:
        # 1. Send initial snapshot upon attachment
        snapshot = {
            "status": state_sync.get_status(),
            "positions": state_sync.get_positions()
        }
        await websocket.send_json({"type": "INITIAL_ACCOUNT_SNAPSHOT", "data": snapshot})

        # 2. Keepalive listener loop
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket, "account")
    except Exception as e:
        logger.debug(f"[WS-ACCOUNT] Connection closed note: {e}")
        ws_hub.disconnect(websocket, "account")


@router.websocket("/executions")
async def ws_executions_endpoint(websocket: WebSocket):
    """
    Real-time trade execution lifecycle event stream.
    Emits transitions: SIGNAL_GENERATED -> RISK_APPROVED/REJECTED -> ORDER_SUBMITTED -> FILLED -> CLOSED.
    """
    await ws_hub.connect(websocket, "executions")
    try:
        # 1. Send initial recent execution events from database
        recent_events = []
        try:
            from ...database.session import SessionLocal
            from ...database.models import ExecutionEvent
            with SessionLocal() as db:
                events = db.query(ExecutionEvent).order_by(ExecutionEvent.created_at.desc()).limit(20).all()
                recent_events = [e.to_dict() for e in reversed(events)]
        except Exception:
            pass

        await websocket.send_json({"type": "INITIAL_EXECUTIONS_SNAPSHOT", "data": recent_events})

        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket, "executions")
    except Exception as e:
        logger.debug(f"[WS-EXECUTIONS] Connection closed note: {e}")
        ws_hub.disconnect(websocket, "executions")


@router.websocket("/signals")
async def ws_signals_endpoint(websocket: WebSocket):
    """
    Real-time strategy signal stream emitted by the Pine Script state engine.
    """
    await ws_hub.connect(websocket, "signals")
    try:
        recent_signals = state_sync.get_signals(limit=20)
        await websocket.send_json({"type": "INITIAL_SIGNALS_SNAPSHOT", "data": recent_signals})

        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket, "signals")
    except Exception as e:
        logger.debug(f"[WS-SIGNALS] Connection closed note: {e}")
        ws_hub.disconnect(websocket, "signals")

