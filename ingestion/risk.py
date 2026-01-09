"""
Sentiment ingestion and scoring module.

Purpose:
- Measure investor sentiment using positioning and behavior
- Capture risk-on vs risk-off dynamics

Sources:
- Volatility regime (VIX via FRED)
- S&P 500 daily close (FRED)
- CBOE Put/Call Ratio (YCharts.com)
- S&P 500 daily close (FRED)
- CBOE Put/Call Ratio (scraped)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Dict

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup
from fredapi import Fred

from utils.config import FRED_API_KEY

from utils.cache import (
    is_cache_valid,
    load_cached_csv,
    load_cached_json,
    save_csv,
    save_json,
)
from utils.config import RAW_DATA_DIR


# ---------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class RiskResult:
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



def _zscore(series: pd.Series, lookback: int = 252) -> float:
    recent = series.tail(lookback)
    return float((recent.iloc[-1] - recent.mean()) / recent.std())


def _slope(series: pd.Series, lookback: int = 20) -> float:
    if len(series) < lookback:
        return 0.0
    return float(series.iloc[-1] - series.iloc[-lookback])


def _moving_average(series: pd.Series, window: int = 10) -> pd.Series:
    """Calculate moving average of a series."""
    return series.rolling(window=window, min_periods=1).mean()


# ---------------------------------------------------------------------
# Put/Call Ratio Scraper
# ---------------------------------------------------------------------

# YCharts URL for SPX Put/Call Ratio
YCHARTS_PUT_CALL_URL = "https://ycharts.com/indicators/cboe_spx_put_call_ratio"

PUT_CALL_CACHE_PATH = RAW_DATA_DIR / "put_call_ratio" / "latest.json"
PUT_CALL_HISTORY_PATH = RAW_DATA_DIR / "put_call_ratio" / "history.csv"
PUT_CALL_CACHE_TTL_HOURS = 24

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://en.macromicro.me/",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Cache-Control": "max-age=0",
}


def _fetch_put_call_ratio() -> tuple[float, float]:
    """
    Fetch CBOE Total Put/Call Ratio from MacroMicro.me and calculate 10-day moving average.
    
    Returns:
        Tuple of (current_ratio, 10_day_ma)
    """
    # Check cache first
    current_ratio: float | None = None
    if is_cache_valid(PUT_CALL_CACHE_PATH, PUT_CALL_CACHE_TTL_HOURS):
        cached_data = load_cached_json(PUT_CALL_CACHE_PATH)
        current_ratio = float(cached_data["put_call_ratio"])
    else:
        # Scrape from YCharts.com
        try:
            response = requests.get(
                YCHARTS_PUT_CALL_URL,
                headers=HEADERS,
                timeout=15,
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            
            # Look for Put/Call ratio in YCharts table structure
            # The value is in a table with class="table", in the first row's second column
            put_call_ratio: float | None = None
            
            # Method 1: Find table with class="table" and get first row's value
            table = soup.find("table", class_="table")
            if table:
                # Find tbody
                tbody = table.find("tbody")
                if tbody:
                    # Get the first row (most recent date)
                    first_row = tbody.find("tr")
                    if first_row:
                        # Get all td elements
                        cells = first_row.find_all("td")
                        if len(cells) >= 2:
                            # The value should be in the second cell (index 1) with class="text-right"
                            value_cell = cells[1]
                            text = value_cell.get_text(strip=True)
                            # Extract the number
                            match = re.search(r"(\d+\.\d+)", text)
                            if match:
                                potential = float(match.group(1))
                                # Put/Call ratios are typically between 0.5 and 2.0
                                if 0.5 <= potential <= 2.0:
                                    put_call_ratio = potential
            
            # Method 2: Look for "Last Value" in the Stats section
            if put_call_ratio is None:
                # Find text that says "Last Value" and get the value next to it
                stats_section = soup.find("table", class_=re.compile("table", re.IGNORECASE))
                if stats_section:
                    # Look for "Last Value" text
                    for row in stats_section.find_all("tr"):
                        cells = row.find_all(["td", "th"])
                        for i, cell in enumerate(cells):
                            text = cell.get_text(strip=True)
                            if "last value" in text.lower() and i + 1 < len(cells):
                                # Next cell should have the value
                                value_cell = cells[i + 1]
                                value_text = value_cell.get_text(strip=True)
                                match = re.search(r"(\d+\.\d+)", value_text)
                                if match:
                                    potential = float(match.group(1))
                                    if 0.5 <= potential <= 2.0:
                                        put_call_ratio = potential
                                        break
                        if put_call_ratio is not None:
                            break
            
            # Method 3: Look for the value in the page text near "SPX Put/Call Ratio"
            if put_call_ratio is None:
                page_text = soup.get_text()
                # Look for pattern like "1.14 for Jan 07 2026" or "is at a current level of 1.14"
                patterns = [
                    r"is at a current level of (\d+\.\d+)",
                    r"(\d+\.\d+)\s+for\s+\w+\s+\d+",
                    r"SPX Put/Call Ratio.*?(\d+\.\d+)",
                ]
                for pattern in patterns:
                    match = re.search(pattern, page_text, re.IGNORECASE)
                    if match:
                        potential = float(match.group(1))
                        if 0.5 <= potential <= 2.0:
                            put_call_ratio = potential
                            break
            
            if put_call_ratio is None:
                # If all methods fail, try to use cached value even if expired
                if PUT_CALL_CACHE_PATH.exists():
                    try:
                        cached_data = load_cached_json(PUT_CALL_CACHE_PATH)
                        current_ratio = float(cached_data["put_call_ratio"])
                        return (current_ratio, current_ratio)
                    except Exception:
                        pass
                
                raise RuntimeError(
                    "Could not find Put/Call ratio on YCharts page. "
                    "Page structure may have changed."
                )
            
            current_ratio = put_call_ratio
            
            # Cache the result
            save_json(
                PUT_CALL_CACHE_PATH,
                {"put_call_ratio": current_ratio},
            )
            
        except Exception as exc:
            # If scraping fails, try to use cached value even if expired
            if PUT_CALL_CACHE_PATH.exists():
                try:
                    cached_data = load_cached_json(PUT_CALL_CACHE_PATH)
                    current_ratio = float(cached_data["put_call_ratio"])
                    return (current_ratio, current_ratio)
                except Exception:
                    pass
            
            raise RuntimeError(
                f"Failed to fetch Put/Call ratio from YCharts: {exc}. "
                "Page structure may have changed."
            )
    
    # Load or create history for 10-day MA
    PUT_CALL_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    
    if PUT_CALL_HISTORY_PATH.exists():
        history_df = load_cached_csv(PUT_CALL_HISTORY_PATH)
        history_df["date"] = pd.to_datetime(history_df["date"])
        history_series = pd.Series(
            history_df["value"].values,
            index=history_df["date"],
        )
    else:
        history_series = pd.Series(dtype=float)
    
    # Add current value to history if it's new
    today = pd.Timestamp(date.today())
    if len(history_series) == 0 or history_series.index[-1] < today:
        history_series = pd.concat([history_series, pd.Series([current_ratio], index=[today])])
        # Keep only last 20 days
        history_series = history_series.tail(20)
        
        # Save updated history
        history_df = (
            history_series
            .to_frame("value")
            .reset_index()
            .rename(columns={"index": "date"})
        )
        save_csv(PUT_CALL_HISTORY_PATH, history_df)
    
    # Calculate 10-day MA
    if len(history_series) >= 10:
        ma_10 = float(history_series.tail(10).mean())
    else:
        # Use current value if not enough history
        ma_10 = current_ratio
    
    return (current_ratio, ma_10)


# ---------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------

def fetch_latest_risk_score() -> RiskResult:
    """
    Compute a sentiment score in [-2, +2].

    Interpretation:
    + score  -> risk-on behavior / bullish sentiment
    - score  -> risk-off behavior / bearish sentiment
    """

    drivers: Dict[str, float | str] = {}
    scores: list[int] = []

    # --------------------------------------------------
    # S&P 500 Z-Score (based on daily close)
    # --------------------------------------------------
    spx = _fetch_fred("SP500")
    spx_z = _zscore(spx, lookback=252)  # 1 year lookback
    
    drivers["SP500_Level"] = round(float(spx.iloc[-1]), 2)
    drivers["SP500_ZScore"] = round(spx_z, 4)
    
    # Scoring: If < -2 = +1, If > 2 = -1, If between = 0
    if spx_z < -2:
        scores.append(1)      # oversold / bullish
    elif spx_z > 2:
        scores.append(-1)     # overbought / bearish
    else:
        scores.append(0)
    
    # --------------------------------------------------
    # Volatility regime (VIX) - keeping for now
    # --------------------------------------------------
    vix = _fetch_fred("VIXCLS")
    vix_latest = float(vix.iloc[-1])
    vix_z = _zscore(vix)

    drivers["VIX_Level"] = round(vix_latest, 2)
    drivers["VIX_ZScore"] = round(vix_z, 2)

    if vix_z < -1:
        scores.append(1)      # complacency / risk-on
    elif vix_z > 1:
        scores.append(-1)     # fear / risk-off
    else:
        scores.append(0)
    
    # --------------------------------------------------
    # S&P Put/Call Ratio (10-day moving average)
    # --------------------------------------------------
    try:
        put_call_ratio, put_call_10dma = _fetch_put_call_ratio()
        drivers["Put_Call_Ratio"] = round(put_call_ratio, 2)
        drivers["Put_Call_10DMA"] = round(put_call_10dma, 2)
        
        # Scoring: If > 1.1 = +1, If < 0.85 = -1, If between = 0
        # High put/call ratio means bearish sentiment (more puts), which is contrarian bullish
        if put_call_10dma > 1.1:
            scores.append(1)      # high put/call = bearish sentiment = contrarian bullish signal
        elif put_call_10dma < 0.85:
            scores.append(-1)     # low put/call = bullish sentiment = contrarian bearish signal
        else:
            scores.append(0)
            
    except Exception as exc:
        drivers["Put_Call_Error"] = str(exc)
        scores.append(0)  # neutral if unavailable

    # --------------------------------------------------
    # Final sentiment score (sum of components, not average)
    # --------------------------------------------------
    sentiment_score = float(sum(scores))
    drivers["Signal_Count"] = len(scores)

    return RiskResult(
        value=round(sentiment_score, 2),
        drivers=drivers,
    )
