"""Weekly signup-cohort retention heatmap."""

import plotly.express as px
import streamlit as st

from app import queries
from app.dashboard import chart, page, query


def show(dates):
    cohorts = query(queries.RETENTION, **dates)
    if cohorts.empty:
        st.info("No complete signup and activity weeks fall in this date range.")
        return
    cohorts["cohort_label"] = cohorts["cohort_week"].astype(str)
    matrix = cohorts.pivot(index="cohort_label", columns="week_number", values="retention_rate")
    fig = px.imshow(
        matrix.to_numpy(), x=[f"Week {offset}" for offset in matrix.columns], y=matrix.index.tolist(),
        labels={"x": "Weeks since signup", "y": "Signup week", "color": "Retention"},
        aspect="auto", zmin=0, zmax=1, color_continuous_scale=["#eaf6f3", "#52b5a7", "#006e65"],
    )
    fig.update_traces(hovertemplate="%{y}<br>%{x}<br>Retention %{z:.1%}<extra></extra>")
    fig.update_layout(coloraxis_colorbar=dict(tickformat=".0%"), xaxis=dict(side="top"))
    chart(fig, "cohort_heatmap", max(370, min(820, 30 * len(matrix) + 115)))
    st.caption("Signup establishes the week-zero baseline. Later weeks count app opens or non-top-up payment attempts. Blank cells have no complete follow-up week.")


with page("Retention", "retention", "Weekly activity among signup cohorts.") as dates:
    if dates is not None:
        show(dates)
