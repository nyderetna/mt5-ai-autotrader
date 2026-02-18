"""
sentiment.py — NLP-based sentiment analysis for financial news headlines.

Strategy (tiered, best-available):
  1. Hugging Face `transformers` with FinBERT (ProsusAI/finbert) — best accuracy
     for financial text. Loaded once and cached.
  2. If transformers unavailable: VADER (vaderSentiment) — lightweight rule-based
     lexicon tailored to social / news sentiment.
  3. If neither available: simple keyword-based scorer as last resort.

The final sentiment is normalised to a float in [-1.0, +1.0]:
  +1.0 = strongly bullish  /  -1.0 = strongly bearish  /  0.0 = neutral

Public API
----------
  score_items(items: List[NewsItem]) -> List[SentimentResult]
  aggregate_sentiment(results: List[SentimentResult]) -> AggregatedSentiment
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .feeds import NewsItem

# ---------------------------------------------------------------------------
# Attempt to load heavyweight NLP backends
# ---------------------------------------------------------------------------

_PIPELINE = None      # transformers pipeline object (FinBERT)
_VADER    = None      # SentimentIntensityAnalyzer

_BACKEND: str = "keyword"  # default; overridden below


def _try_load_finbert():
    global _PIPELINE, _BACKEND
    # Respect environment variable to disable transformer load (useful on low-RAM machines)
    if os.getenv("NEWS_USE_FINBERT", "1").strip() in ("0", "false", "False"):
        return
    try:
        from transformers import pipeline as hf_pipeline  # type: ignore
        model_name = os.getenv("FINBERT_MODEL", "ProsusAI/finbert")
        print(f"[news/sentiment] Loading FinBERT model '{model_name}' … (first run may download ~400 MB)")
        _PIPELINE = hf_pipeline(
            "text-classification",
            model=model_name,
            tokenizer=model_name,
            top_k=None,       # return all labels
            truncation=True,
            max_length=512,
        )
        _BACKEND = "finbert"
        print(f"[news/sentiment] FinBERT loaded successfully (backend=finbert)")
    except Exception as exc:
        print(f"[news/sentiment] FinBERT unavailable ({exc}); trying VADER …")


def _try_load_vader():
    global _VADER, _BACKEND
    if _BACKEND == "finbert":
        return
    try:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer  # type: ignore
        _VADER = SentimentIntensityAnalyzer()
        _BACKEND = "vader"
        print("[news/sentiment] VADER loaded successfully (backend=vader)")
    except Exception as exc:
        print(f"[news/sentiment] VADER unavailable ({exc}); falling back to keyword scorer")


# Run once at module load
_try_load_finbert()
_try_load_vader()


# ---------------------------------------------------------------------------
# Label → score mappings for FinBERT
# ---------------------------------------------------------------------------

_FINBERT_LABEL_SCORE: dict[str, float] = {
    "positive": 1.0,
    "negative": -1.0,
    "neutral":  0.0,
}

# Extra booster keywords used by the keyword fallback and as a tie-breaker
_BULLISH_WORDS = {
    "surge", "surged", "rally", "rallied", "rise", "risen", "gains", "gain", "jumps",
    "strong", "upgrade", "beat", "beats", "optimism", "optimistic", "hawkish",
    "hike", "hikes", "recovery", "boom", "buoyant", "outperform", "tightening",
    "eur/usd up", "dollar strength", "strong jobs", "rate hike", "gdp growth",
}
_BEARISH_WORDS = {
    "drop", "drops", "fell", "fall", "plunge", "plunged", "decline", "slump",
    "weak", "downgrade", "miss", "misses", "recession", "slowdown", "dovish",
    "cut", "cuts", "crash", "fear", "risk", "uncertainty", "concern", "worries",
    "eur/usd down", "dollar weakness", "rate cut", "inflation fears", "gdp miss",
    "bank failure", "banking crisis", "debt default",
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SentimentResult:
    news_id: str
    source: str
    title: str
    published_ts: float
    symbols: List[str]
    category: str
    # core sentiment output
    score: float          # [-1, +1]
    label: str            # 'bullish' | 'bearish' | 'neutral'
    confidence: float     # [0, 1]
    backend: str          # 'finbert' | 'vader' | 'keyword'
    # human-readable short explanation
    rationale: str = ""


@dataclass
class AggregatedSentiment:
    symbol: Optional[str]          # None = overall / cross-asset
    score: float                   # weighted average in [-1, +1]
    label: str                     # 'bullish' | 'bearish' | 'neutral'
    confidence: float
    item_count: int
    breakdown: dict = field(default_factory=dict)   # counts by label
    top_headlines: List[str] = field(default_factory=list)
    ts: float = field(default_factory=time.time)


# ---------------------------------------------------------------------------
# Core scoring functions
# ---------------------------------------------------------------------------

def _score_finbert(text: str) -> Tuple[float, float, str]:
    """Return (score, confidence, label) using FinBERT."""
    try:
        results = _PIPELINE(text[:512])
        # pipeline with top_k=None returns a list of lists; flatten
        if results and isinstance(results[0], list):
            results = results[0]
        best = max(results, key=lambda x: x["score"])
        label_raw = best["label"].lower()
        confidence = float(best["score"])
        score = _FINBERT_LABEL_SCORE.get(label_raw, 0.0) * confidence
        label = "bullish" if score > 0.1 else ("bearish" if score < -0.1 else "neutral")
        return score, confidence, label
    except Exception:
        return 0.0, 0.5, "neutral"


def _score_vader(text: str) -> Tuple[float, float, str]:
    """Return (score, confidence, label) using VADER compound score."""
    scores = _VADER.polarity_scores(text)
    compound = float(scores.get("compound", 0.0))
    # map compound [-1,1] directly to score; confidence derived from magnitude
    confidence = min(abs(compound) * 1.5, 1.0)
    label = "bullish" if compound > 0.05 else ("bearish" if compound < -0.05 else "neutral")
    return compound, max(confidence, 0.2), label


def _score_keyword(text: str) -> Tuple[float, float, str]:
    """Naïve keyword-based fallback scorer."""
    lower = text.lower()
    bullish_hits = sum(1 for w in _BULLISH_WORDS if w in lower)
    bearish_hits = sum(1 for w in _BEARISH_WORDS if w in lower)
    net = bullish_hits - bearish_hits
    total = bullish_hits + bearish_hits or 1
    score = max(-1.0, min(1.0, net / total))
    confidence = min(total / 5.0, 0.7)
    label = "bullish" if score > 0.05 else ("bearish" if score < -0.05 else "neutral")
    return score, confidence, label


def _score_text(text: str) -> Tuple[float, float, str, str]:
    """Dispatch to best available backend. Returns (score, confidence, label, backend)."""
    if _BACKEND == "finbert":
        s, c, l = _score_finbert(text)
        return s, c, l, "finbert"
    if _BACKEND == "vader":
        s, c, l = _score_vader(text)
        return s, c, l, "vader"
    s, c, l = _score_keyword(text)
    return s, c, l, "keyword"


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------

def score_items(items: List[NewsItem]) -> List[SentimentResult]:
    """Score a list of NewsItem objects and return SentimentResult list."""
    results = []
    for item in items:
        text = f"{item.title}. {item.summary}"
        score, confidence, label, backend = _score_text(text)
        # build a short human-readable rationale
        rationale = _build_rationale(item.title, score, label, backend)
        results.append(SentimentResult(
            news_id=item.id,
            source=item.source,
            title=item.title,
            published_ts=item.published_ts,
            symbols=item.symbols,
            category=item.category,
            score=round(score, 4),
            label=label,
            confidence=round(confidence, 4),
            backend=backend,
            rationale=rationale,
        ))
    return results


def aggregate_sentiment(results: List[SentimentResult], symbol: Optional[str] = None) -> AggregatedSentiment:
    """
    Aggregate a list of SentimentResults into a single summary.

    If `symbol` is provided, items related to that symbol are weighted 2×;
    macro/calendar items are included at 1× weight.
    """
    if not results:
        return AggregatedSentiment(
            symbol=symbol, score=0.0, label="neutral",
            confidence=0.5, item_count=0,
            top_headlines=[], ts=time.time(),
        )

    sym_upper = symbol.upper() if symbol else None
    weighted_sum = 0.0
    weight_total = 0.0
    breakdown = {"bullish": 0, "bearish": 0, "neutral": 0}
    top = []

    for r in results:
        # compute item weight
        weight = 1.0
        if sym_upper:
            if sym_upper in [s.upper() for s in r.symbols]:
                weight = 2.0
        # extra weight for central bank / calendar items (high impact)
        if r.category in ("central_bank", "calendar"):
            weight *= 1.5
        # recency decay: halve weight every 6 hours
        age_h = max(0, (time.time() - r.published_ts) / 3600.0)
        decay = 0.5 ** (age_h / 6.0)
        effective_weight = weight * decay * r.confidence

        weighted_sum += r.score * effective_weight
        weight_total += effective_weight
        breakdown[r.label] = breakdown.get(r.label, 0) + 1
        if len(top) < 5:
            top.append(r.title)

    avg_score = weighted_sum / weight_total if weight_total > 0 else 0.0
    avg_score = max(-1.0, min(1.0, avg_score))
    label = "bullish" if avg_score > 0.08 else ("bearish" if avg_score < -0.08 else "neutral")
    # confidence: proportion of items that agree with final label
    agree = breakdown.get(label, 0)
    confidence = agree / len(results) if results else 0.5
    confidence = max(0.2, min(1.0, confidence))

    return AggregatedSentiment(
        symbol=symbol,
        score=round(avg_score, 4),
        label=label,
        confidence=round(confidence, 4),
        item_count=len(results),
        breakdown=breakdown,
        top_headlines=top,
        ts=time.time(),
    )


def _build_rationale(title: str, score: float, label: str, backend: str) -> str:
    direction = "bullish" if score > 0 else ("bearish" if score < 0 else "neutral")
    strength = "strongly" if abs(score) > 0.6 else ("moderately" if abs(score) > 0.3 else "slightly")
    return f"[{backend}] '{title[:80]}' → {strength} {direction} (score={score:+.3f})"
