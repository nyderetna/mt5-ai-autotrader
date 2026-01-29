from fastapi import FastAPI
from pydantic import BaseModel
from typing import Optional
import numpy as np
import time

app = FastAPI(title="AI/ML Service - mt5-ai-autotrader")


class Market(BaseModel):
    symbol: str
    price: float
    ts: Optional[float]


class AnalyzeRequest(BaseModel):
    market: Market
    state: Optional[dict]


class AnalyzeResponse(BaseModel):
    signal: str
    direction: Optional[str]
    price: Optional[float]
    size: Optional[float]
    stop_loss: Optional[float]
    confidence: Optional[float]
    # human-readable analysis / explanation of the decision
    analysis_text: Optional[str]
    # a short tag indicating whether the explanation is technical or economic
    reason_type: Optional[str]


# in-memory price history per-symbol (very small demo)
HISTORY = {}


def simple_signal(symbol: str, price: float):
    hist = HISTORY.setdefault(symbol, [])
    hist.append(price)
    if len(hist) > 32:
        hist.pop(0)

    arr = np.array(hist)
    sma_short = arr[-5:].mean() if len(arr) >= 5 else arr.mean()
    sma_long = arr.mean()

    # simple crossover logic
    if sma_short > sma_long * 1.0002 and len(arr) >= 5:
        return dict(
            signal='trade', direction='buy', price=price * 1.0001, size=0.05, stop_loss=price * 0.997, confidence=0.6,
            analysis_text=f'short-average ({sma_short:.5f}) above long-average ({sma_long:.5f}) — momentum skew to the upside',
            reason_type='technical'
        )
    if sma_short < sma_long * 0.9998 and len(arr) >= 5:
        return dict(
            signal='trade', direction='sell', price=price * 0.9999, size=0.05, stop_loss=price * 1.003, confidence=0.6,
            analysis_text=f'short-average ({sma_short:.5f}) below long-average ({sma_long:.5f}) — momentum skew to the downside',
            reason_type='technical'
        )
    # no trade: provide a short analysis to help audit or downstream UI
    return dict(signal='hold', analysis_text='no meaningful short-term momentum detected', reason_type='technical')


@app.post('/analyze', response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest):
    """Receive market data and return a decision.

    This endpoint is intentionally simple and synchronous to keep the
    orchestration easy to follow. Replace with model serving as needed.
    """
    market = req.market
    # lightweight analysis
    out = simple_signal(market.symbol, market.price)
    return out


@app.get('/health')
async def health():
    return { 'ok': True, 'ts': time.time() }
