# mt5-ai-autotrader

AI-powered auto-trading system using Bun.js, Python, and MetaTrader 5

## Overview

This repository is a scaffold for an AI-powered auto-trading system with three distinct modules:

- Bun.js application server: orchestrator and trading loop (management API, SSE logs).
- Python AI/ML service: FastAPI service that receives market data and returns trading signals.
- Python MT5 Bridge: FastAPI service that connects to MetaTrader5 or runs in simulation mode; provides price and execution endpoints.

The files added in this scaffold provide a working developer flow where the MT5 Bridge runs in simulation mode (so you can develop without MT5 installed). Replace or extend the MT5 client integration in `python/mt5_bridge/mt5_client.py` to use a live MetaTrader 5 terminal.

## What was added

- `bun-server/index.ts` — Bun.js orchestrator. Endpoints: POST /start, POST /stop, GET /health, POST /override, GET /events (SSE).
- `config.json` — runtime configuration for orchestrator (poll interval, endpoints, symbol, risk limits).
- `python/ai_service` — FastAPI AI service (POST /analyze).
- `python/mt5_bridge` — FastAPI MT5 bridge with simulation fallback (GET /price, POST /execute, GET /health, websocket `/ws/price`).
- `python/requirements.txt` — Python deps for dev.
- `package.json` — helper scripts for local dev (calls to start services).

## Quickstart (development /simulation)

Prerequisites:

- Bun (for the orchestrator) — https://bun.sh/
- Python 3.10+ and pip

Start the AI and MT5 Bridge services (Python) in separate terminals:

```powershell
# from repository root
cd python
python -m pip install -r requirements.txt
# run AI service
uvicorn python.ai_service.main:app --reload --port 8000
# in another terminal run MT5 bridge (simulation mode)
uvicorn python.mt5_bridge.main:app --reload --port 8001
```

Start the Bun orchestrator in another terminal:

```powershell
cd bun-server
# using bun: bun run index.ts
bun index.ts
```

Control endpoints (examples):

```powershell
# start trading loop
Invoke-RestMethod -Method Post http://localhost:3000/start

# stop trading loop
Invoke-RestMethod -Method Post http://localhost:3000/stop

# health
Invoke-RestMethod http://localhost:3000/health

# manual override (execute an order)
Invoke-RestMethod -Method Post -Body (ConvertTo-Json @{symbol='EURUSD';direction='buy';price=1.12;size=0.01}) -ContentType 'application/json' http://localhost:3000/override
```

View real-time logs via Server-Sent Events (SSE): open `http://localhost:3000/events` in a browser or use an SSE client.

## Next steps / suggestions

- Wire the MT5 client to a real MetaTrader 5 terminal by enabling MetaTrader5 in `python/mt5_bridge/mt5_client.py` and adjusting connection logic.
- Replace the demo AI strategy in `python/ai_service/main.py` with your model server (Torch/TensorFlow/ONNX or external inference).
- Improve authentication between services (mTLS, API keys) before connecting a real trading account.
- Add persistent logging and audit trail (rotate logs, push to database or object store).

### Running with a real MetaTrader 5 terminal

This scaffold supports connecting to a real MT5 terminal on Windows using the `MetaTrader5` Python package. Important safety notes:

- Do NOT commit your account credentials to the repository. Use environment variables or a local `.env` file and keep it out of version control.
- Prefer a demo account when testing.

Steps:

1. Install the MetaTrader5 Python package on the machine running the MT5 Terminal (Windows):

```powershell
python -m pip install MetaTrader5
```

2. Create a local `.env` file in the `python` folder (use `.env.example` as a template). Example `.env` (DO NOT commit):

```
MT5_SIMULATE=0
MT5_LOGIN=5045596712
MT5_PASSWORD=<your_password_here>
MT5_SERVER=MetaQuotes-Demo
```

3. Start the MT5 Bridge (it will attempt to initialize and login if `MT5_SIMULATE=0`):

```powershell
cd python
uvicorn python.mt5_bridge.main:app --reload --port 8001
```

4. Check `/health` to confirm `connected: true` and `simulate: false`.

If you prefer not to store env files, set environment variables in your shell session before starting the bridge.
