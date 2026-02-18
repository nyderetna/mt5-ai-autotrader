// Bun.js orchestrator for mt5-ai-autotrader
// Responsibilities:
// - Manage trading loop (poll MT5 Bridge for prices, call AI service, send execute commands)
// - Periodically fetch news sentiment from the News Intelligence Service
// - Expose HTTP management API: /start, /stop, /health, /override, /news/sentiment
// - Expose Server-Sent Events (SSE) at /events for realtime logs

// Provide a minimal declaration for the Bun global so TypeScript/linters
// do not complain in editors. At runtime Bun provides this.
declare const Bun: any;

export {};

type Config = {
  marketPollMs: number;
  aiServiceUrl: string;
  mt5BridgeUrl: string;
  newsServiceUrl: string;
  symbol: string;
  watchSymbols: string[];
  maxPositionSize: number;
  newsPollMs: number;
  newsMaxAgeHours: number;
  newsWeightInAI: number;
};

// Load configuration via JSON module import which works in Bun/ESM environments
// and falls back to fetching the file if needed. This keeps the loader
// robust across editors and runtimes.
let config: Config;
try {
  // prefer JSON module import (Node/Bun with assert support)
  // @ts-ignore
  const mod = await import('../config.json', { assert: { type: 'json' } });
  config = (mod as any).default ?? (mod as any);
} catch (err) {
  // fallback: read the JSON using fetch against the file URL
  const cfgUrl = new URL('../config.json', import.meta.url).href;
  const res = await fetch(cfgUrl);
  if (!res.ok) throw new Error(`Failed to load config: ${res.status}`);
  config = await res.json();
}

let running = false;
let loopTimer: any = null;
let newsTimer: any = null;
const clients: Set<any> = new Set(); // SSE clients
// keep recent executions in-memory for UI/history
const lastExecutions: any[] = [];
const MAX_EXEC_HISTORY = 200;
// lightweight statistics for wins/losses and basic PnL estimate
let totalTrades = 0;
let winCount = 0;
let lossCount = 0;
let cumulativePnl = 0;
// track open trades by ticket so we can attribute closed reports
const trackedOpenTrades: Map<string, any> = new Map();
const processedClosedTickets: Set<string> = new Set();
// latest news sentiment per symbol
const newsSentimentCache: Map<string, any> = new Map();

function log(...args: any[]) {
  const line = `[${new Date().toISOString()}] ${args.join(' ')}\n`;
  console.log(line.trim());
  for (const res of clients) {
    try {
      res.write(`data: ${JSON.stringify({ ts: Date.now(), text: line })}\n\n`);
    } catch (e) {
      // ignore
    }
  }
}

function broadcastExec(exec: any) {
  const payload = { type: 'exec', ts: Date.now(), exec };
  lastExecutions.unshift(payload);
  if (lastExecutions.length > MAX_EXEC_HISTORY) lastExecutions.pop();
  for (const res of clients) {
    try {
      res.write(`data: ${JSON.stringify(payload)}\n\n`);
    } catch (e) {
      // ignore
    }
  }
}

function broadcastNews(sentiment: any) {
  const payload = { type: 'news', ts: Date.now(), sentiment };
  for (const res of clients) {
    try {
      res.write(`data: ${JSON.stringify(payload)}\n\n`);
    } catch (e) { /* ignore */ }
  }
}

async function fetchNewsSentiment(symbol: string): Promise<any | null> {
  try {
    const url = `${config.newsServiceUrl}/news/sentiment?symbol=${encodeURIComponent(symbol)}`;
    const res = await fetch(url);
    if (!res.ok) return null;
    const j = await res.json();
    if (j.ok && j.sentiment) return j.sentiment;
  } catch (e) {
    log('news-poll', `sentiment fetch failed for ${symbol}: ${String(e)}`);
  }
  return null;
}

async function pollNewsSentiment() {
  const symbols = config.watchSymbols?.length ? config.watchSymbols : [config.symbol];
  for (const sym of symbols) {
    const sentiment = await fetchNewsSentiment(sym);
    if (sentiment) {
      newsSentimentCache.set(sym.toUpperCase(), { ...sentiment, fetchedAt: Date.now() });
      log('news', `${sym} sentiment: ${sentiment.label} score=${sentiment.score} (${sentiment.item_count} items)`);
      broadcastNews({ symbol: sym, ...sentiment });
    }
  }
}

async function fetchPrice(symbol: string) {
  const url = `${config.mt5BridgeUrl}/price?symbol=${encodeURIComponent(symbol)}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Price fetch failed: ${res.status}`);
  return res.json();
}

async function analyze(data: any) {
  const url = `${config.aiServiceUrl}/analyze`;
  const res = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });
  if (!res.ok) throw new Error(`AI analyze failed: ${res.status}`);
  return res.json();
}

