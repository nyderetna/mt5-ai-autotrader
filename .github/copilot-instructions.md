# GitHub Copilot Instructions — mt5-ai-autotrader

> These instructions are authoritative guidance for AI agents (GitHub Copilot, Copilot Chat, Copilot Workspace, and any MCP-connected agent) working on this repository.
> Read this file before touching any code. It describes the full architecture, data-flows, coding conventions, environment variables, and rules for extension.

---

## 1. Project Overview

**mt5-ai-autotrader** is an AI-powered forex auto-trading system built around MetaTrader 5 (MT5). It combines technical analysis, NLP-based news sentiment, and a signal-fusion layer to generate BUY/SELL/HOLD decisions in real time.

| Concern                          | Technology                                 |
| -------------------------------- | ------------------------------------------ |
| Orchestrator (control plane)     | Bun.js ≥ 1.0, TypeScript                   |
| AI / signal generation           | Python 3.10+, FastAPI, numpy               |
| News intelligence (NLP)          | Python 3.10+, FastAPI, FinBERT / VADER     |
| MT5 connectivity                 | Python 3.10+, FastAPI, MetaTrader5 package |
| Expert Advisor (optional bridge) | MQL5                                       |
| UI dashboard                     | Single-page HTML (vanilla JS + SSE)        |
| Infrastructure                   | Docker Compose v3.9                        |

**Current version:** 0.2.0  
**Default trading symbol:** `EURUSD`  
**Watched symbols (multi-symbol analysis):** `EURUSD`, `GBPUSD`, `USDJPY`

---

## 2. Service Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│  Browser UI  (public/executions.html)                             │
│  SSE ← GET /events  |  REST → POST /start /stop                   │
└───────────────────────────────┬────────────────────────────────────┘
                                │ HTTP :3000
┌───────────────────────────────▼────────────────────────────────────┐
│  Bun Orchestrator  (bun-server/index.ts)                          │
│  • Central control plane                                           │
│  • Trading loop: poll price → analyze → execute → reconcile       │
│  • News loop: poll sentiment every newsPollMs (default 15 min)     │
│  • SSE broadcast to UI (exec events + news events)                │
│  • Config loaded from config.json                                  │
└────┬────────────────────┬─────────────────────┬───────────────────┘
     │ HTTP :8000          │ HTTP :8001           │ HTTP :8002
┌────▼────────────┐  ┌────▼────────────┐  ┌─────▼────────────────┐
│ AI Service      │  │ MT5 Bridge      │  │ News Intelligence    │
│ ai_service/     │  │ mt5_bridge/     │  │ news_service/        │
│ main.py         │  │ main.py         │  │ main.py              │
│                 │  │ mt5_client.py   │  │ feeds.py             │
│ 5 indicators +  │  │                 │  │ sentiment.py         │
│ news fusion     │  │ Simulation or   │  │                      │
│                 │  │ live MT5        │  │ RSS+NewsAPI → NLP    │
└─────────────────┘  └─────────────────┘  └──────────────────────┘
        ↑ fetches sentiment from :8002                   ↑
        └──────────── async HTTP (httpx) ────────────────┘
