"""
Rates score interface.

Thin wrapper around ingestion.rates.
"""

from ingestion.rates import fetch_latest_rates_score


def get_rates_score():
    """
    Returns:
        RatesResult
    """
    return fetch_latest_rates_score()
