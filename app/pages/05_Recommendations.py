"""Data-driven payment and onboarding recommendations."""

import pandas as pd
import streamlit as st

from app import queries
from app.dashboard import experiment_rows, page, percent, pp, query, readable
from src.analysis.reliability import MIN_ATTEMPTS, rate_intervals
from src.simulate import params as simulation


def reliability_recommendation(dates):
    segments = query(queries.RELIABILITY_SEGMENTS, **dates)
    baseline = query(queries.RELIABILITY_BASELINE, **dates, min_attempts=MIN_ATTEMPTS)
    eligible = segments.loc[segments["dimension"].eq("bank_hour") & segments["attempts"].ge(MIN_ATTEMPTS)]
    if baseline.empty or eligible.empty:
        return None
    worst = eligible.sort_values(["failure_rate", "attempts", "label"], ascending=[False, False, True]).iloc[0]
    median = baseline["failure_rate"].median()
    excess = max(0, worst.failures - worst.attempts * median)
    if excess <= 0:
        return None
    intervals = rate_intervals(pd.DataFrame({"resolved_attempts": [worst.attempts], "failed_attempts": [worst.failures]}))
    priority = "High" if intervals.iloc[0]["wilson_ci_low"] > median else "Medium"
    return {
        "title": f"Investigate {worst.bank_code} at {int(worst.local_hour):02d}:00 IST",
        "priority": priority,
        "evidence": f"Failure rate {worst.failure_rate:.2%} ({int(worst.failures):,} of {int(worst.attempts):,} resolved payments). "
                    f"Platform median {median:.2%} across {len(baseline):,} supported complete days.",
        "impact": f"{excess:,.1f} fewer failures at the same volume if the segment reached the benchmark.",
        "formula": f"Observed failures − resolved attempts × median daily failure rate = "
                   f"{int(worst.failures):,} − {int(worst.attempts):,} × {median:.4%}.",
    }


def kyc_recommendation(dates):
    cohorts = query(queries.KYC, **dates, channel=None, os=None)
    eligible = cohorts.loc[cohorts["started"].ge(MIN_ATTEMPTS) & cohorts["uploaded"].gt(0)].copy()
    if eligible.empty:
        return None
    platform = cohorts["uploaded"].sum() / cohorts["started"].sum()
    eligible["upload_rate"] = eligible["uploaded"] / eligible["started"]
    weakest = eligible.sort_values(["upload_rate", "started", "acquisition_channel", "device_os"], ascending=[True, False, True, True]).iloc[0]
    approval_rate = weakest.approved / weakest.uploaded
    additional = max(0, weakest.started * (platform - weakest.upload_rate) * approval_rate)
    if additional <= 0:
        return None
    return {
        "title": f"Reduce upload friction for {readable(weakest.acquisition_channel)} on {weakest.device_os}",
        "priority": "Medium",
        "evidence": f"Upload rate {weakest.upload_rate:.2%} ({int(weakest.uploaded):,} of {int(weakest.started):,} starts) "
                    f"versus {platform:.2%} platform-wide. The segment's approval rate among uploads was {approval_rate:.2%}.",
        "impact": f"{additional:,.1f} additional approvals if upload conversion reached the platform rate and downstream approval held.",
        "formula": f"Started × (platform upload rate − segment upload rate) × segment approvals per upload = "
                   f"{int(weakest.started):,} × ({platform:.4%} − {weakest.upload_rate:.4%}) × {approval_rate:.4%}.",
    }


def pin_recommendation(dates):
    results = experiment_rows(dates)
    candidates = results.loc[
        results["experiment_name"].eq(simulation.PIN_EXPERIMENT) & results["role"].eq("primary") & results["decision"].eq("SHIP")
    ]
    if candidates.empty:
        return None
    primary = candidates.iloc[0]
    if pd.isna(primary.absolute_lift) or primary.absolute_lift <= 0:
        return None
    guardrail = results.loc[results["experiment_name"].eq(simulation.PIN_EXPERIMENT) & results["role"].eq("guardrail")]
    guardrail_value = f" The payment failure rate was {percent(guardrail.iloc[0].treatment_value)} in treatment." if not guardrail.empty else ""
    treatment_n = int(primary.treatment_n)
    return {
        "title": "Roll out the simplified UPI PIN flow in the simulated scenario",
        "priority": "High",
        "evidence": f"The saved decision is {primary.decision}. First-payment initiation was "
                    f"{percent(primary.control_value)} in control and {percent(primary.treatment_value)} in treatment "
                    f"({pp(primary.absolute_lift)}).{guardrail_value}",
        "impact": f"{treatment_n * primary.absolute_lift:,.1f} additional first-payment initiations at the analyzed treatment cohort size.",
        "formula": f"Treatment users × absolute primary lift = {treatment_n:,} × {primary.absolute_lift:.4%}. "
                   f"Uses the full saved assignment window, {primary.first_assignment:%d %b %Y}–{primary.last_assignment:%d %b %Y}.",
    }


def show(dates):
    cards = [
        card for card in (reliability_recommendation(dates), kyc_recommendation(dates), pin_recommendation(dates))
        if card is not None
    ]
    if not cards:
        st.info("No recommendation meets the evidence requirements for this date range.")
        return
    for card in sorted(cards, key=lambda item: item["priority"] != "High"):
        with st.container(border=True):
            st.subheader(card["title"])
            st.markdown(f"**Priority** · {card['priority']}")
            st.markdown(f"**Evidence** · {card['evidence']}")
            st.markdown(f"**Estimated impact** · {card['impact']}")
            st.caption(card["formula"])
    st.caption("Benchmark projections hold volume and downstream rates fixed. Experiment projections use the saved simulated effect.")


with page("Recommendations", "recommendations", "Priorities for improving payment success and reducing onboarding friction.") as dates:
    if dates is not None:
        show(dates)
