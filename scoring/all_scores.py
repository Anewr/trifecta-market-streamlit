"""
Composite market tone scoring.

Combines liquidity, breadth, and sentiment scores
into a single continuous market tone score.
"""

from dataclasses import dataclass
from typing import Dict

import numpy as np

from scoring.liquidity_score import get_liquidity_score
from scoring.breadth_score import get_breadth_score
from scoring.sentiment_score import get_sentiment_score


@dataclass(frozen=True)
class MarketToneScore:
    liquidity: float
    breadth: float
    sentiment: float
    composite: float
    drivers: Dict[str, Dict]


def compute_market_tone_score() -> MarketToneScore:
    liquidity = get_liquidity_score()
    breadth = get_breadth_score()
    sentiment = get_sentiment_score()

    # Overall score is the sum of the three dimensions (not weighted average)
    # Range: -7 (most bearish) to +7 (most bullish)
    composite = liquidity.value + breadth.value + sentiment.value
    composite = float(np.clip(composite, -7, 7))

    return MarketToneScore(
        liquidity=liquidity.value,
        breadth=breadth.value,
        sentiment=sentiment.value,
        composite=round(composite, 2),
        drivers={
            "liquidity": liquidity.drivers,
            "breadth": breadth.drivers,
            "sentiment": sentiment.drivers,
        },
    )
