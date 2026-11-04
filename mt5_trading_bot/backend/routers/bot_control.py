from typing import Dict, Any, Optional
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, Field

from ..process_manager import bot_process_manager
from ..security import verify_admin_access
from ...utils.logger import logger

router = APIRouter(prefix="/api/bot", tags=["Bot Management & Lifecycle"])


class StartBotRequest(BaseModel):
    mode: str = Field(default="DEMO", description="Execution mode: DEMO, LIVE, or PAPER")
    confirm_live: bool = Field(default=False, description="Explicit confirmation required to start LIVE real-money trading")


class BotStatusResponse(BaseModel):
    status: str = Field(..., description="Operational status: RUNNING, PAUSED, STOPPED, OFFLINE, STOPPING")
    pid: Optional[int] = Field(None, description="Worker operating system process ID")
    is_alive: bool = Field(..., description="Whether worker process is actively running on host OS")
    execution_mode: str = Field(default="UNKNOWN", description="Current execution mode")
    dry_run: bool = Field(default=True, description="Whether dry run order blocking is active")
    account: int = Field(default=0, description="MT5 account login number")
    server: str = Field(default="", description="MT5 broker server name")
    uptime_seconds: int = Field(default=0, description="Continuous uptime in seconds")
    last_heartbeat: Optional[str] = Field(None, description="ISO timestamp of last heartbeat")
    open_positions: int = Field(default=0, description="Count of open positions currently managed")
    is_paused: bool = Field(default=False, description="Whether signal processing is paused")
    stop_requested: bool = Field(default=False, description="Whether stop signal is pending")


@router.get("/status", response_model=BotStatusResponse, summary="Query trading worker process status")
def get_bot_status() -> Dict[str, Any]:
    """
    Retrieve live worker status, PID, execution mode, active orders count, and heartbeat timestamp.
    Safely queries status without contending for MT5 terminal IPC.
    """
    return bot_process_manager.get_status()


@router.post("/start", summary="Start trading worker process", dependencies=[Depends(verify_admin_access)])
def start_bot(body: StartBotRequest) -> Dict[str, Any]:
    """
    Start the background trading worker under Watchdog supervision.
    Guarantees single-instance lock enforcement.
    Blocks unconfirmed LIVE trading with pre-flight validation.
    """
    mode = body.mode.upper()
    if mode not in ("DEMO", "LIVE", "PAPER"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid execution mode '{body.mode}'. Must be one of DEMO, LIVE, or PAPER."
        )

    try:
        return bot_process_manager.start_worker(mode=mode, confirm_live=body.confirm_live)
    except ValueError as val_err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(val_err)
        )
    except RuntimeError as run_err:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(run_err)
        )
    except Exception as exc:
        logger.error(f"[BOT API] Error starting worker: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to start trading worker: {exc}"
        )


@router.post("/stop", summary="Stop trading worker process", dependencies=[Depends(verify_admin_access)])
def stop_bot(timeout_seconds: float = 5.0) -> Dict[str, Any]:
    """
    Safely stop the active trading worker via graceful IPC stop signal.
    Ensures MT5 positions and open resources are properly handled.
    """
    try:
        return bot_process_manager.stop_worker(timeout_seconds=timeout_seconds)
    except Exception as exc:
        logger.error(f"[BOT API] Error stopping worker: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to stop trading worker: {exc}"
        )


@router.post("/pause", summary="Pause trading operations", dependencies=[Depends(verify_admin_access)])
def pause_bot() -> Dict[str, Any]:
    """
    Pause new entry signal evaluation and order placement.
    Open positions and SL/TP closures continue to be tracked safely by the MT5 worker.
    """
    try:
        return bot_process_manager.pause_worker()
    except RuntimeError as run_err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(run_err)
        )
    except Exception as exc:
        logger.error(f"[BOT API] Error pausing worker: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to pause trading worker: {exc}"
        )


@router.post("/resume", summary="Resume trading operations", dependencies=[Depends(verify_admin_access)])
def resume_bot() -> Dict[str, Any]:
    """
    Resume normal trading operations from a paused state.
    """
    try:
        return bot_process_manager.resume_worker()
    except RuntimeError as run_err:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(run_err)
        )
    except Exception as exc:
        logger.error(f"[BOT API] Error resuming worker: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to resume trading worker: {exc}"
        )


@router.get("/health", summary="Worker health & heartbeat diagnostics")
def get_bot_health() -> Dict[str, Any]:
    """
    Get worker health metrics, process responsiveness, and heartbeat freshness.
    """
    return bot_process_manager.get_health()

