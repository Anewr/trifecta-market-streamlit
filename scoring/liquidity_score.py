"""
Liquidity score interface.

Thin wrapper around ingestion.liquidity.
"""

from ingestion.liquidity import fetch_latest_liquidity_score


def get_liquidity_score():
    """
    Returns:
        LiquidityResult
    """
    return fetch_latest_liquidity_score()
