# JaduTona Algo — Production Cloud-Hosted Algorithmic Trading Platform

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.14-blue.svg?logo=python)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?logo=fastapi)](https://fastapi.tiangolo.com/)
[![Database](https://img.shields.io/badge/SQLAlchemy%20%7C%20Alembic-PostgreSQL%20%7C%20SQLite-4169E1.svg?logo=postgresql)](https://www.sqlalchemy.org/)
[![WebSockets](https://img.shields.io/badge/WebSockets-Real--Time%20Streaming-00f2fe.svg)](https://websockets.readthedocs.io/)
[![MetaTrader 5](https://img.shields.io/badge/MetaTrader-5-red.svg)](https://www.mql5.com/)
[![Tests](https://img.shields.io/badge/Tests-87%2F87%20Passed%20(100%25)-brightgreen.svg)](https://docs.pytest.org/)
[![Strategy](https://img.shields.io/badge/Strategy-MTF%20(H4%E2%86%92H1%E2%86%92M15%E2%86%92M5)%20%7C%20M5%20Exec-teal.svg)](#2-active-strategy--current-status)
[![License](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

**JaduTona Algo** is an enterprise-grade, algorithmic trading platform that translates TradingView Pine Script v6 indicator logic (**"RM'S JADU TONA"**) into an asynchronous, production-hardened **Multi-Timeframe (MTF)** Python execution engine for MetaTrader 5 (MT5).

Designed as an end-to-end Software Development Engineering (SDE) and Quantitative Trading systems project, it features **independent H4 / H1 / M15 / M5 structure state machines with M5-only execution**, **zero MT5 IPC contention**, **relational persistence with schema migrations**, **sub-millisecond WebSocket telemetry**, **quantitative performance analytics**, and **remote lifecycle bot control** with fail-safe risk parameters.

---

## 1. System Architecture

```
                                  USER / INTERVIEWER / OPERATOR
                                                │
                                                ▼
                     ┌────────────────────────────────────────────────────────┐
                     │    Vanilla JS / HTML5 / CSS3 Glassmorphism Dashboard    │
                     │  • Live M5 Price Chart (Chart.js)                      │
                     │  • Real-Time Execution Lifecycle Pipeline              │
                     │  • Quantitative Performance Analytics Matrix           │
                     │  • Remote Bot Management Action Console                │
                     └───────────────────┬────────────────┬───────────────────┘
                                         │                │
                              WebSockets │ (/ws/*)        │ REST APIs (/api/*)
                                         ▼                ▼
                     ┌────────────────────────────────────────────────────────┐
                     │              FastAPI Backend Application               │
                     │  ┌──────────────────────────┐ ┌──────────────────────┐ │
                     │  │      WebSocket Hub       │ │  Telemetry Router    │ │
                     │  │  • /ws/market (Rates/SMC)│ │  • /api/status       │ │
                     │  │  • /ws/account (Balances)│ │  • /api/positions    │ │
                     │  │  • /ws/executions(Events)│ │  • /api/signals      │ │
                     │  │  • /ws/signals (Triggers)│ │  • /api/trades       │ │
                     │  └─────────────┬────────────┘ └──────────┬───────────┘ │
                     │                │                         │             │
                     │  ┌─────────────┴────────────┐ ┌──────────┴───────────┐ │
                     │  │ Bot Management Router    │ │ Performance Analytics│ │
                     │  │  • /api/bot/start, stop  │ │  • Win Rate, PF, Exp │ │
                     │  │  • /api/bot/pause, resume│ │  • Max Drawdown (DD) │ │
                     │  └─────────────┬────────────┘ └──────────────────────┘ │
                     └────────────────┼─────────────────────────┼─────────────┘
                                      │                         │
                                      │ Atomic File Signals     ▼
                                      │ & Process Lifecycle   ┌───────────────┐
                                      ▼                       │  PostgreSQL / │
                     ┌─────────────────────────────────┐      │    SQLite     │
                     │  Inter-Process Command Layer    │      │  (SQLAlchemy  │
                     │  • logs/bot.lock (Mutex Lock)   │◀────▶│   + Alembic)  │
                     │  • logs/stop.signal (Shutdown)  │      └───────────────┘
                     │  • logs/pause.signal (Pause)    │              ▲
                     │  • logs/bot_status.json (State) │              │
                     └────────────────┬────────────────┘              │
                                      │                               │
                                      ▼                               │
┌─────────────────────────────────────────────────────────────────────┼───────────────────────┐
│                      Decoupled Trading Worker Process (Watchdog)    │                       │
│                                                                     │ Database Audit Trail  │
│   ┌─────────────────────┐   ┌───────────────────────────┐   ┌───────┴───────────────┐       │
│   │    BotSupervisor    │──▶│      LiveTradingLoop      │──▶│  MTF StrategyEngines  │       │
│   │  • Auto MT5 Launch  │   │  • 1s Closed-Bar Polling  │   │  • H4 → H1 → M15 → M5 │       │
│   │  • Crash Recovery   │   │  • M5-Only Signal/Orders  │   │  • BOS/CHOCH/QML/TJL  │       │
│   │  • Single Instance  │   │  • RiskManager Safeguards │   │  • 4-State ISS & Taps │       │
│   └─────────────────────┘   └─────────────┬─────────────┘   └───────────────────────┘       │
│                                           │                                                 │
│                                           ▼                                                 │
│                             ┌───────────────────────────┐                                   │
│                             │     MetaTrader 5 API      │                                   │
│                             │   Sole IPC Owner (-10004  │                                   │
│                             │     contention-free)      │                                   │
│                             └─────────────┬─────────────┘                                   │
└───────────────────────────────────────────┼─────────────────────────────────────────────────┘
                                            │
                                            ▼
                              ┌───────────────────────────┐
                              │  MetaTrader 5 Windows VPS │
                              │    Broker Trading Server  │
                              └───────────────────────────┘
```

---

## 2. Active Strategy & Current Status

### Current Runtime Configuration (`mt5_trading_bot/.env` & `config.py`)
| Parameter | Active Setting | Notes |
|---|---|---|
| **Symbol / Timeframes** | `XAUUSD` · Levels: `H4,H1,M15,M5` · Execution: `M5` | `MAX_BARS = 1000` per timeframe |
| **Execution Mode** | `DEMO` (`ENABLE_TRADING=true`, `PAPER_MODE=false`, `DRY_RUN=false`) | Account `8642637` (`EasyTradingOnlineLtd-Demo`) |
| **Core Zone & Tap Rules** | `ZONE_BODY_PCT=1.0`, `TAP_SOURCE=TapByWick` | Candle wick overlap (`high >= bot and low <= top`) |
| **Level & ISS Behavior** | `ENABLE_ISS=true`, `STOP_ON_TAP=true`, `STOP_ISS_34_BY_WICK_TAP=true` | Up to `140` active levels per timeframe engine |
| **Optional Filters (Off)** | `SHOW_FVG=false`, `SHOW_OB=false`, `USE_EMA_FILTER=false`, `SHOW_KZ=false`, `SHOW_LEVEL_ANALYZER=false` | All `.env` toggles remain honored |
| **Risk & Stops** | `RISK_PERCENT=1.0`, `MAX_POSITIONS=1`, `MAX_SPREAD=30`, `MAX_DAILY_LOSS_PERCENT=5.0`, `MAX_CONSECUTIVE_LOSSES=3`, `CONFLICT_POLICY=REJECT_CONTRADICTORY` | Tap SL: 10 pips beyond zone/bar extreme; ISS4 SL: `50.0` pips; Fixed TP: `150.0` pips |

### Multi-Timeframe Execution Flow
1. **Four Independent Engines (`H4`, `H1`, `M15`, `M5`)**: Each timeframe maintains isolated `trend`, `phase`, `runHigh`, `runLow`, `lastCH`, `lastCL`, `tjl1`, `tjl2`, ISS state machines, and `levels` (each tagged with `bornTime` = creating candle UTC close timestamp).
2. **Historical Warmup (`perform_warmup`)**: Fetches `MAX_BARS` closed candles (`df.iloc[:-1]`) per timeframe, builds historical structure, and persists historical signals in `logs/processed_signals.json` without placing orders.
3. **Live Polling & M5-Only Execution (`tick`)**: Polls MT5 every `1.0s`, updates each HTF engine only when a new closed bar closes on that timeframe, and evaluates trade triggers **strictly once per newly closed `M5` candle**:
   - **Priority 1 (`ISS4`)**: Checks `H4 -> H1 -> M15 -> M5` for fresh `BULL_ISS4_CONFIRMED` / `BEAR_ISS4_CONFIRMED` events and enters at `M5` close.
   - **Priority 2 (Level Tap)**: Iterates `H4 -> H1 -> M15 -> M5` active levels with `m5_close_time > lv.bornTime`, checks `TapByWick`, aligns against that level's own timeframe trend (`BUY` if `lv.dir == 1 and tf_trend >= 0`; `SELL` if `lv.dir == -1 and tf_trend <= 0`), and deactivates tapped levels (`lv.active = False`) when `STOP_ON_TAP=true`.
   - **Collision-Free Signal IDs**: MTF signal IDs are prefixed by source timeframe (`{tf}_{strategy_component}_{m5_time}_{symbol}_{direction}`), and triggering timeframe is recorded in `logs/signals.csv`, `logs/trades.csv`, PostgreSQL/SQLite records, and MT5 order comments (`Bot_{tf}_{component}`).
4. **MTF State Snapshots**: `logs/market_state.json` and `logs/bot_status.json` export per-timeframe `trend`, `phase`, and active `levels` (with `tf`, `txt`, `top`, `bot`, `dir`, `bornTime`) under `"timeframes": {"H4", "H1", "M15", "M5"}` alongside top-level dashboard compatibility fields.

---

## 3. Key Engineering Innovations & Solutions

### A. Zero MT5 IPC Contention Architecture
* **The Problem**: MetaTrader 5's C-API is fundamentally single-threaded per process. If a web server and trading engine share or independently initialize `mt5.initialize()`, the MT5 terminal terminates the IPC pipe with error `-10004` (Terminal not responsive).
* **The Solution**: The Trading Worker runs as an independent OS process supervised by a watchdog. The FastAPI web server **never touches the MT5 IPC connection**. Telemetry and command synchronization occur exclusively through atomic state files, database repositories, and IPC signals (`stop.signal`, `pause.signal`).

### B. High-Frequency Real-Time Telemetry with REST Fallback
* Subscribes browser clients to 4 dedicated WebSocket topics:
  - `/ws/market`: Live ticks, M5 candles, EMA 132, and active SMC levels.
  - `/ws/account`: Live balance, equity, margin, free margin, and floating P&L.
  - `/ws/executions`: Real-time order routing, fill retcodes, and position closures.
  - `/ws/signals`: Pine Script strategy signal triggers.
* Immediate initial state snapshots sent on handshake to prevent blank-screen delay.
* Transparent **2.5s REST polling fallback** automatically takes over if the WebSocket connection is interrupted.

### C. Persistent Relational Storage & Schema Migrations
* Managed via **SQLAlchemy 2.0** and **Alembic** migrations.
* PostgreSQL in production (TimescaleDB compatible) with SQLite local dev fallback.
* 7 relational models: `Account`, `Signal`, `Trade`, `ExecutionEvent`, `StrategyConfig`, `RiskConfig`, `BotStatus`.
* Deduplication enforcement:
  - Unique `signal_uuid` (generated from bar index, timestamp, and direction) prevents duplicate signals.
  - Unique `mt5_ticket` prevents double-counting order executions.
* Bidirectional CSV import backfill and one-click audit exports (`/api/export/signals`, `/api/export/trades`).

### D. Quantitative Performance Analytics
Mathematical computations calculated over closed trades without mocking or fabrication:
$$\text{Win Rate} = \left(\frac{\text{Winning Trades}}{\text{Closed Trades}}\right) \times 100$$
$$\text{Profit Factor} = \frac{\sum \text{Gross Profits}}{\sum |\text{Gross Losses}|}$$
$$\text{Mathematical Expectancy} = (P_{\text{win}} \times \overline{\text{Win}}) - (P_{\text{loss}} \times \overline{\text{Loss}})$$
$$\text{Max Drawdown} = \max_{t \in [0, T]} \left(\max_{s \le t} \text{Equity}_s - \text{Equity}_t\right)$$

### E. Remote Bot Management & Safety Gates
* Full lifecycle control from web dashboard: **Start**, **Stop**, **Pause**, **Resume**.
* **Single-Instance Process Lock**: Enforced via Windows Kernel Named Mutex (`Local\TopGStrategy_MT5_Bot_Mutex`) and PID validation (`is_pid_alive()`).
* **Live Safety Gate**: Starting in `LIVE` real-money mode requires explicit confirmation (`confirm_live=True`). Unconfirmed requests fail closed.
* **Pause State**: Pausing keeps the MT5 connection alive to safely trail stops and manage existing open trades, while suspending new entry signals.

---

## 4. Project Directory Structure

```
topgstrategy/
├── alembic/                         # Database schema migration environment
│   ├── versions/                    # Versioned migration scripts
│   └── env.py                       # Dynamic DATABASE_URL migration runner
├── alembic.ini                      # Alembic configuration
├── start_production.bat             # Production VPS startup sequence
├── setup_vps_service.ps1            # Windows service & autostart installer
├── requirements.txt                 # Platform dependencies
├── .env.example                     # Production environment variable template
│
└── mt5_trading_bot/                 # Core Algorithmic Trading Package
    ├── main.py                      # CLI entry point (watchdog, live, paper, web)
    ├── config.py                    # Hardened Pydantic configuration loader
    ├── watchdog.py                  # Single-instance supervisor & crash recovery
    │
    ├── backend/                     # FastAPI Backend Subsystem
    │   ├── app.py                   # FastAPI factory, CORS, static mounts
    │   ├── process_manager.py       # Decoupled worker process manager & PID tracker
    │   ├── state_sync.py            # Contention-free state synchronization service
    │   ├── analytics.py             # Quantitative performance analytics engine
    │   ├── security.py              # API Key & Bearer Token authentication
    │   ├── websocket/
    │   │   └── hub.py               # WebSocket connection manager & broadcaster
    │   └── routers/
    │       ├── telemetry.py         # REST telemetry, signals, rates, SMC levels
    │       ├── ws.py                # WebSocket endpoints (/ws/market, account, ...)
    │       └── bot_control.py       # Bot lifecycle APIs (/api/bot/start, stop, ...)
    │
    ├── database/                    # Relational Storage & Repositories
    │   ├── session.py               # SQLAlchemy engine & session factory
    │   ├── models.py                # 7 relational database models
    │   ├── repository.py            # Data access objects with deduplication
    │   └── csv_exporter.py          # CSV import backfill and audit export
    │
    ├── engine/                    # Runtime Loop & Orchestration
    │   ├── trading_loop.py          # MTF LiveTradingLoop, warmup, M5 execution & state sync
    │   └── strategy_engine.py       # Historical bar-by-bar backtest engine
    │
    ├── signals/                   # Signal Models & MTF Trigger Evaluation
    │   ├── signal.py                # Timeframe-prefixed Signal dataclass & signal_id
    │   └── signal_generator.py      # Priority-ordered MTF ISS4 & TapByWick signal generator
    │
    ├── strategy/                    # Pine Script v6 State Machine Engine
    │   ├── strategy.py              # StrategyEngine coordinating per-timeframe state
    │   ├── state.py                 # Pure state objects (Snap, Level + bornTime, FVG, OB)
    │   ├── candles.py               # candle_zone() & is_tapped() (TapByWick / TapByClose)
    │   ├── levels.py                # Level lifecycle, bornTime & STOP_ON_TAP deactivation
    │   ├── structure.py             # Swing & candle snapshot helpers
    │   ├── ema.py                   # EMA 132 calculation with optional smoothing
    │   ├── bos_choch.py             # BOS, CHOCH & Dual-CHOCH detection
    │   ├── fvg.py                   # Fair Value Gap detection & tap deletion
    │   ├── order_blocks.py          # Supply/Demand Order Blocks
    │   ├── iss.py                   # 4-State Initial Structure Shift logic
    │   ├── kill_zones.py            # Session Kill Zone definitions
    │   ├── analyzer.py              # Optional Level Analyzer statistics
    │   ├── qml.py                   # QML level promotion
    │   └── tjl.py                   # TJL 1 & 2 market structure logic
    │
    ├── mt5/                         # MetaTrader 5 API Wrapper Layer
    │   ├── connection.py            # MT5 connection & exponential backoff
    │   ├── market_data.py           # M5 candle copy & tick retriever
    │   ├── execution.py             # Order routing & retcode normalization
    │   ├── account.py               # Live balance & equity inspection
    │   └── symbols.py               # Broker symbol suffix resolver
    │
    ├── risk/                        # Risk Management Controls
    │   ├── position_sizing.py       # Dynamic equity-based lot sizing
    │   ├── stop_loss.py             # Swing-based stop loss calculation
    │   └── risk_manager.py          # Drawdown limits, max spread, position limits
    │
    ├── web/                         # Frontend Web Dashboard (Vanilla JS)
    │   ├── index.html               # Obsidian dark glassmorphism dashboard
    │   ├── styles.css               # Modern responsive glassmorphism styles
    │   ├── app.js                   # WebSocket client, Chart.js, lifecycle manager
    │   └── server.py                # Uvicorn server launcher
    │
    └── tests/                       # Automated Pytest Suite (87 Tests Across 20 Files)
        ├── test_mtf_strategy.py     # MTF warmup, HTF level taps, bornTime & deduplication
        ├── test_live_execution.py   # Polling, warmup boundary, risk & MT5 execution mocks
        ├── test_execution_safety.py # Account/server guard, spread/tick & conflict checks
        ├── test_signals.py          # Signal generation & TapByWick level deactivation
        ├── test_strategy.py         # Zones, taps, EMA & level directions
        ├── test_autostart_watchdog.py
        ├── test_fastapi_backend.py
        ├── test_database.py
        ├── test_websocket.py
        └── test_bot_control.py      # (+ unit suites for bos_choch, ema, fvg, iss, ob, qml, risk, tjl, etc.)
```

---

## 5. REST API Endpoint Reference

Interactive Swagger documentation available at `http://localhost:8000/docs`.

| Method | Endpoint | Description | Auth Required |
|---|---|---|---|
| `GET` | `/api/status` | Live account balance, equity, margin, mode, bot status | No |
| `GET` | `/api/account` | Target architecture alias for `/api/status` | No |
| `GET` | `/api/positions` | Active open positions (tickets, open prices, floating P&L) | No |
| `GET` | `/api/signals` | Recent strategy signals with direction, SL, TP, reason | No |
| `GET` | `/api/trades` | Executed trade history with fill prices and realized P&L | No |
| `GET` | `/api/rates` | Recent OHLCV candles formatted for Chart.js | No |
| `GET` | `/api/levels` | Active MTF levels (`timeframes` H4/H1/M15/M5 + aggregated list), EMA, and trend | No |
| `GET` | `/api/analytics` | Win rate, profit factor, expectancy, max drawdown | No |
| `GET` | `/api/health` | Backend and database connectivity diagnostics | No |
| `GET` | `/api/risk/config` | Pre-trade risk controls (risk %, max spread, max DD) | No |
| `PUT` | `/api/risk/config` | Update risk controls (persisted to database) | **Yes** |
| `GET` | `/api/export/signals` | Download historical signals CSV export | No |
| `GET` | `/api/export/trades` | Download historical executed trades CSV export | No |
| `GET` | `/api/bot/status` | Worker status, PID, uptime, active positions | No |
| `POST`| `/api/bot/start` | Start trading worker (DEMO, PAPER, or LIVE) | **Yes** |
| `POST`| `/api/bot/stop` | Gracefully shut down active trading worker | **Yes** |
| `POST`| `/api/bot/pause` | Pause signal evaluation (keeps position tracking active)| **Yes** |
| `POST`| `/api/bot/resume` | Resume active trading operations | **Yes** |
| `GET` | `/api/bot/health` | Process vitality and heartbeat freshness | No |

---

## 6. Quickstart & Installation

### Prerequisites
* Windows 10/11 or Windows Server VPS
* Python 3.11, 3.12, or 3.14
* MetaTrader 5 Terminal installed

### Step 1: Clone and Set Up Environment
```powershell
git clone https://github.com/your-username/jadutona-algo.git
cd jadutona-algo

# Create and activate virtual environment
python -m venv venv
.\venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables
Copy `.env.example` to `.env`:
```powershell
copy .env.example .env
```
Key configuration parameters in `.env`:
```env
# Market Data & MTF Strategy Configuration
SYMBOL=XAUUSD
TIMEFRAME=M5
EXECUTION_TIMEFRAME=M5
LEVEL_TIMEFRAMES=H4,H1,M15,M5
MAX_BARS=1000

# Execution Mode & Account Configuration
EXECUTION_MODE=DEMO
ENABLE_TRADING=true
PAPER_MODE=false
DRY_RUN=false
MT5_LOGIN=your_account_id
MT5_PASSWORD=your_password
MT5_SERVER=your_broker_server
EXPECTED_MT5_ACCOUNT=your_account_id
EXPECTED_MT5_SERVER=your_broker_server
MT5_PATH=C:/Program Files/MetaTrader 5/terminal64.exe

# Database Connection (PostgreSQL or SQLite fallback)
DATABASE_URL=sqlite:///./jadutona_algo.db

# API Security
API_AUTH_ENABLED=false
API_SECRET_KEY=change-me-to-a-secure-token
```

### Step 3: Run Database Migrations
```powershell
alembic upgrade head
```

### Step 4: Run the Full Test Suite
```powershell
python -m pytest mt5_trading_bot/tests -v
```
*(All 87 unit and integration tests run in ~6 seconds).*

### Step 5: Launch the Platform
Double-click `start_production.bat` or run:
```powershell
python -m mt5_trading_bot.web.server --port 8000
```
- Open `http://localhost:8000` to access the live dashboard.
- Click **▶ Start** in the top navigation bar to launch the trading worker.

---

## 7. Windows VPS Production Deployment

To run 24/7 on a Windows VPS (e.g. AWS EC2, Kamatera, Contabo):

1. **Install MetaTrader 5** on the VPS and log into your broker account.
2. In MT5, ensure **Algo Trading** is enabled in the top toolbar.
3. Configure automatic startup by running:
   ```powershell
   powershell.exe -ExecutionPolicy Bypass -File setup_vps_service.ps1
   ```
   *This automatically creates a Windows Firewall rule for port 8000 and registers a Windows Task Scheduler task that restarts the platform if the server reboots.*
4. Access the dashboard remotely via `http://<your-vps-ip>:8000`.

---

## 8. Software Engineering (SDE) Portfolio Highlights

For inclusion on software development engineering resumes:

* **High-Concurrency Trading Microservices**: Designed a decoupled algorithmic trading architecture separating high-frequency MT5 IPC execution from an asynchronous FastAPI telemetry layer, eliminating terminal contention crashes.
* **Real-Time Data Streaming & WebSockets**: Implemented a topic-based WebSocket hub with channel isolation, heartbeat ping frames, exponential reconnect backoff, and transparent REST polling fallback for zero telemetry interruptions.
* **Relational Schema Migrations & Deduplication**: Engineered relational persistence using SQLAlchemy and Alembic, with idempotent constraint enforcement (`signal_uuid`, `mt5_ticket`) preventing duplicate executions during network drops.
* **Quantitative Risk Analytics**: Built a quantitative analytics engine calculating mathematical expectancy, profit factor, and continuous peak-to-trough maximum drawdown over trade equity curves.
* **Process Management & Fault Tolerance**: Developed a self-healing watchdog supervisor with Windows Kernel Named Mutex locks, process vitality polling (`is_pid_alive`), and automated crash recovery with bounded exponential backoff.
* **Rigorous Automated Testing**: Authored an 87-test automated Pytest suite covering Multi-Timeframe Pine Script state machine translations, `bornTime` cross-timeframe guards, MT5 execution safety gates, REST routers, and WebSocket broadcasting with 100% pass rates.

---

## 9. License & Disclaimer

This project is licensed under the MIT License.

**Disclaimer**: This software is built for educational, analytical, and research purposes. Algorithmic trading involves substantial financial risk. Always test thoroughly in dry-run and demo modes before committing real capital.
