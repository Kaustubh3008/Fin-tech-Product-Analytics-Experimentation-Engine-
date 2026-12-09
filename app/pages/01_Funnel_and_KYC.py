"""Interactive onboarding and KYC diagnostics."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app import queries
from app.dashboard import AMBER, TEAL, chart, page, percent, query, readable


def show(dates):
    options = query(queries.ACQUISITION_FILTERS).iloc[0]
    left, right = st.columns(2)
    channel = left.selectbox("Acquisition channel", [None, *options["channels"]], format_func=lambda x: readable(x) if x else "All channels")
    os = right.selectbox("Device OS", [None, *options["operating_systems"]], format_func=lambda x: x if x else "All operating systems")
    filters = {**dates, "channel": channel, "os": os}
    funnel = query(queries.FUNNEL, **filters)
    kyc = query(queries.KYC, **filters)
    st.subheader("Onboarding funnel")
    if funnel.empty or funnel.iloc[0]["reached"] == 0:
        st.info("No installations match these filters.")
    else:
        funnel["step"] = funnel["event_name"].map(readable)
        fig = go.Figure(go.Funnel(
            x=funnel["reached"], y=funnel["step"], textinfo="value+percent previous",
            marker={"color": TEAL}, connector={"line": {"color": "#8fb4ad"}},
        ))
        chart(fig, "onboarding", 510)
        steps = funnel["previous_reached"].where(funnel["previous_reached"].gt(0))
        table = pd.DataFrame({
            "Step": funnel["step"], "Reached": funnel["reached"],
            "Dropped": (funnel["previous_reached"] - funnel["reached"]).astype("Int64"),
            "Drop-off rate": (1 - funnel["reached"].div(steps)).map(percent),
        })
        st.dataframe(table, hide_index=True)
        st.caption("The date range selects installation cohorts. Subsequent steps use the observed path through the extract.")

    st.subheader("KYC drop-off")
    if kyc.empty:
        st.info("No KYC applications started with these filters.")
        return
    totals = kyc[["started", "uploaded", "submitted", "approved", "rejected"]].sum()
    steps = ["Started", "Uploaded", "Submitted"]
    progressed = [totals.uploaded, totals.submitted, totals.approved + totals.rejected]
    stalled = [totals.started - progressed[0], totals.uploaded - progressed[1], totals.submitted - progressed[2]]
    fig = go.Figure([
        go.Bar(name="Reached next step", y=steps, x=progressed, orientation="h", marker_color=TEAL),
        go.Bar(name="Still at this step at cutoff", y=steps, x=stalled, orientation="h", marker_color=AMBER),
    ])
    fig.update_layout(barmode="stack", legend=dict(orientation="h"), xaxis_title="Applications")
    fig.update_yaxes(autorange="reversed")
    chart(fig, "kyc", 320)
    a, b = st.columns(2)
    a.metric("Approved", f"{totals.approved:,}", border=True)
    b.metric("Rejected", f"{totals.rejected:,}", border=True)
    st.caption("The date range selects KYC start dates. Pending decisions can appear as stalls at the extract cutoff.")


with page("Funnel & KYC", "funnel", "Follow onboarding from install to payment and find where KYC applications stall.") as dates:
    if dates is not None:
        show(dates)