```

### 2.1 Port Map

| Service           | Port | File                          |
| ----------------- | ---- | ----------------------------- |
| Bun Orchestrator  | 3000 | `bun-server/index.ts`         |
| AI Service        | 8000 | `python/ai_service/main.py`   |
| MT5 Bridge        | 8001 | `python/mt5_bridge/main.py`   |
| News Intelligence | 8002 | `python/news_service/main.py` |

**Inter-service URLs** are configured via `config.json` (for Bun) and environment variables (for Python services). Never hardcode inter-service URLs in logic code.

---

## 3. File-by-File Reference

### 3.1 `config.json` (Bun Orchestrator config)

```json
{
  "marketPollMs": 5000,
  "aiServiceUrl": "http://localhost:8000",
  "mt5BridgeUrl": "http://localhost:8001",
  "newsServiceUrl": "http://localhost:8002",
  "symbol": "EURUSD",
  "watchSymbols": ["EURUSD", "GBPUSD", "USDJPY"],
  "maxPositionSize": 0.1,
  "newsPollMs": 900000,
  "newsMaxAgeHours": 12,
  "newsWeightInAI": 0.35
}
```

- **`marketPollMs`** — trading loop interval in ms
- **`newsPollMs`** — news sentiment refresh interval in ms (900000 = 15 min)
- **`watchSymbols`** — all symbols the news loop fetches sentiment for
- **`newsWeightInAI`** — sent to the AI service as `news_weight` per request (overrides `NEWS_WEIGHT` env var)
- **Rule:** All Bun orchestrator tunables live here. Do NOT use `process.env` in `index.ts` for business logic config.

---

### 3.2 `bun-server/index.ts` — Bun Orchestrator

**Runtime:** Bun ≥ 1.0 (TypeScript, ESM). Do NOT use Node.js APIs (`fs`, `http`, etc.).

#### State variables

| Variable             | Type                     | Purpose                                                 |
| -------------------- | ------------------------ | ------------------------------------------------------- |
| `config`             | `Config`                 | Loaded from `config.json` at startup                    |
| `running`            | `boolean`                | Trading loop active flag                                |
| `loopTimer`          | timer handle             | `setInterval` for `tradingLoopOnce()`                   |
| `newsTimer`          | timer handle             | `setInterval` for `pollNewsSentiment()`                 |
| `clients`            | `Set<any>`               | Active SSE response writers                             |
| `executions`         | `Execution[]`            | In-memory history (max ~1000)                           |
| `trackedOpenTrades`  | `Map<string, Execution>` | Ticket → open execution                                 |
| `newsSentimentCache` | `Map<string, any>`       | Symbol → latest sentiment object (includes `fetchedAt`) |
| `stats`              | `Stats`                  | Aggregate PnL/win metrics                               |

#### Key functions

```typescript
startLoop(); // starts loopTimer + newsTimer; calls pollNewsSentiment() immediately
stopLoop(); // clears both timers
tradingLoopOnce(); // fetchPrice → analyze → execute → pollClosedTrades
pollNewsSentiment(); // iterates watchSymbols → fetchNewsSentiment(sym) → cache + broadcast
fetchNewsSentiment(sym); // GET newsServiceUrl/news/sentiment?symbol=sym
broadcastExec(exec); // SSE: {type:"exec", data:exec}
broadcastNews(sym, s); // SSE: {type:"news", symbol:sym, data:s}
pollClosedTrades(); // GET mt5BridgeUrl/trades/history → reconcile with trackedOpenTrades
```

#### HTTP endpoints

| Method | Path                      | Description                                      |
| ------ | ------------------------- | ------------------------------------------------ |
| POST   | `/start`                  | Start trading + news loops                       |
| POST   | `/stop`                   | Stop both loops                                  |
| GET    | `/health`                 | Service status, uptime, newsSymbols              |
| POST   | `/override`               | Manual trade — body `{symbol, direction, size?}` |
| GET    | `/executions`             | Full in-memory execution history                 |
| GET    | `/stats`                  | Aggregate metrics + per-symbol sentiment map     |
| GET    | `/news/sentiment?symbol=` | Proxy to news service (+ updates cache)          |
| GET    | `/news/latest`            | Proxy to news service latest headlines           |
| GET    | `/events`                 | SSE stream (exec + news events)                  |
| GET    | `/ui`                     | Serves `public/executions.html`                  |

#### SSE event shapes

```jsonc
// Trade execution
{ "type": "exec", "data": { "ticket": "…", "symbol": "EURUSD", "direction": "buy", … } }

