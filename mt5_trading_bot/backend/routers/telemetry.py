from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Query, HTTPException, status, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..state_sync import state_sync
from ..analytics import analytics_engine
from ..security import verify_admin_access

router = APIRouter(prefix="/api", tags=["Telemetry, Risk & Data"])


class StatusResponse(BaseModel):
    is_live: bool = Field(..., description="Whether live real-money execution is active")
    mode: str = Field(..., description="Human-readable execution mode")
    account: int = Field(..., description="MT5 account number")
    company: str = Field(..., description="Broker server or company name")
    balance: float = Field(..., description="Account balance in broker currency")
    equity: float = Field(..., description="Current equity in broker currency")
    margin: float = Field(default=0.0, description="Used margin in broker currency")
    free_margin: float = Field(default=0.0, description="Available free margin")
    floating_pnl: float = Field(default=0.0, description="Net floating unrealized P&L")
    open_positions: int = Field(default=0, description="Count of currently active open positions")
    symbol: str = Field(..., description="Primary traded instrument")
    timeframe: str = Field(..., description="Primary strategy timeframe")
    risk_percent: float = Field(..., description="Configured equity risk percent per trade")
    total_signals: int = Field(default=0, description="Total historical signals recorded")
    total_trades: int = Field(default=0, description="Total historical trades executed")
    bot_status: Optional[str] = Field(default="OFFLINE", description="Worker process lifecycle status")
    connection_state: Optional[str] = Field(default="DISCONNECTED", description="MT5 connection state")
    last_heartbeat: Optional[str] = Field(default=None, description="ISO timestamp of last heartbeat")
    uptime_seconds: Optional[int] = Field(default=0, description="Worker uptime in seconds")


class PositionItem(BaseModel):
    ticket: int = Field(..., description="MT5 unique position ticket identifier")
    symbol: str = Field(..., description="Traded currency or commodity symbol")
    type: str = Field(..., description="Position direction (BUY or SELL)")
    volume: float = Field(..., description="Position volume in lots")
    price_open: float = Field(..., description="Entry fill price")
    price_current: float = Field(..., description="Current market price")
    sl: float = Field(..., description="Stop Loss price level")
    tp: float = Field(..., description="Take Profit price level")
    profit: float = Field(..., description="Current unrealized floating profit/loss")
    time: int = Field(..., description="UNIX timestamp of position entry")


class ActiveLevelItem(BaseModel):
    txt: str = Field(..., description="Level label (e.g. OB, FVG, TJL, QML)")
    top: float = Field(..., description="Upper price boundary of the level zone")
    bot: float = Field(..., description="Lower price boundary of the level zone")
    dir: int = Field(..., description="Direction: 1 for bullish, -1 for bearish")


class LevelsResponse(BaseModel):
    trend: str = Field(..., description="Market structure trend (BULLISH, BEARISH, NEUTRAL)")
    current_price: float = Field(..., description="Latest recorded close price")
    ema132: float = Field(..., description="EMA 132 indicator filter level")
    ema_status: str = Field(..., description="Status of price relative to EMA (ABOVE or BELOW)")
    active_levels: List[ActiveLevelItem] = Field(default_factory=list, description="Currently active SMC levels")


class RateItem(BaseModel):
    time: str = Field(..., description="Bar timestamp")
    open: float = Field(..., description="Bar Open price")
    high: float = Field(..., description="Bar High price")
    low: float = Field(..., description="Bar Low price")
    close: float = Field(..., description="Bar Close price")


class RiskConfigUpdate(BaseModel):
    risk_percentage: Optional[float] = Field(None, ge=0.1, le=10.0, description="Risk percent per trade")
    max_daily_drawdown: Optional[float] = Field(None, ge=1.0, le=50.0, description="Max daily drawdown percent")
    max_open_positions: Optional[int] = Field(None, ge=1, le=20, description="Max concurrent open positions")
    max_spread: Optional[float] = Field(None, ge=1.0, le=100.0, description="Max spread allowed in pips")


@router.get("/status", response_model=StatusResponse, summary="Retrieve account and bot telemetry")
def get_status() -> Dict[str, Any]:
    """
    Get live account balance, equity, margin, trading mode, and bot health status.
    Served via controlled state synchronization layer with zero MT5 IPC contention.
    """
    return state_sync.get_status()


@router.get("/account", response_model=StatusResponse, summary="Account information alias")
def get_account() -> Dict[str, Any]:
    """Alias for /api/status compliant with target architecture specifications."""
    return state_sync.get_status()


