"""
Wrapper for MetaTrader5 client with a simulation fallback.

If the MetaTrader5 package is available and the terminal can be connected,
this module will use it. Otherwise it exposes a simple simulated interface
suitable for development on machines without MT5.
"""
import random
import time
from typing import Optional
import os

from dotenv import load_dotenv

load_dotenv()

try:
    import MetaTrader5 as mt5
    HAS_MT5 = True
except Exception:
    HAS_MT5 = False


class MT5Client:
    def __init__(self, simulate: Optional[bool] = None):
        # decide simulation: explicit env var MT5_SIMULATE ("0" or "1") or default to simulate when MT5 package missing
        env_sim = os.getenv('MT5_SIMULATE')
        if simulate is None:
            if env_sim is not None:
                self.simulate = env_sim.strip() not in ('0', 'false', 'False')
            else:
                self.simulate = not HAS_MT5
        else:
            self.simulate = simulate

        self._state = {}
        self._rnd = random.Random(1234)
        self._connected = False

        # credentials
        self.login = os.getenv('MT5_LOGIN')
        self.password = os.getenv('MT5_PASSWORD')
        self.server = os.getenv('MT5_SERVER')

    def connect(self):
        """Attempt to initialize and login to MetaTrader5 when not in simulation mode.

        Returns True on success (or when in simulation)."""
        if self.simulate:
            self._connected = False
            return True

        if not HAS_MT5:
            self._connected = False
            return False

        # initialize terminal connection
        try:
            ok = mt5.initialize()
            if not ok:
                self._connected = False
                return False

            # if credentials provided, attempt login
            if self.login:
                try:
                    login_int = int(self.login)
                except Exception:
                    login_int = self.login
                # mt5.login returns True on success
                logged = mt5.login(login_int, password=self.password, server=self.server) if self.password else mt5.login(login_int)
                if not logged:
                    # still may be connected to terminal but not logged in
                    self._connected = False
                    return False

            self._connected = True
            return True
        except Exception:
            self._connected = False
            return False

    @property
    def connected(self) -> bool:
        return self._connected

    def get_price(self, symbol: str):
        """Return a simple {price, ts} dict. In simulate mode does a random walk.

        In live mode returns the ask price for buys.
        """
        s = self._state.setdefault(symbol, {'price': 1.1000})
        if self.simulate:
            # small random walk
            s['price'] = round(s['price'] * (1.0 + (self._rnd.random() - 0.5) * 0.0005), 5)
            return {'symbol': symbol, 'price': s['price'], 'ts': time.time()}

        # Real MT5
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            # try to select the symbol in Market Watch and re-query
            try:
                mt5.symbol_select(symbol, True)
            except Exception:
                pass
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                raise RuntimeError(f'symbol not available: {symbol}')
        return {'symbol': symbol, 'price': float(tick.ask), 'ts': time.time()}

    def execute_order(self, symbol: str, direction: str, price: float, size: float, stop_loss: Optional[float] = None, take_profit: Optional[float] = None):
        """Execute an order. In simulate mode returns a mock execution receipt.

        In live mode uses mt5.order_send and returns the result dict including retcode and ticket when available.
        """
        if self.simulate:
            exec_id = f"SIM-{int(time.time() * 1000)}"
            # record simulated trade as 'open' — it will be reported as closed when history is queried
            trade = {
                'ticket': exec_id,
                'symbol': symbol,
                'direction': direction,
                'open_price': price,
                'size': size,
                'status': 'open',
                'open_ts': time.time(),
            }
            self._sim_trades = getattr(self, '_sim_trades', [])
            self._sim_trades.append(trade)
            return {**trade}

        if not HAS_MT5:
            raise RuntimeError('MetaTrader5 package not available')

        # ensure symbol is selected
        try:
            mt5.symbol_select(symbol, True)
        except Exception:
            pass

        # determine order type and current price
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            return {'ok': False, 'error': 'symbol not found'}

        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return {'ok': False, 'error': 'no tick data'}

        order_type = mt5.ORDER_TYPE_BUY if direction.lower() in ('buy', 'long') else mt5.ORDER_TYPE_SELL

        # volume in lots (size param expected as lots)
        volume = float(size)

        price_field = float(tick.ask) if order_type == mt5.ORDER_TYPE_BUY else float(tick.bid)
        deviation = 20

        request = {
            'action': mt5.TRADE_ACTION_DEAL,
            'symbol': symbol,
            'volume': volume,
            'type': order_type,
            'price': price_field,
            'deviation': deviation,
            'magic': 234000,
            'comment': 'mt5-ai-autotrader',
            'type_time': mt5.ORDER_TIME_GTC,
            'type_filling': mt5.ORDER_FILLING_IOC,
        }

        if stop_loss:
            request['sl'] = float(stop_loss)
        if take_profit:
            request['tp'] = float(take_profit)

        result = mt5.order_send(request)
        # result is a tuple-like object; convert to dict for readability
        try:
            res = {k: getattr(result, k) for k in dir(result) if not k.startswith('_')}
        except Exception:
            res = {'raw': str(result)}

        return res

    def get_closed_trades(self, since: Optional[float] = None):
        """Return a list of closed trades (normalized). If simulate, convert open sim trades to closed using current price."""
        out = []
        if self.simulate:
            self._sim_trades = getattr(self, '_sim_trades', [])
            now = time.time()
            # use current simulated price for symbol close
            for t in list(self._sim_trades):
                if t.get('status') == 'open':
                    # determine a close price from current simulated price
                    cur = self.get_price(t['symbol'])['price']
                    close_price = cur
                    t['close_price'] = close_price
                    t['close_ts'] = now
                    # compute profit using pct * size as a naive proxy
                    if str(t['direction']).lower() in ('buy', 'long'):
                        profit = (close_price - t['open_price']) / (t['open_price'] or 1) * float(t['size'])
                    else:
                        profit = (t['open_price'] - close_price) / (t['open_price'] or 1) * float(t['size'])
                    t['profit'] = profit
                    t['status'] = 'closed'
                    out.append({
                        'ticket': t['ticket'], 'symbol': t['symbol'], 'direction': t['direction'],
                        'open_price': t['open_price'], 'close_price': t['close_price'], 'size': t['size'],
                        'profit': t['profit'], 'open_ts': t['open_ts'], 'close_ts': t['close_ts'], 'status': 'closed'
                    })
            # keep sim trades
            return out

        # live mode: query MT5 history
        if not HAS_MT5:
            return out
        # time range: from 'since' to now
        to_ts = int(time.time())
        from_ts = int(since) if since else max(0, to_ts - 3600)
        try:
            deals = mt5.history_deals_get(from_ts, to_ts)
            if deals is None:
                return out
            for d in deals:
                try:
                    # normalize commonly available fields
                    ticket = getattr(d, 'ticket', None) or getattr(d, 'order', None) or getattr(d, 'deal', None)
                    symbol = getattr(d, 'symbol', None)
                    price = getattr(d, 'price', None)
                    profit = getattr(d, 'profit', None)
                    time_m = getattr(d, 'time', None) or getattr(d, 'time_msc', None)
                    direction = None
                    # derive direction from entry type if available
                    type_field = getattr(d, 'type', None)
                    if type_field is not None:
                        # ENTRY/DEAL types may indicate buy/sell
                        try:
                            # numeric constants vary by platform — do a best-effort mapping
                            if int(type_field) in (0, 1):
                                direction = 'buy'
                            else:
                                direction = 'sell'
                        except Exception:
                            direction = str(type_field)

                    out.append({
                        'ticket': str(ticket), 'symbol': symbol, 'direction': direction,
                        'open_price': float(price) if price is not None else None,
                        'close_price': float(price) if price is not None else None,
                        'size': getattr(d, 'volume', getattr(d, 'size', None)),
                        'profit': float(profit) if profit is not None else None,
                        'open_ts': int(time_m) if time_m else None,
                        'close_ts': int(time_m) if time_m else None,
                        'status': 'closed'
                    })
                except Exception:
                    continue
            return out
        except Exception:
            return out


__all__ = ['MT5Client']
