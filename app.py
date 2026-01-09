"""
Streamlit UI for the Macro Market Tone Scoring Dashboard.

This app is intentionally thin:
- Ingestion logic lives in ingestion/*
- Scoring orchestration lives in scoring/*
- UI only displays scores and drivers
"""

from __future__ import annotations

from datetime import date
from typing import Dict

import json
import streamlit as st
import pandas as pd
import plotly.express as px

from scoring.all_scores import compute_market_tone_score
from utils.config import SNAPSHOT_DIR
from utils.io import save_snapshot


# ---------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------

def _format_score(x: float) -> str:
    return f"{x:+.2f}"


def _interpret_liquidity_score(score: float) -> str:
    """Interpret liquidity score based on the scoring table."""
    if score <= -1.5:
        return "Tightening fast"
    elif score <= -0.5:
        return "Tightening"
    elif score < 0.5:
        return "Neutral"
    elif score < 1.5:
        return "Easing"
    else:
        return "Strong easing"


def _interpret_breadth_score(score: float) -> str:
    """Interpret breadth score."""
    if score <= -1.5:
        return "Very weak breadth"
    elif score <= -0.5:
        return "Weak breadth"
    elif score < 0.5:
        return "Neutral"
    elif score < 1.5:
        return "Strong breadth"
    else:
        return "Very strong breadth"


def _interpret_sentiment_score(score: float) -> str:
    """Interpret sentiment score."""
    if score <= -1.5:
        return "Strongly bearish"
    elif score <= -0.5:
        return "Bearish"
    elif score < 0.5:
        return "Neutral"
    elif score < 1.5:
        return "Bullish"
    else:
        return "Strongly bullish"


def _get_liquidity_calculation_explanation() -> str:
    """Return explanation of how liquidity score is calculated."""
    return """
    **Liquidity Score Calculation:**
    
    The liquidity score is computed from multiple components, each contributing +1, -1, or 0:
    
    1. **Baa Corporate Yield Z-Score** (FRED: BAA)
       - Z-score < -2 → +1 (very low yields, easing)
       - Z-score > +2 → -1 (very high yields, tightening)
       - Otherwise → 0
       - *Calculation: (current_value - mean) / std_dev over 252 trading days*
    
    2. **LQD RSI Divergence** (iShares iBoxx $ Investment Grade Corporate Bond ETF)
       - Price down, RSI up → +1 (bullish divergence, easing signal)
       - Price up, RSI down → -1 (bearish divergence, tightening signal)
       - Otherwise → 0
       - *RSI: Relative Strength Index (14-period)*
    
    3. **IEF RSI Divergence** (iShares 7-10 Year Treasury Bond ETF)
       - Same logic as LQD divergence
    
    4. **LQD/IEF RSI Ratio**
       - Ratio > 1 → -1 (corporate bonds outperforming, bearish signal)
       - Ratio < 1 → +1 (treasuries outperforming, bullish signal)
       - Ratio = 1 → 0
    
    5. **Russell 3000 Breadth** (High/Low Ratio)
       - Ratio ≥ 2 → +1 (strong breadth, easing)
       - Ratio ≤ 0.5 → -1 (weak breadth, tightening)
       - Otherwise → 0
    
    **Final Score:** Sum of all component scores
    """


def _get_breadth_calculation_explanation() -> str:
    """Return explanation of how breadth score is calculated."""
    return """
    **Breadth Score Calculation:**
    
    The breadth score measures market breadth using NYSE 1 Month High/Low data:
    
    1. **NYSE 1 Month High % Total**
       - Percentage >= 60% → +1 (strong breadth, bullish)
       - Percentage between 40-60% → 0 (neutral)
       - Percentage < 40% → 0 (below threshold)
       - *Data: Scraped from Barchart*
       - *Calculation: (NYSE 1 Month Highs / Total NYSE Stocks) × 100*
    
    2. **NYSE 1 Month Low % of Total**
       - Percentage >= 40% → -1 (weak breadth, bearish)
       - Percentage between 40-60% → 0 (neutral)
       - Percentage < 40% → 0 (below threshold)
       - *Data: Scraped from Barchart*
       - *Calculation: (NYSE 1 Month Lows / Total NYSE Stocks) × 100*
    
    **Final Score:** Sum of all component scores
    
    **Interpretation:**
    - Positive scores indicate strong market breadth (many stocks making new highs)
    - Negative scores indicate weak market breadth (many stocks making new lows)
    """


