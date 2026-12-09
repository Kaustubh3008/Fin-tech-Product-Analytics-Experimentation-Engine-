"""Analyze resolved non-top-up payments in PostgreSQL and export measured reliability."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.genmod.families import Binomial
from statsmodels.genmod.generalized_linear_model import GLM
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import proportion_confint

from src.config import PROJECT_ROOT
from src.db import get_engine
from src.simulate import params as simulation

ALPHA = 0.05
MIN_ATTEMPTS = 200
MIN_OUTCOMES_PER_SIDE = 5
EXPECTED_FAILURE_RANGE = (0.02, 0.06)
EXPORT_DIR = PROJECT_ROOT / "data" / "exports"
SQL_FILE = PROJECT_ROOT / "sql" / "04_reliability.sql"
OS_VERSION_REFERENCE = {"android": "15", "ios": "18"}
REFERENCES = {"bank_code": "bank_a", "device_os": "android", "device_tier": "mid",
              "channel": "contact", "iso_weekday": 1}


def rate_intervals(counts, min_attempts=MIN_ATTEMPTS):
    """Attach failure rates, two-sided Wilson intervals, and a volume eligibility flag."""
    frame = counts.copy()
    total, failed = frame["resolved_attempts"], frame["failed_attempts"]
    if min_attempts < 1 or (failed < 0).any() or (failed > total).any():
        raise ValueError("Require a positive threshold and 0 <= failures <= resolved attempts")
    observed = total.gt(0)
    frame["failure_rate"] = failed.div(total.where(observed))
    frame["wilson_ci_low"] = np.nan
    frame["wilson_ci_high"] = np.nan
    if observed.any():
        low, high = proportion_confint(failed[observed], total[observed], alpha=ALPHA, method="wilson")
        frame.loc[observed, "wilson_ci_low"] = np.clip(low, 0, 1)
        frame.loc[observed, "wilson_ci_high"] = np.clip(high, 0, 1)
    frame["min_resolved_attempts"] = min_attempts
    frame["eligible_for_screen"] = total.ge(min_attempts)
    return frame


def excess_failures(segments, daily):
    """Estimate avoided failures for the worst eligible segment at the platform's daily median."""
    baseline = daily.loc[daily["eligible_for_screen"], "failure_rate"]
    eligible = segments.loc[segments["eligible_for_screen"] & segments["segment_type"].ne("platform")]
    if baseline.empty or eligible.empty:
        raise ValueError("No supported baseline days or segments")
    median = float(baseline.median())
    worst = eligible.sort_values(
        ["failure_rate", "resolved_attempts", "segment_type", "segment_key"],
        ascending=[False, False, True, True],
    ).iloc[0]
    expected = worst["resolved_attempts"] * median
    return {
        "segment_type": worst["segment_type"], "segment_key": worst["segment_key"],
        "resolved_attempts": int(worst["resolved_attempts"]), "observed_failures": int(worst["failed_attempts"]),
        "observed_failure_rate": worst["failure_rate"], "platform_median_daily_failure_rate": median,
        "eligible_baseline_days": len(baseline), "expected_failures_at_median": expected,
        "estimated_excess_failures": max(0.0, worst["failed_attempts"] - expected),
    }


def failure_mix(segments, reason_counts):
    """Give each observed segment every documented reason, including zero-frequency reasons."""
    keys = ["segment_type", "segment_key"]
    totals = segments.drop(columns=["wilson_ci_low", "wilson_ci_high", "failure_rate", "screen_above_median"])
    reasons = pd.DataFrame({"failure_reason": list(simulation.FAILURE_WEIGHTS)})
    failures = reason_counts.loc[reason_counts["failure_reason"].notna(), keys + ["failure_reason", "attempts"]]
    mix = totals.merge(reasons, how="cross").merge(failures, on=keys + ["failure_reason"], how="left", validate="one_to_one")
    mix = mix.rename(columns={"attempts": "reason_failures"})
    mix["reason_failures"] = mix["reason_failures"].fillna(0).astype("int64")
    denominator = mix["failed_attempts"]
    mix["share_of_failures"] = mix["reason_failures"].div(denominator.where(denominator.gt(0)))
    mix["reason_rate_per_resolved"] = mix["reason_failures"].div(mix["resolved_attempts"])
    if not mix.groupby(keys)["reason_failures"].sum().eq(segments.set_index(keys)["failed_attempts"]).all():
        raise ValueError("Failure reason totals disagree with the segment totals")
    return mix.sort_values(keys + ["failure_reason"])