async function execute(cmd: any) {
  const url = `${config.mt5BridgeUrl}/execute`;
  const res = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(cmd) });
  if (!res.ok) throw new Error(`Execute failed: ${res.status}`);
  return res.json();
}

async function tradingLoopOnce() {
  try {
    const market = await fetchPrice(config.symbol);
    log('market', JSON.stringify(market));

    const analysis = await analyze({ market, state: { running } });
    log('analysis', JSON.stringify(analysis));

    // very small risk management: cap size
    if (analysis && analysis.signal === 'trade') {
      const size = Math.min(analysis.size ?? 0, config.maxPositionSize);
      const cmd = {
        symbol: config.symbol,
        direction: analysis.direction,
        price: analysis.price ?? market.price,
        size,
        extras: { reason: 'ai-signal' }
      };
      const exec = await execute(cmd);
      log('exec', JSON.stringify(exec));
      // do not mark win/loss yet — wait for realized closed trade from MT5 Bridge
      try {
        // extract ticket if available and track the open trade
        const ticket = exec?.ticket ?? exec?.order ?? exec?.order_id ?? exec?.trans_id ?? null;
        if (ticket) {
          trackedOpenTrades.set(String(ticket), { cmd, result: exec, ts: Date.now(), analysis });
        }
      } catch (e) {
        // ignore tracking errors
      }
      // broadcast immediate exec (open) with analysis — stats update happens on close
      try { broadcastExec({ cmd, result: exec, analysis, open: true }); } catch (err) {}
    }

    // after each loop try to poll for closed trades and update realized PnL
    try {
      await pollClosedTrades();
    } catch (e) {
      // ignore poll errors
    }
  } catch (err) {
    log('error', String(err));
  }
}

async function pollClosedTrades() {
  const url = `${config.mt5BridgeUrl}/trades/history`;
  try {
    const res = await fetch(url);
    if (!res.ok) return;
    const j = await res.json();
    if (!j.ok || !Array.isArray(j.trades)) return;
    for (const t of j.trades) {
      const ticket = String(t.ticket ?? '');
      if (!ticket) continue;
      if (processedClosedTickets.has(ticket)) continue;
      // mark processed
      processedClosedTickets.add(ticket);
      // reconcile with tracked open trade if present
      const open = trackedOpenTrades.get(ticket) ?? null;
      // profit reported by bridge (account currency) if available
      const profit = (typeof t.profit === 'number') ? t.profit : (typeof t.profit === 'string' ? Number(t.profit) : NaN);
      const profitVal = Number.isFinite(profit) ? profit : 0;
      // update realized stats
      totalTrades += 1;
      if (profitVal > 0) winCount += 1; else if (profitVal < 0) lossCount += 1;
      cumulativePnl += profitVal;
      // broadcast a closed event for UI/audit
      const payload = { ticket, closed: t, open: open?.cmd ?? null, open_exec: open?.result ?? null };
      try { broadcastExec({ ...payload, analysis: open?.analysis ?? null }); } catch (e) {}
      // remove tracked open trade
      if (open) trackedOpenTrades.delete(ticket);
    }
  } catch (e) {
    log('error', 'pollClosedTrades', String(e));
  }
}

function startLoop() {
  if (running) return false;
  running = true;
  log('starting trading loop');
  loopTimer = setInterval(() => tradingLoopOnce(), config.marketPollMs);
  // start news polling loop (default every 15 min)
  const newsInterval = config.newsPollMs ?? 900_000;
  pollNewsSentiment(); // immediate first fetch
  newsTimer = setInterval(() => pollNewsSentiment(), newsInterval);
  return true;
}

function stopLoop() {
  if (!running) return false;
  running = false;
  if (loopTimer) clearInterval(loopTimer);
  if (newsTimer) clearInterval(newsTimer);
  log('stopped trading loop');
  return true;
}

