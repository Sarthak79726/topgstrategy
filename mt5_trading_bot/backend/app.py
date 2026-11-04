import asyncio
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .routers import telemetry, ws, bot_control
from .websocket.hub import ws_hub

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

def create_app() -> FastAPI:
    """
    Application factory for JaduTona Algo FastAPI Backend.
    Serves REST APIs, WebSockets, interactive Swagger UI (/docs), and mounts the existing
    Vanilla JS / HTML5 / CSS3 dark glassmorphism dashboard.
    """
    app = FastAPI(
        title="JaduTona Algo — Algorithmic Trading Platform API",
        version="2.0.0",
        description=(
            "Production-ready backend for JaduTona Algo trading system. "
            "Interfaces with MetaTrader 5 via controlled state synchronization, "
            "providing real-time telemetry, open positions, order records, and SMC levels."
        ),
        docs_url="/docs",
        redoc_url="/redoc"
    )

    # 1. CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"]
    )

    # 2. Register API & WebSocket Routers
    app.include_router(telemetry.router)
    app.include_router(ws.router)
    app.include_router(bot_control.router)

    # 3. Mount Static Files for Dashboard (must be after API routers)
    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="static-dashboard")

    return app

app = create_app()

