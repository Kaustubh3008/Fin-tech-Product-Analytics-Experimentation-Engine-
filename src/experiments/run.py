"""Run both simulated experiments, persist metrics, and print the measured results."""

from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
from sqlalchemy import text

from src.config import PROJECT_ROOT
from src.db import get_engine
from src.simulate import params as simulation

from .ab import (
    ALPHA, BOOTSTRAP_RESAMPLES, SEED, TARGET_POWER, compare_clustered_rates, compare_means,
    compare_proportions, holm_adjust, minimum_detectable_lift, minimum_sample_per_arm,
    rollout_decision, sample_ratio_mismatch,
)
from .queries import ASSIGNMENT_COUNTS, PIN_OUTCOMES, RETRY_OUTCOMES

EXPORT = PROJECT_ROOT / "data" / "exports" / "experiment_results.csv"
FAILURE_HARM_MARGIN = 0.02
RETRY_PLANNED_POSITIVE_LIFT = 0.04

RESULTS_DDL = """
CREATE SCHEMA IF NOT EXISTS experiments;
CREATE TABLE IF NOT EXISTS experiments.results (
    experiment_id UUID NOT NULL,
    experiment_name TEXT NOT NULL,
    metric TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('primary', 'secondary', 'guardrail')),
    method TEXT NOT NULL,
    control_n INTEGER NOT NULL,
    treatment_n INTEGER NOT NULL,
    control_value DOUBLE PRECISION,
    treatment_value DOUBLE PRECISION,
    absolute_lift DOUBLE PRECISION,
    relative_lift DOUBLE PRECISION,
    p_value DOUBLE PRECISION,
    ci_low DOUBLE PRECISION,
    ci_high DOUBLE PRECISION,
    newcombe_low DOUBLE PRECISION,
    newcombe_high DOUBLE PRECISION,
    control_numerator BIGINT,
    treatment_numerator BIGINT,
    control_denominator BIGINT,
    treatment_denominator BIGINT,
    control_skew DOUBLE PRECISION,
    treatment_skew DOUBLE PRECISION,
    holm_p_value DOUBLE PRECISION,
    assignment_control_n INTEGER NOT NULL,
    assignment_treatment_n INTEGER NOT NULL,
    assignment_srm_chi2 DOUBLE PRECISION NOT NULL,
    assignment_srm_p DOUBLE PRECISION NOT NULL,
    analysis_srm_chi2 DOUBLE PRECISION NOT NULL,
    analysis_srm_p DOUBLE PRECISION NOT NULL,
    alpha DOUBLE PRECISION NOT NULL,
    planned_power DOUBLE PRECISION,
    planned_control_rate DOUBLE PRECISION,
    planned_positive_lift DOUBLE PRECISION,
    planned_minimum_per_arm INTEGER,
    posthoc_positive_mde DOUBLE PRECISION,
    harm_margin DOUBLE PRECISION,
    bootstrap_resamples INTEGER,
    bootstrap_seed INTEGER,
    decision TEXT NOT NULL CHECK (decision IN ('SHIP', 'DO NOT SHIP', 'INCONCLUSIVE')),
    decision_reason TEXT NOT NULL,
    PRIMARY KEY (experiment_id, metric)
);
"""


def read_experiments(engine):
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        for name, query in ((simulation.PIN_EXPERIMENT, PIN_OUTCOMES), (simulation.RETRY_EXPERIMENT, RETRY_OUTCOMES)):
            experiment_id = simulation.EXPERIMENT_IDS[name]
            assigned = dict(conn.execute(text(ASSIGNMENT_COUNTS), {"experiment_id": experiment_id}).all())
            parameters = {"experiment_id": experiment_id}
            if name == simulation.RETRY_EXPERIMENT:
                parameters.update(zip(("min_minutes", "max_minutes"), simulation.RETRY_DELAY_MINUTES, strict=True))
            users = pd.read_sql_query(text(query), conn, params=parameters)
            yield name, experiment_id, assigned, users


