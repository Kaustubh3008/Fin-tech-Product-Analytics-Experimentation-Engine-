"""Executive page for the FINAA dashboard."""

import pandas as pd
import plotly.express as px
import streamlit as st

from app import queries
from app.dashboard import TEAL, chart, page, percent, pp, previous_period, query


def show(dates):
    start, end = dates["start"], dates["end"]
    previous_start, previous_end = previous_period(start, end)
    metrics = query(queries.EXECUTIVE, **dates, previous_start=previous_start, previous_end=previous_end).set_index("period")
    columns = st.columns(4)
    for card, (label, field, definition) in zip(columns, [
        ("Activation", "activation_rate", "Seven-day first successful payment rate for mature signup weeks."),
        ("Engagement", "stickiness", "Mean weekly WAU divided by trailing 30-day MAU."),
        ("Retention", "retention", "D7 activity rate for eligible signup-day cohorts."),
        ("Reliability", "success_rate", "Successful payments divided by resolved non-top-up attempts."),
    ], strict=True):
        current = metrics.at["current", field]
        previous = metrics.at["previous", field]
        comparable = pd.notna(current) and pd.notna(previous)
        card.metric(label, percent(current), pp(current - previous) if comparable else None, help=definition, border=True)
    st.caption(
        f"Comparison period {previous_start:%d %b %Y}–{previous_end:%d %b %Y}. "
        "Deltas are percentage points and appear when both periods have data."
    )
    st.subheader("Weekly Successful Payers")
    trend = query(queries.NORTH_STAR, **dates)
    if trend.empty:
        st.info("No complete reporting weeks fall within this date range.")
    else:
        fig = px.line(
            trend, x="week_start", y="weekly_successful_payers", markers=True,
            labels={"week_start": "Week starting", "weekly_successful_payers": "Distinct successful payers"},
            color_discrete_sequence=[TEAL],
        )
        fig.update_yaxes(rangemode="tozero", separatethousands=True)
        chart(fig, "north_star", 410)
        st.caption("Distinct users with at least one successful payment in each complete reporting week.")


with page("Executive Overview", "overview", "Payments product performance across activation, engagement, retention, and reliability.") as dates:
    if dates is not None:
        show(dates)
