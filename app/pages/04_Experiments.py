"""Experiment readouts with interval charts."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.dashboard import AMBER, TEAL, chart, experiment_rows, page, percent, pp, readable

LABELS = {
    "exp_upi_pin_simplified_flow": "Simplified UPI PIN",
    "exp_retry_on_failure_prompt": "Retry prompt",
    "first_payment_initiation_7d": "First payment initiation",
    "pin_completion_7d": "PIN completion",
    "matching_retry_2_to_16m": "Matching retry",
    "successful_matching_retry_2_to_16m": "Successful matching retry",
    "payment_attempts_per_user_7d": "Payment attempts per user",
    "payment_attempts_per_user_16m": "Payment attempts per user",
    "payment_failure_rate_7d": "Payment failure rate",
    "payment_failure_rate_16m": "Payment failure rate",
}


def probability(value):
    return f"{value:.4g}" if pd.notna(value) else "—"


def signed(value, is_mean):
    return (f"{value:+.4f}" if is_mean else pp(value)) if pd.notna(value) else "—"


def summary_table(frame):
    rows = []
    for metric in frame.itertuples(index=False):
        srm = "PASS" if min(metric.assignment_srm_p, metric.analysis_srm_p) >= metric.alpha else "FLAG"
        rows.append({
            "Experiment": metric.experiment_label, "Metric": metric.metric_label, "Role": metric.role.title(),
            "Lift": signed(metric.absolute_lift, metric.is_mean),
            "Relative lift": percent(metric.relative_lift),
            "CI": f"[{signed(metric.low, metric.is_mean)}, {signed(metric.high, metric.is_mean)}]",
            "p-value": probability(metric.p_value), "Holm p": probability(metric.holm_p_value),
            "SRM": srm, "SRM p (assigned / analyzed)": f"{probability(metric.assignment_srm_p)} / {probability(metric.analysis_srm_p)}",
            "Decision": metric.decision,
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("Rate differences use percentage points. Continuous differences use attempts per user.")


def forest(frame):
    kind = st.radio("Forest plot scale", ["Rate metrics", "Continuous metrics"], horizontal=True)
    is_mean = kind == "Continuous metrics"
    visible = frame.loc[frame["is_mean"].eq(is_mean)].dropna(subset=["absolute_lift", "low", "high"]).copy()
    if visible.empty:
        st.info("No confidence intervals are available on this scale.")
        return
    scale = 1 if is_mean else 100
    figure = go.Figure()
    for experiment, group in visible.groupby("experiment_label"):
        point, lo, hi = (group[field] * scale for field in ("absolute_lift", "low", "high"))
        figure.add_trace(go.Scatter(
            x=point, y=group["experiment_label"] + " · " + group["metric_label"],
            error_x={"type": "data", "symmetric": False, "array": (hi - point).clip(lower=0),
                     "arrayminus": (point - lo).clip(lower=0), "thickness": 1.7, "width": 4},
            mode="markers", name=experiment, marker={"size": 10, "color": TEAL if experiment == "Simplified UPI PIN" else AMBER},
            customdata=group[["low", "high"]].apply(lambda values: [signed(value, is_mean) for value in values]).to_numpy(),
            hovertemplate="%{y}<br>Lift %{x:+.3f}<br>CI [%{customdata[0]}, %{customdata[1]}]<extra></extra>",
        ))
    figure.add_vline(x=0, line_dash="dot", line_color="#64748b")
    figure.update_layout(showlegend=False, xaxis_title="Absolute lift (attempts per user)" if is_mean else "Absolute lift (percentage points)")
    figure.update_yaxes(autorange="reversed")
    chart(figure, "experiment_forest", max(320, len(visible) * 48 + 110))


def show(dates):
    frame = experiment_rows(dates)
    if frame.empty:
        st.info("No experiment assignment windows overlap this date range.")
        return
    frame["experiment_label"] = frame["experiment_name"].map(lambda key: LABELS.get(key, readable(key)))
    frame["metric_label"] = frame["metric"].map(lambda key: LABELS.get(key, readable(key)))
    frame["is_mean"] = frame["method"].str.startswith("Welch", na=False)
    st.caption("The date filter selects experiments whose analyzed assignment windows overlap the range. Each row shows the full saved experiment readout.")
    for row in frame.drop_duplicates("experiment_name").itertuples(index=False):
        st.caption(f"{row.experiment_label} · assignments {row.first_assignment:%d %b %Y}–{row.last_assignment:%d %b %Y}")
    summary_table(frame)
    st.subheader("Treatment lift and confidence intervals")
    forest(frame)
    st.caption("Binary outcome intervals use Newcombe when available. Other rows use the confidence interval saved with the metric.")


with page("Experiments", "experiments", "Compare treatment effects, sample balance, and rollout decisions.") as dates:
    if dates is not None:
        show(dates)
