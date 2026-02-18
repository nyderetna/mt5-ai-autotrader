"""
Enhanced AI/ML Service — mt5-ai-autotrader
==========================================
Combines:
  1. Technical indicators  (SMA crossover, RSI, MACD, Bollinger Bands, ATR)
  2. News / economic sentiment  (from the News Intelligence Service at NEWS_SERVICE_URL)
  3. Confidence-weighted signal fusion

POST /analyze   — main signal endpoint (called by Bun orchestrator)
GET  /health    — health check
"""

from __future__ import annotations

import os
import time
from collections import deque
from typing import Deque, Dict, Optional

import httpx
import numpy as np
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="AI/ML Service — mt5-ai-autotrader")

# ─────────────────────────────────────────────────────────────
# Configuration (env vars / defaults)
# ─────────────────────────────────────────────────────────────
NEWS_SERVICE_URL     = os.getenv("NEWS_SERVICE_URL",  "http://localhost:8002")
NEWS_WEIGHT          = float(os.getenv("NEWS_WEIGHT",   "0.35"))   # 0 → pure technical
TECH_WEIGHT          = 1.0 - NEWS_WEIGHT
MIN_CONFIDENCE_TRADE = float(os.getenv("MIN_CONFIDENCE_TRADE", "0.52"))
HISTORY_SIZE         = int(os.getenv("HISTORY_SIZE",   "120"))
NEWS_CACHE_TTL_S     = float(os.getenv("NEWS_CACHE_TTL_S", "300"))

# ─────────────────────────────────────────────────────────────
# In-memory state
# ─────────────────────────────────────────────────────────────
PRICE_HISTORY: Dict[str, Deque[float]] = {}
NEWS_CACHE: Dict[str, dict] = {}

# ─────────────────────────────────────────────────────────────
# Pydantic models
# ─────────────────────────────────────────────────────────────
class Market(BaseModel):
    symbol: str
    price: float
    ts: Optional[float] = None


class AnalyzeRequest(BaseModel):
    market: Market
    state: Optional[dict] = None


class AnalyzeResponse(BaseModel):
    signal: str
    direction: Optional[str] = None
    price: Optional[float] = None
    size: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    confidence: Optional[float] = None
    analysis_text: Optional[str] = None
    reason_type: Optional[str] = None
    tech_score: Optional[float] = None
    news_score: Optional[float] = None
    news_label: Optional[str] = None
    news_item_count: Optional[int] = None
    top_headlines: Optional[list] = None


# ─────────────────────────────────────────────────────────────
# Technical Indicator helpers (numpy-only, no pandas)
# ─────────────────────────────────────────────────────────────

def _sma(arr: np.ndarray, n: int) -> float:
    return float(arr[-n:].mean()) if len(arr) >= n else float(arr.mean())


def _ema(arr: np.ndarray, span: int) -> np.ndarray:
    alpha = 2.0 / (span + 1)
    ema = np.empty_like(arr)
    ema[0] = arr[0]
    for i in range(1, len(arr)):
        ema[i] = alpha * arr[i] + (1.0 - alpha) * ema[i - 1]
    return ema


def _rsi(arr: np.ndarray, period: int = 14) -> float:
    if len(arr) < period + 1:
        return 50.0
    deltas = np.diff(arr[-(period + 1):])
    gains  = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = gains.mean()
    avg_loss = losses.mean() or 1e-10
    rs = avg_gain / avg_loss
    return float(100.0 - 100.0 / (1.0 + rs))


def _macd(arr: np.ndarray, fast: int = 12, slow: int = 26, signal_span: int = 9) -> tuple[float, float]:
    """Return (macd_line, signal_line) normalised by price."""
    if len(arr) < slow + signal_span:
        return 0.0, 0.0
    ema_fast  = _ema(arr, fast)
    ema_slow  = _ema(arr, slow)
    macd_line = ema_fast - ema_slow
    sig_line  = _ema(macd_line, signal_span)
    norm      = arr[-1] if arr[-1] != 0 else 1.0
    return float(macd_line[-1] / norm), float(sig_line[-1] / norm)