def _get_sentiment_calculation_explanation() -> str:
    """Return explanation of how sentiment score is calculated."""
    return """
    **Sentiment Score Calculation:**
    
    The sentiment score measures investor sentiment and risk-on vs risk-off behavior:
    
    1. **S&P 500 Z-Score** (based on daily close)
       - Z-score < -2 → +1 (oversold, bullish signal)
       - Z-score > +2 → -1 (overbought, bearish signal)
       - Otherwise → 0
       - *Calculation: (current_SP500 - mean) / std_dev over 252 trading days*
       - *Data: FRED SP500 (S&P 500 Index daily close)*
    
    2. **S&P Put/Call Ratio (10-day MA)**
       - Ratio > 1.1 → +1 (high put/call = bearish sentiment = contrarian bullish)
       - Ratio < 0.85 → -1 (low put/call = bullish sentiment = contrarian bearish)
       - Otherwise → 0
       - *Data: YCharts.com (CBOE SPX Put/Call Ratio)*
       - *Calculation: 10-day moving average of daily Put/Call ratios*
    
    3. **VIX Z-Score** (CBOE Volatility Index)
       - Z-score < -1 → +1 (low volatility, complacency/bullish sentiment)
       - Z-score > +1 → -1 (high volatility, fear/bearish sentiment)
       - Otherwise → 0
       - *Calculation: (current_VIX - mean) / std_dev over 252 trading days*
       - *Data: FRED VIXCLS (VIX Closing Price)*
    
    **Final Score:** Sum of all component scores
    
    **Interpretation:**
    - Positive scores indicate bullish sentiment / risk-on behavior
    - Negative scores indicate bearish sentiment / risk-off behavior
    """


def _render_dimension(title: str, value: float, drivers: Dict, score_type: str = "liquidity") -> None:
    st.subheader(title)
    
    # Display metric with interpretation
    col_metric, col_interp = st.columns([2, 3])
    with col_metric:
        st.metric(title, _format_score(value))
    
    with col_interp:
        if score_type == "liquidity":
            interpretation = _interpret_liquidity_score(value)
        elif score_type == "breadth":
            interpretation = _interpret_breadth_score(value)
        elif score_type == "sentiment":
            interpretation = _interpret_sentiment_score(value)
        else:
            interpretation = "Unknown"
        
        st.info(f"**Level:** {interpretation}")

    # Drivers expander
    if drivers:
        with st.expander("Drivers"):
            st.json(drivers)
    
    # Calculation explanation expander
    with st.expander("How is this calculated?"):
        if score_type == "liquidity":
            st.markdown(_get_liquidity_calculation_explanation())
        elif score_type == "breadth":
            st.markdown(_get_breadth_calculation_explanation())
        elif score_type == "sentiment":
            st.markdown(_get_sentiment_calculation_explanation())


# ---------------------------------------------------------------------
# History chart
# ---------------------------------------------------------------------

def render_liquidity_history() -> None:
    files = sorted(SNAPSHOT_DIR.glob("*.json"))
    if not files:
        return

    records = []
    for f in files:
        with open(f, "r") as fh:
            snap = json.load(fh)
            records.append(
                {
                    "date": snap["date"],
                    "liquidity": snap["liquidity"],
                }
            )

    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])

    fig = px.line(
        df,
        x="date",
        y="liquidity",
        title="Liquidity Score History",
    )
    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------
# Main app
# ---------------------------------------------------------------------