def add_indicators(columns, name, values, reference):
    for level in sorted(set(values) - {reference}):
        columns[f"{name}:{level} vs {reference}"] = values.eq(level)


def make_design(frame, detailed):
    columns = {"intercept": np.ones(len(frame), dtype=float)}
    for category, reference in REFERENCES.items():
        if reference not in set(frame[category]):
            raise ValueError(f"Missing model reference {category}: {reference}")
        add_indicators(columns, category, frame[category], reference)

    android = frame["device_os"].eq("android")
    if detailed:
        for os, reference in OS_VERSION_REFERENCE.items():
            on_os = frame["device_os"].eq(os)
            versions = set(frame.loc[on_os, "os_version"])
            if reference not in versions:
                raise ValueError(f"Missing model reference for {os} version {reference}")
            for version in sorted(versions - {reference}):
                columns[f"os_version:{os} {version} vs {reference}"] = on_os & frame["os_version"].eq(version)
        volumes = frame["local_hour"].value_counts()
        hourly = frame["local_hour"].astype(str).where(frame["local_hour"].map(volumes).ge(MIN_ATTEMPTS), "pooled_sparse_hours")
        add_indicators(columns, "hour_ist", hourly, "12")
    else:
        columns["legacy_android"] = android & frame["os_version"].isin(simulation.LEGACY_ANDROID_VERSIONS)
        columns["peak_ist"] = frame["local_hour"].isin(simulation.PEAK_HOURS)

    columns["bank_e_x_peak"] = frame["bank_code"].eq(simulation.PEAK_OUTAGE_BANK) & frame["local_hour"].isin(simulation.PEAK_HOURS)
    return pd.DataFrame(columns, index=frame.index, dtype=float)


def fit_failure_model(outcome, design, user_ids):
    """Fit a binomial GLM with user-clustered covariance for repeated attempts."""
    if pd.Series(outcome).nunique() != 2 or pd.Series(user_ids).nunique() < 2:
        raise ValueError("Both outcomes and multiple user clusters are required")
    matrix = design.to_numpy()
    if np.linalg.matrix_rank(matrix.T @ matrix) != len(design.columns):
        raise ValueError("Reliability model design is rank deficient")
    result = GLM(outcome, design, family=Binomial(), missing="raise").fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(user_ids)[0]},
    )
    if not result.converged or not np.isfinite(result.cov_params()).all().all():
        raise ValueError("Reliability model failed to converge with a finite covariance")
    return result


def odds_contrast(model, weights):
    """Estimate the OR, Wald interval, and two-sided p-value of a log-odds contrast."""
    contrast = pd.Series(0.0, index=model.params.index)
    for term, weight in weights.items():
        contrast.loc[term] = weight
    estimate = float(contrast @ model.params)
    se = float(np.sqrt(contrast @ model.cov_params() @ contrast))
    half_width = stats.norm.isf(ALPHA / 2) * se
    return {"odds_ratio": np.exp(estimate), "or_ci_low": np.exp(estimate - half_width),
            "or_ci_high": np.exp(estimate + half_width), "p_value": float(2 * stats.norm.sf(abs(estimate) / se))}


def support(mask, outcome):
    count, events = int(mask.sum()), int(outcome[mask].sum())
    return count >= MIN_ATTEMPTS and min(events, count - events) >= MIN_OUTCOMES_PER_SIDE


def add_holm(results, supported_column):
    results["holm_p"] = np.nan
    tested = results[supported_column] & results["p_value"].notna()
    if tested.any():
        results.loc[tested, "holm_p"] = multipletests(results.loc[tested, "p_value"], alpha=ALPHA, method="holm")[1]
    return results


def adjusted_failure_odds(frame):
    design = make_design(frame, detailed=True)
    model = fit_failure_model(frame["failed"], design, frame["user_id"])
    rows = []
    for term in design.columns.drop("intercept"):
        present = design[term].eq(1)
        rows.append({
            "term": term, "resolved_attempts": len(frame), "user_clusters": frame["user_id"].nunique(),
            "indicator_attempts": int(present.sum()),
            "indicator_failures": int(frame.loc[present, "failed"].sum()),
            "supported": support(present, frame["failed"]) and support(~present, frame["failed"]),
            **odds_contrast(model, {term: 1}),
        })
    results = add_holm(pd.DataFrame(rows), "supported")
    results["adjusted_p_below_alpha"] = results["holm_p"].lt(ALPHA)
    return results.sort_values(["holm_p", "term"], na_position="last")


