"""
Liquidity ingestion and scoring module.

Sources:
- ANFCI (FRED)
- Baa corporate bond yields (FRED)
- LQD / IEF ETF prices (Yahoo Finance via yfinance)
- Russell 3000 breadth (Barchart scrape)

This module:
- Fetches and caches raw data
- Computes liquidity indicators
- Produces a single liquidity score in [-2, +2]
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np
import pandas as pd
import yfinance as yf
from fredapi import Fred

from ingestion.russell_breadth import fetch_russell_breadth
from utils.cache import is_cache_valid, load_cached_csv, save_csv
from utils.config import FRED_API_KEY, LIQUIDITY_LOOKBACK, RAW_DATA_DIR


# ---------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class LiquidityResult:
    value: float
    drivers: Dict[str, float | str]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def _zscore(series: pd.Series, window: int) -> float:
    recent = series.tail(window)
    std = recent.std()
    if std == 0 or len(recent) == 0:
        return 0.0
    return float((recent.iloc[-1] - recent.mean()) / std)


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def _divergence(price: pd.Series, rsi: pd.Series) -> int:
    """
    Simple divergence logic (returns score):
    - Price lower over window + RSI higher → +1
    - Price higher over window + RSI lower → -1
    - Otherwise → 0
    """
    if len(price) < 20 or len(rsi) < 20:
        return 0

    price_trend = price.iloc[-1] - price.iloc[-20]
    rsi_trend = rsi.iloc[-1] - rsi.iloc[-20]

    if price_trend < 0 and rsi_trend > 0:
        return 1
    if price_trend > 0 and rsi_trend < 0:
        return -1
    return 0


def _divergence_value(price: pd.Series, rsi: pd.Series) -> float:
    """
    Calculate divergence value (numeric):
    - Returns the difference between RSI trend and normalized price trend
    - Positive = bullish divergence (price down, RSI up)
    - Negative = bearish divergence (price up, RSI down)
    - Zero = no divergence
    """
    if len(price) < 20 or len(rsi) < 20:
        return 0.0

    price_trend = price.iloc[-1] - price.iloc[-20]
    rsi_trend = rsi.iloc[-1] - rsi.iloc[-20]
    
    # Normalize price trend by percentage change
    price_pct_change = (price_trend / price.iloc[-20]) * 100 if price.iloc[-20] != 0 else 0
    
    # Divergence value: RSI change minus normalized price change
    # When price goes down but RSI goes up, this will be positive
    divergence = rsi_trend - price_pct_change
    
    return float(divergence)


# ---------------------------------------------------------------------
# Data fetchers (cached) — ALL return pd.Series
# ---------------------------------------------------------------------

def _fetch_fred(series_id: str, ttl_hours: int = 24) -> pd.Series:
    cache_path = RAW_DATA_DIR / "fred" / f"{series_id}.csv"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    if is_cache_valid(cache_path, ttl_hours):
        df = load_cached_csv(cache_path)
        series = pd.Series(
            df["value"].values,
            index=pd.to_datetime(df["date"]),
            name=series_id,
        )
        assert isinstance(series, pd.Series)
        return series

    fred = Fred(api_key=FRED_API_KEY)
    series = fred.get_series(series_id).dropna()
    series.name = series_id

    df = (
        series
        .to_frame()
        .reset_index()
        .rename(columns={"index": "date", series_id: "value"})
    )

    save_csv(cache_path, df)
    return series


def _fetch_etf_prices(
    ticker: str,
    lookback_years: int = 3,
    ttl_hours: int = 24,
) -> pd.Series:
    """
    Fetch adjusted close prices for an ETF using yfinance.

    Invariant:
        ALWAYS returns pd.Series indexed by date
    """
    cache_path = RAW_DATA_DIR / "etf" / f"{ticker}.csv"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    if is_cache_valid(cache_path, ttl_hours):
        df = load_cached_csv(cache_path)
        series = pd.Series(
            df["adj_close"].values,
            index=pd.to_datetime(df["date"]),
            name="adj_close",
        )
        assert isinstance(series, pd.Series)
        return series

    data = yf.download(
        ticker,
        period=f"{lookback_years}y",
        auto_adjust=True,
        progress=False,
    )

    if data.empty:
        raise RuntimeError(f"No data returned for ETF: {ticker}")

    if "Close" not in data.columns:
        raise RuntimeError(f"Unexpected columns for {ticker}: {data.columns}")

    close_data = data["Close"].dropna().copy()
    # Ensure we have a Series (yfinance may return DataFrame in some cases)
    if isinstance(close_data, pd.DataFrame):
        series = close_data.squeeze()
        if not isinstance(series, pd.Series):
            raise RuntimeError(f"Unexpected data type for {ticker} Close: {type(series)}")
    else:
        series = close_data
    
    series.name = "adj_close"

    df = (
        series
        .to_frame()
        .reset_index()
        .rename(columns={"Date": "date"})
    )

    save_csv(cache_path, df)
    return series


# ---------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------

def fetch_latest_liquidity_score() -> LiquidityResult:
    """
    Compute an institutional liquidity score in [-2, +2].
    """

    drivers: Dict[str, float | str] = {}
    scores: list[int] = []

    # --------------------------------------------------
    # ANFCI (contextual)
    # --------------------------------------------------
    anfcf = _fetch_fred("ANFCI")
    drivers["ANFCI_latest"] = round(float(anfcf.iloc[-1]), 3)

    # --------------------------------------------------
    # Baa corporate yield Z-score
    # --------------------------------------------------
    baa = _fetch_fred("BAA")
    baa_z = _zscore(baa, LIQUIDITY_LOOKBACK)
    drivers["Baa_ZScore"] = round(baa_z, 2)

    scores.append(1 if baa_z < -2 else -1 if baa_z > 2 else 0)

    # --------------------------------------------------
    # LQD / IEF RSI + divergence
    # --------------------------------------------------
    lqd = _fetch_etf_prices("LQD")
    ief = _fetch_etf_prices("IEF")

    lqd_rsi = _rsi(lqd)
    ief_rsi = _rsi(ief)

    # Calculate divergence values (actual numeric values, not just +1/-1/0)
    lqd_div_value = _divergence_value(lqd, lqd_rsi)
    ief_div_value = _divergence_value(ief, ief_rsi)

    drivers["LQD_RSI_Divergence"] = round(lqd_div_value, 2)
    drivers["IEF_RSI_Divergence"] = round(ief_div_value, 2)

    # Scoring: If > (positive divergence) = +1, If < (negative) = -1, No divergence = 0
    lqd_div_score = 1 if lqd_div_value > 0 else -1 if lqd_div_value < 0 else 0
    ief_div_score = 1 if ief_div_value > 0 else -1 if ief_div_value < 0 else 0
    
    scores.extend([lqd_div_score, ief_div_score])

    rsi_ratio = lqd_rsi.iloc[-1] / max(ief_rsi.iloc[-1], 1e-6)
    drivers["LQD_IEF_RSI_Ratio"] = round(rsi_ratio, 2)

    # Scoring: If > 1 = -1, If < 1 = +1, If = 1 = 0
    # (Image shows 1.280 with score -1, so ratio > 1 is bearish)
    scores.append(-1 if rsi_ratio > 1 else 1 if rsi_ratio < 1 else 0)

    # --------------------------------------------------
    # Russell 3000 breadth
    # --------------------------------------------------
    try:
        breadth = fetch_russell_breadth()

        drivers["Russell_Highs_pct"] = breadth.highs_pct
        drivers["Russell_Lows_pct"] = breadth.lows_pct

        high_low_ratio = breadth.highs_pct / max(breadth.lows_pct, 0.01)
        drivers["Russell_HighLow_Ratio"] = round(high_low_ratio, 2)

        scores.append(1 if high_low_ratio >= 2 else -1 if high_low_ratio <= 0.5 else 0)

    except Exception as exc:
        drivers["Russell_Error"] = str(exc)
        scores.append(0)

    # --------------------------------------------------
    # Final liquidity score (sum of components, not average)
    # --------------------------------------------------
    liquidity_score = float(sum(scores) if scores else 0.0)
    drivers["Signal_Count"] = len(scores)

    return LiquidityResult(
        value=round(liquidity_score, 2),
        drivers=drivers,
    )
