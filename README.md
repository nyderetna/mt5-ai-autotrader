# mt5-ai-autotrader# mt5-ai-autotrader# mt5-ai-autotrader

AI-powered forex auto-trading system using **Bun.js**, **Python (FastAPI)**, and **MetaTrader 5**.AI-powered auto-trading system using Bun.js, Python, and MetaTrader 5.AI-powered auto-trading system using Bun.js, Python, and MetaTrader 5

Combines 5 technical indicators (SMA, RSI, MACD, Bollinger Bands, ATR) with real-time NLP news sentiment (FinBERT / VADER) to generate BUY/SELL/HOLD signals and execute trades automatically.## Architecture (v0.2)## Overview

---````This repository is a scaffold for an AI-powered auto-trading system with three distinct modules:

## Architecture (v0.2)┌──────────────────────────────────────────────────────────────┐

````│ Bun.js Orchestrator  :3000                                  │- Bun.js application server: orchestrator and trading loop (management API, SSE logs).

┌──────────────────────────────────────────────────────────────┐

│  Bun.js Orchestrator  :3000                                  ││  • Trading loop (poll price → AI → execute)                  │- Python AI/ML service: FastAPI service that receives market data and returns trading signals.

│  • Trading loop (poll price → AI → execute)                  │

│  • News sentiment poll (every 15 min, configurable)          ││  • News sentiment poll (every 15 min, configurable)          │- Python MT5 Bridge: FastAPI service that connects to MetaTrader5 or runs in simulation mode; provides price and execution endpoints.

│  • SSE realtime log + news broadcast                         │

│  • REST: /start /stop /health /stats /override               ││  • SSE realtime log + news broadcast                         │

│  • Proxy: /news/sentiment  /news/latest                      │

└──────────┬────────────────────┬─────────────────────────────┘│  • REST: /start /stop /health /stats /override               │The files added in this scaffold provide a working developer flow where the MT5 Bridge runs in simulation mode (so you can develop without MT5 installed). Replace or extend the MT5 client integration in `python/mt5_bridge/mt5_client.py` to use a live MetaTrader 5 terminal.

           │                    │

           ▼                    ▼│  • Proxy: /news/sentiment  /news/latest                      │

┌──────────────────┐  ┌──────────────────────────────────────┐

│ AI Service :8000 │  │ MT5 Bridge :8001                     │└──────────┬────────────────────┬─────────────────────────────┘## What was added

│ 5 indicators +   │  │ Simulation or live MetaTrader 5      │

│ news fusion      │  │ /price  /execute  /trades/history    │           │                    │

└──────────────────┘  └──────────────────────────────────────┘

           │           ▼                    ▼- `bun-server/index.ts` — Bun.js orchestrator. Endpoints: POST /start, POST /stop, GET /health, POST /override, GET /events (SSE).

           ▼

┌──────────────────────────────────────────────────────────────┐┌──────────────────┐  ┌──────────────────────────────────────┐- `config.json` — runtime configuration for orchestrator (poll interval, endpoints, symbol, risk limits).

│ News Intelligence :8002                                      │

│ RSS feeds (8 sources) + optional NewsAPI.org                 ││  MT5 Bridge :8001│  │  AI / ML Service  :8000              │- `python/ai_service` — FastAPI AI service (POST /analyze).

│ FinBERT → VADER → keyword NLP pipeline                      │

│ /news/sentiment  /news/latest  /news/sentiment/batch         ││  GET /price      │  │  • SMA, RSI(14), MACD, Bollinger, ATR│- `python/mt5_bridge` — FastAPI MT5 bridge with simulation fallback (GET /price, POST /execute, GET /health, websocket `/ws/price`).

└──────────────────────────────────────────────────────────────┘