// News sentiment update
{ "type": "news", "symbol": "EURUSD", "data": { "score": 0.42, "label": "bullish", … } }
```

---

### 3.3 `python/ai_service/main.py` — AI Signal Service

**Framework:** FastAPI. **Port:** 8000.

#### Environment variables

| Variable               | Default                 | Purpose                                   |
| ---------------------- | ----------------------- | ----------------------------------------- |
| `NEWS_SERVICE_URL`     | `http://localhost:8002` | URL to news intelligence service          |
| `NEWS_WEIGHT`          | `0.35`                  | Default weight of news score in fusion    |
| `MIN_CONFIDENCE_TRADE` | `0.52`                  | Minimum confidence to emit a trade signal |
| `HISTORY_SIZE`         | `120`                   | Rolling price buffer size per symbol      |
| `NEWS_CACHE_TTL_S`     | `300`                   | Local news sentiment cache TTL (seconds)  |

#### Data structures

```python
price_history: Dict[str, deque]  # symbol → rolling deque of floats (maxlen=HISTORY_SIZE)
NEWS_CACHE: Dict[str, dict]      # symbol → {data: AggregatedSentiment, ts: float}
```

#### Technical indicators (all computed with numpy)

| Indicator       | Parameters  | Signal contribution                     |
| --------------- | ----------- | --------------------------------------- |
| SMA crossover   | 5 / 20 bars | Trend direction                         |
| RSI             | 14 bars     | Overbought/oversold                     |
| MACD            | 12 / 26 / 9 | Momentum                                |
| Bollinger Bands | 20 bars, 2σ | Mean reversion                          |
| ATR             | 14 bars     | Volatility (also used for SL/TP sizing) |

#### Signal pipeline

```
technical_score(symbol, price)
  → score ∈ [-1, +1],  confidence ∈ [0, 1],  explanation: str

get_news_sentiment(symbol)   ← async, cached 5 min
  → AggregatedSentiment dict from news service

fuse_signals(tech_score, tech_conf, news_score, news_conf, news_weight)
  combined = NEWS_WEIGHT * news_score + TECH_WEIGHT * tech_score
  trade if abs(combined) > 0.05 AND confidence >= MIN_CONFIDENCE_TRADE
  → AnalyzeResponse
```

#### Risk parameters (`_risk_params`)

- Position size: fixed `0.05` lots (configurable)
- Stop loss: `price ± 1.5 × ATR`
- Take profit: `price ± 2.5 × ATR`

#### POST `/analyze` request/response

```jsonc
// Request
{ "symbol": "EURUSD", "price": 1.0850, "news_weight": 0.35 }

// Response (AnalyzeResponse)
{
  "signal": "trade" | "hold",
  "direction": "buy" | "sell" | "hold",
  "price": 1.0850,
  "size": 0.05,
  "stop_loss": 1.0820,
  "take_profit": 1.0900,
  "confidence": 0.67,
  "analysis_text": "…human-readable explanation…",
  "reason_type": "tech_only" | "news_boosted" | "news_suppressed" | "news_only",
  "tech_score": 0.45,
  "news_score": 0.60,
  "news_label": "bullish",
  "news_item_count": 14,
  "top_headlines": ["…", "…"]
}
```

---

### 3.4 `python/mt5_bridge/mt5_client.py` — MT5 Client

**Class:** `MT5Client`

#### Key methods

```python
connect() -> bool
get_price(symbol: str) -> dict   # {"bid": float, "ask": float, "spread": float}
execute_order(symbol, direction, price, size, sl, tp) -> dict
get_closed_trades(since: float) -> list[dict]
```

#### Simulation mode (`MT5_SIMULATE=1`, default on)

- Prices: random walk seeded at 1234 (reproducible). Base prices: EURUSD=1.085, GBPUSD=1.265, USDJPY=149.5, others=1.0.
- Tickets: `SIM-{timestamp_ms}`
- Trades stored in `_sim_trades[]`; returned as closed immediately when `get_closed_trades()` is called.

#### Live MT5 mode (`MT5_SIMULATE=0`)

- Uses `MetaTrader5` Python package (Windows only).
- Order type: `TRADE_ACTION_DEAL`, `ORDER_TIME_GTC`, `ORDER_FILLING_IOC`
- Magic number: `234000`
- Comment tag: `mt5-ai-autotrader`
- **MT5 only runs on Windows.** Docker/Linux deployments must use simulation mode.

---

### 3.5 `python/mt5_bridge/main.py` — MT5 Bridge API

