BEGIN;

CREATE SCHEMA IF NOT EXISTS analytics;

-- The raw event stream provides observation bounds for the joint snapshot.
CREATE OR REPLACE VIEW analytics.v_observation_bounds AS
SELECT
    bounds.first_event_ts,
    bounds.as_of_ts,
    (bounds.first_event_ts AT TIME ZONE 'Asia/Kolkata')::date + 1 AS first_complete_date,
    (bounds.as_of_ts AT TIME ZONE 'Asia/Kolkata')::date AS end_exclusive_date
FROM (
    SELECT MIN(event_ts) AS first_event_ts, MAX(event_ts) AS as_of_ts
    FROM raw.events
) bounds;

CREATE OR REPLACE VIEW analytics.v_signup AS
SELECT user_id, MIN(event_ts) AS signup_ts,
       (MIN(event_ts) AT TIME ZONE 'Asia/Kolkata')::date AS signup_local_date
FROM raw.events
WHERE event_name = 'signup_completed' AND user_id IS NOT NULL
GROUP BY user_id;

-- A non-top-up attempt is activity even if it fails or remains pending.
CREATE OR REPLACE VIEW analytics.v_user_activity_daily AS
WITH activity AS (
    SELECT user_id, (event_ts AT TIME ZONE 'Asia/Kolkata')::date AS activity_date,
           FALSE AS is_payment_attempt
    FROM raw.events
    WHERE event_name = 'app_open' AND user_id IS NOT NULL
    UNION ALL
    SELECT user_id, (txn_ts AT TIME ZONE 'Asia/Kolkata')::date, TRUE
    FROM raw.transactions
    WHERE txn_type <> 'topup'
)
SELECT user_id, activity_date,
       COUNT(*) FILTER (WHERE is_payment_attempt) AS payment_attempts
FROM activity
GROUP BY user_id, activity_date;

CREATE OR REPLACE VIEW analytics.v_weekly_successful_payers AS
WITH weeks AS (
    SELECT week_start::date AS week_start
    FROM analytics.v_observation_bounds b
    CROSS JOIN LATERAL generate_series(
        date_trunc('week', (b.first_complete_date + 6)::timestamp),
        (b.end_exclusive_date - 7)::timestamp,
        interval '1 week'
    ) AS calendar(week_start)
), successes AS (
    SELECT date_trunc('week', event_ts AT TIME ZONE 'Asia/Kolkata')::date AS week_start,
           COUNT(DISTINCT user_id) AS successful_payers
    FROM raw.events
    WHERE event_name = 'payment_success' AND user_id IS NOT NULL
    GROUP BY 1
)
SELECT w.week_start, w.week_start + 7 AS week_end_exclusive,
       COALESCE(s.successful_payers, 0) AS weekly_successful_payers
FROM weeks w
LEFT JOIN successes s USING (week_start);

CREATE OR REPLACE VIEW analytics.v_activation AS
WITH signup_cohorts AS (
    SELECT s.user_id, s.signup_ts,
           date_trunc('week', s.signup_local_date::timestamp)::date AS signup_week,
           s.signup_ts + interval '168 hours' <= b.as_of_ts AS is_mature
    FROM analytics.v_signup s
    CROSS JOIN analytics.v_observation_bounds b
), outcomes AS (
    SELECT s.*, first_steps.first_payment_ts, first_steps.first_kyc_approval_ts
    FROM signup_cohorts s
    LEFT JOIN LATERAL (
        SELECT MIN(e.event_ts) FILTER (WHERE e.event_name = 'payment_success') AS first_payment_ts,
               MIN(e.event_ts) FILTER (WHERE e.event_name = 'kyc_approved') AS first_kyc_approval_ts
        FROM raw.events e
        WHERE s.is_mature
          AND e.user_id = s.user_id
          AND e.event_name IN ('payment_success', 'kyc_approved')
          AND e.event_ts >= s.signup_ts
          AND e.event_ts < s.signup_ts + interval '168 hours'
    ) first_steps ON TRUE
), weekly AS (
    SELECT signup_week, COUNT(*) AS observed_signups,
           COUNT(*) FILTER (WHERE is_mature) AS eligible_signups_7d,
           COUNT(first_payment_ts) AS first_successful_payers_7d,
           COUNT(first_kyc_approval_ts) AS kyc_approved_users_7d,
           percentile_cont(0.5) WITHIN GROUP (
               ORDER BY EXTRACT(EPOCH FROM first_payment_ts - signup_ts)::double precision / 3600
           ) AS median_hours_to_first_successful_payment_7d
    FROM outcomes
    GROUP BY signup_week
)
SELECT *,
       observed_signups = eligible_signups_7d AS is_fully_mature,
       first_successful_payers_7d::numeric / NULLIF(eligible_signups_7d, 0) AS signup_to_first_successful_payment_rate_7d,
       kyc_approved_users_7d::numeric / NULLIF(eligible_signups_7d, 0) AS kyc_completion_rate_7d
FROM weekly;