@router.get("/positions", response_model=List[PositionItem], summary="Retrieve active open positions")
def get_positions() -> List[Dict[str, Any]]:
    """
    Get currently active open market positions with tickets, lots, prices, and floating P&L.
    """
    return state_sync.get_positions()


@router.get("/signals", summary="Retrieve recent strategy signals")
def get_signals(limit: int = Query(default=50, ge=1, le=500, description="Maximum signals to return")) -> List[Dict[str, Any]]:
    """
    Get recent strategy signals from PostgreSQL with CSV auditing fallback.
    """
    return state_sync.get_signals(limit=limit)


@router.get("/trades", summary="Retrieve executed trade logs")
def get_trades(limit: int = Query(default=50, ge=1, le=500, description="Maximum trades to return")) -> List[Dict[str, Any]]:
    """
    Get recent executed trades and order history from PostgreSQL with CSV auditing fallback.
    """
    return state_sync.get_trades(limit=limit)


@router.get("/rates", response_model=List[RateItem], summary="Retrieve recent OHLCV rates for Chart.js")
def get_rates(limit: int = Query(default=50, ge=1, le=500, description="Number of bars to return")) -> List[Dict[str, Any]]:
    """
    Get recent candle rates used to render the M5 price chart on the dashboard.
    """
    return state_sync.get_rates(limit=limit)


@router.get("/levels", response_model=LevelsResponse, summary="Retrieve active market structure & SMC levels")
def get_levels() -> Dict[str, Any]:
    """
    Get active Fair Value Gaps (FVG), Order Blocks (OB), EMA 132, and market trend.
    """
    return state_sync.get_levels()


@router.get("/risk/config", summary="Retrieve risk management parameters")
def get_risk_config() -> Dict[str, Any]:
    """
    Get current pre-trade risk controls (risk percentage, max drawdown, max spread, position limits).
    """
    return state_sync.get_risk_config()


@router.get("/analytics", summary="Retrieve strategy performance analytics")
def get_analytics() -> Dict[str, Any]:
    """
    Get win rate, profit factor, max drawdown, and expectancy calculated from actual closed trades.
    """
    return analytics_engine.calculate_metrics()


@router.put("/risk/config", summary="Update risk management parameters", dependencies=[Depends(verify_admin_access)])
def update_risk_config(body: RiskConfigUpdate) -> Dict[str, Any]:
    """
    Update pre-trade risk parameters stored in the database.
    """
    return state_sync.update_risk_config(
        risk_percentage=body.risk_percentage,
        max_daily_drawdown=body.max_daily_drawdown,
        max_open_positions=body.max_open_positions,
        max_spread=body.max_spread
    )


@router.get("/export/signals", summary="Download signals CSV export")
def export_signals():
    """
    Generate and download CSV export of all recorded trading signals for audit.
    """
    path = state_sync.export_signals_csv()
    return FileResponse(
        path=str(path),
        media_type="text/csv",
        filename="signals_export.csv"
    )


@router.get("/export/trades", summary="Download trades CSV export")
def export_trades():
    """
    Generate and download CSV export of all executed trades for audit.
    """
    path = state_sync.export_trades_csv()
    return FileResponse(
        path=str(path),
        media_type="text/csv",
        filename="trades_export.csv"
    )


@router.post("/database/backfill", summary="Backfill historical CSV logs into database")
def backfill_csv_to_db() -> Dict[str, Any]:
    """
    Import existing CSV signal and trade logs into the relational database with deduplication.
    """
    from ...database.session import SessionLocal
    with SessionLocal() as db:
        res = state_sync.csv_sync.import_existing_csvs(db)
        return {
            "status": "success",
            "imported": res
        }


@router.get("/health", summary="Basic service health check")
def health_check() -> Dict[str, Any]:
    """
    Service health check verifying FastAPI backend and database responsiveness.
    """
    status_info = state_sync.get_status()
    db_ok = True
    try:
        from ...database.session import SessionLocal
        with SessionLocal() as db:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    return {
        "status": "healthy" if db_ok else "degraded",
        "service": "JaduTona Algo FastAPI Backend",
        "database_connected": db_ok,
        "worker_status": status_info.get("bot_status", "OFFLINE"),
        "connection_state": status_info.get("connection_state", "DISCONNECTED"),
        "timestamp": status_info.get("last_heartbeat")
    }