**Framework:** FastAPI. **Port:** 8001.

#### Environment variables

| Variable             | Default | Purpose                                               |
| -------------------- | ------- | ----------------------------------------------------- |
| `MT5_SIMULATE`       | `1`     | `1` = simulation, `0` = live MT5                      |
| `MT5_LOGIN`          | —       | MT5 account number (live only)                        |
| `MT5_PASSWORD`       | —       | MT5 password (live only)                              |
| `MT5_SERVER`         | —       | MT5 broker server (live only)                         |
| `MT5_BRIDGE_API_KEY` | —       | Optional API key for `/execute` (header: `X-API-KEY`) |

#### Endpoints

| Method | Path              | Auth                 | Description                               |
| ------ | ----------------- | -------------------- | ----------------------------------------- |
| GET    | `/price`          | None                 | `?symbol=EURUSD` — current bid/ask/spread |
| POST   | `/execute`        | Optional `X-API-KEY` | Execute trade order                       |
| GET    | `/trades/history` | None                 | `?since=unix_ts` — closed trades          |
| GET    | `/health`         | None                 | Bridge health + simulate flag             |
| WS     | `/ws/price`       | None                 | WebSocket price stream                    |

---

### 3.6 `python/news_service/feeds.py` — News Feed Fetcher

**No external HTTP libraries required** for RSS (uses Python stdlib `urllib`). Uses `httpx` for NewsAPI.

#### RSS feed sources

| Key             | Source                | Category     |
| --------------- | --------------------- | ------------ |
| `yahoo_forex`   | Yahoo Finance Forex   | forex        |
| `yahoo_economy` | Yahoo Finance Economy | economy      |
| `reuters_mkts`  | Reuters Markets       | markets      |
| `investing_fx`  | Investing.com Forex   | forex        |
| `fxstreet`      | FXStreet              | forex        |
| `ecb`           | European Central Bank | central_bank |
| `fed`           | US Federal Reserve    | central_bank |
| `forexfactory`  | ForexFactory          | calendar     |

#### `NewsItem` dataclass

```python
@dataclass
class NewsItem:
    id: str             # SHA-1 of (source + title)
    source: str
    category: str       # "forex" | "economy" | "markets" | "central_bank" | "calendar"
    title: str
    summary: str
    url: str
    published_ts: float # Unix timestamp
    symbols: list[str]  # detected forex symbols e.g. ["EURUSD", "GBPUSD"]
```

#### Symbol detection

Recognises: `EUR/USD`, `EURUSD`, `Euro`, `Dollar`, `Pound`, `Yen`, `Franc`, `Aussie`, `Loonie`, `Kiwi` (case-insensitive regex).

#### Key public function

```python
async def fetch_all_news(
    symbols: list[str] | None,
    max_age_hours: float
) -> list[NewsItem]
```

Fetches all RSS feeds concurrently (asyncio). Deduplicates by `NewsItem.id`. Filters by age and optionally by symbol list.

#### Optional: NewsAPI.org

Set `NEWSAPI_KEY` env var to enable paid NewsAPI.org integration alongside RSS feeds.

---

### 3.7 `python/news_service/sentiment.py` — NLP Sentiment Scorer

#### Backend selection (auto at import time)

```
_BACKEND global: "finbert" | "vader" | "keyword"

Priority:
  1. FinBERT (transformers) — if NEWS_USE_FINBERT != "0" and transformers installed
  2. VADER (vaderSentiment) — lightweight, recommended for development
  3. Keyword fallback — zero-dependency rule-based scorer
```

Force VADER: set `NEWS_USE_FINBERT=0` in env.

#### `SentimentResult` dataclass

```python
@dataclass
class SentimentResult:
    news_id: str
    source: str
    title: str
    published_ts: float
    symbols: list[str]
    category: str
    score: float        # [-1.0, +1.0]
    label: str          # "bullish" | "bearish" | "neutral"
    confidence: float   # [0.0, 1.0]
    backend: str
    rationale: str
```

#### `AggregatedSentiment` dataclass

