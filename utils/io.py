"""
I/O utilities for saving and loading macro snapshots.

This module is the single boundary for filesystem access.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from utils.config import SNAPSHOT_DIR


def save_snapshot(payload: Dict[str, Any]) -> Path:
    """
    Save a point-in-time macro snapshot to disk.

    Args:
        payload: Dictionary containing macro scores and drivers.

    Returns:
        Path to the saved snapshot file.
    """
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"snapshot_{timestamp}.json"
    path = SNAPSHOT_DIR / filename

    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    return path


def load_snapshots() -> List[Dict[str, Any]]:
    """
    Load all saved macro snapshots from disk.

    Returns:
        List of snapshot payloads, sorted by timestamp ascending.
    """
    if not SNAPSHOT_DIR.exists():
        return []

    snapshots: List[Dict[str, Any]] = []

    for path in sorted(SNAPSHOT_DIR.glob("snapshot_*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
                payload["_path"] = str(path)
                snapshots.append(payload)
        except (OSError, json.JSONDecodeError):
            # Skip corrupted or unreadable snapshots
            continue

    return snapshots
