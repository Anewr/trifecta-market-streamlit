"""
Central configuration for the Macro Market Tone application.

All constants, thresholds, and parameters live here to ensure:
- No magic numbers in logic code
- Easy tuning without refactoring
- Auditability and reproducibility
"""

from __future__ import annotations

import os
import ssl
from pathlib import Path

import certifi
from dotenv import load_dotenv

# ---------------------------------------------------------------------
# Configure SSL certificates (fix for macOS SSL certificate issues)
# ---------------------------------------------------------------------

# Set environment variables for libraries that respect them (requests, etc.)
os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

# For urllib (used by fredapi), disable SSL verification as workaround
# TODO: Properly install certificates using: /Applications/Python\ 3.13/Install\ Certificates.command
# This is a development workaround for macOS SSL certificate issues
# In production, properly install certificates instead of disabling verification
ssl._create_default_https_context = ssl._create_unverified_context

# ---------------------------------------------------------------------
# Load environment variables
# ---------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------

DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
SNAPSHOT_DIR = DATA_DIR / "snapshots"

RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------

# Try to get API key from multiple sources (priority order):
# 1. Streamlit secrets (for cloud deployments)
# 2. Environment variable
# 3. .env file (already loaded by load_dotenv above)

FRED_API_KEY = os.getenv("FRED_API_KEY")

# Try Streamlit secrets if available (only works when running in Streamlit)
try:
    import streamlit as st
    from streamlit.errors import StreamlitSecretNotFoundError
    
    try:
        # Try to access Streamlit secrets (only works in Streamlit runtime)
        if hasattr(st, "secrets"):
            FRED_API_KEY = st.secrets.get("FRED_API_KEY", FRED_API_KEY) or FRED_API_KEY
    except (StreamlitSecretNotFoundError, AttributeError, RuntimeError, KeyError, TypeError):
        # Not running in Streamlit, secrets not configured, or not in Streamlit context
        # Fall back to environment variable (already set above)
        pass
except ImportError:
    # Streamlit not installed (shouldn't happen, but handle gracefully)
    pass

if not FRED_API_KEY:
    raise RuntimeError(
        "FRED_API_KEY not set.\n\n"
        "Set it in one of the following ways:\n"
        "1) Create a .env file with FRED_API_KEY=your_key (recommended for local)\n"
        "2) For Streamlit Cloud: Add it in Settings > Secrets\n"
        "3) Export it in your shell: export FRED_API_KEY=your_key\n"
        "4) Add it to your IDE run configuration\n\n"
        "Get your free API key from: https://fred.stlouisfed.org/docs/api/api_key.html"
    )

# ---------------------------------------------------------------------
# Liquidity configuration
# ---------------------------------------------------------------------

LIQUIDITY_LOOKBACK = 252  # ~1 trading year
RSI_PERIOD = 14
DIVERGENCE_LOOKBACK = 20

# ---------------------------------------------------------------------
# Scoring ranges
# ---------------------------------------------------------------------

SCORE_MIN = -2.0
SCORE_MAX = 2.0
SCORE_STEP = 0.25

DEFAULT_LIQUIDITY_SCORE = 0.0
DEFAULT_BREADTH_SCORE = 0.0
DEFAULT_SENTIMENT_SCORE = 0.0

# ---------------------------------------------------------------------
# Composite weights
# ---------------------------------------------------------------------

WEIGHTS = {
    "liquidity": 0.4,
    "sentiment": 0.3,
    "breadth": 0.3,
}