def _bollinger(arr: np.ndarray, n: int = 20, k: float = 2.0) -> tuple[float, float, float]:
    if len(arr) < n:
        return 0.0, 0.0, 0.0
    window = arr[-n:]
    mid = window.mean()
    std = window.std()
    return float(mid + k * std), float(mid), float(mid - k * std)


def _atr(arr: np.ndarray, period: int = 14) -> float:
    if len(arr) < period + 1:
        return float(arr.std()) if len(arr) > 1 else 0.0
    return float(np.abs(np.diff(arr[-(period + 1):])).mean())


def technical_score(symbol: str, price: float) -> tuple[float, float, str]:
    """Compute normalised technical score [-1, +1]. Returns (score, confidence, explanation)."""
    hist = PRICE_HISTORY.setdefault(symbol, deque(maxlen=HISTORY_SIZE))
    hist.append(price)
    arr = np.array(hist)

    if len(arr) < 10:
        return 0.0, 0.0, "insufficient price history"

    signals: list[float] = []
    notes: list[str] = []

    # SMA crossover
    sma5, sma20 = _sma(arr, 5), _sma(arr, 20)
    if sma20 != 0:
        diff  = (sma5 - sma20) / sma20
        sig   = max(-1.0, min(1.0, diff * 500))
        signals.append(sig * 0.25)
        notes.append(f"SMA5={sma5:.5f}/SMA20={sma20:.5f}({'▲' if sig > 0 else '▼'})")

    # RSI
    rsi = _rsi(arr, 14)
    if rsi < 30:
        signals.append((1.0 - rsi / 30) * 0.25)
        notes.append(f"RSI={rsi:.1f}(oversold)")
    elif rsi > 70:
        signals.append(-((rsi - 70) / 30) * 0.25)
        notes.append(f"RSI={rsi:.1f}(overbought)")
    else:
        signals.append(((rsi - 50) / 50) * 0.025)
        notes.append(f"RSI={rsi:.1f}(neutral)")

    # MACD histogram
    macd_val, sig_val = _macd(arr)
    cross = macd_val - sig_val
    macd_sig = max(-1.0, min(1.0, cross * 2000))
    signals.append(macd_sig * 0.25)
    notes.append(f"MACD_cross={cross*1e4:+.2f}e-4({'▲' if macd_sig > 0 else '▼'})")

    # Bollinger Band mean-reversion
    if len(arr) >= 20:
        upper, mid, lower = _bollinger(arr, 20)
        band_range = upper - lower
        if band_range > 0:
            pos    = (price - mid) / (band_range / 2)
            bb_sig = max(-1.0, min(1.0, -pos * 0.5))
            signals.append(bb_sig * 0.25)
            notes.append(f"BB_pos={pos:+.2f}")

    raw_score = max(-1.0, min(1.0, float(np.sum(signals))))
    conf = max(0.2, min(0.9, 1.0 - float(np.std(signals)) / (float(np.mean(np.abs(signals))) + 1e-8))) if len(signals) > 1 else 0.4
    return raw_score, conf, " | ".join(notes)


# ─────────────────────────────────────────────────────────────
# News sentiment fetcher (cached)
# ─────────────────────────────────────────────────────────────

async def get_news_sentiment(symbol: str) -> dict:
    cached = NEWS_CACHE.get(symbol.upper())
    if cached and (time.time() - cached.get("ts", 0)) < NEWS_CACHE_TTL_S:
        return cached
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{NEWS_SERVICE_URL}/news/sentiment?symbol={symbol}", timeout=5.0)
            if resp.status_code == 200:
                sent = resp.json().get("sentiment", {})
                result = {
                    "score":        float(sent.get("score", 0.0)),
                    "label":        sent.get("label", "neutral"),
                    "confidence":   float(sent.get("confidence", 0.5)),
                    "item_count":   int(sent.get("item_count", 0)),
                    "top_headlines": sent.get("top_headlines", []),
                    "ts":           time.time(),
                    "available":    True,
                }
                NEWS_CACHE[symbol.upper()] = result
                return result
    except Exception as exc:
        print(f"[ai-service] news fetch failed ({symbol}): {exc}")
    fallback = {"score": 0.0, "label": "neutral", "confidence": 0.3,
                "item_count": 0, "top_headlines": [], "ts": time.time(), "available": False}
    NEWS_CACHE[symbol.upper()] = fallback
    return fallback


