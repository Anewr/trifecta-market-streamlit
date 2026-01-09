"""
CFTC Commitment of Traders ingestion.

Source:
https://www.cftc.gov/dea/newcot/FinFutWk.txt

Purpose:
- Extract large speculator (non-commercial) positioning
- Compute net position and z-score for equity index futures
- Cache raw CFTC data for reproducibility and stability
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from utils.cache import is_cache_valid, load_cached_csv, save_csv
from utils.config import RAW_DATA_DIR


# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------

CFTC_URL = "https://www.cftc.gov/dea/newcot/FinFutWk.txt"

CACHE_PATH = RAW_DATA_DIR / "cftc" / "FinFutWk.csv"
CACHE_TTL_HOURS = 24 * 7  # weekly refresh


# ---------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class CFTCPositioning:
    """
    Large speculator positioning snapshot.
    """

    zscore: float
    net_position: int


# ---------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------

def fetch_cftc_equity_positioning(
    market_name: str = "S&P 500 Consolidated",
) -> CFTCPositioning:
    """
    Fetch and compute large speculator positioning z-score
    for a given equity futures market.

    Args:
        market_name: CFTC market name (exact match)

    Returns:
        CFTCPositioning
    """

    # --------------------------------------------------
    # Load cached raw data or fetch fresh
    # --------------------------------------------------
    if is_cache_valid(CACHE_PATH, CACHE_TTL_HOURS):
        df = load_cached_csv(CACHE_PATH)
    else:
        df = pd.read_csv(CFTC_URL)
        save_csv(CACHE_PATH, df)

    df.columns = [c.strip() for c in df.columns]

    # --------------------------------------------------
    # Filter for market
    # --------------------------------------------------
    market_df = df[df["Market_and_Exchange_Names"] == market_name].copy()

    if market_df.empty:
        raise RuntimeError(f"CFTC market not found: {market_name}")

    # --------------------------------------------------
    # Large speculator net position
    # --------------------------------------------------
    market_df["net_spec"] = (
        market_df["Noncommercial_Long_All"]
        - market_df["Noncommercial_Short_All"]
    )

    market_df = market_df.sort_values("Report_Date_as_YYYY-MM-DD")

    net_series = market_df["net_spec"]

    zscore = float(
        (net_series.iloc[-1] - net_series.mean())
        / net_series.std()
    )

    return CFTCPositioning(
        zscore=round(zscore, 2),
        net_position=int(net_series.iloc[-1]),
    )
