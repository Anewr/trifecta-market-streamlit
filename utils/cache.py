"""
Generic raw-data caching utilities.

Used by ingestion modules to:
- load cached raw data
- decide when to refresh
- persist new raw data
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd


def is_cache_valid(
    path: Path,
    ttl_hours: int,
) -> bool:
    if not path.exists():
        return False

    modified = datetime.utcfromtimestamp(path.stat().st_mtime)
    return datetime.utcnow() - modified < timedelta(hours=ttl_hours)


def load_cached_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def load_cached_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def save_csv(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
