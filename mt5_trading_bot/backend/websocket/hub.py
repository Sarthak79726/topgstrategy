import asyncio
import json
from typing import Dict, Set, Any, Optional
from fastapi import WebSocket
from ...utils.logger import logger


class WebSocketHub:
    """
    Central connection manager and topic-based broadcaster for real-time WebSocket telemetry.
    Channels:
    - /ws/market: tick rates, current price, EMA 132, active SMC levels
    - /ws/account: balance, equity, margin, free margin, floating PnL, connection states
    - /ws/executions: order routing, risk decisions, MT5 execution responses, closures
    - /ws/signals: strategy signal emissions
    """

    def __init__(self):
        self._channels: Dict[str, Set[WebSocket]] = {
            "market": set(),
            "account": set(),
            "executions": set(),
            "signals": set()
        }
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        """Set the active ASGI event loop for threadsafe dispatching."""
        self._loop = loop

    async def connect(self, websocket: WebSocket, channel: str):
        """Accept connection and register under designated channel."""
        await websocket.accept()
        if channel not in self._channels:
            self._channels[channel] = set()
        self._channels[channel].add(websocket)
        logger.debug(f"[WS] Client connected to /ws/{channel}. Total in channel: {len(self._channels[channel])}")

    def disconnect(self, websocket: WebSocket, channel: str):
        """Remove connection from designated channel."""
        if channel in self._channels and websocket in self._channels[channel]:
            self._channels[channel].remove(websocket)
            logger.debug(f"[WS] Client disconnected from /ws/{channel}. Remaining: {len(self._channels[channel])}")

    async def broadcast(self, channel: str, message: Dict[str, Any]):
        """Broadcast payload to all active clients subscribed to the channel."""
        if channel not in self._channels or not self._channels[channel]:
            return

        dead_connections = set()
        payload = json.dumps(message)

        for client in self._channels[channel]:
            try:
                await client.send_text(payload)
            except Exception:
                dead_connections.add(client)

        for dead in dead_connections:
            self.disconnect(dead, channel)

    def broadcast_threadsafe(self, channel: str, message: Dict[str, Any]):
        """Schedule an asynchronous broadcast from synchronous trading worker threads."""
        try:
            loop = self._loop or asyncio.get_event_loop()
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(self.broadcast(channel, message), loop)
        except Exception as e:
            logger.debug(f"[WS] Error dispatching threadsafe broadcast: {e}")

    # Specific channel broadcasters
    async def broadcast_market(self, data: Dict[str, Any]):
        await self.broadcast("market", {"type": "MARKET_UPDATE", "data": data})

    async def broadcast_account(self, data: Dict[str, Any]):
        await self.broadcast("account", {"type": "ACCOUNT_UPDATE", "data": data})

    async def broadcast_execution(self, data: Dict[str, Any]):
        await self.broadcast("executions", {"type": "EXECUTION_EVENT", "data": data})

    async def broadcast_signal(self, data: Dict[str, Any]):
        await self.broadcast("signals", {"type": "SIGNAL_GENERATED", "data": data})


# Global singleton hub
ws_hub = WebSocketHub()