def check_simulator_patterns(frame):
    design = make_design(frame, detailed=False)
    peak = frame["local_hour"].isin(simulation.PEAK_HOURS)
    bank_e = frame["bank_code"].eq(simulation.PEAK_OUTAGE_BANK)
    android = frame["device_os"].eq("android")
    legacy = android & frame["os_version"].isin(simulation.LEGACY_ANDROID_VERSIONS)
    low_android = android & frame["device_tier"].eq("low")
    mid_android = android & frame["device_tier"].eq("mid")
    outage = frame["failure_reason"].eq("bank_server_down").astype(int)
    timeout = frame["failure_reason"].eq("timeout").astype(int)
    outage_model = fit_failure_model(outage, design, frame["user_id"])
    timeout_model = fit_failure_model(timeout, design.drop(columns="bank_e_x_peak"), frame["user_id"])

    rows = []

    def contrast(pattern, model, outcome, coefficients, exposed, reference, multiplier, *additional_support):
        rows.append({
            "pattern": pattern, "expected_risk_multiplier": multiplier,
            "exposed_resolved": int(exposed.sum()), "reference_resolved": int(reference.sum()),
            "exposed_cause_rate": float(outcome[exposed].mean()), "reference_cause_rate": float(outcome[reference].mean()),
            "supported": all(support(group, outcome) for group in (exposed, reference, *additional_support)),
            **odds_contrast(model, coefficients),
        })

    contrast("bank_e peak outage interaction", outage_model, outage, {"bank_e_x_peak": 1},
             bank_e & peak, bank_e & ~peak, simulation.PEAK_BANK_OUTAGE_MULTIPLIER, ~bank_e & peak, ~bank_e & ~peak)
    bank_base = simulation.BANK_OUTAGE_MULTIPLIER["bank_a"]
    for bank, multiplier in simulation.BANK_OUTAGE_MULTIPLIER.items():
        if bank != "bank_a":
            contrast(f"{bank} off-peak outage vs bank_a", outage_model, outage, {f"bank_code:{bank} vs bank_a": 1},
                     frame["bank_code"].eq(bank) & ~peak, frame["bank_code"].eq("bank_a") & ~peak, multiplier / bank_base)

    contrast("peak-hour timeouts", timeout_model, timeout, {"peak_ist": 1}, peak, ~peak, simulation.PEAK_TIMEOUT_MULTIPLIER)
    contrast("low-tier vs mid-tier Android timeouts", timeout_model, timeout, {"device_tier:low vs mid": 1},
             low_android, mid_android, simulation.LOW_TIER_ANDROID_TIMEOUT_MULTIPLIER)
    contrast("Android 11/12 vs newer Android timeouts", timeout_model, timeout, {"legacy_android": 1},
             legacy, android & ~legacy, simulation.LEGACY_ANDROID_TIMEOUT_MULTIPLIER)
    contact_multiplier = simulation.CHANNEL_TIMEOUT_MULTIPLIER["contact"]
    for channel in ("qr", "upi_id", "intent"):
        contrast(f"{channel} vs contact timeouts", timeout_model, timeout, {f"channel:{channel} vs contact": 1},
                 frame["channel"].eq(channel), frame["channel"].eq("contact"),
                 simulation.CHANNEL_TIMEOUT_MULTIPLIER[channel] / contact_multiplier)

    patterns = add_holm(pd.DataFrame(rows), "supported")
    patterns["status"] = np.select(
        [~patterns["supported"], patterns["odds_ratio"].le(1), patterns["holm_p"].lt(ALPHA)],
        ["INSUFFICIENT SUPPORT", "NOT RECOVERED", "RECOVERED"],
        default="DIRECTION ONLY",
    )

    rate = frame["failed"].mean()
    failed_timeout = frame["failure_reason"].eq("timeout")
    latency = {
        "success": frame.loc[frame["failed"].eq(0), "latency_ms"].median(),
        "other_failure": frame.loc[frame["failed"].eq(1) & ~failed_timeout, "latency_ms"].median(),
        "timeout": frame.loc[failed_timeout, "latency_ms"].median(),
    }
    descriptive = pd.DataFrame([
        {"pattern": "overall failure rate within scenario target", "observed_value": rate,
         "target_low": EXPECTED_FAILURE_RANGE[0], "target_high": EXPECTED_FAILURE_RANGE[1],
         "status": "RECOVERED (DESCRIPTIVE)" if EXPECTED_FAILURE_RANGE[0] <= rate <= EXPECTED_FAILURE_RANGE[1] else "NOT RECOVERED"},
        {"pattern": "non-timeout failure median latency exceeds success", "observed_value": latency["other_failure"],
         "reference_value": latency["success"], "status": "RECOVERED (DESCRIPTIVE)" if latency["other_failure"] > latency["success"] else "NOT RECOVERED"},
        {"pattern": "timeout median latency exceeds other failures", "observed_value": latency["timeout"],
         "reference_value": latency["other_failure"], "status": "RECOVERED (DESCRIPTIVE)" if latency["timeout"] > latency["other_failure"] else "NOT RECOVERED"},
    ])
    inferential = patterns.assign(check_method="cause-specific logistic contrast, clustered by user; Holm")
    return pd.concat([inferential, descriptive.assign(check_method="descriptive")], ignore_index=True)


