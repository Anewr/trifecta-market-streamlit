"""
Risk appetite score interface.

Thin wrapper around ingestion.risk.
"""

from ingestion.risk import fetch_latest_risk_score


def get_risk_score():
    """
    Returns:
        RiskResult
    """
    return fetch_latest_risk_score()
