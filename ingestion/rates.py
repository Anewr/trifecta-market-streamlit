"""
Rates ingestion and scoring module.

Purpose:
- Measure directional rate pressure on markets
- Focus on momentum and curve shape, not absolute levels

Sources (FRED):
- Effective Federal Funds Rate (EFFR)
- 10Y Treasury Yield (DGS10)
- 2Y Treasury Yield (DGS2)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np
import pandas as pd
from fredapi import Fred

from utils.config import FRED_API_KEY


from utils.cache import (
    is_cache_valid,
    load_cached_csv,
    save_csv,
)
from utils.config import RAW_DATA_DIR



# ---------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class RatesResult:
    value: float
    drivers: Dict[str, float | str]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def _fetch_fred(series_id: str, ttl_hours: int = 24) -> pd.Series:
    cache_path = RAW_DATA_DIR / "fred" / f"{series_id}.csv"

    if is_cache_valid(cache_path, ttl_hours):
        df = load_cached_csv(cache_path)
        return pd.Series(df["value"].values, index=pd.to_datetime(df["date"]))

    fred = Fred(api_key=FRED_API_KEY)
    series = fred.get_series(series_id).dropna()

    df = (
        series
        .rename("value")
        .to_frame()
        .reset_index()
        .rename(columns={"index": "date"})
    )

    save_csv(cache_path, df)
    return series



def _slope(series: pd.Series, lookback: int = 20) -> float:
    """
    Simple slope approximation over a lookback window.
    """
    if len(series) < lookback:
        return 0.0
    return float(series.iloc[-1] - series.iloc[-lookback])


# ---------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------

def fetch_latest_rates_score() -> RatesResult:
    """
    Compute a rate pressure score in [-2, +2].

    Interpretation:
    + score  -> easing pressure / supportive
    - score  -> tightening pressure / restrictive
    """

    drivers: Dict[str, float | str] = {}
    scores: list[int] = []

    # --------------------------------------------------
    # Fetch data
    # --------------------------------------------------
    effr = _fetch_fred("EFFR")
    y10 = _fetch_fred("DGS10")
    y2 = _fetch_fred("DGS2")

    effr_latest = float(effr.iloc[-1])
    curve_level = float(y10.iloc[-1] - y2.iloc[-1])

    drivers["FedFunds"] = round(effr_latest, 2)
    drivers["YieldCurve_10y_2y"] = round(curve_level, 2)

    # --------------------------------------------------
    # Fed funds momentum (1 month)
    # --------------------------------------------------
    ff_slope = _slope(effr, lookback=20)
    drivers["FedFunds_1M_Change"] = round(ff_slope, 2)

    if ff_slope < -0.05:
        scores.append(1)      # easing
    elif ff_slope > 0.05:
        scores.append(-1)     # tightening
    else:
        scores.append(0)

    # --------------------------------------------------
    # Yield curve level
    # --------------------------------------------------
    if curve_level > 0.75:
        scores.append(1)      # healthy / reflationary
    elif curve_level < 0:
        scores.append(-1)     # inverted
    else:
        scores.append(0)

    # --------------------------------------------------
    # Yield curve momentum
    # --------------------------------------------------
    curve_series = y10 - y2
    curve_slope = _slope(curve_series, lookback=20)
    drivers["YieldCurve_1M_Change"] = round(curve_slope, 2)

    if curve_slope > 0.10:
        scores.append(1)      # steepening
    elif curve_slope < -0.10:
        scores.append(-1)     # flattening
    else:
        scores.append(0)

    # --------------------------------------------------
    # Final rate pressure score
    # --------------------------------------------------
    rate_score = float(np.clip(np.mean(scores), -2, 2))
    drivers["Signal_Count"] = len(scores)

    return RatesResult(
        value=round(rate_score, 2),
        drivers=drivers,
    )