```python
@dataclass
class AggregatedSentiment:
    symbol: str | None
    score: float          # weighted aggregate score [-1, +1]
    label: str
    confidence: float
    item_count: int
    breakdown: dict       # label → count
    top_headlines: list[str]
    ts: float             # timestamp of aggregation
```

#### Aggregation weights

- **Recency decay:** weight halves every 6 hours (`exp(-age_hours * ln2 / 6)`)
- **Category boost:** `central_bank` and `calendar` items get 1.5× weight
- **Symbol relevance:** item explicitly mentioning the target symbol gets 2× weight

#### Key public functions

```python
score_items(items: list[NewsItem]) -> list[SentimentResult]
aggregate_sentiment(results: list[SentimentResult], symbol: str | None) -> AggregatedSentiment
```

---

### 3.8 `python/news_service/main.py` — News Intelligence API

**Framework:** FastAPI. **Port:** 8002.

#### Environment variables

| Variable               | Default                | Purpose                               |
| ---------------------- | ---------------------- | ------------------------------------- |
| `NEWS_REFRESH_MINUTES` | `15`                   | Background refresh interval           |
| `NEWS_MAX_AGE_HOURS`   | `12`                   | Max age of news items to keep         |
| `NEWS_SYMBOLS`         | `EURUSD,GBPUSD,USDJPY` | Symbols to pre-compute sentiment for  |
| `NEWSAPI_KEY`          | —                      | NewsAPI.org API key (optional)        |
| `NEWS_USE_FINBERT`     | `1`                    | Set to `0` to skip FinBERT, use VADER |

#### In-memory caches

```python
_NEWS_CACHE: list[NewsItem]                   # all fetched items
_SENTIMENT_CACHE: dict[str, AggregatedSentiment]  # keyed by symbol or "ALL"
```

#### Endpoints

| Method | Path                    | Description                                                     |
| ------ | ----------------------- | --------------------------------------------------------------- |
| GET    | `/news/latest`          | `?symbol=&limit=50` — latest news items                         |
| GET    | `/news/sentiment`       | `?symbol=EURUSD&force_refresh=false` — sentiment for one symbol |
| POST   | `/news/sentiment/batch` | Body: `["EURUSD","GBPUSD"]` — bulk sentiment                    |
| GET    | `/health`               | Service status, backend, cache info                             |

---

### 3.9 `public/executions.html` — Trading Dashboard

Single-page HTML application served via `GET /ui` on the Bun orchestrator.

**Features:**

- Stats cards: total trades, win rate (%), gross PnL
- Per-symbol news sentiment cards: score bar (colour-coded), bullish/bearish/neutral badge, top 3 headlines
- Live execution table: ticket, symbol, direction, price, size, PnL (colour-coded), SL/TP, timestamp
- Start / Stop buttons (POST /start, POST /stop)
- Real-time updates via SSE (`/events`) — no polling needed after initial load

**Data dependencies:** Bun orchestrator must be running on port 3000.

---

### 3.10 `mql5/bridge_ea.mq5` — MetaTrader 5 Expert Advisor

**Language:** MQL5. **Purpose:** Optional — lets MT5 charts independently POST trade signals to the MT5 Bridge.

**Input parameters:**
| Parameter | Default | Purpose |
|---|---|---|
| `BridgeUrl` | `http://localhost:8001/execute` | MT5 Bridge endpoint |
| `LotSize` | `0.01` | Trade size |
| `Direction` | `"buy"` | `"buy"` or `"sell"` |
| `ApiKey` | `""` | Optional `X-API-KEY` header value |
| `TimeoutMs` | `10000` | WebRequest timeout |

**Setup requirement:** In MT5 → Tools → Options → Expert Advisors, add `http://localhost:8001` to the allowed URLs list.

**Note:** This EA fires once per chart attach (one signal). It is a bridge demonstration, not a full autonomous strategy. The main AI-driven loop lives in the Bun orchestrator.

---

## 4. Complete Data Flow

### 4.1 Trading Loop (every `marketPollMs` ms)

