"""
feeds.py — Fetch and parse financial news from multiple reliable public sources.

Sources (no API key required by default):
  - Yahoo Finance RSS for each symbol / topic
  - Reuters RSS (markets)
  - Investing.com RSS (forex)
  - ECB / Federal Reserve press-release RSS
  - FXStreet RSS

Optional (requires NEWSAPI_KEY env var):
  - NewsAPI.org — richer search, forex / economic headlines
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import os
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from urllib.parse import quote_plus

# Prefer httpx if available; otherwise provide a minimal async-compatible fallback
try:
    import httpx
except Exception:
    import json
    import urllib.request
    from types import SimpleNamespace

    class _SyncResp:
        def __init__(self, status_code: int, text: str, url: str):
            self.status_code = status_code
            self.text = text
            self._url = url

        def raise_for_status(self) -> None:
            if not (200 <= self.status_code < 300):
                raise Exception(f"HTTP {self.status_code} for {self._url}")

        def json(self):
            return json.loads(self.text)

    class _FallbackAsyncClient:
        """A very small async-compatible client that uses urllib in a threadpool.
        Only implements the methods used by this module (get, context manager)."""
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str, params: dict | None = None, timeout: float | None = None,
                      follow_redirects: bool = False, headers: dict | None = None):
            # build URL with params if provided
            full_url = url
            if params:
                from urllib.parse import urlencode
                full_url = f"{url}?{urlencode(params)}"

            def _fetch():
                req = urllib.request.Request(full_url, headers=headers or {})
                with urllib.request.urlopen(req, timeout=(timeout or 10)) as resp:
                    status = getattr(resp, "status", None) or getattr(resp, "getcode", lambda: 200)()
                    body = resp.read().decode("utf-8", errors="replace")
                    return status, body

            status, body = await asyncio.to_thread(_fetch)
            return _SyncResp(status, body, full_url)

    httpx = SimpleNamespace(AsyncClient=_FallbackAsyncClient)

# ---------------------------------------------------------------------------
# RSS feed catalogue
# ---------------------------------------------------------------------------

# Entries: (name, url, category)
_RSS_FEEDS: list[tuple[str, str, str]] = [
    # Yahoo Finance – Forex / currencies section
    ("yahoo_forex",   "https://feeds.finance.yahoo.com/rss/2.0/headline?s=EURUSD=X,GBPUSD=X,USDJPY=X&region=US&lang=en-US", "forex"),
    # Yahoo Finance – Major economic news
    ("yahoo_economy", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC,%5EDJI&region=US&lang=en-US", "economy"),
    # Reuters – Markets
    ("reuters_mkts",  "https://feeds.reuters.com/reuters/businessNews", "economy"),
    # Investing.com – Forex news
    ("investing_fx",  "https://www.investing.com/rss/news_25.rss", "forex"),
    # FXStreet – Forex news
    ("fxstreet",      "https://www.fxstreet.com/rss/news", "forex"),
    # ECB press releases
    ("ecb",           "https://www.ecb.europa.eu/rss/press.html", "central_bank"),
    # Federal Reserve – press releases
    ("fed",           "https://www.federalreserve.gov/feeds/press_all.xml", "central_bank"),
    # ForexFactory – calendar / news  (public RSS)
    ("forexfactory",  "https://forexfactory.com/ff_calendar_thisweek.xml", "calendar"),
]

# NewsAPI endpoint (requires NEWSAPI_KEY)
_NEWSAPI_URL = "https://newsapi.org/v2/everything"

TIMEOUT_S = 12.0  # per-feed HTTP timeout


@dataclass
class NewsItem:
    id: str          # stable hash of title+source
    source: str
    category: str
    title: str
    summary: str
    url: str
    published_ts: float  # unix timestamp (best-effort)
    symbols: List[str] = field(default_factory=list)  # detected forex symbols


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _simple_xml_items(text: str) -> list[dict]:
    """Ultra-light RSS/Atom item extractor — no lxml dependency.

    Returns a list of dicts with keys: title, summary, link, pubDate.
    """
    items = []
    # handle both <item> and <entry> (Atom)
    for block in re.findall(r'<(?:item|entry)>(.*?)</(?:item|entry)>', text, re.DOTALL):
        def _tag(tag: str) -> str:
            # try CDATA first
            m = re.search(rf'<{tag}[^>]*>\s*<!\[CDATA\[(.*?)\]\]>\s*</{tag}>', block, re.DOTALL)
            if m:
                return m.group(1).strip()
            # plain text
            m = re.search(rf'<{tag}[^>]*>(.*?)</{tag}>', block, re.DOTALL)
            return html.unescape(m.group(1).strip()) if m else ''

        def _link() -> str:
            # <link href="..."> or <link>...</link>
            m = re.search(r'<link[^>]+href=["\']([^"\']+)["\']', block)
            if m:
                return m.group(1)
            m = re.search(r'<link[^>]*>(.*?)</link>', block, re.DOTALL)
            return html.unescape(m.group(1).strip()) if m else ''

        title = _tag('title')
        if not title:
            continue
        summary = _tag('description') or _tag('summary') or _tag('content')
        link = _link()
        pub = _tag('pubDate') or _tag('published') or _tag('updated')
        items.append({'title': title, 'summary': summary, 'link': link, 'pubDate': pub})
    return items


def _parse_ts(raw: str) -> float:
    """Try to parse an RFC-822 / ISO-8601 date string into a unix timestamp."""
    if not raw:
        return time.time()
    # Try common formats
    import email.utils
    try:
        return email.utils.parsedate_to_datetime(raw).timestamp()
    except Exception:
        pass
    try:
        from datetime import datetime, timezone
        for fmt in ('%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%d %H:%M:%S'):
            try:
                dt = datetime.strptime(raw[:25], fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.timestamp()
            except Exception:
                pass
    except Exception:
        pass
    return time.time()


_SYMBOL_PATTERNS = [
    # standard 6-letter forex pairs
    (re.compile(r'\b(EUR/USD|GBP/USD|USD/JPY|USD/CHF|AUD/USD|NZD/USD|USD/CAD|EUR/GBP|EUR/JPY)\b', re.IGNORECASE), lambda m: m.group(1).replace('/', '').upper()),
    # compact variants
    (re.compile(r'\b(EURUSD|GBPUSD|USDJPY|USDCHF|AUDUSD|NZDUSD|USDCAD|EURGBP|EURJPY)\b', re.IGNORECASE), lambda m: m.group(1).upper()),
    # currency mentions
    (re.compile(r'\b(Euro|Dollar|Pound|Yen|Franc|Aussie|Loonie|Kiwi)\b', re.IGNORECASE), None),
]

_CURRENCY_MAP = {
    'euro': 'EURUSD', 'dollar': 'USDJPY', 'pound': 'GBPUSD',
    'yen': 'USDJPY', 'franc': 'USDCHF', 'aussie': 'AUDUSD',
    'loonie': 'USDCAD', 'kiwi': 'NZDUSD',
}


def _detect_symbols(text: str) -> List[str]:
    found = set()
    for pat, fn in _SYMBOL_PATTERNS:
        for m in pat.finditer(text):
            if fn:
                found.add(fn(m))
            else:
                word = m.group(1).lower()
                sym = _CURRENCY_MAP.get(word)
                if sym:
                    found.add(sym)
    return sorted(found)


def _make_id(source: str, title: str) -> str:
    raw = f"{source}::{title}"
    return hashlib.sha1(raw.encode('utf-8', errors='replace')).hexdigest()[:16]


def _items_to_news(source: str, category: str, raw_items: list[dict]) -> List[NewsItem]:
    out = []
    for it in raw_items:
        title = it.get('title', '').strip()
        if not title:
            continue
        summary = re.sub(r'<[^>]+>', ' ', it.get('summary', '')).strip()
        url = it.get('link', '')
        ts = _parse_ts(it.get('pubDate', ''))
        text_for_sym = f"{title} {summary}"
        syms = _detect_symbols(text_for_sym)
        out.append(NewsItem(
            id=_make_id(source, title),
            source=source,
            category=category,
            title=title,
            summary=summary[:500],
            url=url,
            published_ts=ts,
            symbols=syms,
        ))
    return out


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------

async def fetch_rss_feed(client: httpx.AsyncClient, name: str, url: str, category: str) -> List[NewsItem]:
    try:
        resp = await client.get(url, timeout=TIMEOUT_S, follow_redirects=True,
                                headers={'User-Agent': 'mt5-ai-autotrader/1.0 (+news-aggregator)'})
        resp.raise_for_status()
        items = _simple_xml_items(resp.text)
        return _items_to_news(name, category, items)
    except Exception as exc:
        # log but don't crash — the news module is best-effort
        print(f"[news/feeds] RSS fetch failed for {name} ({url}): {exc}")
        return []


async def fetch_newsapi(client: httpx.AsyncClient, query: str, api_key: str, page_size: int = 20) -> List[NewsItem]:
    """Fetch from NewsAPI.org (requires NEWSAPI_KEY env var)."""
    try:
        params = {
            'q': query,
            'language': 'en',
            'sortBy': 'publishedAt',
            'pageSize': page_size,
            'apiKey': api_key,
        }
        resp = await client.get(_NEWSAPI_URL, params=params, timeout=TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
        articles = data.get('articles', [])
        out = []
        for a in articles:
            title = (a.get('title') or '').strip()
            if not title or title == '[Removed]':
                continue
            summary = (a.get('description') or a.get('content') or '')[:500]
            url = a.get('url', '')
            pub_raw = a.get('publishedAt', '')
            ts = _parse_ts(pub_raw)
            source_name = a.get('source', {}).get('name', 'newsapi')
            text_for_sym = f"{title} {summary}"
            syms = _detect_symbols(text_for_sym)
            out.append(NewsItem(
                id=_make_id(source_name, title),
                source=source_name,
                category='economy',
                title=title,
                summary=summary,
                url=url,
                published_ts=ts,
                symbols=syms,
            ))
        return out
    except Exception as exc:
        print(f"[news/feeds] NewsAPI fetch failed: {exc}")
        return []


async def fetch_all_news(symbols: Optional[List[str]] = None, max_age_hours: float = 12.0) -> List[NewsItem]:
    """
    Fetch from all configured RSS feeds (+ NewsAPI if key is present).

    Parameters
    ----------
    symbols:
        If provided, filter results to news mentioning at least one of these symbols
        (OR no specific symbol at all for broad macro articles).
    max_age_hours:
        Discard items older than this many hours.
    """
    cutoff = time.time() - max_age_hours * 3600.0
    api_key = os.getenv('NEWSAPI_KEY', '')

    async with httpx.AsyncClient() as client:
        tasks = [fetch_rss_feed(client, name, url, cat) for name, url, cat in _RSS_FEEDS]
        if api_key:
            query_terms = 'forex OR "interest rate" OR "inflation" OR "central bank" OR "GDP"'
            tasks.append(fetch_newsapi(client, query_terms, api_key))
        results = await asyncio.gather(*tasks, return_exceptions=True)

    all_items: List[NewsItem] = []
    seen_ids: set[str] = set()
    for batch in results:
        if isinstance(batch, Exception):
            continue
        for item in batch:
            if item.id in seen_ids:
                continue
            seen_ids.add(item.id)
            if item.published_ts < cutoff:
                continue
            all_items.append(item)

    # optional symbol filter
    if symbols:
        sym_set = {s.upper() for s in symbols}
        filtered = []
        for item in all_items:
            if not item.symbols:
                # macro/calendar article with no specific symbol — include for broad context
                filtered.append(item)
            elif sym_set.intersection({s.upper() for s in item.symbols}):
                filtered.append(item)
        all_items = filtered

    # sort newest first
    all_items.sort(key=lambda x: x.published_ts, reverse=True)
    return all_items
