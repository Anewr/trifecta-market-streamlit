"""
Breadth score interface.

Thin wrapper around ingestion.breadth.
"""

from ingestion.breadth import fetch_latest_breadth_score


def get_breadth_score():
    """
    Returns:
        BreadthResult
    """
    return fetch_latest_breadth_score()

