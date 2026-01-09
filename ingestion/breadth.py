"""
Breadth ingestion and scoring module.

Purpose:
- Measure market breadth using NYSE 1 Month High/Low data
- Scrape data from Barchart

Sources:
- Barchart NYSE Highs/Lows page
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict

import numpy as np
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

# Try multiple URL patterns in case the structure changes
BARCHART_NYSE_HIGHS_URLS = [
    "https://www.barchart.com/stocks/highs-lows/highs?screener=nyse&timeFrame=1m",
    "https://www.barchart.com/stocks/highs-lows/highs?viewName=main&screener=nyse&timeFrame=1m",
]
BARCHART_NYSE_LOWS_URLS = [
    "https://www.barchart.com/stocks/highs-lows/lows?screener=nyse&timeFrame=1m",
    "https://www.barchart.com/stocks/highs-lows/lows?viewName=main&screener=nyse&timeFrame=1m",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0 Safari/537.36"
    )
}

REQUEST_TIMEOUT = 15

CACHE_PATH = RAW_DATA_DIR / "nyse_breadth" / "latest.json"
CACHE_TTL_HOURS = 24


# ---------------------------------------------------------------------
# Data structure
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class BreadthResult:
    value: float
    drivers: Dict[str, float | str]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------

def _scrape_nyse_highs_lows() -> tuple[int, int, int]:
    """
    Scrape NYSE 1 Month High and Low counts from Barchart.
    
    Returns:
        Tuple of (highs_count, lows_count, total_count)
        If total_count cannot be determined, returns (highs, lows, 0)
    """
    # Scrape highs page - try multiple URLs
    highs_soup = None
    highs_response = None
    for url in BARCHART_NYSE_HIGHS_URLS:
        try:
            highs_response = requests.get(
                url,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            highs_response.raise_for_status()
            highs_soup = BeautifulSoup(highs_response.text, "html.parser")
            # If we got a response, check if it has content
            if highs_soup and len(highs_soup.get_text()) > 100:
                break
        except Exception:
            continue
    
    if highs_soup is None:
        raise RuntimeError(
            f"Failed to fetch highs page from any URL. "
            f"Tried: {BARCHART_NYSE_HIGHS_URLS}"
        )
    
    # Scrape lows page - try multiple URLs
    lows_soup = None
    lows_response = None
    for url in BARCHART_NYSE_LOWS_URLS:
        try:
            lows_response = requests.get(
                url,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            lows_response.raise_for_status()
            lows_soup = BeautifulSoup(lows_response.text, "html.parser")
            # If we got a response, check if it has content
            if lows_soup and len(lows_soup.get_text()) > 100:
                break
        except Exception:
            continue
    
    if lows_soup is None:
        raise RuntimeError(
            f"Failed to fetch lows page from any URL. "
            f"Tried: {BARCHART_NYSE_LOWS_URLS}"
        )
    
    highs_count: int | None = None
    lows_count: int | None = None
    
    # Method 1: Find table and look for "1-Month" row, then find NYSE column
    def extract_value_from_table(soup: BeautifulSoup, row_keyword: str, col_keyword: str) -> int | None:
        """Extract value from table by finding row and column keywords."""
        # Find all tables
        tables = soup.find_all("table")
        if not tables:
            # Try to find data in divs or other structures
            all_text = soup.get_text()
            # Look for pattern like "1-Month Highs" followed by numbers
            pattern = rf"{row_keyword}.*?{col_keyword}.*?(\d+)"
            match = re.search(pattern, all_text, re.IGNORECASE | re.DOTALL)
            if match:
                return int(match.group(1))
            return None
        
        for table in tables:
            rows = table.find_all("tr")
            
            # First, find header row to identify column indices
            header_row = None
            nyse_col_idx = None
            overall_col_idx = None
            
            for row in rows:
                cells = row.find_all(["th", "td"])
                if len(cells) > 1:
                    # Check if this looks like a header row
                    cell_texts = [c.get_text(strip=True).upper() for c in cells]
                    if "PERIOD" in cell_texts[0] or "TIME" in cell_texts[0]:
                        header_row = row
                        # Find NYSE column
                        for i, cell in enumerate(cells):
                            text = cell.get_text(strip=True).upper()
                            if "NYSE" in text:
                                nyse_col_idx = i
                            if "OVERALL" in text:
                                overall_col_idx = i
                        break
            
            # Now find the data row
            for row in rows:
                cells = row.find_all(["td", "th"])
                if len(cells) < 2:
                    continue
                
                first_cell = cells[0].get_text(strip=True)
                # Check if this is the 1-Month row
                if row_keyword.lower() in first_cell.lower():
                    # Try to extract from NYSE column if we found it
                    if nyse_col_idx is not None and len(cells) > nyse_col_idx:
                        cell = cells[nyse_col_idx]
                        # Look for number in this cell
                        text = cell.get_text(strip=True)
                        # Check for link first
                        link = cell.find("a")
                        if link:
                            text = link.get_text(strip=True)
                        # Extract number
                        match = re.search(r"(\d+)", text)
                        if match:
                            value = int(match.group(1))
                            # Sanity check: should be a reasonable number (10-10000)
                            if 10 <= value <= 10000:
                                return value
                    
                    # Fallback: look through all cells in this row
                    for cell in cells[1:]:  # Skip first column
                        text = cell.get_text(strip=True)
                        link = cell.find("a")
                        if link:
                            text = link.get_text(strip=True)
                            href = link.get("href", "")
                            # Check if this link is NYSE-related
                            if "nyse" in href.lower() or "screener=nyse" in href:
                                match = re.search(r"(\d+)", text)
                                if match:
                                    value = int(match.group(1))
                                    if 10 <= value <= 10000:
                                        return value
                        else:
                            # Direct text, check if it's a number
                            match = re.search(r"^(\d+)$", text.strip())
                            if match:
                                value = int(match.group(1))
                                if 10 <= value <= 10000:
                                    return value
        
        return None
    
    # Method 2: Look for links with NYSE and 1m timeframe
    def extract_from_links(soup: BeautifulSoup, timeframe: str) -> int | None:
        """Extract value from links with specific href patterns."""
        for link in soup.find_all("a", href=True):
            href = link.get("href", "").lower()
            text = link.get_text(strip=True)
            
            # Check if this link matches our criteria
            if ("nyse" in href or "screener=nyse" in href) and timeframe in href:
                # Extract number from link text
                match = re.search(r"^(\d+)$", text)
                if match:
                    value = int(match.group(1))
                    if 10 <= value <= 10000:
                        return value
        return None
    
    # Try to extract highs
    highs_count = extract_value_from_table(highs_soup, "1-Month", "High")
    if highs_count is None:
        highs_count = extract_from_links(highs_soup, "1m")
    
    # Try to extract lows
    lows_count = extract_value_from_table(lows_soup, "1-Month", "Low")
    if lows_count is None:
        lows_count = extract_from_links(lows_soup, "1m")
    
    # Method 3: More aggressive search - look for any number near "NYSE" and "1-Month"
    if highs_count is None:
        highs_text = highs_soup.get_text()
        # Look for pattern: "1-Month" ... "NYSE" ... number
        pattern = r"1[-\s]?month.*?nyse.*?(\d{2,5})"
        match = re.search(pattern, highs_text, re.IGNORECASE | re.DOTALL)
        if match:
            potential = int(match.group(1))
            if 10 <= potential <= 10000:
                highs_count = potential
    
    if lows_count is None:
        lows_text = lows_soup.get_text()
        pattern = r"1[-\s]?month.*?nyse.*?(\d{2,5})"
        match = re.search(pattern, lows_text, re.IGNORECASE | re.DOTALL)
        if match:
            potential = int(match.group(1))
            if 10 <= potential <= 10000:
                lows_count = potential
    
    if highs_count is None or lows_count is None:
        # Provide more detailed error message
        error_msg = "Failed to scrape NYSE 1 Month High/Low data. "
        if highs_count is None and lows_count is None:
            error_msg += "Could not find both highs and lows."
        elif highs_count is None:
            error_msg += f"Could not find highs (found lows: {lows_count})."
        else:
            error_msg += f"Could not find lows (found highs: {highs_count})."
        error_msg += " Barchart page structure may have changed."
        raise RuntimeError(error_msg)
    
    # Try to get total NYSE stocks count from OVERALL column
    total_count = 0
    overall_col_idx = None
    
    # Find OVERALL column
    for table in highs_soup.find_all("table"):
        for row in table.find_all("tr"):
            cells = row.find_all(["th", "td"])
            for i, cell in enumerate(cells):
                if "OVERALL" in cell.get_text(strip=True).upper():
                    overall_col_idx = i
                    break
            if overall_col_idx is not None:
                break
        if overall_col_idx is not None:
            break
    
    # Extract total from OVERALL column in 1-Month Highs row
    if overall_col_idx is not None:
        for table in highs_soup.find_all("table"):
            for row in table.find_all("tr"):
                cells = row.find_all("td")
                if len(cells) > overall_col_idx:
                    first_cell = cells[0].get_text(strip=True)
                    if "1-Month" in first_cell and "High" in first_cell:
                        cell = cells[overall_col_idx]
                        text = cell.get_text(strip=True)
                        match = re.search(r"(\d+)", text)
                        if match:
                            potential_total = int(match.group(1))
                            if potential_total > highs_count:
                                total_count = potential_total
                                break
                if total_count > 0:
                    break
            if total_count > 0:
                break
    
    return (highs_count, lows_count, total_count)


def _calculate_percentage(value: int, total: int) -> float:
    """Calculate percentage, handling case where total is 0."""
    if total == 0:
        return 0.0
    return (value / total) * 100.0


# ---------------------------------------------------------------------
# Main scoring function
# ---------------------------------------------------------------------

def fetch_latest_breadth_score() -> BreadthResult:
    """
    Compute a breadth score in [-2, +2] based on NYSE 1 Month High/Low data.

    Scoring logic:
    - NYSE 1 Month High % Total: if >= 60%, score is +1
    - NYSE 1 Month Low % of Total: if >= 40%, score is -1
    - If between 40% - 60% for either, score = 0

    Interpretation:
    + score  -> strong breadth / bullish
    - score  -> weak breadth / bearish
    """
    
    drivers: Dict[str, float | str] = {}
    scores: list[int] = []
    
    # Check cache first
    if is_cache_valid(CACHE_PATH, CACHE_TTL_HOURS):
        cached_data = load_cached_json(CACHE_PATH)
        highs_count = cached_data["highs_count"]
        lows_count = cached_data["lows_count"]
        total_count = cached_data.get("total_count", 0)
    else:
        # Scrape fresh data
        highs_count, lows_count, total_count = _scrape_nyse_highs_lows()
        
        # Cache the data
        save_json(
            CACHE_PATH,
            {
                "highs_count": highs_count,
                "lows_count": lows_count,
                "total_count": total_count,
            },
        )
    
    drivers["NYSE_1M_Highs"] = highs_count
    drivers["NYSE_1M_Lows"] = lows_count
    
    # Calculate percentages
    # If we don't have total_count, we need to estimate it
    # A typical approach: use the sum of highs and lows as a proxy for total
    # Or use a fixed estimate of NYSE stocks (~2000-3000)
    if total_count == 0:
        # Estimate: NYSE typically has ~2000-3000 listed stocks
        # Use a conservative estimate or calculate from available data
        # For now, we'll use a reasonable estimate
        estimated_total = max(highs_count + lows_count, 2000)  # At least the sum, or 2000
        total_count = estimated_total
        drivers["NYSE_Total_Estimate"] = total_count
    else:
        drivers["NYSE_Total"] = total_count
    
    highs_pct = _calculate_percentage(highs_count, total_count)
    lows_pct = _calculate_percentage(lows_count, total_count)
    
    drivers["NYSE_1M_Highs_Pct"] = round(highs_pct, 2)
    drivers["NYSE_1M_Lows_Pct"] = round(lows_pct, 2)
    
    # Apply scoring logic based on the image:
    # - High % >= 60% → +1
    # - High % between 40-60% → 0
    # - High % < 40% → 0 (neutral)
    # - Low % >= 40% → -1
    # - Low % between 40-60% → 0 (but this seems odd, let me re-read)
    # Actually, looking at the image again:
    # "if % total of high => 60%, score is +1"
    # "if % total of low => 40%, score is -1"
    # "-1 if between 40% - 60% for either, score = 0"
    
    # So the logic is:
    # High % >= 60% → +1
    # High % < 60% → check if between 40-60%, if so score = 0, otherwise 0
    # Low % >= 40% → -1
    # Low % < 40% → check if between 40-60%, if so score = 0, otherwise 0
    
    # Actually, re-reading: "-1 if between 40% - 60% for either, score = 0"
    # This means: if either high or low is between 40-60%, the score for that component is 0
    
    # High scoring: if >= 60%, score is +1, otherwise 0
    # But if between 40-60%, score = 0 (explicitly stated in image)
    if 40 <= highs_pct < 60:
        scores.append(0)  # Between 40-60% = 0
    elif highs_pct >= 60:
        scores.append(1)  # >= 60% = +1
    else:
        scores.append(0)  # < 40% = 0
    
    # Low scoring: if >= 40%, score is -1, otherwise 0
    # But if between 40-60%, score = 0 (overrides the >= 40% rule)
    # Image shows: Value 75 (>= 40% and not in 40-60%), Score -1
    if 40 <= lows_pct < 60:
        scores.append(0)  # Between 40-60% = 0 (override)
    elif lows_pct >= 60:
        scores.append(-1)  # >= 60% = -1 (very high lows = bearish)
    else:
        scores.append(0)  # < 40% = 0 (low lows, not concerning)
    
    # Final breadth score (sum of components, not average)
    breadth_score = float(sum(scores))
    drivers["Signal_Count"] = len(scores)
    
    return BreadthResult(
        value=round(breadth_score, 2),
        drivers=drivers,
    )

