"""
Russell 3000 breadth ingestion.

Scrapes Barchart to extract:
- % of stocks making new 1-month highs
- % of stocks making new 1-month lows

Source:
https://www.barchart.com/stocks/indices/russell/russell3000?viewName=technical

Design principles:
- No scoring logic
- No thresholds
- No UI
- Automatic raw-data caching
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup

from utils.cache import (
    is_cache_valid,
    load_cached_json,
    save_json,
)
from utils.config import RAW_DATA_DIR


# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------

BARCHART_URL = (
    "https://www.barchart.com/stocks/indices/russell/"
    "russell3000?viewName=technical"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0 Safari/537.36"
    )
}

REQUEST_TIMEOUT = 15

CACHE_PATH = RAW_DATA_DIR / "russell_breadth" / "latest.json"
CACHE_TTL_HOURS = 24


# ---------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class RussellBreadth:
    """
    Russell breadth snapshot.
    """

    highs_pct: float
    lows_pct: float


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def _extract_percentage(text: str) -> float:
    """
    Extract percentage from strings like:
        '484 (19%)'
        '888 (35%)'
    """
    match = re.search(r"\((\d+(?:\.\d+)?)%\)", text)
    if not match:
        raise ValueError(f"Unable to parse percentage from '{text}'")
    return float(match.group(1))


def _scrape_russell_breadth_from_barchart() -> RussellBreadth:
    """
    Scrape Russell breadth data directly from Barchart HTML.
    """
    response = requests.get(
        BARCHART_URL,
        headers=HEADERS,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    highs_pct: float | None = None
    lows_pct: float | None = None

    for row in soup.find_all("tr"):
        label_cell = row.find("td", class_="text-left")
        value_cell = row.find("td", class_="text-center")

        if not label_cell or not value_cell:
            continue

        label = label_cell.get_text(strip=True)
        value_text = value_cell.get_text(strip=True)

        if "Today's New Highs" in label:
            highs_pct = _extract_percentage(value_text)

        elif "Today's New Lows" in label:
            lows_pct = _extract_percentage(value_text)

    if highs_pct is None or lows_pct is None:
        raise RuntimeError(
            "Failed to scrape Russell breadth data. "
            "Barchart page structure may have changed."
        )

    return RussellBreadth(
        highs_pct=highs_pct,
        lows_pct=lows_pct,
    )


# ---------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------

def fetch_russell_breadth() -> RussellBreadth:
    """
    Fetch Russell 3000 breadth data with automatic caching.

    Returns:
        RussellBreadth
    """
    if is_cache_valid(CACHE_PATH, CACHE_TTL_HOURS):
        payload = load_cached_json(CACHE_PATH)
        return RussellBreadth(**payload)

    breadth = _scrape_russell_breadth_from_barchart()

    save_json(
        CACHE_PATH,
        {
            "highs_pct": breadth.highs_pct,
            "lows_pct": breadth.lows_pct,
        },
    )

    return breadth