```
Bun: tradingLoopOnce()
  │
  ├─ GET :8001/price?symbol=EURUSD
  │     MT5Bridge returns {bid, ask, spread}
  │
  ├─ POST :8000/analyze  {symbol, price, news_weight}
  │     AI Service:
  │       ├─ append price to price_history[symbol]
  │       ├─ technical_score()  ← SMA5/20, RSI, MACD, BB, ATR
  │       ├─ get_news_sentiment() ← GET :8002/news/sentiment?symbol= (5-min cache)
  │       └─ fuse_signals() → AnalyzeResponse
  │     returns {signal, direction, confidence, stop_loss, take_profit, …}
  │
  ├─ if signal == "trade":
  │     POST :8001/execute {symbol, direction, price, size, stop_loss, take_profit}
  │     MT5Bridge → MT5Client.execute_order() → ticket
  │     Bun: store in trackedOpenTrades, broadcastExec()
  │
  └─ GET :8001/trades/history?since=…
        reconcile trackedOpenTrades → update PnL, remove closed, update stats
```

### 4.2 News Intelligence Loop (every `newsPollMs` ms)

```
Bun: pollNewsSentiment()
  │
  └─ for each sym in config.watchSymbols:
        GET :8002/news/sentiment?symbol=sym
          News Service:
            ├─ _NEWS_CACHE → score_items() → aggregate_sentiment()
            └─ returns AggregatedSentiment
        Bun: newsSentimentCache.set(sym, sentiment)
        Bun: broadcastNews(sym, sentiment)  → SSE to all UI clients
```

### 4.3 News Refresh Background Task (in news_service, every `NEWS_REFRESH_MINUTES` min)

```
_background_loop()
  │
  ├─ fetch_all_news()  ← 8 RSS feeds + optional NewsAPI concurrently
  ├─ score_items()     ← FinBERT / VADER / keyword per NewsItem
  └─ aggregate_sentiment() per watched symbol + "ALL"
       (recency decay + category + symbol-relevance weights)
```

---

## 5. Environment Variables Reference

### Bun Orchestrator

All config in `config.json`. No env vars for business logic.

### Python Services — `python/.env` (gitignored; copy from `python/.env.example`)

```bash
# ── MT5 Bridge (:8001) ─────────────────────────
MT5_SIMULATE=1          # 1=simulation (default), 0=live MT5 (Windows only)
MT5_LOGIN=              # MT5 account number
MT5_PASSWORD=           # MT5 password
MT5_SERVER=             # MT5 broker server
MT5_BRIDGE_API_KEY=     # Optional X-API-KEY for /execute endpoint

# ── AI Service (:8000) ─────────────────────────
NEWS_SERVICE_URL=http://localhost:8002
NEWS_WEIGHT=0.35        # 0.0–1.0; overridden per-request by Bun's newsWeightInAI
MIN_CONFIDENCE_TRADE=0.52
HISTORY_SIZE=120
NEWS_CACHE_TTL_S=300

# ── News Intelligence Service (:8002) ──────────
NEWS_REFRESH_MINUTES=15
NEWS_MAX_AGE_HOURS=12
NEWS_SYMBOLS=EURUSD,GBPUSD,USDJPY
NEWS_USE_FINBERT=1      # Set 0 to skip FinBERT, use VADER (faster, less accurate)
NEWSAPI_KEY=            # Optional: NewsAPI.org paid key for extra news sources
```

---

## 6. Dependency & Runtime Rules

### Python

- **Python 3.10+** required (uses `X | Y` union type hints)
- **Install:** `pip install -r python/requirements.txt`
  - For low-RAM/CI: `pip install -r python/requirements.txt --extra-index-url ... ` omitting torch/transformers, or set `NEWS_USE_FINBERT=0`
  - `MetaTrader5` package is **commented out** in `requirements.txt` — install manually on Windows if using live mode
- **Start all Python services:** `npm run start:all` (uses `concurrently`)
- **Linting/typing:** Use `ruff` or `flake8`; pydantic v2 models throughout

### Bun / TypeScript

