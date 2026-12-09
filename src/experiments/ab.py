"""Statistical comparisons for independently randomized users."""

from dataclasses import dataclass
from math import asin, ceil, pi, sin, sqrt
from operator import index

import numpy as np
from scipy import stats
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import (
    confint_proportions_2indep,
    proportion_effectsize,
    proportions_ztest,
)

ALPHA = 0.05
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_BATCH = 128
SEED = 42
TARGET_POWER = 0.80


@dataclass(frozen=True)
class Effect:
    method: str
    control_n: int
    treatment_n: int
    control_value: float | None
    treatment_value: float | None
    absolute_lift: float | None
    relative_lift: float | None
    p_value: float | None
    ci_low: float | None
    ci_high: float | None
    newcombe_low: float | None = None
    newcombe_high: float | None = None
    control_numerator: int | None = None
    treatment_numerator: int | None = None
    control_denominator: int | None = None
    treatment_denominator: int | None = None
    control_skew: float | None = None
    treatment_skew: float | None = None


def sample_ratio_mismatch(counts, expected_shares):
    """Return Pearson's chi-square statistic and p-value for the planned split."""
    if set(counts) != set(expected_shares) or len(counts) < 2:
        raise ValueError("Counts and shares must specify the same set of two or more variants")
    observed = np.array([index(counts[arm]) for arm in counts])
    shares = np.array([expected_shares[arm] for arm in counts], dtype=float)
    if np.any(observed < 0) or np.any(shares <= 0) or not np.isclose(shares.sum(), 1):
        raise ValueError("Counts must be nonnegative and expected shares must be positive and sum to one")
    expected = observed.sum() * shares / shares.sum()
    if np.any(expected < 5):
        raise ValueError("Pearson's chi-square requires at least five expected observations per arm")
    result = stats.chisquare(observed, f_exp=expected)
    return float(result.statistic), float(result.pvalue)


def compare_proportions(control_success, control_n, treatment_success, treatment_n, alpha=ALPHA):
    """Compare two binary user outcomes using a pooled z-test and two difference CIs."""
    c, nc, t, nt = map(index, (control_success, control_n, treatment_success, treatment_n))
    if nc <= 0 or nt <= 0 or not (0 <= c <= nc and 0 <= t <= nt):
        raise ValueError("Each arm needs a positive denominator and a valid success count")
    control, treatment = c / nc, t / nt
    lift = treatment - control
    if c + t in (0, nc + nt):
        p_value = 1.0
    else:
        _, p_value = proportions_ztest([t, c], [nt, nc], alternative="two-sided")
    wald = confint_proportions_2indep(t, nt, c, nc, method="wald", compare="diff", alpha=alpha)
    newcombe = confint_proportions_2indep(t, nt, c, nc, method="newcomb", compare="diff", alpha=alpha)
    return Effect(
        "two-proportion z-test", nc, nt, control, treatment, lift, lift / control if control else None,
        float(p_value), *map(float, wald), *map(float, newcombe),
        control_numerator=c, treatment_numerator=t, control_denominator=nc, treatment_denominator=nt,
    )


def user_values(values):
    values = np.asarray(values, dtype=float)
    if values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all():
        raise ValueError("Each arm needs at least two finite one-dimensional user observations")
    return values


def _mean_difference(treatment, control, axis):
    return np.mean(treatment, axis=axis) - np.mean(control, axis=axis)


def _skew(values):
    if len(values) >= 3 and np.ptp(values) > 0:
        return float(stats.skew(values, bias=False))
    return None


def compare_means(control, treatment, seed=SEED, alpha=ALPHA, resamples=BOOTSTRAP_RESAMPLES):
    """Compare user means using Welch's test and a seeded percentile bootstrap."""
    c, t = user_values(control), user_values(treatment)
    cm, tm = float(c.mean()), float(t.mean())
    lift = tm - cm
    p_value = None
    if np.var(c, ddof=1) + np.var(t, ddof=1) > 0:
        p_value = float(stats.ttest_ind(t, c, equal_var=False, alternative="two-sided").pvalue)
    result = stats.bootstrap(
        (t, c), _mean_difference, vectorized=True, paired=False, n_resamples=resamples,
        batch=BOOTSTRAP_BATCH, confidence_level=1 - alpha, method="percentile", rng=np.random.default_rng(seed),
    )
    return Effect(
        "Welch t-test; percentile bootstrap CI", len(c), len(t), cm, tm, lift,
        lift / cm if cm else None, p_value, float(result.confidence_interval.low), float(result.confidence_interval.high),
        control_skew=_skew(c), treatment_skew=_skew(t),
    )