```│  POST /execute   │  │  • Pulls news sentiment from :8002   │- `python/requirements.txt` — Python deps for dev.



---│  GET /trades/..  │  │  • Weighted fusion (65% TA, 35% news)│- `package.json` — helper scripts for local dev (calls to start services).



## Services└──────────────────┘  │  • ATR stop-loss / take-profit       │



| Service | Port | Technology | Purpose |                      └──────────────┬───────────────────────┘## Quickstart (development /simulation)

|---|---|---|---|

| Bun Orchestrator | 3000 | Bun.js + TypeScript | Control plane, trading loop, SSE, UI |                                     │

| AI Service | 8000 | Python + FastAPI + numpy | Signal generation (TA + news fusion) |

| MT5 Bridge | 8001 | Python + FastAPI | Order execution + price feed |                                     ▼Prerequisites:

| News Intelligence | 8002 | Python + FastAPI + NLP | RSS/NewsAPI → sentiment aggregation |

                      ┌──────────────────────────────────────┐

---

                      │  News Intelligence Service  :8002    │- Bun (for the orchestrator) — https://bun.sh/

## Quick Start

                      │  Feeds (no API key needed):          │- Python 3.10+ and pip

### Prerequisites

                      │    Yahoo Finance RSS (forex/economy) │

- [Bun](https://bun.sh) ≥ 1.0

- Python 3.10+                      │    Reuters Business RSS              │Start the AI and MT5 Bridge services (Python) in separate terminals:

- Node.js (for `npm run` scripts)

                      │    Investing.com Forex RSS           │

### Install

                      │    FXStreet RSS                      │```powershell

```powershell

# Install Python dependencies (lightweight — VADER only, no FinBERT)                      │    ECB Press Releases RSS            │# from repository root

npm run install:py:light

                      │    Federal Reserve RSS               │cd python

# Or full install (FinBERT + PyTorch ~3 GB)

npm run install:py                      │    ForexFactory Calendar RSS         │python -m pip install -r requirements.txt



# Copy environment template                      │  Optional: NewsAPI.org (free key)    │# run AI service

Copy-Item python\.env.example python\.env

```                      │                                      │uvicorn python.ai_service.main:app --reload --port 8000



### Run (all services)                      │  NLP backends (auto-tiered):         │# in another terminal run MT5 bridge (simulation mode)



```powershell                      │    1. FinBERT (ProsusAI/finbert) ★   │uvicorn python.mt5_bridge.main:app --reload --port 8001

npm run start:all

```                      │    2. VADER (no model download)      │```



Or start individually (recommended order):                      │    3. Keyword fallback (zero deps)   │



```powershell                      │                                      │Start the Bun orchestrator in another terminal:

npm run start:news   # :8002 — start first (AI depends on it)

npm run start:ai     # :8000                      │  GET /news/latest                    │

npm run start:mt5    # :8001

npm run start:bun    # :3000                      │  GET /news/sentiment?symbol=EURUSD   │```powershell

````

                      │  POST /news/sentiment/batch          │cd bun-server

### Dashboard

                      └──────────────────────────────────────┘# using bun: bun run index.ts