CREATE OR REPLACE VIEW analytics.v_engagement_weekly AS
WITH weeks AS (
    SELECT week_start::date AS week_start
    FROM analytics.v_observation_bounds b
    CROSS JOIN LATERAL generate_series(
        date_trunc('week', (b.first_complete_date + 29)::timestamp),
        (b.end_exclusive_date - 7)::timestamp,
        interval '1 week'
    ) AS calendar(week_start)
), weekly AS (
    SELECT w.week_start, w.week_start + 7 AS week_end_exclusive,
           COUNT(DISTINCT a.user_id) FILTER (WHERE a.activity_date >= w.week_start) AS wau,
           COUNT(DISTINCT a.user_id) AS mau_30d,
           COALESCE(SUM(a.payment_attempts) FILTER (WHERE a.activity_date >= w.week_start), 0) AS weekly_payment_attempts,
           COUNT(*) FILTER (WHERE a.activity_date >= w.week_start AND a.payment_attempts > 0) AS weekly_payment_user_days
    FROM weeks w
    LEFT JOIN analytics.v_user_activity_daily a
      ON a.activity_date >= w.week_start - 23
     AND a.activity_date < w.week_start + 7
    GROUP BY w.week_start
)
SELECT *,
       wau::numeric / NULLIF(mau_30d, 0) AS stickiness_wau_mau,
       weekly_payment_attempts::numeric / NULLIF(wau, 0) AS transactions_per_active_user,
       weekly_payment_user_days::numeric / NULLIF(wau, 0) AS payment_use_frequency_days_per_active_user
FROM weekly;

CREATE OR REPLACE VIEW analytics.v_retention_daily AS
WITH eligible AS (
    SELECT s.user_id, s.signup_local_date AS cohort_date,
           offsets.day_number, s.signup_local_date + offsets.day_number AS activity_date
    FROM analytics.v_signup s
    CROSS JOIN (VALUES (1), (7), (30)) AS offsets(day_number)
    CROSS JOIN analytics.v_observation_bounds b
    WHERE s.signup_local_date >= b.first_complete_date
      AND s.signup_local_date + offsets.day_number < b.end_exclusive_date
), retained AS (
    SELECT e.cohort_date, e.day_number,
           COUNT(*) AS cohort_users, COUNT(a.user_id) AS retained_users
    FROM eligible e
    LEFT JOIN analytics.v_user_activity_daily a
      ON a.user_id = e.user_id AND a.activity_date = e.activity_date
    GROUP BY e.cohort_date, e.day_number
)
SELECT *, retained_users::numeric / NULLIF(cohort_users, 0) AS retention_rate
FROM retained;

CREATE OR REPLACE VIEW analytics.v_retention_weekly AS
WITH signups AS MATERIALIZED (
    SELECT s.user_id, s.signup_local_date,
           date_trunc('week', s.signup_local_date::timestamp)::date AS cohort_week
    FROM analytics.v_signup s
), complete_cohorts AS (
    SELECT s.cohort_week, COUNT(*) AS cohort_users
    FROM signups s
    CROSS JOIN analytics.v_observation_bounds b
    WHERE s.cohort_week >= b.first_complete_date
      AND s.cohort_week + 7 <= b.end_exclusive_date
    GROUP BY s.cohort_week
), observations AS (
    SELECT c.cohort_week, c.cohort_users, activity_week::date AS activity_week
    FROM complete_cohorts c
    CROSS JOIN analytics.v_observation_bounds b
    CROSS JOIN LATERAL generate_series(
        c.cohort_week::timestamp, (b.end_exclusive_date - 7)::timestamp, interval '1 week'
    ) AS calendar(activity_week)
), retained AS (
    SELECT s.cohort_week, date_trunc('week', a.activity_date::timestamp)::date AS activity_week,
           COUNT(DISTINCT a.user_id) AS retained_users
    FROM signups s
    JOIN analytics.v_user_activity_daily a
      ON a.user_id = s.user_id AND a.activity_date >= s.signup_local_date
    GROUP BY 1, 2
)
SELECT o.cohort_week, o.activity_week, (o.activity_week - o.cohort_week) / 7 AS week_number,
       o.cohort_users, COALESCE(r.retained_users, 0) AS retained_users,
       COALESCE(r.retained_users, 0)::numeric / NULLIF(o.cohort_users, 0) AS retention_rate
FROM observations o
LEFT JOIN retained r USING (cohort_week, activity_week);

CREATE OR REPLACE VIEW analytics.v_reliability_daily AS
WITH daily AS (
    SELECT (txn_ts AT TIME ZONE 'Asia/Kolkata')::date AS payment_date,
           COUNT(*) AS payment_attempts,
           COUNT(*) FILTER (WHERE status IN ('success', 'failed')) AS resolved_attempts,
           COUNT(*) FILTER (WHERE status = 'pending') AS pending_attempts,
           COUNT(*) FILTER (WHERE status = 'success') AS successful_attempts,
           COUNT(*) FILTER (WHERE status = 'failed' AND failure_reason IN (
               'bank_server_down', 'timeout', 'network_error'
           )) AS technical_failures,
           COUNT(*) FILTER (WHERE status = 'failed' AND failure_reason IN (
               'insufficient_funds', 'wrong_upi_pin', 'daily_limit_exceeded'
           )) AS user_error_failures,
           COUNT(*) FILTER (WHERE status = 'failed' AND failure_reason = 'risk_declined') AS risk_policy_failures,
           percentile_cont(ARRAY[0.5, 0.95]::double precision[]) WITHIN GROUP (
               ORDER BY latency_ms
           ) FILTER (WHERE status IN ('success', 'failed')) AS latency_percentiles
    FROM raw.transactions
    WHERE txn_type <> 'topup'
    GROUP BY 1
)
SELECT payment_date, payment_attempts, resolved_attempts, pending_attempts, successful_attempts,
       technical_failures, user_error_failures, risk_policy_failures,
       successful_attempts::numeric / NULLIF(resolved_attempts, 0) AS payment_success_rate,
       technical_failures::numeric / NULLIF(resolved_attempts, 0) AS technical_failure_rate,
       user_error_failures::numeric / NULLIF(resolved_attempts, 0) AS user_error_failure_rate,
       risk_policy_failures::numeric / NULLIF(resolved_attempts, 0) AS risk_policy_failure_rate,
       latency_percentiles[1] AS p50_latency_ms,
       latency_percentiles[2] AS p95_latency_ms
FROM daily;

COMMIT;
