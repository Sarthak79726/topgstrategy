// ==============================================================================
// JaduTona Algo - Real-Time Dashboard Controller
// Hybrid Architecture: Dual WebSockets + Dynamic REST Polling Fallback
// ==============================================================================

document.addEventListener("DOMContentLoaded", () => {
  // ----------------------------------------------------------------------------
  // 1. Chart.js Initialization
  // ----------------------------------------------------------------------------
  const ctx = document.getElementById("liveChart").getContext("2d");
  const liveChart = new Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "XAUUSD M5 Live Price",
          data: [],
          borderColor: "#00f2fe",
          backgroundColor: "rgba(0, 242, 254, 0.08)",
          fill: true,
          tension: 0.15,
          borderWidth: 2,
          pointRadius: 3,
          pointBackgroundColor: "#00f2fe"
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: {
        legend: {
          labels: { color: "#94a3b8", font: { family: "Inter", size: 12 } }
        }
      },
      scales: {
        x: {
          grid: { color: "rgba(255, 255, 255, 0.05)" },
          ticks: { color: "#94a3b8", maxTicksLimit: 12 }
        },
        y: {
          grid: { color: "rgba(255, 255, 255, 0.05)" },
          ticks: { color: "#94a3b8" }
        }
      }
    }
  });

  // Cached state for reconciliation & lifecycle tracking
  let cachedStatus = null;
  let cachedPositions = [];
  let cachedSignals = [];
  let cachedTrades = [];
  let cachedAnalytics = null;
  let lastExecutionEvent = null;

  // ----------------------------------------------------------------------------
  // 2. Formatting & Helper Utilities
  // ----------------------------------------------------------------------------
  function formatMoney(amount, showSign = false) {
    if (amount === undefined || amount === null || isNaN(amount)) return "$0.00";
    const num = parseFloat(amount);
    const sign = num > 0 && showSign ? "+$" : (num < 0 ? "-$" : "$");
    return `${sign}${Math.abs(num).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function formatTime(isoStr) {
    if (!isoStr) return "-";
    return isoStr.replace("T", " ").substring(0, 19);
  }

  // ----------------------------------------------------------------------------
  // 3. UI Updater Handlers
  // ----------------------------------------------------------------------------

  // Account & Bot Status
  function updateStatus(data) {
    if (!data) return;
    cachedStatus = data;

    // Mode Toggle Button & Badge
    const btn = document.getElementById("toggle-mode-btn");
    if (btn) {
      if (data.is_live) {
        btn.style.backgroundColor = "rgba(16, 185, 129, 0.2)";
        btn.style.borderColor = "#10b981";
        btn.style.color = "#10b981";
        btn.innerHTML = `<span class="mode-icon">🚀</span> Mode: REAL LIVE TRADING`;
      } else {
        btn.style.backgroundColor = "rgba(245, 158, 11, 0.15)";
        btn.style.borderColor = "#f59e0b";
        btn.style.color = "#f59e0b";
        btn.innerHTML = `<span class="mode-icon">🛡️</span> Mode: DRY-RUN / PAPER`;
      }
    }

    // Header Account Text
    const statusAcc = document.getElementById("status-account");
    if (statusAcc) {
      if (data.account) {
        statusAcc.innerText = `MT5 IPC CONNECTED (${data.account} - ${data.company || "Broker"})`;
      } else {
        statusAcc.innerText = `MT5 IPC (${data.connection_state || "READY"})`;
      }
    }

    // Balance, Equity & Free Margin
    const balEl = document.getElementById("stat-balance");
    const eqEl = document.getElementById("stat-equity");
    const freeMargEl = document.getElementById("stat-free-margin");

    if (balEl && data.balance !== undefined) {
      balEl.innerText = formatMoney(data.balance);
    }
    if (eqEl && data.equity !== undefined) {
      eqEl.innerText = formatMoney(data.equity);
    }
    if (freeMargEl && data.free_margin !== undefined) {
      freeMargEl.innerText = `Free Margin: ${formatMoney(data.free_margin)}`;
    }

    // Floating P&L
    const pnlEl = document.getElementById("stat-pnl");
    const openPosEl = document.getElementById("stat-open-positions");
    if (pnlEl && data.floating_pnl !== undefined) {
      const pnlVal = parseFloat(data.floating_pnl);
      pnlEl.innerText = formatMoney(pnlVal, true);
      pnlEl.style.color = pnlVal > 0 ? "#10b981" : (pnlVal < 0 ? "#ef4444" : "#f8fafc");
    }
    if (openPosEl) {
      const openCount = data.open_positions !== undefined ? data.open_positions : cachedPositions.length;
      openPosEl.innerText = `${openCount} Active Open Position${openCount === 1 ? "" : "s"}`;
    }

    // Signals & Trades activity counter
    const actEl = document.getElementById("stat-activity");
    if (actEl) {
      const sigs = data.total_signals !== undefined ? data.total_signals : cachedSignals.length;
      const trades = data.total_trades !== undefined ? data.total_trades : cachedTrades.length;
      actEl.innerText = `${sigs} Signals / ${trades} Trades`;
    }

    // Symbol & Timeframe header
    const headerSym = document.getElementById("header-symbol");
    if (headerSym && data.symbol && data.timeframe) {
      headerSym.innerText = `${data.symbol} | ${data.timeframe}`;
    }

    // Sidebar System Health Matrix
    const healthMt5 = document.getElementById("health-mt5");
    const healthWorker = document.getElementById("health-worker");
    const liveBadge = document.getElementById("live-mt5-badge");

    if (healthMt5) {
      const isConn = data.connection_state === "CONNECTED" || data.account > 0;
      healthMt5.innerText = isConn ? "CONNECTED" : "OFFLINE";
      healthMt5.style.color = isConn ? "#10b981" : "#ef4444";
    }
    if (healthWorker) {
      healthWorker.innerText = data.bot_status || "RUNNING";
      healthWorker.style.color = data.bot_status === "PAUSED" ? "#f59e0b" : "#00f2fe";
    }
    if (liveBadge) {
      liveBadge.innerText = (data.account ? `MT5 #${data.account}` : "MT5 IPC CONNECTED");
    }

    updateBotControlButtons(data.bot_status || (data.account > 0 ? "RUNNING" : "OFFLINE"));
    updateExecutionLifecycle();
  }

  // Open Positions
  function updatePositions(positions) {
    if (!Array.isArray(positions)) return;
    cachedPositions = positions;

    const listContainer = document.getElementById("open-positions-list");
    if (!listContainer) return;

    if (positions.length === 0) {
      listContainer.innerHTML = `
        <div class="telemetry-item" style="justify-content: center; color: #94a3b8; padding: 18px 0;">
          <span>No open positions on MT5 right now.</span>
        </div>
      `;
      updateExecutionLifecycle();
      return;
    }

    let html = "";
    positions.forEach(p => {
      const isBuy = p.type === "BUY";
      const color = isBuy ? "#10b981" : "#ef4444";
      const pnl = parseFloat(p.profit || 0);
      const pnlStr = formatMoney(pnl, true);
      const pnlColor = pnl >= 0 ? "#10b981" : "#ef4444";
      const priceOpen = p.price_open !== undefined ? parseFloat(p.price_open).toFixed(2) : "-";
      const priceCurr = p.price_current !== undefined ? parseFloat(p.price_current).toFixed(2) : "-";

      html += `
        <div class="telemetry-item" style="border-left: 3px solid ${color}; padding-left: 12px; margin-bottom: 6px;">
          <div style="display:flex; flex-direction:column; gap: 2px;">
            <strong style="color: ${color}; font-size: 0.9rem;">${p.type} ${p.volume} Lots (${p.symbol})</strong>
            <span style="font-size: 0.78rem; color: #94a3b8;">Ticket #${p.ticket} | Open: ${priceOpen} | Current: ${priceCurr}</span>
          </div>
          <div style="font-weight: 700; font-size: 1rem; color: ${pnlColor}; font-family: 'JetBrains Mono', monospace;">
            ${pnlStr}
          </div>
        </div>
      `;
    });
    listContainer.innerHTML = html;

    updateExecutionLifecycle();
  }

  // Computed Strategy Levels & Market Trend
  function updateLevels(data) {
    if (!data) return;

    // Trend Indicator Card
    const trendEl = document.getElementById("stat-trend");
    if (trendEl && data.trend) {
      trendEl.innerText = data.trend;
      trendEl.style.color = data.trend === "BULLISH" ? "#10b981" : (data.trend === "BEARISH" ? "#ef4444" : "#38bdf8");
    }

    // Levels List Container
    const levelsContainer = document.getElementById("live-levels-container");
    if (!levelsContainer) return;

    const levels = data.active_levels || [];
    if (levels.length === 0 && !data.ema132) {
      levelsContainer.innerHTML = `
        <div class="telemetry-item" style="justify-content: center; color: #94a3b8; padding: 18px 0;">
          <span>No active level bounds detected on current bar structure.</span>
        </div>
      `;
      return;
    }

    let html = "";
    levels.forEach(lv => {
      const isBull = lv.dir === 1;
      const col = isBull ? "#10b981" : "#ef4444";
      const badgeBg = isBull ? "rgba(16, 185, 129, 0.15)" : "rgba(239, 68, 68, 0.15)";
      const bot = lv.bot !== undefined ? parseFloat(lv.bot).toFixed(2) : "0.00";
      const top = lv.top !== undefined ? parseFloat(lv.top).toFixed(2) : "0.00";

      html += `
        <div class="telemetry-item" style="border-left: 3px solid ${col}; padding-left: 10px; margin-bottom: 6px;">
          <span class="t-label" style="font-weight: 600; color: #f8fafc;">${lv.txt}</span>
          <span class="t-value" style="color: ${col}; background: ${badgeBg}; padding: 2px 8px; border-radius: 4px; font-family: 'JetBrains Mono', monospace; font-size: 0.85rem;">
            ${bot} - ${top}
          </span>
        </div>
      `;
    });

    // EMA 132 Indicator Row
    if (data.ema132) {
      html += `
        <div class="telemetry-item" style="border-left: 3px solid #f59e0b; padding-left: 10px; margin-top: 8px;">
          <span class="t-label" style="color: #94a3b8;">EMA 132 Filter Level</span>
          <span class="t-value" style="color: #f59e0b; font-family: 'JetBrains Mono', monospace; font-weight: 600;">
            ${parseFloat(data.ema132).toFixed(2)} (${data.ema_status || "FILTER"})
          </span>
        </div>
      `;
    }

    levelsContainer.innerHTML = html;
  }

  // Price Rates & Chart.js
  function updateRates(rates) {
    if (!Array.isArray(rates) || rates.length === 0) return;

    const labels = rates.map(r => r.time ? r.time.substring(11, 16) : "");
    const prices = rates.map(r => parseFloat(r.close));

    liveChart.data.labels = labels;
    liveChart.data.datasets[0].data = prices;
    liveChart.update("none");

    const lastPrice = prices[prices.length - 1];
    const livePriceEl = document.getElementById("live-price");
    if (livePriceEl && !isNaN(lastPrice)) {
      livePriceEl.innerText = `$${lastPrice.toFixed(2)}`;
    }
  }

  // Strategy Signals & Trade Log Table
  function updateTradeLogs(signals) {
    if (!Array.isArray(signals)) return;
    cachedSignals = signals;

    const tbody = document.getElementById("trade-log-body");
    if (!tbody) return;

    if (signals.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="9" style="text-align: center; color: #94a3b8; padding: 25px;">
            No strategy signals recorded yet. Trading engine actively analyzing closed bars...
          </td>
        </tr>
      `;
      return;
    }

    let html = "";
    // Display recent first
    const items = [...signals].reverse().slice(0, 50);
    items.forEach(sig => {
      const isBuy = sig.direction === "BUY";
      const badgeClass = isBuy ? "buy" : "sell";
      const entry = sig.entry !== undefined ? parseFloat(sig.entry).toFixed(2) : "-";
      const sl = sig.stop_loss !== undefined ? parseFloat(sig.stop_loss).toFixed(2) : "-";
      const tp = sig.take_profit !== undefined ? parseFloat(sig.take_profit).toFixed(2) : "-";
      const timeStr = formatTime(sig.timestamp);
      const comp = sig.strategy_component || sig.reason || "SMC Retest";

      html += `
        <tr>
          <td style="font-family: 'JetBrains Mono', monospace; font-size: 11px;">${timeStr}</td>
          <td><strong>${sig.symbol || "XAUUSD"}</strong></td>
          <td><span class="badge ${badgeClass}">${sig.direction}</span></td>
          <td style="font-family: 'JetBrains Mono', monospace;">${entry}</td>
          <td style="font-family: 'JetBrains Mono', monospace; color: #ef4444;">${sl}</td>
          <td style="font-family: 'JetBrains Mono', monospace; color: #10b981;">${tp}</td>
          <td>Auto Risk (${sig.risk_percentage || "1.0"}%)</td>
          <td>${comp}</td>
          <td><span class="badge" style="background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid #10b981;">LOGGED</span></td>
        </tr>
      `;
    });
    tbody.innerHTML = html;

    updateExecutionLifecycle();
  }

  // Strategy Performance Analytics
  function updateAnalytics(data) {
    if (!data) return;
    cachedAnalytics = data;

    const winRateEl = document.getElementById("stat-win-rate");
    const winsLossesEl = document.getElementById("stat-wins-losses");
    const pfEl = document.getElementById("stat-profit-factor");
    const netPnlEl = document.getElementById("stat-net-pnl");
    const expEl = document.getElementById("stat-expectancy");
    const rrEl = document.getElementById("stat-rr-ratio");
    const maxDdEl = document.getElementById("stat-max-dd");
    const ddPctEl = document.getElementById("stat-dd-pct");

    if (winRateEl) winRateEl.innerText = `${data.win_rate !== undefined ? data.win_rate : 0.0}%`;
    if (winsLossesEl) winsLossesEl.innerText = `${data.winning_trades || 0} W / ${data.losing_trades || 0} L`;
    if (pfEl) pfEl.innerText = `${data.profit_factor !== undefined ? data.profit_factor : 0.0}`;
    if (netPnlEl) {
      const net = data.total_profit || 0.0;
      netPnlEl.innerText = `Net: ${formatMoney(net, true)}`;
      netPnlEl.style.color = net >= 0 ? "#10b981" : "#ef4444";
    }
    if (expEl) {
      const exp = data.expectancy || 0.0;
      expEl.innerText = formatMoney(exp, true);
      expEl.style.color = exp >= 0 ? "#10b981" : "#ef4444";
    }
    if (rrEl) rrEl.innerText = `R:R ${data.risk_reward_ratio || 0.0}`;
    if (maxDdEl) maxDdEl.innerText = formatMoney(data.max_drawdown || 0.0);
    if (ddPctEl) ddPctEl.innerText = `${data.max_drawdown_pct || 0.0}% DD`;
  }

  // Real-Time Execution Lifecycle Pipeline Visualizer
  function updateExecutionLifecycle(event = null) {
    if (event) {
      lastExecutionEvent = event;
    }

    const stepSignal = document.getElementById("step-signal");
    const stepRisk = document.getElementById("step-risk");
    const stepOrder = document.getElementById("step-order");
    const stepFill = document.getElementById("step-fill");
    const stepClosed = document.getElementById("step-closed");
    const lastEventEl = document.getElementById("last-event-time");
    const pill = document.getElementById("lifecycle-pill");

    if (!stepSignal || !stepRisk || !stepOrder || !stepFill || !stepClosed) return;

    // Reset all step classes
    const allSteps = [stepSignal, stepRisk, stepOrder, stepFill, stepClosed];
    allSteps.forEach(s => s.className = "lifecycle-step");

    const metaSignal = document.getElementById("meta-signal");
    const metaRisk = document.getElementById("meta-risk");
    const metaOrder = document.getElementById("meta-order");
    const metaFill = document.getElementById("meta-fill");
    const metaClosed = document.getElementById("meta-closed");

    // Case 1: Specific Execution Event received
    if (lastExecutionEvent) {
      const evType = (lastExecutionEvent.event_type || "").toUpperCase();
      const timeStr = lastExecutionEvent.created_at ? formatTime(lastExecutionEvent.created_at) : "Just now";
      if (lastEventEl) lastEventEl.innerText = `Last Event: ${evType} (${timeStr})`;

      if (evType.includes("SIGNAL")) {
        stepSignal.className = "lifecycle-step active";
        if (metaSignal) metaSignal.innerText = lastExecutionEvent.message || "Pine Script Engine";
      } else if (evType.includes("RISK_REJECTED")) {
        stepSignal.className = "lifecycle-step completed";
        stepRisk.className = "lifecycle-step rejected";
        if (metaRisk) metaRisk.innerText = "Spread/DD Exceeded";
      } else if (evType.includes("RISK")) {
        stepSignal.className = "lifecycle-step completed";
        stepRisk.className = "lifecycle-step active";
        if (metaRisk) metaRisk.innerText = "Approved Sizing";
      } else if (evType.includes("SUBMITTED")) {
        stepSignal.className = "lifecycle-step completed";
        stepRisk.className = "lifecycle-step completed";
        stepOrder.className = "lifecycle-step active";
        if (metaOrder) metaOrder.innerText = "Dispatched MT5 IPC";
      } else if (evType.includes("FILL") || evType.includes("ORDER_PLACED")) {
        stepSignal.className = "lifecycle-step completed";
        stepRisk.className = "lifecycle-step completed";
        stepOrder.className = "lifecycle-step completed";
        stepFill.className = "lifecycle-step active";
        if (metaFill) metaFill.innerText = `Retcode ${lastExecutionEvent.mt5_retcode || 10009}`;
      } else if (evType.includes("CLOSE")) {
        stepSignal.className = "lifecycle-step completed";
        stepRisk.className = "lifecycle-step completed";
        stepOrder.className = "lifecycle-step completed";
        stepFill.className = "lifecycle-step completed";
        stepClosed.className = "lifecycle-step active";
        if (metaClosed) metaClosed.innerText = "Profit Realized";
      }
      return;
    }

    // Case 2: Derive lifecycle state from active positions & signals
    if (cachedPositions.length > 0) {
      // Trade is actively live and running on MT5!
      const p = cachedPositions[0];
      stepSignal.className = "lifecycle-step completed";
      stepRisk.className = "lifecycle-step completed";
      stepOrder.className = "lifecycle-step completed";
      stepFill.className = "lifecycle-step completed";
      stepClosed.className = "lifecycle-step active";

      if (metaSignal) metaSignal.innerText = `${p.type} ${p.symbol}`;
      if (metaRisk) metaRisk.innerText = `${p.volume} Lots Approved`;
      if (metaOrder) metaOrder.innerText = `Ticket #${p.ticket}`;
      if (metaFill) metaFill.innerText = `Entry @ ${p.price_open}`;
      if (metaClosed) metaClosed.innerText = `P&L: ${formatMoney(p.profit, true)}`;

      if (lastEventEl) lastEventEl.innerText = `Live Trade Active: Ticket #${p.ticket}`;
      if (pill) pill.innerText = "ACTIVE TRADE";
    } else if (cachedSignals.length > 0) {
      // Most recent signal logged
      const s = cachedSignals[cachedSignals.length - 1];
      stepSignal.className = "lifecycle-step completed";
      stepRisk.className = "lifecycle-step completed";
      stepOrder.className = "lifecycle-step completed";
      stepFill.className = "lifecycle-step completed";
      stepClosed.className = "lifecycle-step completed";

      if (metaSignal) metaSignal.innerText = `${s.direction} ${s.symbol}`;
      if (metaRisk) metaRisk.innerText = `Risk ${s.risk_percentage || 1.0}%`;
      if (metaOrder) metaOrder.innerText = `Processed`;
      if (metaFill) metaFill.innerText = `Done`;
      if (metaClosed) metaClosed.innerText = `Standby`;

      if (lastEventEl) lastEventEl.innerText = `Latest Signal: ${s.direction} @ ${s.entry || "-"}`;
      if (pill) pill.innerText = "LISTENING";
    } else {
      // Fresh start / idle state
      stepSignal.className = "lifecycle-step active";
      if (lastEventEl) lastEventEl.innerText = "Awaiting market bar close...";
      if (pill) pill.innerText = "STREAMING";
    }
  }

  // ----------------------------------------------------------------------------
  // 4. WebSocket Client Engine (Channels: market, account, executions, signals)
  // ----------------------------------------------------------------------------
  const wsChannels = ["market", "account", "executions", "signals"];
  const sockets = {};
  const reconnectAttempts = {};
  let pingIntervalId = null;

  function updateWsBadge() {
    const badge = document.getElementById("ws-badge");
    const healthWs = document.getElementById("health-ws");
    if (!badge) return;

    const openCount = Object.values(sockets).filter(ws => ws && ws.readyState === WebSocket.OPEN).length;
    const connectingCount = Object.values(sockets).filter(ws => ws && ws.readyState === WebSocket.CONNECTING).length;

    if (openCount === wsChannels.length) {
      badge.className = "ws-badge";
      badge.innerHTML = `<span class="dot-sm"></span> WS CONNECTED`;
      if (healthWs) {
        healthWs.innerText = "CONNECTED";
        healthWs.style.color = "#10b981";
      }
    } else if (openCount > 0 || connectingCount > 0) {
      badge.className = "ws-badge reconnecting";
      badge.innerHTML = `<span class="dot-sm"></span> WS RECONNECTING...`;
      if (healthWs) {
        healthWs.innerText = "RECONNECTING";
        healthWs.style.color = "#f59e0b";
      }
    } else {
      badge.className = "ws-badge disconnected";
      badge.innerHTML = `<span class="dot-sm"></span> REST FALLBACK`;
      if (healthWs) {
        healthWs.innerText = "FALLBACK";
        healthWs.style.color = "#ef4444";
      }
    }
  }

  function connectChannel(channel) {
    try {
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const host = window.location.host;
      const wsUrl = `${protocol}//${host}/ws/${channel}`;

      const ws = new WebSocket(wsUrl);
      sockets[channel] = ws;

      ws.onopen = () => {
        reconnectAttempts[channel] = 0;
        updateWsBadge();
      };

      ws.onmessage = (event) => {
        try {
          if (event.data === "pong") return;
          const msg = JSON.parse(event.data);
          handleWebSocketMessage(channel, msg);
        } catch (err) {
          // Non-JSON message (e.g. heartbeat pong)
        }
      };

      ws.onclose = () => {
        sockets[channel] = null;
        updateWsBadge();
        scheduleReconnect(channel);
      };

      ws.onerror = (err) => {
        console.warn(`[WS-${channel.toUpperCase()}] error:`, err);
        try { ws.close(); } catch (_) {}
      };
    } catch (err) {
      console.warn(`[WS-${channel.toUpperCase()}] init error:`, err);
      scheduleReconnect(channel);
    }
  }

  function scheduleReconnect(channel) {
    const attempts = (reconnectAttempts[channel] || 0) + 1;
    reconnectAttempts[channel] = attempts;
    const delay = Math.min(1000 * Math.pow(1.5, attempts), 15000);

    setTimeout(() => {
      connectChannel(channel);
    }, delay);
  }

  function handleWebSocketMessage(channel, msg) {
    if (!msg || !msg.type) return;

    switch (msg.type) {
      case "INITIAL_MARKET_SNAPSHOT":
        if (msg.data) {
          if (msg.data.rates) updateRates(msg.data.rates);
          if (msg.data.levels) updateLevels(msg.data.levels);
        }
        break;

      case "INITIAL_ACCOUNT_SNAPSHOT":
        if (msg.data) {
          if (msg.data.status) updateStatus(msg.data.status);
          if (msg.data.positions) updatePositions(msg.data.positions);
        }
        break;

      case "INITIAL_EXECUTIONS_SNAPSHOT":
        if (Array.isArray(msg.data) && msg.data.length > 0) {
          updateExecutionLifecycle(msg.data[msg.data.length - 1]);
        }
        break;

      case "INITIAL_SIGNALS_SNAPSHOT":
        if (Array.isArray(msg.data)) {
          updateTradeLogs(msg.data);
        }
        break;

      case "STATUS_UPDATE":
        updateStatus(msg.data);
        break;

      case "POSITIONS_UPDATE":
        updatePositions(msg.data);
        break;

      case "RATE_TICK":
        if (msg.rate) {
          // Push tick to chart
          const rates = liveChart.data.datasets[0].data;
          rates.push(parseFloat(msg.rate.close));
          liveChart.data.labels.push(msg.rate.time ? msg.rate.time.substring(11, 16) : "");
          if (rates.length > 50) {
            rates.shift();
            liveChart.data.labels.shift();
          }
          liveChart.update("none");

          const livePriceEl = document.getElementById("live-price");
          if (livePriceEl && msg.rate.close) {
            livePriceEl.innerText = `$${parseFloat(msg.rate.close).toFixed(2)}`;
          }
        }
        break;

      case "LEVELS_UPDATE":
        updateLevels(msg.data);
        break;

      case "SIGNAL_NEW":
        if (msg.data) {
          cachedSignals.push(msg.data);
          updateTradeLogs(cachedSignals);
          updateExecutionLifecycle({
            event_type: "SIGNAL_GENERATED",
            message: `${msg.data.direction} ${msg.data.symbol} @ ${msg.data.entry}`,
            created_at: msg.data.timestamp
          });
        }
        break;

      case "EXECUTION_EVENT":
        updateExecutionLifecycle(msg.data);
        break;

      default:
        break;
    }
  }

  function startWebSockets() {
    wsChannels.forEach(ch => connectChannel(ch));

    // Send keepalive ping every 15s
    if (pingIntervalId) clearInterval(pingIntervalId);
    pingIntervalId = setInterval(() => {
      Object.values(sockets).forEach(ws => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          try { ws.send("ping"); } catch (_) {}
        }
      });
    }, 15000);
  }

  // ----------------------------------------------------------------------------
  // 5. REST Polling Engine (Fallback & Periodic Analytics Reconciliation)
  // ----------------------------------------------------------------------------
  async function fetchStatus() {
    try {
      const res = await fetch("/api/status");
      if (res.ok) updateStatus(await res.json());
    } catch (_) {}
  }

  async function fetchPositions() {
    try {
      const res = await fetch("/api/positions");
      if (res.ok) updatePositions(await res.json());
    } catch (_) {}
  }

  async function fetchLevels() {
    try {
      const res = await fetch("/api/levels");
      if (res.ok) updateLevels(await res.json());
    } catch (_) {}
  }

  async function fetchTradeLogs() {
    try {
      const res = await fetch("/api/signals");
      if (res.ok) updateTradeLogs(await res.json());
    } catch (_) {}
  }

  async function fetchRates() {
    try {
      const res = await fetch("/api/rates");
      if (res.ok) updateRates(await res.json());
    } catch (_) {}
  }

  async function fetchAnalytics() {
    try {
      const res = await fetch("/api/analytics");
      if (res.ok) updateAnalytics(await res.json());
    } catch (_) {}
  }

  async function fetchHealth() {
    try {
      const res = await fetch("/api/health");
      if (res.ok) {
        const health = await res.json();
        const healthDb = document.getElementById("health-db");
        if (healthDb) {
          healthDb.innerText = health.database_connected ? "CONNECTED" : "OFFLINE";
          healthDb.style.color = health.database_connected ? "#10b981" : "#ef4444";
        }
      }
    } catch (_) {}
  }

  // ----------------------------------------------------------------------------
  // 5.5 Remote Bot Lifecycle Management & Modal Controller
  // ----------------------------------------------------------------------------
  const btnStart = document.getElementById("btn-bot-start");
  const btnPause = document.getElementById("btn-bot-pause");
  const btnResume = document.getElementById("btn-bot-resume");
  const btnStop = document.getElementById("btn-bot-stop");
  const modal = document.getElementById("start-bot-modal");
  const modalClose = document.getElementById("modal-close-btn");
  const modalCancel = document.getElementById("modal-cancel-btn");
  const modalConfirm = document.getElementById("modal-start-confirm-btn");
  const checkLive = document.getElementById("confirm-live-check");
  const liveWarning = document.getElementById("live-warning-banner");

  let selectedLaunchMode = "DEMO";

  function updateBotControlButtons(botStatus) {
    const s = (botStatus || "OFFLINE").toUpperCase();
    if (s === "RUNNING") {
      if (btnStart) { btnStart.disabled = true; btnStart.style.opacity = "0.4"; }
      if (btnPause) { btnPause.style.display = "inline-flex"; btnPause.disabled = false; btnPause.innerText = "⏸ Pause"; }
      if (btnResume) { btnResume.style.display = "none"; }
      if (btnStop) { btnStop.disabled = false; btnStop.style.opacity = "1"; btnStop.innerText = "⏹ Stop"; }
    } else if (s === "PAUSED") {
      if (btnStart) { btnStart.disabled = true; btnStart.style.opacity = "0.4"; }
      if (btnPause) { btnPause.style.display = "none"; }
      if (btnResume) { btnResume.style.display = "inline-flex"; btnResume.disabled = false; btnResume.innerText = "▶ Resume"; }
      if (btnStop) { btnStop.disabled = false; btnStop.style.opacity = "1"; btnStop.innerText = "⏹ Stop"; }
    } else {
      // STOPPED or OFFLINE
      if (btnStart) { btnStart.disabled = false; btnStart.style.opacity = "1"; btnStart.innerText = "▶ Start"; }
      if (btnPause) { btnPause.style.display = "inline-flex"; btnPause.disabled = true; btnPause.innerText = "⏸ Pause"; }
      if (btnResume) { btnResume.style.display = "none"; }
      if (btnStop) { btnStop.disabled = true; btnStop.style.opacity = "0.4"; btnStop.innerText = "⏹ Stop"; }
    }
  }

  function setupBotControls() {
    const optDemo = document.getElementById("opt-demo");
    const optPaper = document.getElementById("opt-paper");
    const optLive = document.getElementById("opt-live");

    function setMode(mode) {
      selectedLaunchMode = mode;
      [optDemo, optPaper, optLive].forEach(el => el && el.classList.remove("selected", "live-selected"));
      if (liveWarning) liveWarning.classList.remove("active");

      if (mode === "DEMO" && optDemo) {
        optDemo.classList.add("selected");
        const r = document.getElementById("radio-demo");
        if (r) r.checked = true;
      } else if (mode === "PAPER" && optPaper) {
        optPaper.classList.add("selected");
        const r = document.getElementById("radio-paper");
        if (r) r.checked = true;
      } else if (mode === "LIVE" && optLive) {
        optLive.classList.add("live-selected");
        const r = document.getElementById("radio-live");
        if (r) r.checked = true;
        if (liveWarning) liveWarning.classList.add("active");
      }
    }

    if (optDemo) optDemo.addEventListener("click", () => setMode("DEMO"));
    if (optPaper) optPaper.addEventListener("click", () => setMode("PAPER"));
    if (optLive) optLive.addEventListener("click", () => setMode("LIVE"));

    if (btnStart) {
      btnStart.addEventListener("click", () => {
        setMode("DEMO");
        if (checkLive) checkLive.checked = false;
        if (modal) modal.classList.add("active");
      });
    }

    function closeModal() {
      if (modal) modal.classList.remove("active");
    }
    if (modalClose) modalClose.addEventListener("click", closeModal);
    if (modalCancel) modalCancel.addEventListener("click", closeModal);

    if (modalConfirm) {
      modalConfirm.addEventListener("click", async () => {
        const isLive = selectedLaunchMode === "LIVE";
        if (isLive && checkLive && !checkLive.checked) {
          alert("Safety gate: Please check 'I confirm live real-money execution' to proceed with real broker trading.");
          return;
        }

        modalConfirm.disabled = true;
        modalConfirm.innerText = "Launching...";

        try {
          const res = await fetch("/api/bot/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              mode: selectedLaunchMode,
              confirm_live: isLive && checkLive ? checkLive.checked : false
            })
          });

          const respData = await res.json();
          if (!res.ok) {
            alert(`Could not start trading worker: ${respData.detail || "Server error"}`);
          } else {
            closeModal();
            fetchStatus();
          }
        } catch (err) {
          alert(`Network error starting worker: ${err}`);
        } finally {
          modalConfirm.disabled = false;
          modalConfirm.innerText = "Launch Bot";
        }
      });
    }

    if (btnPause) {
      btnPause.addEventListener("click", async () => {
        btnPause.disabled = true;
        btnPause.innerText = "Pausing...";
        try {
          const res = await fetch("/api/bot/pause", { method: "POST" });
          if (!res.ok) {
            const data = await res.json();
            alert(`Pause failed: ${data.detail || "Server error"}`);
          } else {
            fetchStatus();
          }
        } catch (err) {
          alert(`Network error pausing worker: ${err}`);
        }
      });
    }

    if (btnResume) {
      btnResume.addEventListener("click", async () => {
        btnResume.disabled = true;
        btnResume.innerText = "Resuming...";
        try {
          const res = await fetch("/api/bot/resume", { method: "POST" });
          if (!res.ok) {
            const data = await res.json();
            alert(`Resume failed: ${data.detail || "Server error"}`);
          } else {
            fetchStatus();
          }
        } catch (err) {
          alert(`Network error resuming worker: ${err}`);
        }
      });
    }

    if (btnStop) {
      btnStop.addEventListener("click", async () => {
        if (!confirm("Are you sure you want to stop the MT5 trading worker?")) return;
        btnStop.disabled = true;
        btnStop.innerText = "Stopping...";
        try {
          const res = await fetch("/api/bot/stop", { method: "POST" });
          if (!res.ok) {
            const data = await res.json();
            alert(`Stop failed: ${data.detail || "Server error"}`);
          } else {
            fetchStatus();
          }
        } catch (err) {
          alert(`Network error stopping worker: ${err}`);
        }
      });
    }
  }

  setupBotControls();

  // ----------------------------------------------------------------------------
  // 6. Bootstrap & Polling Scheduling
  // ----------------------------------------------------------------------------
  // Immediate initial load for instant DOM readiness
  fetchStatus();
  fetchPositions();
  fetchLevels();
  fetchTradeLogs();
  fetchRates();
  fetchAnalytics();
  fetchHealth();

  // Connect WebSockets
  startWebSockets();

  // Periodic polling timer (every 3s when WS is offline, every 10s for background reconciliation when WS is online)
  setInterval(() => {
    const anyWsOpen = Object.values(sockets).some(ws => ws && ws.readyState === WebSocket.OPEN);
    if (!anyWsOpen) {
      // Full fallback polling
      fetchStatus();
      fetchPositions();
      fetchLevels();
      fetchTradeLogs();
      fetchRates();
    }
  }, 2500);

  // Background analytics & health reconciliation (every 8 seconds regardless of WS)
  setInterval(() => {
    fetchAnalytics();
    fetchHealth();
  }, 8000);
});