def _user_ratio(numerator, denominator):
    x, y = user_values(numerator), user_values(denominator)
    if x.shape != y.shape or np.any(x < 0) or np.any(y < x):
        raise ValueError("Ratio inputs must be aligned with 0 <= numerator <= denominator")
    total_x, total_y = int(x.sum()), int(y.sum())
    if not np.all(x == np.floor(x)) or not np.all(y == np.floor(y)):
        raise ValueError("Ratio numerators and denominators must be counts")
    if not total_y:
        return len(x), total_x, total_y, None, None
    rate = total_x / total_y
    influence = (x - rate * y) / y.mean()
    mean_variance = float(np.var(influence, ddof=1) / len(x))
    return len(x), total_x, total_y, rate, mean_variance


def compare_clustered_rates(control_events, control_attempts, treatment_events, treatment_attempts, alpha=ALPHA):
    """Compare pooled attempt rates with delta-method uncertainty clustered by user."""
    nc, xc, yc, c, vc = _user_ratio(control_events, control_attempts)
    nt, xt, yt, t, vt = _user_ratio(treatment_events, treatment_attempts)
    lift = relative = p_value = low = high = None
    if c is not None and t is not None:
        lift = t - c
        relative = lift / c if c else None
        error = sqrt(vc + vt)
        if error > 0:
            p_value = float(2 * stats.norm.sf(abs(lift) / error))
            half_width = float(stats.norm.isf(alpha / 2) * error)
            low, high = lift - half_width, lift + half_width
    return Effect(
        "user-clustered delta-method z-test and Wald CI", nc, nt, c, t, lift, relative, p_value, low, high,
        control_numerator=xc, treatment_numerator=xt, control_denominator=yc, treatment_denominator=yt,
    )


def holm_adjust(p_values, alpha=ALPHA):
    """Return adjusted p-values for the secondary family, keeping unavailable tests in the family."""
    if not p_values:
        return []
    adjusted = multipletests([1 if p is None else p for p in p_values], alpha=alpha, method="holm")[1]
    return [None if raw is None else float(value) for raw, value in zip(p_values, adjusted, strict=True)]


def minimum_sample_per_arm(baseline, target_lift, power=TARGET_POWER, alpha=ALPHA):
    """Return the minimum approximate equal-allocation sample per arm for a proportion lift."""
    if not (0 < baseline < baseline + target_lift < 1 and alpha < power < 1 and alpha > 0):
        raise ValueError("Require valid probabilities, positive lift, and power above alpha")
    h = proportion_effectsize(baseline + target_lift, baseline)
    n = NormalIndPower().solve_power(effect_size=h, power=power, alpha=alpha, ratio=1, alternative="two-sided")
    return ceil(n)


def minimum_detectable_lift(baseline, control_n, treatment_n, power=TARGET_POWER, alpha=ALPHA):
    """Return the positive absolute lift detectable at the supplied sample sizes and target power."""
    if not (0 < baseline < 1 and control_n > 0 and treatment_n > 0 and alpha < power < 1 and alpha > 0):
        raise ValueError("Require a non-boundary baseline, positive arm sizes, and valid power/alpha")
    h = NormalIndPower().solve_power(
        nobs1=control_n, power=power, alpha=alpha, ratio=treatment_n / control_n, alternative="two-sided",
    )
    angle = asin(sqrt(baseline)) + h / 2
    return sin(angle) ** 2 - baseline if angle <= pi / 2 else None


def rollout_decision(primary, guardrail, srm_p_values, harm_margin, alpha=ALPHA):
    """Require a positive primary win and evidence against unacceptable guardrail harm."""
    if any(p < alpha for p in srm_p_values):
        return "INCONCLUSIVE", "Sample-ratio mismatch"
    if guardrail.ci_low is not None and guardrail.ci_low > harm_margin:
        return "DO NOT SHIP", "Guardrail CI is entirely above the harm margin"
    if primary.p_value is not None and primary.p_value < alpha:
        if primary.absolute_lift < 0:
            return "DO NOT SHIP", "Primary metric significantly declined"
        if primary.absolute_lift > 0 and guardrail.ci_high is not None and guardrail.ci_high < harm_margin:
            return "SHIP", "Positive primary result and guardrail CI excludes the harm margin"
    return "INCONCLUSIVE", "Primary benefit or guardrail safety was not established"
