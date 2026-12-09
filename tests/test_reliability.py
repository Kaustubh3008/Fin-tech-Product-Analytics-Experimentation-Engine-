"""Focused checks for reliability estimates and segmentation."""

from math import exp

import numpy as np
import pandas as pd
import pytest

from src.analysis.reliability import (
    ALPHA, MIN_ATTEMPTS, excess_failures, failure_mix, fit_failure_model, odds_contrast, rate_intervals,
)
from src.simulate.params import FAILURE_WEIGHTS, SEED


def test_wilson_interval_and_minimum_volume():
    counts = pd.DataFrame({
        "resolved_attempts": [MIN_ATTEMPTS - 1, MIN_ATTEMPTS, MIN_ATTEMPTS, 0],
        "failed_attempts": [0, 20, MIN_ATTEMPTS, 0],
    })
    result = rate_intervals(counts)
    assert result["eligible_for_screen"].tolist() == [False, True, True, False]
    assert result.loc[0, "wilson_ci_low"] == pytest.approx(0)
    assert result.loc[0, "wilson_ci_high"] > 0
    assert result.loc[1, "wilson_ci_low"] < 0.1 < result.loc[1, "wilson_ci_high"]
    assert result.loc[2, "wilson_ci_high"] == pytest.approx(1)
    assert pd.isna(result.loc[3, "failure_rate"])
    with pytest.raises(ValueError, match="failures"):
        rate_intervals(pd.DataFrame({"resolved_attempts": [5], "failed_attempts": [6]}))


def test_excess_uses_daily_median_and_supported_nonplatform_segment():
    daily = rate_intervals(pd.DataFrame({
        "resolved_attempts": [250, 250, 250, 10], "failed_attempts": [5, 10, 15, 10],
    }))
    segments = rate_intervals(pd.DataFrame({
        "segment_type": ["platform", "bank_hour", "bank_hour", "bank_code"],
        "segment_key": ["all", "tiny", "worst", "other"],
        "resolved_attempts": [250, 20, 250, 250], "failed_attempts": [75, 20, 30, 25],
    }))
    result = excess_failures(segments, daily)
    assert result["segment_key"] == "worst"
    assert result["eligible_baseline_days"] == 3
    assert result["platform_median_daily_failure_rate"] == pytest.approx(0.04)
    assert result["expected_failures_at_median"] == pytest.approx(10)
    assert result["estimated_excess_failures"] == pytest.approx(20)


def test_failure_mix_denominators_and_missing_reasons():
    segments = rate_intervals(pd.DataFrame({
        "segment_type": ["bank_code", "bank_code"], "segment_key": ["a", "b"],
        "resolved_attempts": [250, 250], "failed_attempts": [10, 0],
    })).assign(screen_above_median=False)
    reasons = pd.DataFrame({
        "segment_type": ["bank_code"] * 3, "segment_key": ["a", "a", "b"],
        "failure_reason": ["timeout", "network_error", None], "attempts": [6, 4, 250],
    })
    mix = failure_mix(segments, reasons)
    assert len(mix) == 2 * len(FAILURE_WEIGHTS)
    timeout = mix.loc[mix["segment_key"].eq("a") & mix["failure_reason"].eq("timeout")].iloc[0]
    assert timeout["share_of_failures"] == pytest.approx(0.6)
    assert timeout["reason_rate_per_resolved"] == pytest.approx(6 / 250)
    assert mix.loc[mix["segment_key"].eq("b"), "share_of_failures"].isna().all()


def test_clustered_logistic_recovers_adjusted_odds_ratio():
    rng = np.random.default_rng(SEED)
    cluster = np.repeat(np.arange(3500), 3)
    confounder = np.repeat(rng.binomial(1, 0.5, 3500), 3)
    exposure = rng.binomial(1, 0.25 + 0.5 * confounder)
    design = pd.DataFrame({"intercept": 1.0, "exposed": exposure, "confounder": confounder}, dtype=float)
    true_slope = 0.55
    linear = -2.8 + true_slope * exposure + 0.75 * confounder
    outcome = rng.binomial(1, 1 / (1 + np.exp(-linear)))
    model = fit_failure_model(outcome, design, cluster)
    assert model.cov_type == "cluster"
    result = odds_contrast(model, {"exposed": 1})
    assert result["or_ci_low"] < exp(true_slope) < result["or_ci_high"]
    assert result["p_value"] < ALPHA
    combined = odds_contrast(model, {"exposed": 1, "confounder": 1})
    assert combined["odds_ratio"] == pytest.approx(exp(model.params["exposed"] + model.params["confounder"]))
    with pytest.raises(ValueError, match="rank deficient"):
        fit_failure_model(outcome, design.assign(duplicate=exposure), cluster)