def main() -> None:
    st.set_page_config(
        page_title="Macro Market Tone Score",
        layout="wide",
    )

    st.title("Macro Market Tone Scoring Dashboard")

    # Initialize session state for results
    if "results" not in st.session_state:
        st.session_state.results = None

    # --------------------------------------------------
    # Compute button
    # --------------------------------------------------
    st.markdown("---")
    col_button, col_status = st.columns([1, 4])
    
    with col_button:
        if st.button("Calculate Market Tone", type="primary", use_container_width=True):
            with st.spinner("Computing macro scores..."):
                try:
                    st.session_state.results = compute_market_tone_score()
                    st.success("Calculations completed!")
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Calculation failed: {exc}")
                    st.session_state.results = None
    
    with col_status:
        if st.session_state.results is None:
            st.info("Click the button above to fetch data and calculate market tone scores.")

    # Only display results if they exist
    if st.session_state.results is None:
        st.stop()
    
    result = st.session_state.results

    # --------------------------------------------------
    # Top row: three dimensions
    # --------------------------------------------------
    st.markdown("---")
    col1, col2, col3 = st.columns(3, gap="large")

    with col1:
        _render_dimension(
            "Liquidity",
            result.liquidity,
            result.drivers["liquidity"],
            score_type="liquidity",
        )

    with col2:
        _render_dimension(
            "Breadth",
            result.breadth,
            result.drivers["breadth"],
            score_type="breadth",
        )

    with col3:
        _render_dimension(
            "Sentiment",
            result.sentiment,
            result.drivers["sentiment"],
            score_type="sentiment",
        )

    # --------------------------------------------------
    # Composite
    # --------------------------------------------------
    st.markdown("---")

    st.subheader("Composite Market Tone Score")
    
    col1, col2 = st.columns([2, 3])
    with col1:
        st.metric("Market Tone", _format_score(result.composite))
    
    with col2:
        if result.composite <= -5:
            composite_interp = "Strongly Bearish"
        elif result.composite <= -2:
            composite_interp = "Bearish"
        elif result.composite < 2:
            composite_interp = "Neutral"
        elif result.composite < 5:
            composite_interp = "Bullish"
        else:
            composite_interp = "Strongly Bullish"
        st.info(f"**Market Tone:** {composite_interp}")
    
    with st.expander("How is the Composite Score calculated?"):
        st.markdown("""
        **Composite Market Tone Score Calculation:**
        
        The composite score is the sum of the three dimension scores:
        
        - **Liquidity Score** (sum of liquidity components)
        - **Breadth Score** (sum of breadth components)
        - **Sentiment Score** (sum of sentiment components)
        
        **Formula:**
        ```
        Composite = Liquidity + Breadth + Sentiment
        ```
        
        **Interpretation:**
        - **Positive scores** indicate a supportive/bullish market environment
        - **Negative scores** indicate a restrictive/bearish market environment
        - Scores range from -7 (most bearish) to +7 (most bullish)
        
        Each dimension score is the sum of its individual component scores (+1, 0, or -1).
        The composite provides a single metric summarizing the overall macro market tone
        by combining liquidity conditions, breadth, and sentiment.
        """)

    # --------------------------------------------------
    # Sidebar actions
    # --------------------------------------------------
    st.sidebar.header("Actions")

    if st.sidebar.button("Save Snapshot", type="primary"):
        payload = {
            "date": str(date.today()),
            "liquidity": result.liquidity,
            "breadth": result.breadth,
            "sentiment": result.sentiment,
            "composite": result.composite,
            "drivers": result.drivers,
        }

        try:
            path = save_snapshot(payload)
            st.sidebar.success(f"Saved snapshot: {path}")
        except Exception as exc:  # noqa: BLE001
            st.sidebar.error(f"Save failed: {exc}")

    st.sidebar.markdown("---")
    st.sidebar.caption("Snapshots are point-in-time macro states.")

    # --------------------------------------------------
    # History
    # --------------------------------------------------
    st.markdown("---")
    render_liquidity_history()


if __name__ == "__main__":
    main()