// HTTP request handler used by Bun.serve
async function handleRequest(req: Request) {
  const url = new URL(req.url);

  try {
    if (url.pathname === '/start' && req.method === 'POST') {
      const ok = startLoop();
      return new Response(JSON.stringify({ ok, running }), { status: 200, headers: { 'content-type': 'application/json' } });
    }

    if (url.pathname === '/stop' && req.method === 'POST') {
      const ok = stopLoop();
      return new Response(JSON.stringify({ ok, running }), { status: 200, headers: { 'content-type': 'application/json' } });
    }

    if (url.pathname === '/health' && req.method === 'GET') {
      return new Response(JSON.stringify({ running, ts: Date.now(), newsSymbols: [...newsSentimentCache.keys()] }), { status: 200, headers: { 'content-type': 'application/json' } });
    }

    if (url.pathname === '/override' && req.method === 'POST') {
      try {
        const body = await req.json();
        const exec = await execute(body);
        try { broadcastExec({ cmd: body, result: exec }); } catch (e) {}
        return new Response(JSON.stringify({ ok: true, exec }), { status: 200, headers: { 'content-type': 'application/json' } });
      } catch (err) {
        return new Response(JSON.stringify({ ok: false, error: String(err) }), { status: 500, headers: { 'content-type': 'application/json' } });
      }
    }

    // return recent executions
    if (url.pathname === '/executions' && req.method === 'GET') {
      return new Response(JSON.stringify({ ok: true, executions: lastExecutions }), { status: 200, headers: { 'content-type': 'application/json' } });
    }

    if (url.pathname === '/stats' && req.method === 'GET') {
      const winrate = totalTrades > 0 ? (winCount / totalTrades) : 0;
      const sentiment: Record<string, any> = {};
      newsSentimentCache.forEach((v, k) => { sentiment[k] = v; });
      return new Response(JSON.stringify({ ok: true, totalTrades, winCount, lossCount, winrate, cumulativePnl, sentiment }), { status: 200, headers: { 'content-type': 'application/json' } });
    }

    // proxy news sentiment from news service (cached in orchestrator + real-time)
    if (url.pathname === '/news/sentiment' && req.method === 'GET') {
      const sym = (url.searchParams.get('symbol') || config.symbol).toUpperCase();
      // return orchestrator-cached sentiment if available
      if (newsSentimentCache.has(sym)) {
        return new Response(JSON.stringify({ ok: true, cached: true, sentiment: newsSentimentCache.get(sym) }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      // fallback: proxy to news service
      try {
        const nsRes = await fetch(`${config.newsServiceUrl}/news/sentiment?symbol=${encodeURIComponent(sym)}`);
        const nsJson = await nsRes.json();
        if (nsJson.sentiment) newsSentimentCache.set(sym, { ...nsJson.sentiment, fetchedAt: Date.now() });
        return new Response(JSON.stringify(nsJson), { status: nsRes.status, headers: { 'content-type': 'application/json' } });
      } catch (e) {
        return new Response(JSON.stringify({ ok: false, error: String(e) }), { status: 503, headers: { 'content-type': 'application/json' } });
      }
    }

    // proxy news latest headlines from news service
    if (url.pathname === '/news/latest' && req.method === 'GET') {
      try {
        const nsRes = await fetch(`${config.newsServiceUrl}/news/latest?${url.searchParams.toString()}`);
        const nsJson = await nsRes.json();
        return new Response(JSON.stringify(nsJson), { status: nsRes.status, headers: { 'content-type': 'application/json' } });
      } catch (e) {
        return new Response(JSON.stringify({ ok: false, error: String(e) }), { status: 503, headers: { 'content-type': 'application/json' } });
      }
    }

    // serve simple UI
    if (url.pathname === '/ui' && req.method === 'GET') {
      const pageUrl = new URL('../public/executions.html', import.meta.url).href;
      const pageRes = await fetch(pageUrl);
      if (!pageRes.ok) return new Response('UI not found', { status: 404 });
      const html = await pageRes.text();
      return new Response(html, { status: 200, headers: { 'content-type': 'text/html' } });
    }

    if (url.pathname === '/events' && req.method === 'GET') {
      // SSE log stream
      const headers = new Headers({ 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
      const stream = new ReadableStream({
        start(controller) {
          const enc = new TextEncoder();
          const res = {
            write(chunk: string) {
              controller.enqueue(enc.encode(chunk));
            }
          } as any;
          clients.add(res);
          // send a hello
          res.write(`data: ${JSON.stringify({ ts: Date.now(), text: 'connected' })}\n\n`);
          // Note: we don't yet implement removal of the client on disconnect here.
        }
      });
      return new Response(stream, { status: 200, headers });
    }

    // default: show status
    return new Response(`mt5-ai-autotrader bun orchestrator\nrunning=${running}`, { status: 200 });
  } catch (err) {
    return new Response(JSON.stringify({ ok: false, error: String(err) }), { status: 500, headers: { 'content-type': 'application/json' } });
  }
}

// Start Bun HTTP server if available
try {
  // @ts-ignore - Bun global
  if (typeof Bun !== 'undefined' && typeof Bun.serve === 'function') {
    // listen on port 3000
    Bun.serve({ port: 3000, fetch: handleRequest });
    console.log('Bun orchestrator listening on http://localhost:3000');
  } else if (typeof globalThis.addEventListener === 'function') {
    // fallback for environments that dispatch fetch events
    // keep compatibility with existing addEventListener pattern
    // @ts-ignore
    addEventListener('fetch', (event: any) => {
      event.respondWith(handleRequest(event.request));
    });
  } else {
    console.log('No Bun HTTP server available in this environment; interactive fetch handling disabled.');
  }
} catch (err) {
  console.error('Failed to start Bun server:', err);
}

// If run directly (bun run), log instructions
console.log('Bun orchestrator ready. Management endpoints: POST /start /stop, GET /health, POST /override, GET /events (SSE)');
