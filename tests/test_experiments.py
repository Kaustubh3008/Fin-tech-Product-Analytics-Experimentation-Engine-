"""Calibration and regression checks for the reusable experiment statistics."""

from dataclasses import replace

import numpy as np
import pytest
from scipy import stats

from src.experiments.ab import (
    ALPHA, SEED, compare_clustered_rates, compare_means, compare_proportions, holm_adjust,
    minimum_detectable_lift, minimum_sample_per_arm, rollout_decision, sample_ratio_mismatch,
)
from src.simulate import params as simulation


def test_a_a_p_values_are_calibrated():
    rng = np.random.default_rng(SEED)
    runs, n, probability = 2000, 600, 0.42
    control, treatment = rng.binomial(n, probability, size=(2, runs))
    p_values = np.array([compare_proportions(c, n, t, n).p_value for c, t in zip(control, treatment, strict=True)])
    false_positive_rate = np.mean(p_values < ALPHA)
    uniform_distance = stats.kstest(p_values, "uniform").statistic
    print(f"A/A: {runs:,} simulations, false positive rate={false_positive_rate:.3%}, KS D={uniform_distance:.5f}")
    # Binomial test statistics are discrete, so use a tolerance on the empirical CDF.
    assert 0.035 <= false_positive_rate <= 0.065
    assert uniform_distance < 0.05


def test_injected_primary_lift_is_inside_both_intervals():
    rng = np.random.default_rng(SEED)
    n = 40_000
    pin = simulation.FUNNEL_PROBABILITY["upi_pin_set"]
    payment = simulation.FUNNEL_PROBABILITY["first_payment"]
    control = pin * payment
    treatment = (pin + simulation.TREATMENT_PIN_UPLIFT) * (payment + simulation.TREATMENT_FIRST_PAYMENT_UPLIFT)
    truth = treatment - control
    result = compare_proportions(rng.binomial(n, control), n, rng.binomial(n, treatment), n)
    print(f"Injected-effect test: true={truth * 100:.4f} pp, observed={result.absolute_lift * 100:.4f} pp, "
          f"Wald=[{result.ci_low * 100:.4f}, {result.ci_high * 100:.4f}] pp, "
          f"Newcombe=[{result.newcombe_low * 100:.4f}, {result.newcombe_high * 100:.4f}] pp")
    assert result.ci_low < truth < result.ci_high
    assert result.newcombe_low < truth < result.newcombe_high
    assert result.p_value < ALPHA
    assert result.relative_lift == pytest.approx(result.absolute_lift / result.control_value)


def test_srm_and_holm():
    shares = {"control": 0.5, "treatment": 0.5}
    assert sample_ratio_mismatch({"treatment": 500, "control": 500}, shares) == (0, 1)
    chi2, p = sample_ratio_mismatch({"control": 400, "treatment": 600}, shares)
    assert chi2 == pytest.approx(40)
    assert p < ALPHA
    assert holm_adjust([0.01, 0.03, 0.04]) == pytest.approx([0.03, 0.06, 0.06])


def test_welch_and_seeded_bootstrap():
    control, treatment = [0, 1, 0, 4, 10], [0, 2, 3, 8, 20, 1]
    result = compare_means(control, treatment)
    assert result == compare_means(control, treatment)
    assert result.absolute_lift == pytest.approx(np.mean(treatment) - np.mean(control))
    assert result.p_value == pytest.approx(stats.ttest_ind(treatment, control, equal_var=False).pvalue)
    assert result.ci_low < result.absolute_lift < result.ci_high
    assert result.control_skew > 0 and result.treatment_skew > 0


def test_power_and_minimum_detectable_effect_agree_at_planned_sample():
    baseline, target = 0.31, 0.04
    minimum = minimum_sample_per_arm(baseline, target)
    assert minimum_detectable_lift(baseline, minimum, minimum) <= target
    assert minimum_detectable_lift(baseline, minimum - 1, minimum - 1) > target
    assert minimum_detectable_lift(baseline, minimum, minimum * 2) < target


def test_clustered_guardrail_and_rollout():
    guardrail = compare_clustered_rates([1, 0, 0], [3, 1, 0], [0, 1, 0], [4, 2, 0])
    assert guardrail.control_value == 1 / 4 and guardrail.treatment_value == 1 / 6
    assert guardrail.control_n == 3 and guardrail.treatment_n == 3
    assert guardrail.ci_low < guardrail.absolute_lift < guardrail.ci_high

    winner = compare_proportions(500, 1000, 600, 1000)
    loser = compare_proportions(600, 1000, 500, 1000)
    neutral = compare_proportions(500, 1000, 500, 1000)
    safe = replace(guardrail, ci_low=-0.01, ci_high=0.01)
    uncertain = replace(guardrail, ci_low=-0.01, ci_high=0.03)
    harmed = replace(guardrail, ci_low=0.03, ci_high=0.05)
    assert rollout_decision(winner, safe, (0.1, 0.1), 0.02)[0] == "SHIP"
    assert rollout_decision(winner, safe, (0.01, 0.1), 0.02)[0] == "INCONCLUSIVE"
    assert rollout_decision(winner, uncertain, (0.1,), 0.02)[0] == "INCONCLUSIVE"
    assert rollout_decision(neutral, safe, (0.1,), 0.02)[0] == "INCONCLUSIVE"
    assert rollout_decision(winner, harmed, (0.1,), 0.02)[0] == "DO NOT SHIP"
    assert rollout_decision(loser, safe, (0.1,), 0.02)[0] == "DO NOT SHIP"

def test_newcombe_difference_uses_independent_wilson_limits():
    c, nc, t, nt = 3, 20, 8, 40
    z = stats.norm.isf(ALPHA / 2)

    def wilson(events, sample):
        rate = events / sample
        scale = 1 + z**2 / sample
        center = (rate + z**2 / (2 * sample)) / scale
        half_width = z * np.sqrt(rate * (1 - rate) / sample + z**2 / (4 * sample**2)) / scale
        return center - half_width, center + half_width

    result = compare_proportions(c, nc, t, nt)
    cl, cu = wilson(c, nc)
    tl, tu = wilson(t, nt)
    control, treatment = c / nc, t / nt
    difference = treatment - control
    assert result.newcombe_low == pytest.approx(difference - np.hypot(treatment - tl, cu - control))
    assert result.newcombe_high == pytest.approx(difference + np.hypot(tu - treatment, control - cl))