- **Bun ≥ 1.0** required
- Do NOT use Node.js-specific globals (`require`, `process.env` for config, `fs`, `http` module)
- Use `fetch()` for all HTTP requests (built into Bun)
- Use `Bun.serve()` for the HTTP server
- Import `config.json` via ESM `import` with `assert { type: "json" }` or fetch fallback
- SSE: Bun's `ReadableStream` with `TextEncoder` — the current pattern in `index.ts` is canonical

### Docker

- Orchestrator uses `oven/bun:1` image
- Python services use `python:3.11-slim`
- All inter-service URLs in Docker mode: `http://ai-service:8000`, `http://mt5-bridge:8001`, `http://news-service:8002` (service names from `docker-compose.yml`)
- MT5 live mode NOT supported in Docker — keep `MT5_SIMULATE=1`

---

## 7. Coding Conventions

### Python FastAPI Services

```python
# 1. Use pydantic v2 BaseModel for all request/response bodies
# 2. Async endpoints preferred (async def); sync only for CPU-bound code
# 3. Use python-dotenv for all config; call load_dotenv() at module top
# 4. Use dataclasses for internal data transfer (NewsItem, SentimentResult)
# 5. Use pydantic BaseModel for API-facing I/O (response_model=...)
# 6. Service-level in-memory cache: module-level dicts/lists, protected by asyncio.Lock
# 7. No database — all state is in-memory (intentional for v0.x)
# 8. Startup tasks: use @app.on_event("startup") → asyncio.create_task()
# 9. Error handling: try/except in background tasks, return {"ok": false, "error": ...}
#    in HTTP handlers
# 10. Imports from sibling modules: relative imports (from .feeds import ...)
```

### Bun TypeScript

```typescript
// 1. All config from config.json — no process.env for business config
// 2. All HTTP calls: native fetch(), async/await
// 3. State: module-level variables (no classes needed)
// 4. SSE: add client writer to clients Set; write "data: JSON\n\n" format
// 5. Structured logging: log() helper → console.log with ISO timestamp
// 6. Route matching: if/else chain in handleRequest() — keep alphabetical by path
// 7. Error responses: { ok: false, error: string } JSON with appropriate HTTP status
// 8. TypeScript: define interfaces/types at top of file (Config, Execution, Stats, etc.)
```

### MQL5

```cpp
// 1. Use WebRequest() for all HTTP calls
// 2. Always check GetLastError() after WebRequest
// 3. Add allowed URL in MT5 Options before testing
// 4. Keep EA parameters as input variables (not hardcoded)
```

---

## 8. How to Add New Features

### Add a new technical indicator

1. Edit `python/ai_service/main.py`
2. Add a pure numpy function: `def my_indicator(prices: np.ndarray) -> float`
3. Call it inside `technical_score()` and contribute to `score` / `confidence`
4. Update `analysis_text` to mention the new indicator
5. No schema changes needed if score/confidence/explanation remain the output

### Add a new news RSS feed

1. Edit `python/news_service/feeds.py`
2. Add a new entry to the `RSS_FEEDS` dict: `"my_feed": ("https://…/rss", "category")`
3. The `fetch_all_news()` function automatically iterates all keys — no other changes needed

### Add a new Bun endpoint

1. Edit `bun-server/index.ts`
2. Add a new `if (url.pathname === '/my-path' && req.method === 'GET')` block inside `handleRequest()`
3. Keep the route check before the default fallback return
4. Maintain alphabetical order for readability

### Add a new Python FastAPI endpoint

1. Add a pydantic response model at the top of the relevant `main.py`
2. Add `@app.get("/my-endpoint", response_model=MyResponse)` decorated async function
3. Use `Query(...)` for query params, `Body(...)` or pydantic model for POST body

### Add a new watched symbol

1. Add to `config.json` → `watchSymbols` array
2. Add to `python/.env` → `NEWS_SYMBOLS`
3. No code changes needed — all loops iterate these lists dynamically

### Switch from simulation to live MT5

1. Set `MT5_SIMULATE=0` in `python/.env`
2. Set `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`
3. Run on **Windows** with MT5 installed
4. Optionally set `MT5_BRIDGE_API_KEY` for `/execute` auth

