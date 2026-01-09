"""
Sentiment score interface.

Thin wrapper around ingestion.risk (renamed from risk appetite to sentiment).
"""

from ingestion.risk import fetch_latest_risk_score


def get_sentiment_score():
    """
    Returns:
        RiskResult (keeping internal name for now to avoid breaking changes)
    """
    return fetch_latest_risk_score()