# ─────────────────────────────────────────────────────────────
# Signal fusion
# ─────────────────────────────────────────────────────────────

def _risk_params(direction: str, price: float, atr: float) -> tuple[float, float, float]:
    if atr <= 0:
        atr = price * 0.0005
    if direction == "buy":
        return 0.05, round(price - atr * 1.5, 5), round(price + atr * 2.5, 5)
    return 0.05, round(price + atr * 1.5, 5), round(price - atr * 2.5, 5)


def fuse_signals(symbol, price, tech_sc, tech_conf, tech_note,
                 news_sc, news_conf, news_label, news_item_count, news_headlines) -> dict:
    eff_tech_w = 1.0 if news_item_count == 0 else TECH_WEIGHT
    eff_news_w = 0.0 if news_item_count == 0 else NEWS_WEIGHT

    combined = max(-1.0, min(1.0, eff_tech_w * tech_sc + eff_news_w * news_sc))
    combined_conf = eff_tech_w * tech_conf + eff_news_w * news_conf
    direction = "buy" if combined > 0 else ("sell" if combined < 0 else None)
    emit = abs(combined) > 0.05 and combined_conf >= MIN_CONFIDENCE_TRADE and direction

    arr  = np.array(PRICE_HISTORY.get(symbol, [price]))
    size, sl, tp = _risk_params(direction or "buy", price, _atr(arr))

    news_part = ""
    if news_item_count > 0:
        hl = f"'{news_headlines[0][:80]}'" if news_headlines else "—"
        news_part = f" | News({news_item_count} items, {news_label}, {news_sc:+.3f}): {hl}"

    analysis = (f"Tech[{tech_note}] score={tech_sc:+.3f}, conf={tech_conf:.2f}"
                f"{news_part} → Combined={combined:+.3f} "
                f"{'TRADE ' + (direction or '').upper() if emit else 'HOLD'}")

    base = dict(
        analysis_text=analysis,
        reason_type="technical+news" if news_item_count > 0 else "technical",
        tech_score=round(tech_sc, 4),
        news_score=round(news_sc, 4),
        news_label=news_label,
        news_item_count=news_item_count,
        top_headlines=news_headlines[:3],
        confidence=round(combined_conf, 4),
    )

    if emit:
        return {**base, "signal": "trade", "direction": direction,
                "price": round(price * (1.0001 if direction == "buy" else 0.9999), 5),
                "size": size, "stop_loss": sl, "take_profit": tp}
    return {**base, "signal": "hold"}


# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest):
    """Receive market data and return a combined technical + news decision."""
    symbol, price = req.market.symbol, req.market.price
    tech_sc, tech_conf, tech_note = technical_score(symbol, price)
    news = await get_news_sentiment(symbol)
    return fuse_signals(symbol, price, tech_sc, tech_conf, tech_note,
                        news["score"], news["confidence"], news["label"],
                        news["item_count"], news["top_headlines"])


@app.get("/health")
async def health():
    news_ok = False
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{NEWS_SERVICE_URL}/health", timeout=2.0)
            news_ok = r.status_code == 200
    except Exception:
        pass
    return {
        "ok": True, "ts": time.time(),
        "news_service_reachable": news_ok,
        "news_service_url": NEWS_SERVICE_URL,
        "tech_weight": TECH_WEIGHT,
        "news_weight": NEWS_WEIGHT,
        "min_confidence_trade": MIN_CONFIDENCE_TRADE,
        "symbols_in_cache": list(NEWS_CACHE.keys()),
    }