---

## 9. What NOT to Do

| ❌ Don't                                                      | ✅ Instead                                                                 |
| ------------------------------------------------------------- | -------------------------------------------------------------------------- |
| Hardcode credentials, API keys, or passwords anywhere in code | Use `python/.env` (gitignored) or Docker secrets                           |
| Add inter-service logic to the wrong service                  | AI = signals; MT5Bridge = order execution; News = NLP; Bun = orchestration |
| Use `pandas` or `scipy` in the AI service                     | Use `numpy` only (keeps image slim)                                        |
| Import `MetaTrader5` unconditionally                          | Guard with `try/except ImportError` (already done in `mt5_client.py`)      |
| Use blocking `requests` in async FastAPI endpoints            | Use `httpx.AsyncClient()` for all async HTTP                               |
| Store secrets in `config.json`                                | `config.json` is version-controlled — keep it non-secret                   |
| Run live MT5 mode in Docker/Linux                             | MT5 Python API is Windows-only; keep `MT5_SIMULATE=1` in Docker            |
| Break the SSE `data: JSON\n\n` format                         | SSE clients in the UI parse exactly this format                            |
| Remove `_REFRESH_LOCK` in news_service                        | It prevents concurrent cache writes from multiple requests                 |
| Add pandas/sklearn to news_service                            | Sentiment scoring is intentionally self-contained                          |

---

## 10. Project File Map

```
mt5-ai-autotrader/
├── .github/
│   └── copilot-instructions.md   ← THIS FILE
├── .gitignore
├── LICENSE
├── README.md
├── config.json                   ← Bun orchestrator tunables
├── package.json                  ← npm scripts (start:bun, start:ai, etc.)
├── docker-compose.yml            ← 4-service Docker setup
├── bun-server/
│   └── index.ts                  ← Main orchestrator (371 lines)
├── mql5/
│   ├── bridge_ea.mq5             ← Optional MQL5 Expert Advisor
│   └── README.md
├── public/
│   └── executions.html           ← Single-page trading dashboard
└── python/
    ├── .env                      ← GITIGNORED — actual secrets
    ├── .env.example              ← Template for .env
    ├── requirements.txt
    ├── ai_service/
    │   └── main.py               ← Signal generation (5 indicators + news fusion)
    ├── mt5_bridge/
    │   ├── main.py               ← FastAPI wrapper
    │   └── mt5_client.py         ← MT5 connection + simulation fallback
    └── news_service/
        ├── __init__.py
        ├── feeds.py              ← RSS + NewsAPI fetcher
        ├── sentiment.py          ← FinBERT / VADER / keyword scorer
        └── main.py               ← FastAPI wrapper + background refresh
```

---

## 11. Running the Project

### Development (local, no Docker)

```powershell
# Install Python deps
npm run install:py          # full (includes torch/transformers ~3GB)
npm run install:py:light    # lightweight (VADER only, no FinBERT)

# Start all 4 services concurrently
npm run start:all

# Or start individually
npm run start:news   # news service :8002 (start first, AI depends on it)
npm run start:ai     # AI service :8000
npm run start:mt5    # MT5 bridge :8001
npm run start:bun    # Bun orchestrator :3000
```

### Docker

```powershell
docker-compose up --build
```

### Dashboard

Open `http://localhost:3000/ui` after all services are running.

---

## 12. Testing Approach

- **Simulation mode is always on by default** — no MT5 installation needed for development
- Test new indicators by running `npm run start:ai` and posting to `POST http://localhost:8000/analyze`
- Test news feeds by running `npm run start:news` and hitting `GET http://localhost:8002/news/latest`
- Test sentiment by `GET http://localhost:8002/news/sentiment?symbol=EURUSD`
- Test full loop by running `npm run start:all` → open dashboard → click Start
- No automated test suite exists yet — integration tests via manual HTTP calls recommended before adding one

---

_Last updated: v0.2.0 — covers news intelligence service, 5-indicator AI, signal fusion, and full SSE dashboard._