def analyze_experiment(name, experiment_id, assigned, users):
    shares = simulation.EXPERIMENT_VARIANT_WEIGHTS
    if set(users["variant"]) != set(shares) or users["user_id"].duplicated().any():
        raise ValueError(f"Invalid per-user outcomes for {name}")
    if "has_trigger" in users and not users["has_trigger"].all():
        raise ValueError(f"Retry assignments with no matching failed transaction in {name}")
    assignment_chi2, assignment_p = sample_ratio_mismatch(assigned, shares)
    analysis_chi2, analysis_p = sample_ratio_mismatch(users["variant"].value_counts().to_dict(), shares)
    control, treatment = (users[users["variant"].eq(variant)] for variant in ("control", "treatment"))

    def binary(field):
        return compare_proportions(
            int(control[field].sum()), len(control), int(treatment[field].sum()), len(treatment),
        )

    if name == simulation.PIN_EXPERIMENT:
        baseline_pin = simulation.FUNNEL_PROBABILITY["upi_pin_set"]
        baseline_payment = simulation.FUNNEL_PROBABILITY["first_payment"]
        planned_baseline = baseline_pin * baseline_payment
        planned_lift = ((baseline_pin + simulation.TREATMENT_PIN_UPLIFT)
                        * (baseline_payment + simulation.TREATMENT_FIRST_PAYMENT_UPLIFT) - planned_baseline)
        primary_metric, primary = "first_payment_initiation_7d", binary("first_payment")
        secondary_metric, secondary = "pin_completion_7d", binary("pin_completed")
        attempt_metric, guardrail_metric = "payment_attempts_per_user_7d", "payment_failure_rate_7d"
    elif name == simulation.RETRY_EXPERIMENT:
        planned_baseline = simulation.RETRY_PROBABILITY
        planned_lift = RETRY_PLANNED_POSITIVE_LIFT
        primary_metric, primary = "matching_retry_2_to_16m", binary("matching_retry")
        secondary_metric, secondary = "successful_matching_retry_2_to_16m", binary("successful_retry")
        attempt_metric, guardrail_metric = "payment_attempts_per_user_16m", "payment_failure_rate_16m"
    else:
        raise ValueError(f"Unknown experiment: {name}")

    attempts = compare_means(control["attempts"], treatment["attempts"])
    guardrail = compare_clustered_rates(
        control["failed_attempts"], control["resolved_attempts"], treatment["failed_attempts"], treatment["resolved_attempts"],
    )
    adjusted = holm_adjust([secondary.p_value, attempts.p_value])
    decision, reason = rollout_decision(primary, guardrail, (assignment_p, analysis_p), FAILURE_HARM_MARGIN)
    records = []
    metrics = (
        (primary_metric, "primary", primary, None),
        (secondary_metric, "secondary", secondary, adjusted[0]),
        (attempt_metric, "secondary", attempts, adjusted[1]),
        (guardrail_metric, "guardrail", guardrail, None),
    )
    for metric, role, effect, holm_p in metrics:
        record = {
            "experiment_id": experiment_id, "experiment_name": name, "metric": metric, "role": role,
            **asdict(effect), "holm_p_value": holm_p,
            "assignment_control_n": int(assigned["control"]), "assignment_treatment_n": int(assigned["treatment"]),
            "assignment_srm_chi2": assignment_chi2, "assignment_srm_p": assignment_p,
            "analysis_srm_chi2": analysis_chi2, "analysis_srm_p": analysis_p, "alpha": ALPHA,
            "planned_power": None, "planned_control_rate": None, "planned_positive_lift": None,
            "planned_minimum_per_arm": None, "posthoc_positive_mde": None,
            "harm_margin": FAILURE_HARM_MARGIN if role == "guardrail" else None,
            "bootstrap_resamples": BOOTSTRAP_RESAMPLES if metric == attempt_metric else None,
            "bootstrap_seed": SEED if metric == attempt_metric else None, "decision": decision,
            "decision_reason": reason,
        }
        if role == "primary":
            record.update(
                planned_power=TARGET_POWER, planned_control_rate=planned_baseline,
                planned_positive_lift=planned_lift,
                planned_minimum_per_arm=minimum_sample_per_arm(planned_baseline, planned_lift),
                posthoc_positive_mde=minimum_detectable_lift(primary.control_value, primary.control_n, primary.treatment_n),
            )
        records.append(record)
    return records


def save_results(engine, records):
    columns = tuple(records[0])
    insert = text(
        f"INSERT INTO experiments.results ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + column for column in columns)})"
    )
    EXPORT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=EXPORT.parent, prefix=".experiment-results-", suffix=".csv", delete=False) as file:
        temporary_csv = Path(file.name)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('finaa'), hashtext('experiment_results'))"))
            conn.exec_driver_sql(RESULTS_DDL)
            conn.execute(
                text("DELETE FROM experiments.results WHERE experiment_id = CAST(:experiment_id AS uuid)"),
                [{"experiment_id": experiment_id} for experiment_id in sorted({row["experiment_id"] for row in records})],
            )
            conn.execute(insert, records)
            # Export the exact committed database representation, including NULL fields.
            with conn.connection.driver_connection.cursor() as cursor, temporary_csv.open("w", encoding="utf-8", newline="") as output:
                cursor.copy_expert(
                    """COPY (
                        SELECT * FROM experiments.results
                        ORDER BY experiment_name, CASE role WHEN 'primary' THEN 1 WHEN 'secondary' THEN 2 ELSE 3 END, metric
                    ) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)""",
                    output,
                )
        temporary_csv.replace(EXPORT)
    finally:
        temporary_csv.unlink(missing_ok=True)


def print_results(records):
    frame = pd.DataFrame(records)
    for name, group in frame.groupby("experiment_name", sort=False):
        primary = group.loc[group["role"].eq("primary")].iloc[0]
        print(f"\n{name} | {primary.decision} | {primary.decision_reason}")
        print(f"Assigned control/treatment: {primary.assignment_control_n:,}/{primary.assignment_treatment_n:,}"
              f" | chi2={primary.assignment_srm_chi2:.6g}, SRM p={primary.assignment_srm_p:.6g}")
        print(f"Mature control/treatment: {primary.control_n:,}/{primary.treatment_n:,}"
              f" | chi2={primary.analysis_srm_chi2:.6g}, SRM p={primary.analysis_srm_p:.6g}")
        columns = ["metric", "role", "control_value", "treatment_value", "absolute_lift", "relative_lift",
                   "p_value", "holm_p_value", "ci_low", "ci_high", "newcombe_low", "newcombe_high"]
        print(group[columns].to_string(index=False, float_format=lambda value: f"{value:.9g}", na_rep=""))
        print(f"Planned minimum per arm: {int(primary.planned_minimum_per_arm):,}"
              f" | Positive post-hoc MDE: {primary.posthoc_positive_mde:.6%}")
    print(f"\nSaved {len(records)} results to experiments.results and {EXPORT.relative_to(PROJECT_ROOT)}")


def main():
    records = []
    engine = get_engine()
    try:
        for name, experiment_id, assigned, users in read_experiments(engine):
            records.extend(analyze_experiment(name, experiment_id, assigned, users))
        save_results(engine, records)
    finally:
        engine.dispose()
    print_results(records)


if __name__ == "__main__":
    main()
