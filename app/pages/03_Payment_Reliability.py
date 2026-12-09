"""Payment reliability by bank, device, channel, and time."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import queries
from app.dashboard import AMBER, NAVY, TEAL, chart, page, percent, query, readable
from src.analysis.reliability import MIN_ATTEMPTS


def breakdown(segments, dimension):
    detail = segments.loc[segments["dimension"].eq(dimension)].copy()
    if detail.empty:
        st.info("No attempts are available for this breakdown.")
        return
    if dimension == "hour":
        detail = detail.sort_values("label")
        figure = px.line(detail, x="label", y="failure_rate", markers=True, custom_data=["attempts", "failures"],
                         labels={"label": "Hour (IST)", "failure_rate": "Failure rate"},
                         color_discrete_sequence=[TEAL])
        figure.update_traces(hovertemplate="%{x}:00 IST<br>%{y:.2%}<br>%{customdata[1]:,} failures / %{customdata[0]:,} attempts<extra></extra>")
        figure.update_yaxes(tickformat=".1%")
    else:
        detail = detail.sort_values(["failure_rate", "attempts"])
        figure = px.bar(detail, y="label", x="failure_rate", orientation="h", custom_data=["attempts", "failures"],
                        labels={"label": dimension.title(), "failure_rate": "Failure rate"},
                        color_discrete_sequence=[TEAL])
        figure.update_traces(hovertemplate="%{y}<br>%{x:.2%}<br>%{customdata[1]:,} failures / %{customdata[0]:,} attempts<extra></extra>")
        figure.update_xaxes(tickformat=".1%")
    chart(figure, f"reliability_{dimension}", max(310, min(710, len(detail) * 24 + 95)))


def bank_heatmap(segments):
    cells = segments.loc[segments["dimension"].eq("bank_hour")].copy()
    if cells.empty:
        st.info("No bank and hour combinations match this range.")
        return
    cells["local_hour"] = cells["local_hour"].astype(int)
    cells["display_rate"] = cells["failure_rate"].where(cells["attempts"].ge(MIN_ATTEMPTS))
    matrix = cells.pivot(index="bank_code", columns="local_hour", values="display_rate").reindex(columns=range(24))
    counts = cells.pivot(index="bank_code", columns="local_hour", values="attempts").reindex_like(matrix)
    if not matrix.notna().any().any():
        st.info(f"No bank-hour cells reach the {MIN_ATTEMPTS:,}-attempt reporting threshold.")
        return
    fig = go.Figure(go.Heatmap(
        z=matrix.to_numpy(), x=[f"{hour:02d}:00" for hour in matrix.columns], y=matrix.index.tolist(),
        customdata=counts.to_numpy(), colorscale=[[0, "#fff2df"], [0.5, "#ef9850"], [1, "#9d3319"]],
        zmin=0, colorbar={"title": "Failure rate", "tickformat": ".1%"},
        hoverongaps=False, hovertemplate="%{y} · %{x} IST<br>Failure rate %{z:.2%}<br>%{customdata:,.0f} resolved attempts<extra></extra>",
    ))
    fig.update_layout(xaxis_title="Hour (IST)", yaxis_title="Bank")
    chart(fig, "bank_hour", 340)
    st.caption(f"Blank cells have fewer than {MIN_ATTEMPTS:,} resolved attempts or no observations.")


def show(dates):
    summary = query(queries.RELIABILITY_TOTAL, **dates).iloc[0]
    if summary.attempts == 0:
        st.info("No resolved non-top-up payments match this date range.")
        return
    cards = st.columns(4)
    cards[0].metric("Failure rate", percent(summary.failures / summary.attempts), border=True)
    cards[1].metric("Resolved payments", f"{int(summary.attempts):,}", border=True)
    cards[2].metric("p50 latency", f"{summary.p50_ms:,.1f} ms" if pd.notna(summary.p50_ms) else "—", border=True)
    cards[3].metric("p95 latency", f"{summary.p95_ms:,.1f} ms" if pd.notna(summary.p95_ms) else "—", border=True)

    segments = query(queries.RELIABILITY_SEGMENTS, **dates)
    st.subheader("Failure rate breakdown")
    for tab, dimension in zip(st.tabs(["Bank", "Device profile", "Channel", "Hour of day"]), ["bank", "device", "channel", "hour"], strict=True):
        with tab:
            breakdown(segments, dimension)

    st.subheader("Bank × hour")
    bank_heatmap(segments)

    left, right = st.columns(2)
    with left:
        st.subheader("Failure reason mix")
        reasons = query(queries.RELIABILITY_REASONS, **dates)
        if reasons.empty:
            st.info("There were no failed payments in this date range.")
        else:
            reasons["reason"] = reasons["failure_reason"].map(readable)
            figure = px.bar(
                reasons.sort_values("failures"), y="reason", x="share", orientation="h", custom_data=["failures"],
                labels={"reason": "Failure reason", "share": "Share of failures"},
                color_discrete_sequence=[AMBER],
            )
            figure.update_traces(hovertemplate="%{y}<br>%{x:.2%} · %{customdata[0]:,} failures<extra></extra>")
            figure.update_xaxes(tickformat=".0%")
            chart(figure, "failure_mix")
    with right:
        st.subheader("Daily payment latency")
        daily = query(queries.RELIABILITY_DAILY, **dates).rename(columns={"p50_latency_ms": "p50", "p95_latency_ms": "p95"})
        figure = px.line(
            daily, x="local_date", y=["p50", "p95"], markers=len(daily) == 1,
            labels={"local_date": "Payment date", "value": "Latency (ms)", "variable": "Percentile"},
            color_discrete_sequence=[TEAL, NAVY],
        )
        chart(figure, "latency_trend")
    st.caption("Resolved payments include successes and failures. Pending attempts and wallet top-ups are excluded.")


with page("Payment Reliability", "reliability", "Explore payment failures, failure reasons, and latency across the selected period.") as dates:
    if dates is not None:
        show(dates)