Open [http://localhost:3000/ui](http://localhost:3000/ui) and click **Start**.

```bun index.ts

---

```

## Docker

## What's new in v0.2

```powershell

docker-compose up --buildControl endpoints (examples):

```

### News Intelligence Service (`python/news_service/`)

All services run in simulation mode inside Docker (MT5 live mode requires Windows + MT5 installed).

- Aggregates **7 free RSS feeds** + optional **NewsAPI.org** (free key)```powershell

---

- Automatically detects forex symbols (`EURUSD`, `GBPUSD`, etc.) in headlines# start trading loop

## Configuration

- Three tiered NLP backends — uses the best one available:Invoke-RestMethod -Method Post http://localhost:3000/start

### `config.json` — Bun Orchestrator tunables 1. **FinBERT** (`ProsusAI/finbert`) — financial-domain transformer, ~400 MB, best accuracy

```json  2. **VADER** (`vaderSentiment`) — lightweight rule-based, no model download# stop trading loop

{

"marketPollMs": 5000, 3. **Keyword** — zero-dependency fallbackInvoke-RestMethod -Method Post http://localhost:3000/stop

"aiServiceUrl": "http://localhost:8000",

"mt5BridgeUrl": "http://localhost:8001",- Recency-decay weighting (older articles count less)

"newsServiceUrl": "http://localhost:8002",

"symbol": "EURUSD",- Central bank & calendar items weighted 1.5× higher (higher market impact)# health

"watchSymbols": ["EURUSD", "GBPUSD", "USDJPY"],

"maxPositionSize": 0.1,- Background refresh every 15 minutes (configurable)Invoke-RestMethod http://localhost:3000/health

"newsPollMs": 900000,

"newsMaxAgeHours": 12,- Endpoints: `GET /news/latest`, `GET /news/sentiment`, `POST /news/sentiment/batch`, `GET /health`

"newsWeightInAI": 0.35

}# manual override (execute an order)

````

### Enhanced AI Service (`python/ai_service/main.py`)Invoke-RestMethod -Method Post -Body (ConvertTo-Json @{symbol='EURUSD';direction='buy';price=1.12;size=0.01}) -ContentType 'application/json' http://localhost:3000/override

### `python/.env` — Python services secrets & tunables

- Now computes **5 technical indicators** per tick:```

Copy from `python/.env.example`. Key variables:  - SMA crossover (5-period vs 20-period)



```bash  - RSI(14) — oversold/overbought detectionView real-time logs via Server-Sent Events (SSE): open `http://localhost:3000/events` in a browser or use an SSE client.

MT5_SIMULATE=1          # 1=simulation (default), 0=live MT5 (Windows only)

NEWS_USE_FINBERT=0      # 0=VADER (fast), 1=FinBERT (accurate, ~1.5 GB model)  - MACD histogram (12/26/9)

NEWS_WEIGHT=0.35        # news sentiment influence on AI signal (0.0–1.0)

MIN_CONFIDENCE_TRADE=0.52  - Bollinger Band position (mean-reversion signal)## Next steps / suggestions

````

- ATR(14) — used for stop-loss / take-profit sizing

---

- Fetches news sentiment from the News Service (cached 5 min)- Wire the MT5 client to a real MetaTrader 5 terminal by enabling MetaTrader5 in `python/mt5_bridge/mt5_client.py` and adjusting connection logic.

## Signal Pipeline

- **Weighted fusion**: `combined = 0.65 × tech_score + 0.35 × news_score` (configurable)- Replace the demo AI strategy in `python/ai_service/main.py` with your model server (Torch/TensorFlow/ONNX or external inference).

````

Price (MT5 Bridge)- ATR-based risk management: stop-loss = 1.5 × ATR, take-profit = 2.5 × ATR- Improve authentication between services (mTLS, API keys) before connecting a real trading account.

    │

    ▼- Every response now includes `tech_score`, `news_score`, `news_label`, `top_headlines`- Add persistent logging and audit trail (rotate logs, push to database or object store).

Technical Analysis (AI Service)

    SMA 5/20 crossover### Orchestrator (`bun-server/index.ts`)### Running with a real MetaTrader 5 terminal

    RSI 14

    MACD 12/26/9- News polling loop starts with the trading loop; polls every `newsPollMs` ms

    Bollinger Bands 20 / 2σ

    ATR 14  →  stop-loss / take-profit sizing- Sentiment updates broadcast over SSE as `type: "news"` eventsThis scaffold supports connecting to a real MT5 terminal on Windows using the `MetaTrader5` Python package. Important safety notes:

    │

    ▼- New endpoints: `GET /news/sentiment`, `GET /news/latest` (proxy to news service)

News Sentiment (News Service)

    8 RSS feeds fetched concurrently- `/stats` now includes live sentiment map per symbol- Do NOT commit your account credentials to the repository. Use environment variables or a local `.env` file and keep it out of version control.

    FinBERT / VADER / keyword NLP

    Recency decay + category boost + symbol relevance- `/health` shows which symbols have cached sentiment- Prefer a demo account when testing.

    │

    ▼### Dashboard UI (`public/executions.html`)Steps:

Signal Fusion

    combined = 0.65 × tech_score + 0.35 × news_score- Stats cards: total trades, win rate, cumulative PnL

    trade if |combined| > 0.05 AND confidence ≥ 0.52

    │- **News Sentiment cards** per symbol — live updates via SSE1. Install the MetaTrader5 Python package on the machine running the MT5 Terminal (Windows):

    ▼

Order Execution (MT5 Bridge)- Start / Stop buttons in the header

    SL = price ± 1.5 × ATR

    TP = price ± 2.5 × ATR- Colour-coded direction badges (buy=green, sell=red)```powershell

````

- Analysis column shows combined tech + news reasoningpython -m pip install MetaTrader5

---

`````

## API Reference

### Other

### Bun Orchestrator (:3000)

- `docker-compose.yml` — all 4 services wired with inter-service URLs and env vars2. Create a local `.env` file in the `python` folder (use `.env.example` as a template). Example `.env` (DO NOT commit):

| Method | Path | Description |

|---|---|---|- `config.json` — added `newsServiceUrl`, `watchSymbols`, `newsPollMs`, `newsMaxAgeHours`

| POST | `/start` | Start trading + news loops |

| POST | `/stop` | Stop all loops |- `python/.env.example` — full reference for all new env vars```

| GET | `/health` | Status, uptime, symbols |

| POST | `/override` | Manual trade `{symbol, direction, size?}` |MT5_SIMULATE=0

| GET | `/executions` | Full trade history |

| GET | `/stats` | PnL metrics + sentiment map |---MT5_LOGIN=5045596712

| GET | `/news/sentiment?symbol=` | Sentiment for one symbol |

| GET | `/news/latest` | Latest headlines |MT5_PASSWORD=<your_password_here>

| GET | `/events` | SSE stream (exec + news events) |

| GET | `/ui` | Trading dashboard |## Quickstart (development / simulation)MT5_SERVER=MetaQuotes-Demo



### AI Service (:8000)````



| Method | Path | Description |### Prerequisites

|---|---|---|

| POST | `/analyze` | `{symbol, price, news_weight}` → signal |3. Start the MT5 Bridge (it will attempt to initialize and login if `MT5_SIMULATE=0`):

| GET | `/health` | Status |

- **Bun** ≥ 1.0 — https://bun.sh/

### MT5 Bridge (:8001)

- **Python** 3.10+```powershell

| Method | Path | Description |

|---|---|---|cd python

| GET | `/price?symbol=` | Current bid/ask/spread |

| POST | `/execute` | Execute trade order |### 1 — Copy env file and configureuvicorn python.mt5_bridge.main:app --reload --port 8001

| GET | `/trades/history?since=` | Closed trades since unix timestamp |

| GET | `/health` | Status + simulate flag |````

| WS | `/ws/price` | WebSocket price stream |

```powershell

### News Intelligence (:8002)

Copy-Item python\.env.example python\.env4. Check `/health` to confirm `connected: true` and `simulate: false`.

| Method | Path | Description |

|---|---|---|# edit python\.env — add NEWSAPI_KEY if you have one; set NEWS_USE_FINBERT=0 for faster startup

| GET | `/news/latest?symbol=&limit=` | Latest news items |

| GET | `/news/sentiment?symbol=` | Aggregated sentiment |```If you prefer not to store env files, set environment variables in your shell session before starting the bridge.

| POST | `/news/sentiment/batch` | Bulk sentiment `["EURUSD","GBPUSD"]` |

| GET | `/health` | Status, backend, cache info |

### 2 — Install Python dependencies

---

```powershell

## Simulation Modepip install -r python/requirements.txt

`````

Simulation mode is **on by default** (`MT5_SIMULATE=1`). No MetaTrader 5 installation required.

> **Light install** (VADER only, no FinBERT download, ~5 MB):

- Prices: reproducible random walk seeded at 1234>

- Base prices: EURUSD=1.085, GBPUSD=1.265, USDJPY=149.5> ```powershell

- Tickets: `SIM-{timestamp_ms}`> pip install fastapi uvicorn pydantic numpy python-dotenv httpx vaderSentiment

- Trades close immediately and appear in history> ```

>

---> Set `NEWS_USE_FINBERT=0` in `python/.env`.

## Live MT5 Mode (Windows only)### 3 — Start all services (four terminals)

`bash`powershell

# python/.env# Terminal 1 — News Intelligence Service (port 8002)

MT5_SIMULATE=0uvicorn python.news_service.main:app --reload --port 8002

MT5_LOGIN=your_account_number

MT5_PASSWORD=your_password# Terminal 2 — AI / ML Service (port 8000)

MT5_SERVER=YourBroker-Serveruvicorn python.ai_service.main:app --reload --port 8000

```````

# Terminal 3 — MT5 Bridge (port 8001, simulation mode by default)

Requires MT5 terminal installed and running on Windows.uvicorn python.mt5_bridge.main:app --reload --port 8001



---# Terminal 4 — Bun orchestrator (port 3000)

bun run bun-server/index.ts

## MQL5 Expert Advisor (optional)```



`mql5/bridge_ea.mq5` is an optional EA that can POST a single trade signal from an MT5 chart directly to the bridge at `:8001/execute`.### 4 — Open the dashboard



Compile in MetaEditor, attach to any chart, and add `http://localhost:8001` to MT5 → Tools → Options → Expert Advisors → Allowed URLs.```

http://localhost:3000/ui

---```



## News Sources### 5 — Control via REST



| Feed | Category |```powershell

|---|---|# Start trading loop (also triggers immediate news poll)

| Yahoo Finance Forex | forex |Invoke-RestMethod -Method Post http://localhost:3000/start

| Yahoo Finance Economy | economy |

| Reuters Markets | markets |# Stop

| Investing.com Forex | forex |Invoke-RestMethod -Method Post http://localhost:3000/stop

| FXStreet | forex |

| European Central Bank | central_bank |# Stats (includes live sentiment per symbol)

| US Federal Reserve | central_bank |Invoke-RestMethod http://localhost:3000/stats

| ForexFactory | calendar |

# News sentiment for EURUSD

Optional: set `NEWSAPI_KEY` in `python/.env` for NewsAPI.org integration.Invoke-RestMethod "http://localhost:3000/news/sentiment?symbol=EURUSD"



---# Latest news headlines

Invoke-RestMethod "http://localhost:3000/news/latest?symbol=EURUSD&limit=10"

## NLP Sentiment Backends

# Force-refresh news

Priority (auto-selected at startup):Invoke-RestMethod "http://localhost:3000/news/sentiment?symbol=EURUSD&force_refresh=true"



1. **FinBERT** — best accuracy, requires `transformers` + `torch` (~1.5 GB model download)# Manual trade override

2. **VADER** — lightweight, no model download, recommended for developmentInvoke-RestMethod -Method Post `

3. **Keyword fallback** — zero-dependency rule-based scorer  -Body (ConvertTo-Json @{symbol='EURUSD';direction='buy';price=1.12;size=0.01}) `

  -ContentType 'application/json' http://localhost:3000/override

Force VADER: set `NEWS_USE_FINBERT=0` in `python/.env`.```



------



## Project Structure## Docker Compose



``````powershell

mt5-ai-autotrader/docker-compose up --build

├── .github/```

│   └── copilot-instructions.md   ← AI agent guidance

├── config.json                   ← Bun orchestrator configAll 4 services start in dependency order. Configure via `python/.env`.

├── package.json

├── docker-compose.yml---

├── bun-server/

│   └── index.ts                  ← Orchestrator## Configuration

├── mql5/

│   └── bridge_ea.mq5             ← Optional MT5 EA### `config.json` (Bun orchestrator)

├── public/

│   └── executions.html           ← Dashboard UI| Key               | Default                        | Description                        |

└── python/| ----------------- | ------------------------------ | ---------------------------------- |

    ├── .env.example| `marketPollMs`    | `5000`                         | Price poll interval (ms)           |

    ├── requirements.txt| `aiServiceUrl`    | `http://localhost:8000`        | AI service URL                     |

    ├── ai_service/main.py        ← 5 indicators + news fusion| `mt5BridgeUrl`    | `http://localhost:8001`        | MT5 Bridge URL                     |

    ├── mt5_bridge/| `newsServiceUrl`  | `http://localhost:8002`        | News service URL                   |

    │   ├── main.py| `symbol`          | `EURUSD`                       | Primary trading symbol             |

    │   └── mt5_client.py         ← MT5 + simulation| `watchSymbols`    | `["EURUSD","GBPUSD","USDJPY"]` | Symbols to track for news          |

    └── news_service/| `maxPositionSize` | `0.1`                          | Maximum lot size cap               |

        ├── feeds.py              ← RSS + NewsAPI fetcher| `newsPollMs`      | `900000`                       | News refresh interval (ms, 15 min) |

        ├── sentiment.py          ← NLP scorer| `newsMaxAgeHours` | `12`                           | Max article age for sentiment      |

        └── main.py               ← FastAPI API

```### Environment variables (`python/.env`)



---| Variable               | Default                 | Description                                      |

| ---------------------- | ----------------------- | ------------------------------------------------ |

## License| `NEWS_USE_FINBERT`     | `1`                     | `0` = use VADER only (faster, no model download) |

| `NEWSAPI_KEY`          | _(empty)_               | Optional NewsAPI.org key                         |

See [LICENSE](LICENSE).| `NEWS_SYMBOLS`         | `EURUSD,GBPUSD,USDJPY`  | Symbols watched by news service                  |

| `NEWS_REFRESH_MINUTES` | `15`                    | Background refresh frequency                     |
| `NEWS_MAX_AGE_HOURS`   | `12`                    | Max article age                                  |
| `FINBERT_MODEL`        | `ProsusAI/finbert`      | HuggingFace model name                           |
| `NEWS_SERVICE_URL`     | `http://localhost:8002` | Used by AI service                               |
| `NEWS_WEIGHT`          | `0.35`                  | News weight in AI fusion (0–1)                   |
| `MIN_CONFIDENCE_TRADE` | `0.52`                  | Min confidence for trade signal                  |
| `MT5_SIMULATE`         | `1`                     | `0` = real MT5 connection                        |
| `MT5_LOGIN`            | _(empty)_               | MT5 account number                               |
| `MT5_PASSWORD`         | _(empty)_               | MT5 account password                             |
| `MT5_SERVER`           | _(empty)_               | MT5 broker server name                           |
| `MT5_BRIDGE_API_KEY`   | _(empty)_               | Optional API key for `/execute`                  |

---

## News sources

| Source                              | Category        | API key? |
| ----------------------------------- | --------------- | -------- |
| Yahoo Finance RSS (forex + economy) | forex / economy | No       |
| Reuters Business RSS                | economy         | No       |
| Investing.com Forex RSS             | forex           | No       |
| FXStreet RSS                        | forex           | No       |
| ECB Press Releases RSS              | central bank    | No       |
| Federal Reserve RSS                 | central bank    | No       |
| ForexFactory Calendar RSS           | calendar        | No       |
| NewsAPI.org                         | economy / forex | Free key |

---

## Connecting to a real MetaTrader 5 terminal

1. Install the `MetaTrader5` Python package (Windows only):
   ```powershell
   pip install MetaTrader5
```````

2. In `python/.env` set `MT5_SIMULATE=0` and your credentials.
3. Restart the MT5 Bridge — it will connect and login automatically.

> ⚠️ **Safety**: always test with a **demo account** first. Never commit credentials to source control.

---

## Next steps

- Persist trade history and sentiment logs to SQLite / PostgreSQL for backtesting
- Fine-tune FinBERT on forex-specific news corpora for higher accuracy
- Add more symbols and a symbol selector in the UI
- Implement daily loss limit, max open positions, drawdown circuit-breaker
- Add mTLS / API key auth between all services before using a live account
- Build a backtesting harness using historical price data + archived news
