# Live Deployment & Testing Guide

> **Platform requirement:** Live MT5 mode requires **Windows** with MetaTrader 5 terminal installed.
> All other services (AI, News, Bun orchestrator) run on any OS, but the MT5 Bridge **must** run on the same Windows machine as your MT5 terminal.

---

## Table of Contents

1. [Prerequisites Checklist](#1-prerequisites-checklist)
2. [Step 1 — Prepare MetaTrader 5](#2-step-1--prepare-metatrader-5)
3. [Step 2 — Install the MetaTrader5 Python Package](#3-step-2--install-the-metatrader5-python-package)
4. [Step 3 — Configure Environment Variables](#4-step-3--configure-environment-variables)
5. [Step 4 — Install Python Dependencies](#5-step-4--install-python-dependencies)
6. [Step 5 — Verify the MT5 Bridge Connects](#6-step-5--verify-the-mt5-bridge-connects)
7. [Step 6 — Start All Services](#7-step-6--start-all-services)
8. [Step 7 — Health Checks](#8-step-7--health-checks)
9. [Step 8 — Open the Dashboard and Start Trading](#9-step-8--open-the-dashboard-and-start-trading)
10. [Step 9 — Monitor Live Trades](#10-step-9--monitor-live-trades)
11. [Step 10 — Risk Settings Before Going Live](#11-step-10--risk-settings-before-going-live)
12. [Troubleshooting](#12-troubleshooting)
13. [Going Back to Simulation](#13-going-back-to-simulation)

---

## 1. Prerequisites Checklist

Before you begin, confirm every item below:

| #   | Requirement                                        | How to verify                    |
| --- | -------------------------------------------------- | -------------------------------- |
| 1   | Windows 10 / 11 (64-bit)                           | Run `winver` in PowerShell       |
| 2   | MetaTrader 5 terminal installed                    | Open MT5; confirm it starts      |
| 3   | A live (or demo-live) MT5 account with your broker | Account visible in MT5 Navigator |
| 4   | Python 3.10+ (64-bit, Windows)                     | `python --version`               |
| 5   | Bun ≥ 1.0 installed                                | `bun --version`                  |
| 6   | Node.js (for npm scripts)                          | `node --version`                 |
| 7   | This repo cloned to `C:\mt5-ai-autotrader`         | `dir C:\mt5-ai-autotrader`       |

> ⚠️ **Use a DEMO account first.** Validate the full pipeline on a demo before switching to a real funded account.

---

## 2. Step 1 — Prepare MetaTrader 5

### 2.1 Log in to your MT5 account

1. Open MT5 terminal.
2. Go to **File → Login to Trade Account**.
3. Enter your account number, password, and select your broker server.
4. Confirm you see the account balance in the toolbar.

### 2.2 Enable Algo Trading

1. In MT5 toolbar, ensure the **Algo Trading** button is ON (green).
   - Menu: **Tools → Options → Expert Advisors → Allow automated trading**
   - Check ✅ **Allow automated trading**
2. Click **OK**.

### 2.3 Allow the MT5 Bridge WebRequest URL (for the optional MQL5 EA only)

If you plan to use the `bridge_ea.mq5` Expert Advisor alongside the Python system:

1. **Tools → Options → Expert Advisors**
2. Check ✅ **Allow WebRequest for listed URL:**
3. Add: `http://localhost:8001`
4. Click **OK**.

---

## 3. Step 2 — Install the MetaTrader5 Python Package

The `MetaTrader5` package is **not** in `requirements.txt` (it is Windows-only and must be installed separately).

```powershell
pip install MetaTrader5
```

Verify it installed correctly:

```powershell
python -c "import MetaTrader5 as mt5; print(mt5.__version__)"
```

You should see a version number (e.g., `5.0.45`). If you see an error, confirm you are using 64-bit Python that matches your 64-bit MT5 installation.

---

## 4. Step 3 — Configure Environment Variables

### 4.1 Copy the template

```powershell
Copy-Item python\.env.example python\.env
```

### 4.2 Edit `python\.env`

Open in any editor (e.g., `notepad python\.env`) and set:

```bash
# ─── MT5 Bridge — LIVE MODE ──────────────────────────────────
MT5_SIMULATE=0                  # ← Switch from 1 to 0

MT5_LOGIN=YOUR_ACCOUNT_NUMBER   # ← Your numeric MT5 account ID
MT5_PASSWORD=YOUR_PASSWORD      # ← Your MT5 password
MT5_SERVER=YourBroker-Server    # ← Broker server name (e.g., ICMarkets-Live01)

# Optional: protect the /execute endpoint with an API key
# MT5_BRIDGE_API_KEY=choose-a-strong-secret

# ─── News Intelligence Service ───────────────────────────────
NEWS_SYMBOLS=EURUSD,GBPUSD,USDJPY

# ─── NLP Backend ─────────────────────────────────────────────
# Use VADER for lighter RAM footprint; FinBERT for best accuracy
NEWS_USE_FINBERT=0              # 0=VADER (recommended for live, less RAM)

# ─── AI Service ──────────────────────────────────────────────
NEWS_SERVICE_URL=http://localhost:8002
NEWS_WEIGHT=0.35
MIN_CONFIDENCE_TRADE=0.52
```

> **How to find your broker server name:** In MT5, go to **File → Login to Trade Account** — the server names are listed in the dropdown. Copy the exact string.

### 4.3 Verify `python\.env` is gitignored

```powershell
git check-ignore -v python\.env
```

You should see output confirming it is ignored. Never commit this file.

---

## 5. Step 4 — Install Python Dependencies

```powershell
# From the repo root
npm run install:py:light      # VADER only (fast, ~50 MB)
# OR for FinBERT (accurate, ~3 GB model download):
npm run install:py
```

Then install the MetaTrader5 package:

```powershell
pip install MetaTrader5
```

---

## 6. Step 5 — Verify the MT5 Bridge Connects

Before starting all services, test the bridge in isolation:

```powershell
cd C:\mt5-ai-autotrader
python -m uvicorn python.mt5_bridge.main:app --port 8001 --reload
```

In a second terminal, test the health endpoint:

```powershell
Invoke-RestMethod http://localhost:8001/health
```

**Expected response (live mode):**

```json
{
  "ok": true,
  "ts": 1700000000.0,
  "simulate": false,
  "connected": true
}
```

If `"simulate": true` — the `.env` file was not loaded or `MT5_SIMULATE` was not set to `0`. Check the `.env` file path and content.

If `"connected": false` — MT5 terminal is not running, or the login credentials are wrong. Check Step 2.

Test a live price fetch:

```powershell
Invoke-RestMethod "http://localhost:8001/price?symbol=EURUSD"
```

**Expected response:**

```json
{
  "symbol": "EURUSD",
  "price": 1.08543,
  "ts": 1700000001.234
}
```

Stop the test server (`Ctrl+C`) before proceeding.

---

## 7. Step 6 — Start All Services

```powershell
# From the repo root
npm run start:all
```

This starts all 4 services concurrently:

- `:8002` News Intelligence
- `:8000` AI Service
- `:8001` MT5 Bridge (live mode)
- `:3000` Bun Orchestrator

Watch the console output. You should see:

```
[mt5-bridge] startup mode=LIVE, connected=true
[news-service] refreshing news feeds …
[news-service] refresh done: N items
Bun orchestrator listening on http://localhost:3000
```

If you see `mode=SIMULATION` — the `.env` is not being picked up. Check file path.
If you see `connected=false` — MT5 terminal is not running. Start MT5 first.

---

## 8. Step 7 — Health Checks

Run all health checks before starting the trading loop:

```powershell
# MT5 Bridge — must show simulate=false, connected=true
Invoke-RestMethod http://localhost:8001/health

# AI Service — must show news_service_reachable=true
Invoke-RestMethod http://localhost:8000/health

# News Service — check cached_items > 0 after first refresh (wait ~30 sec)
Invoke-RestMethod http://localhost:8002/health

# Bun Orchestrator
Invoke-RestMethod http://localhost:3000/health
```

**All four must return `"ok": true` before proceeding.**

---

## 9. Step 8 — Open the Dashboard and Start Trading

1. Open your browser: [http://localhost:3000/ui](http://localhost:3000/ui)
2. You should see the trading dashboard with sentiment cards for EURUSD, GBPUSD, USDJPY.
3. Click **▶ Start** to begin the trading loop.
4. Watch the logs panel — you should see `market` and `analysis` entries every 5 seconds.
5. When the AI emits a `signal: "trade"`, an `exec` entry appears in the trade table.

---

## 10. Step 9 — Monitor Live Trades

### In the Dashboard UI

- **Stats cards:** Total trades, win rate %, cumulative PnL — update in real time via SSE.
- **Trade table:** Each row shows ticket, symbol, direction, entry price, size, PnL, SL/TP.
- **News cards:** Sentiment score bar per symbol, top headlines.

### In MetaTrader 5 Terminal

1. Go to **Trade** tab (bottom panel) — open positions appear here.
2. Go to **History** tab — closed positions with profit/loss appear here.
3. Verify ticket numbers match between the dashboard and MT5.

### Via the REST API

```powershell
# All executions in memory
Invoke-RestMethod http://localhost:3000/executions

# Aggregated stats
Invoke-RestMethod http://localhost:3000/stats

# Latest sentiment
Invoke-RestMethod "http://localhost:3000/news/sentiment?symbol=EURUSD"

# Closed trades directly from MT5 Bridge
Invoke-RestMethod http://localhost:8001/trades/history
```

---

## 11. Step 10 — Risk Settings Before Going Live

Review and tighten these values in their respective config files **before** going live:

### `config.json` — Bun Orchestrator

```json
{
  "marketPollMs": 5000, // ← Poll interval. 5 s is aggressive; 15000 ms is safer to start
  "maxPositionSize": 0.01, // ← START WITH 0.01 lots (micro lot). Increase gradually.
  "newsWeightInAI": 0.35 // ← 35% news, 65% technical. Adjust after observing signals.
}
```

### `python/.env` — AI Service

```bash
MIN_CONFIDENCE_TRADE=0.60    # ← Raise from 0.52 to reduce false signals on live account
NEWS_WEIGHT=0.35             # ← Matches config.json newsWeightInAI
```

### Risk rules to enforce manually

| Rule               | Recommended value                                                         |
| ------------------ | ------------------------------------------------------------------------- |
| Max lots per trade | 0.01 (micro) to start                                                     |
| Max open positions | Watch MT5 directly — the app tracks but does not cap concurrent positions |
| Daily loss limit   | Set an account equity stop in MT5 under **Tools → Options → Trading**     |
| Symbols to trade   | Start with EURUSD only; enable GBPUSD/USDJPY after validating             |

> ⚠️ The system does **not** have a built-in daily drawdown kill-switch. Monitor your account balance and click **■ Stop** on the dashboard if losses exceed your limit.

---

## 12. Troubleshooting

### MT5 Bridge shows `simulate: true` even with `MT5_SIMULATE=0`

- Confirm `python\.env` exists (not `python\.env.txt`).
- In PowerShell, check: `Get-Content python\.env | Select-String MT5_SIMULATE`
- Confirm the working directory when starting services is `C:\mt5-ai-autotrader`.

### MT5 Bridge shows `connected: false`

1. Is MT5 terminal open and logged in? The Python package requires the terminal to be running.
2. Is it a 64-bit Python + 64-bit MT5? Mixed bitness fails silently.
3. Try manually in Python:
   ```powershell
   python -c "import MetaTrader5 as mt5; print(mt5.initialize()); print(mt5.last_error())"
   ```
4. If `initialize()` returns `False`, MT5 is not running or bitness mismatch.

### Orders execute but don't appear in MT5 Trade tab

- The order may have been rejected. Check the `exec` log in the dashboard — look for `retcode` in the result.
- Common rejection codes:
  - `10006` — rejected (check lot size and symbol restrictions with your broker)
  - `10014` — invalid volume (lots too small or not a round step)
  - `10018` — market closed (weekend/holiday)
  - `10019` — not enough margin

### `symbol not available` error from MT5 Bridge

MT5 requires a symbol to be visible in Market Watch before orders can be placed. Fix:

```powershell
python -c "import MetaTrader5 as mt5; mt5.initialize(); mt5.symbol_select('GBPUSD', True); print(mt5.last_error())"
```

Or in MT5: right-click **Market Watch → Show All**.

### News service shows `cached_items: 0` after startup

RSS feeds may be blocked on your network. Check:

```powershell
Invoke-RestMethod "http://localhost:8002/news/latest?limit=5"
```

If the array is empty, the feeds are unreachable. Try:

```powershell
Invoke-WebRequest "https://feeds.finance.yahoo.com/rss/2.0/headline?s=eurusd=x&region=US&lang=en-US"
```

If that fails, check your firewall or proxy settings. The system will fall back to `news_score=0.0` (pure technical signals) automatically — trading still works.

### AI service returns `hold` on every tick

- Price history needs at least 10 data points before indicators activate. Wait ~50 seconds (10 × 5 s poll).
- Check `MIN_CONFIDENCE_TRADE` — if set too high, most signals are suppressed. Try `0.52` (default).
- Check `tech_score` and `news_score` in the analysis log. If both are near zero, indicators are flat.

### Bun orchestrator cannot connect to AI service

```powershell
Invoke-RestMethod http://localhost:8000/health
```

If that fails, restart the AI service: `npm run start:ai`.
Confirm `config.json` → `aiServiceUrl` is `http://localhost:8000`.

---

## 13. Going Back to Simulation

To switch back to simulation at any time:

1. Click **■ Stop** on the dashboard (or `POST http://localhost:3000/stop`).
2. Stop all services (`Ctrl+C` in the terminal running `npm run start:all`).
3. Edit `python\.env`:
   ```bash
   MT5_SIMULATE=1
   ```
4. Restart: `npm run start:all`
5. Dashboard will show `SIM-` prefixed tickets confirming simulation mode.

---

## Quick Reference — All Useful Endpoints

```powershell
# ─── Orchestrator (:3000) ─────────────────────────────────
POST http://localhost:3000/start                   # start trading loop
POST http://localhost:3000/stop                    # stop trading loop
GET  http://localhost:3000/health                  # service status
GET  http://localhost:3000/stats                   # PnL + sentiment map
GET  http://localhost:3000/executions              # trade history
GET  http://localhost:3000/events                  # SSE stream
GET  "http://localhost:3000/news/sentiment?symbol=EURUSD"
GET  http://localhost:3000/news/latest
POST http://localhost:3000/override                # manual trade body: {"symbol":"EURUSD","direction":"buy"}

# ─── MT5 Bridge (:8001) ────────────────────────────────────
GET  "http://localhost:8001/price?symbol=EURUSD"
GET  http://localhost:8001/health
GET  http://localhost:8001/trades/history

# ─── AI Service (:8000) ────────────────────────────────────
GET  http://localhost:8000/health
POST http://localhost:8000/analyze   # body: {"market":{"symbol":"EURUSD","price":1.085}}

# ─── News Service (:8002) ──────────────────────────────────
GET  "http://localhost:8002/news/sentiment?symbol=EURUSD"
GET  "http://localhost:8002/news/latest?limit=10"
GET  http://localhost:8002/health
```

---

_Last updated: v0.2.0 — Windows live MT5 deployment with 5-indicator AI + news fusion._