def export_results(results):
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".reliability-", dir=EXPORT_DIR) as location:
        stage = Path(location)
        for name, frame in results.items():
            frame.to_csv(stage / f"reliability_{name}.csv", index=False, lineterminator="\n")
        for file in sorted(stage.iterdir()):
            file.replace(EXPORT_DIR / file.name)


def main():
    engine = get_engine()
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(SQL_FILE.read_text(encoding="utf-8"))
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            attempts = pd.read_sql_query("SELECT * FROM analytics.v_reliability_attempts ORDER BY txn_id", connection)
            counts = pd.read_sql_query("SELECT * FROM analytics.v_reliability_breakdown ORDER BY segment_type, segment_key", connection)
            reasons = pd.read_sql_query("SELECT * FROM analytics.v_reliability_segment_reason_counts", connection)
            baseline = pd.read_sql_query("SELECT * FROM analytics.v_reliability_baseline_days ORDER BY local_date", connection)
    finally:
        engine.dispose()

    totals = counts.groupby("segment_type")[["resolved_attempts", "failed_attempts"]].sum()
    if not totals["resolved_attempts"].eq(len(attempts)).all() or not totals["failed_attempts"].eq(attempts["failed"].sum()).all():
        raise ValueError("Each breakdown must reconcile to the source attempts and failures")

    segments = rate_intervals(counts)
    daily = rate_intervals(baseline)
    excess = excess_failures(segments, daily)
    segments["screen_above_median"] = (
        segments["eligible_for_screen"] & segments["segment_type"].ne("platform")
        & segments["wilson_ci_low"].gt(excess["platform_median_daily_failure_rate"])
    )
    print(f"Resolved payments: {len(attempts):,} | failures: {attempts['failed'].sum():,} "
          f"({attempts['failed'].mean():.4%}) | minimum segment support: {MIN_ATTEMPTS}", flush=True)
    odds = adjusted_failure_odds(attempts)
    patterns = check_simulator_patterns(attempts)
    results = {
        "segments": segments, "failure_mix": failure_mix(segments, reasons), "odds_ratios": odds,
        "daily_baseline": daily, "excess_failures": pd.DataFrame([excess]), "pattern_checks": patterns,
    }
    export_results(results)

    for name, frame in results.items():
        print(f"reliability_{name}.csv | {len(frame):,} rows")
    print("\nExcess-failures estimate")
    print(results["excess_failures"].to_string(index=False, float_format=lambda x: f"{x:.6g}"))
    print("\nAdjusted odds ratios with strongest statistical support")
    main_columns = ["term", "odds_ratio", "or_ci_low", "or_ci_high", "holm_p"]
    print(odds[main_columns].head().to_string(index=False, float_format=lambda x: f"{x:.6g}"))
    print("\nSimulator pattern checks")
    pattern_columns = ["pattern", "status", "odds_ratio", "or_ci_low", "or_ci_high", "holm_p",
                       "observed_value", "reference_value"]
    print(patterns[pattern_columns].to_string(index=False, na_rep="", float_format=lambda x: f"{x:.6g}"))


if __name__ == "__main__":
    main()
