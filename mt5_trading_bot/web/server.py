import os
import json
import csv
import http.server
import socketserver
import webbrowser
from pathlib import Path
from typing import Dict, Any, List

from ..config import Config
from ..backend.state_sync import state_sync

LOGS_DIR = Path(__file__).parent.parent / "logs"
SIGNALS_CSV = LOGS_DIR / "signals.csv"
TRADES_CSV = LOGS_DIR / "trades.csv"
WEB_DIR = Path(__file__).parent

class DashboardHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    """
    Legacy HTTP handler serving live REST APIs for MT5 Real-Time Trading Engine.
    Preserved for backward compatibility, backed by controlled state synchronization layer.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def do_GET(self):
        if self.path == "/api/status":
            self.handle_api_status()
        elif self.path == "/api/positions":
            self.handle_api_positions()
        elif self.path == "/api/signals":
            self.handle_api_signals()
        elif self.path == "/api/trades":
            self.handle_api_trades()
        elif self.path == "/api/rates":
            self.handle_api_rates()
        elif self.path == "/api/levels":
            self.handle_api_levels()
        else:
            super().do_GET()

    def send_json(self, data: Any, status: int = 200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_api_status(self):
        self.send_json(state_sync.get_status())

    def handle_api_positions(self):
        self.send_json(state_sync.get_positions())

    def handle_api_signals(self):
        self.send_json(state_sync.get_signals(50))

    def handle_api_trades(self):
        self.send_json(state_sync.get_trades(50))

    def handle_api_rates(self):
        self.send_json(state_sync.get_rates(50))

    def handle_api_levels(self):
        self.send_json(state_sync.get_levels())


def start_web_server(port: int = 8000, host: str = "0.0.0.0"):
    """
    Start production-grade FastAPI / Uvicorn server hosting dashboard, REST APIs,
    and interactive Swagger documentation (/docs).
    """
    import uvicorn
    from ..backend.app import app

    print("==================================================================")
    print(f"⚡ JaduTona Algo FastAPI Backend running at http://localhost:{port}")
    print(f"📖 Interactive Swagger API Docs at http://localhost:{port}/docs")
    print(f"📊 Live Telemetry Web Dashboard at http://localhost:{port}/")
    print("==================================================================")

    uvicorn.run(app, host=host, port=port, log_level="info")
