from fastapi import FastAPI, WebSocket, Request
from fastapi.responses import JSONResponse
import os
import asyncio
from pydantic import BaseModel
from typing import Optional
import time
from .mt5_client import MT5Client

app = FastAPI(title='MT5 Bridge - mt5-ai-autotrader')
# Let MT5Client decide simulation mode from environment (MT5_SIMULATE) or package availability
client = MT5Client()
client.connect()

# API key for incoming EA requests. If set, /execute requires this key in X-API-KEY header.
BRIDGE_API_KEY = os.getenv('MT5_BRIDGE_API_KEY')


@app.on_event('startup')
async def on_startup():
    # Log startup configuration for easier debugging in uvicorn output
    try:
        mode = 'SIMULATION' if client.simulate else 'LIVE'
        connected = client.connected
        print(f"[mt5-bridge] startup mode={mode}, connected={connected}")
        if not client.simulate and not connected:
            # attempt a reconnect
            ok = client.connect()
            print(f"[mt5-bridge] reconnect attempt result: {ok}")
    except Exception as e:
        print(f"[mt5-bridge] startup error: {e}")


class PriceResponse(BaseModel):
    symbol: str
    price: float
    ts: float


class ExecRequest(BaseModel):
    symbol: str
    direction: str
    price: float
    size: float


class ExecResponse(BaseModel):
    ticket: str
    symbol: str
    direction: str
    price: float
    size: float
    status: str
    ts: float


@app.get('/price', response_model=PriceResponse)
async def price(symbol: Optional[str] = 'EURUSD'):
    try:
        p = client.get_price(symbol)
        return PriceResponse(**p)
    except Exception as e:
        return JSONResponse(status_code=404, content={ 'ok': False, 'error': str(e) })


@app.post('/execute')
async def execute(req: ExecRequest, request: Request):
    # If BRIDGE_API_KEY is set, require X-API-KEY header to match
    if BRIDGE_API_KEY:
        header_key = request.headers.get('x-api-key')
        if not header_key or header_key != BRIDGE_API_KEY:
            return JSONResponse(status_code=401, content={'ok': False, 'error': 'missing or invalid api key'})

    # forward optional fields if provided
    try:
        r = client.execute_order(req.symbol, req.direction, req.price, req.size)
        # ensure the response is JSON-serializable
        def safe_serialize(obj):
            if obj is None:
                return None
            if isinstance(obj, dict):
                return obj
            try:
                return dict(obj)
            except Exception:
                try:
                    return vars(obj)
                except Exception:
                    return { 'raw': str(obj) }

        return JSONResponse(status_code=200, content={ 'ok': True, 'result': safe_serialize(r) })
    except Exception as e:
        return JSONResponse(status_code=500, content={ 'ok': False, 'error': str(e) })


@app.get('/trades/history')
async def trades_history(since: Optional[float] = None):
    """Return closed trades since the optional unix timestamp (seconds)."""
    try:
        closed = client.get_closed_trades(since)
        return { 'ok': True, 'trades': closed }
    except Exception as e:
        return JSONResponse(status_code=500, content={ 'ok': False, 'error': str(e) })


@app.get('/health')
async def health():
    return { 'ok': True, 'ts': time.time(), 'simulate': client.simulate, 'connected': client.connected }


@app.websocket('/ws/price')
async def ws_price(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            try:
                p = client.get_price('EURUSD')
                await ws.send_json(p)
            except Exception as e:
                await ws.send_json({ 'ok': False, 'error': str(e) })
            await asyncio.sleep(1.0)
    except Exception:
        await ws.close()
