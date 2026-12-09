"""Export the FINAA Power BI star schema from one PostgreSQL snapshot."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from src.analysis.export_funnel_cohort import read_queries
from src.config import PROJECT_ROOT
from src.db import get_engine

OUTPUT = PROJECT_ROOT / "data" / "exports" / "powerbi"

PREPARE_KEYS = """
CREATE TEMP TABLE pbi_users ON COMMIT DROP AS
SELECT ROW_NUMBER() OVER (ORDER BY user_id)::integer AS user_key, user_id
FROM raw.users;
CREATE UNIQUE INDEX ON pbi_users (user_id);

CREATE TEMP TABLE pbi_devices ON COMMIT DROP AS
SELECT ROW_NUMBER() OVER (ORDER BY device_id)::integer AS device_key, device_id
FROM raw.devices;
CREATE UNIQUE INDEX ON pbi_devices (device_id);

CREATE TEMP TABLE pbi_banks ON COMMIT DROP AS
SELECT ROW_NUMBER() OVER (ORDER BY bank_code)::integer AS bank_key,
       bank_code, bank_code AS bank_label
FROM (SELECT DISTINCT bank_code FROM raw.transactions WHERE bank_code IS NOT NULL) codes
UNION ALL
SELECT 0, NULL, '(unknown bank)';

CREATE TEMP TABLE pbi_channels ON COMMIT DROP AS
SELECT ROW_NUMBER() OVER (ORDER BY channel)::integer AS channel_key,
       channel AS channel_code, channel AS channel_label
FROM (SELECT DISTINCT channel FROM raw.transactions WHERE channel IS NOT NULL) codes
UNION ALL
SELECT 0, NULL, '(unknown channel)';

ANALYZE pbi_users;
ANALYZE pbi_devices;
"""

DIM_DATE = """
WITH bounds AS (
    SELECT (first_event_ts AT TIME ZONE 'Asia/Kolkata')::date AS first_observed,
           (as_of_ts AT TIME ZONE 'Asia/Kolkata')::date AS last_observed,
           first_complete_date, end_exclusive_date
    FROM analytics.v_observation_bounds
), dates AS (
    SELECT days.day::date AS date,
           DATE_TRUNC('week', days.day)::date AS week_start,
           DATE_TRUNC('month', days.day)::date AS month_start,
           b.*
    FROM bounds b
    CROSS JOIN LATERAL GENERATE_SERIES(
        DATE_TRUNC('year', b.first_observed::timestamp),
        DATE_TRUNC('year', b.last_observed::timestamp) + INTERVAL '1 year - 1 day',
        INTERVAL '1 day'
    ) days(day)
)
SELECT TO_CHAR(date, 'YYYYMMDD')::integer AS date_key, date,
       EXTRACT(YEAR FROM date)::integer AS year, EXTRACT(MONTH FROM date)::integer AS month_number,
       TO_CHAR(date, 'FMMonth') AS month_name, TO_CHAR(date, 'YYYY-MM') AS year_month,
       month_start, week_start, EXTRACT(ISODOW FROM date)::integer AS weekday_number,
       TO_CHAR(date, 'FMDay') AS weekday_name,
       (date BETWEEN first_observed AND last_observed)::integer AS is_observed_day,
       (date >= first_complete_date AND date < end_exclusive_date)::integer AS is_complete_day,
       (week_start >= first_complete_date AND week_start + 7 <= end_exclusive_date)::integer AS is_complete_week,
       (month_start >= first_complete_date AND month_start + INTERVAL '1 month' <= end_exclusive_date)::integer AS is_complete_month
FROM dates
ORDER BY date
"""

DIM_USER = """
SELECT k.user_key, u.user_id, s.signup_local_date AS signup_date_ist, u.acquisition_channel,
       u.city_tier, u.device_os AS signup_os, u.kyc_status, u.is_experiment_eligible::integer AS is_experiment_eligible
