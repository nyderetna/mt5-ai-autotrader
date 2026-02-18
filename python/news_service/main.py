"""
News Intelligence FastAPI Service
==================================
Exposes endpoints:
  GET  /news/latest          — raw news items (optionally filtered by symbol)
  GET  /news/sentiment       — aggregated sentiment for one or many symbols
  POST /news/sentiment/batch — bulk sentiment for multiple symbols at once
  GET  /health               — service health + backend info

News is refreshed in the background every NEWS_REFRESH_MINUTES (default 15).
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Dict, List, Optional

from fastapi import FastAPI, Query
from pydantic import BaseModel

from .feeds import NewsItem, fetch_all_news
from .sentiment import (
    AggregatedSentiment,
    SentimentResult,
    _BACKEND,
    aggregate_sentiment,
    score_items,
)

app = FastAPI(title="News Intelligence Service — mt5-ai-autotrader")

# ---------------------------------------------------------------------------
# In-memory cache
# ---------------------------------------------------------------------------
_NEWS_CACHE: List[NewsItem] = []
_SENTIMENT_CACHE: Dict[str, AggregatedSentiment] = {}   # keyed by symbol (or "ALL")
_LAST_REFRESH: float = 0.0
_REFRESH_LOCK = asyncio.Lock()

NEWS_REFRESH_MINUTES = float(os.getenv("NEWS_REFRESH_MINUTES", "15"))
NEWS_MAX_AGE_HOURS   = float(os.getenv("NEWS_MAX_AGE_HOURS", "12"))
NEWS_SYMBOLS         = [s.strip() for s in os.getenv("NEWS_SYMBOLS", "EURUSD,GBPUSD,USDJPY").split(",") if s.strip()]


# ---------------------------------------------------------------------------
# Background refresh task
# ---------------------------------------------------------------------------

async def _do_refresh():
    global _NEWS_CACHE, _SENTIMENT_CACHE, _LAST_REFRESH
    async with _REFRESH_LOCK:
        try:
            print("[news-service] refreshing news feeds …")
            items = await fetch_all_news(symbols=None, max_age_hours=NEWS_MAX_AGE_HOURS)
            scored = score_items(items)
            _NEWS_CACHE = items
            # rebuild sentiment for each watched symbol + overall
            new_cache: Dict[str, AggregatedSentiment] = {}
            new_cache["ALL"] = aggregate_sentiment(scored, symbol=None)
            for sym in NEWS_SYMBOLS:
                sym_items = [r for r in scored if not r.symbols or sym.upper() in [s.upper() for s in r.symbols]]
                new_cache[sym.upper()] = aggregate_sentiment(sym_items, symbol=sym)
            _SENTIMENT_CACHE = new_cache
            _LAST_REFRESH = time.time()
            print(f"[news-service] refresh done: {len(items)} items, backends={_BACKEND}")
        except Exception as exc:
            print(f"[news-service] refresh error: {exc}")


async def _background_loop():
    while True:
        await _do_refresh()
        await asyncio.sleep(NEWS_REFRESH_MINUTES * 60)


@app.on_event("startup")
async def startup():
    asyncio.create_task(_background_loop())


# ---------------------------------------------------------------------------
# Pydantic response models
# ---------------------------------------------------------------------------

class NewsItemOut(BaseModel):
    id: str
    source: str
    category: str
    title: str
    summary: str
    url: str
    published_ts: float
    symbols: List[str]


class SentimentResultOut(BaseModel):
    news_id: str
    source: str
    title: str
    published_ts: float
    symbols: List[str]
    category: str
    score: float
    label: str
    confidence: float
    backend: str
    rationale: str


class AggregatedSentimentOut(BaseModel):
    symbol: Optional[str]
    score: float
    label: str
    confidence: float
    item_count: int
    breakdown: dict
    top_headlines: List[str]
    ts: float


class SentimentResponse(BaseModel):
    ok: bool
    cached: bool
    last_refresh_ts: float
    sentiment: AggregatedSentimentOut


class BatchSentimentResponse(BaseModel):
    ok: bool
    last_refresh_ts: float
    sentiments: Dict[str, AggregatedSentimentOut]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/news/latest", response_model=List[NewsItemOut])
async def latest_news(
    symbol: Optional[str] = Query(None, description="Filter by forex symbol e.g. EURUSD"),
    limit: int = Query(50, ge=1, le=200),
):
    """Return the latest cached news items."""
    if not _NEWS_CACHE:
        # trigger a synchronous refresh if cache is empty
        await _do_refresh()

    items = _NEWS_CACHE
    if symbol:
        sym_up = symbol.upper()
        items = [i for i in items if not i.symbols or sym_up in [s.upper() for s in i.symbols]]
    return [
        NewsItemOut(
            id=i.id, source=i.source, category=i.category,
            title=i.title, summary=i.summary, url=i.url,
            published_ts=i.published_ts, symbols=i.symbols,
        )
        for i in items[:limit]
    ]


@app.get("/news/sentiment", response_model=SentimentResponse)
async def get_sentiment(
    symbol: str = Query("EURUSD", description="Forex symbol e.g. EURUSD"),
    force_refresh: bool = Query(False),
):
    """Return aggregated sentiment for the requested symbol."""
    if force_refresh or not _SENTIMENT_CACHE:
        await _do_refresh()

    sym_up = symbol.upper()
    cached = sym_up in _SENTIMENT_CACHE
    agg = _SENTIMENT_CACHE.get(sym_up) or _SENTIMENT_CACHE.get("ALL")

    if agg is None:
        # last-resort: compute now
        items = await fetch_all_news(symbols=[symbol], max_age_hours=NEWS_MAX_AGE_HOURS)
        scored = score_items(items)
        agg = aggregate_sentiment(scored, symbol=symbol)

    return SentimentResponse(
        ok=True,
        cached=cached,
        last_refresh_ts=_LAST_REFRESH,
        sentiment=AggregatedSentimentOut(
            symbol=agg.symbol,
            score=agg.score,
            label=agg.label,
            confidence=agg.confidence,
            item_count=agg.item_count,
            breakdown=agg.breakdown,
            top_headlines=agg.top_headlines,
            ts=agg.ts,
        ),
    )


@app.post("/news/sentiment/batch", response_model=BatchSentimentResponse)
async def batch_sentiment(symbols: List[str]):
    """Return aggregated sentiment for a list of symbols."""
    if not _SENTIMENT_CACHE:
        await _do_refresh()

    out: Dict[str, AggregatedSentimentOut] = {}
    for sym in symbols:
        sym_up = sym.upper()
        agg = _SENTIMENT_CACHE.get(sym_up) or _SENTIMENT_CACHE.get("ALL")
        if agg is None:
            items = await fetch_all_news(symbols=[sym], max_age_hours=NEWS_MAX_AGE_HOURS)
            scored = score_items(items)
            agg = aggregate_sentiment(scored, symbol=sym)
        out[sym_up] = AggregatedSentimentOut(
            symbol=agg.symbol,
            score=agg.score,
            label=agg.label,
            confidence=agg.confidence,
            item_count=agg.item_count,
            breakdown=agg.breakdown,
            top_headlines=agg.top_headlines,
            ts=agg.ts,
        )
    return BatchSentimentResponse(ok=True, last_refresh_ts=_LAST_REFRESH, sentiments=out)


@app.get("/health")
async def health():
    return {
        "ok": True,
        "ts": time.time(),
        "backend": _BACKEND,
        "cached_items": len(_NEWS_CACHE),
        "last_refresh_ts": _LAST_REFRESH,
        "symbols": NEWS_SYMBOLS,
    }