FROM pbi_users k JOIN raw.users u USING (user_id)
LEFT JOIN analytics.v_signup s USING (user_id)
ORDER BY k.user_key
"""

DIM_DEVICE = """
SELECT k.device_key, d.device_id, d.os AS device_os, d.os_version, d.device_tier, d.app_version
FROM pbi_devices k JOIN raw.devices d USING (device_id)
ORDER BY k.device_key
"""

FACT_TRANSACTIONS = """
SELECT t.txn_id, TO_CHAR(local_time.ts, 'YYYYMMDD')::integer AS date_key,
       u.user_key, d.device_key, COALESCE(b.bank_key, 0) AS bank_key, COALESCE(c.channel_key, 0) AS channel_key,
       TO_CHAR(t.txn_ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS txn_timestamp_utc,
       EXTRACT(HOUR FROM local_time.ts)::integer AS hour_ist,
       t.amount AS amount_inr, t.txn_type AS transaction_type, t.status, t.failure_reason,
       CASE
           WHEN t.failure_reason IN ('bank_server_down', 'timeout', 'network_error') THEN 'technical'
           WHEN t.failure_reason IN ('insufficient_funds', 'wrong_upi_pin', 'daily_limit_exceeded') THEN 'user_or_account'
           WHEN t.failure_reason = 'risk_declined' THEN 'risk_policy'
       END AS failure_group, t.latency_ms
FROM raw.transactions t
JOIN pbi_users u USING (user_id)
JOIN pbi_devices d USING (device_id)
LEFT JOIN pbi_banks b ON b.bank_code = t.bank_code
LEFT JOIN pbi_channels c ON c.channel_code = t.channel
CROSS JOIN LATERAL (VALUES (t.txn_ts AT TIME ZONE 'Asia/Kolkata')) local_time(ts)
ORDER BY t.txn_id
"""

FACT_EVENTS_DAILY = """
WITH daily AS (
    SELECT e.user_id, (e.event_ts AT TIME ZONE 'Asia/Kolkata')::date AS event_date,
           COUNT(*) AS event_count,
           COUNT(*) FILTER (WHERE e.event_name = 'app_open') AS app_open_count,
           COUNT(*) FILTER (WHERE e.event_name = 'payment_initiated') AS payment_initiated_count,
           COUNT(*) FILTER (WHERE e.event_name = 'payment_success') AS payment_success_count,
           COUNT(*) FILTER (WHERE e.event_name = 'kyc_approved') AS kyc_approved_count
    FROM raw.events e
    WHERE e.user_id IS NOT NULL
    GROUP BY e.user_id, (e.event_ts AT TIME ZONE 'Asia/Kolkata')::date
)
SELECT TO_CHAR(d.event_date, 'YYYYMMDD')::integer AS date_key, k.user_key, d.event_count,
       d.app_open_count, d.payment_initiated_count, d.payment_success_count, d.kyc_approved_count
FROM daily d JOIN pbi_users k USING (user_id)
ORDER BY date_key, k.user_key
"""

FACT_SIGNUP_OUTCOMES = """
WITH eligible AS (
    SELECT s.user_id, s.signup_ts, s.signup_local_date,
           s.signup_ts + INTERVAL '168 hours' <= b.as_of_ts AS eligible_activation_7d,
           s.signup_local_date >= b.first_complete_date
              AND s.signup_local_date + 7 < b.end_exclusive_date AS eligible_d7
    FROM analytics.v_signup s
    CROSS JOIN analytics.v_observation_bounds b
)
SELECT k.user_key, TO_CHAR(s.signup_local_date, 'YYYYMMDD')::integer AS date_key,
       s.eligible_activation_7d::integer AS eligible_activation_7d,
       (s.eligible_activation_7d AND EXISTS (
           SELECT 1 FROM raw.events e
           WHERE e.user_id = s.user_id AND e.event_name = 'payment_success'
             AND e.event_ts >= s.signup_ts AND e.event_ts < s.signup_ts + INTERVAL '168 hours'
       ))::integer AS activated_7d,
       s.eligible_d7::integer AS eligible_d7,
       (s.eligible_d7 AND a.user_id IS NOT NULL)::integer AS retained_d7
FROM eligible s
JOIN pbi_users k USING (user_id)
LEFT JOIN analytics.v_user_activity_daily a ON a.user_id = s.user_id AND a.activity_date = s.signup_local_date + 7
ORDER BY k.user_key
"""

EXPERIMENT_RESULTS = """
SELECT r.*,
       CASE WHEN LEAST(r.assignment_srm_p, r.analysis_srm_p) < r.alpha THEN 'FLAG' ELSE 'PASS' END AS srm_status,
       CASE WHEN r.method LIKE 'Welch%' THEN 'attempts_per_user' ELSE 'rate' END AS metric_unit
FROM experiments.results r
ORDER BY experiment_name, CASE role WHEN 'primary' THEN 1 WHEN 'secondary' THEN 2 ELSE 3 END, metric
"""


def export_queries():
    analysis = read_queries()
    return {
        "dim_date": DIM_DATE,
        "dim_user": DIM_USER,
        "dim_bank": "SELECT bank_key, bank_code, bank_label FROM pbi_banks ORDER BY bank_key",
        "dim_device": DIM_DEVICE,
        "dim_channel": "SELECT channel_key, channel_code, channel_label FROM pbi_channels ORDER BY channel_key",
        "fact_transactions": FACT_TRANSACTIONS,
        "fact_events_daily": FACT_EVENTS_DAILY,
        "fact_signup_outcomes": FACT_SIGNUP_OUTCOMES,
        "experiment_results": EXPERIMENT_RESULTS,
        "onboarding_funnel": analysis["onboarding_funnel"],
        "kyc_dropoff": analysis["kyc_dropoff"],
        "kyc_rejection_reasons": analysis["kyc_rejection_reasons"],
        "payment_funnel": analysis["payment_funnel"],
        "weekly_cohort_retention": f"""
            SELECT TO_CHAR(q.cohort_week, 'YYYYMMDD')::integer AS cohort_date_key, q.*
            FROM ({analysis['weekly_cohort_retention']}) q
            ORDER BY q.cohort_week, q.week_offset
        """,
    }


def export_powerbi(output=OUTPUT):
    output.mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    counts = {}
    try:
        with TemporaryDirectory(prefix=".powerbi-", dir=output) as temporary:
            stage = Path(temporary)
            with closing(engine.raw_connection()) as connection, connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("SET LOCAL TIME ZONE 'UTC'")
                cursor.execute("SET LOCAL DateStyle = 'ISO, YMD'")
                cursor.execute(PREPARE_KEYS)
                for name, query in export_queries().items():
                    with (stage / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
                        cursor.copy_expert(f"COPY ({query}) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)", file)
                    counts[name] = cursor.rowcount
                connection.commit()
            for name in counts:
                file = stage / f"{name}.csv"
                file.replace(output / file.name)
    finally:
        engine.dispose()
    return counts


def main():
    counts = export_powerbi()
    for name, rows in counts.items():
        file = OUTPUT / f"{name}.csv"
        print(f"{file.name}: {rows:,} rows | {file.stat().st_size:,} bytes")
    print(f"Total: {sum(path.stat().st_size for path in (OUTPUT / f'{name}.csv' for name in counts)):,} bytes")


if __name__ == "__main__":
    main()
