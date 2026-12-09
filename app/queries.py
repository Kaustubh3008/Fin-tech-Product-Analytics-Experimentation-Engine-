"""Parameterized PostgreSQL queries for the dashboard."""

BOUNDS = """
SELECT (first_event_ts AT TIME ZONE 'Asia/Kolkata')::date AS first_date,
       (as_of_ts AT TIME ZONE 'Asia/Kolkata')::date AS last_date
FROM analytics.v_observation_bounds
"""

NORTH_STAR = """
SELECT week_start, weekly_successful_payers
FROM analytics.v_weekly_successful_payers
WHERE week_start >= :start AND week_end_exclusive <= CAST(:end AS date) + 1
ORDER BY week_start
"""

EXECUTIVE = """
WITH periods(period, starts, ends) AS (
    VALUES ('current', CAST(:start AS date), CAST(:end AS date)),
           ('previous', CAST(:previous_start AS date), CAST(:previous_end AS date))
)
SELECT p.period, a.activation_rate, e.stickiness, r.retention, q.success_rate
FROM periods p
CROSS JOIN LATERAL (
    SELECT SUM(first_successful_payers_7d)::numeric / NULLIF(SUM(eligible_signups_7d), 0) AS activation_rate
    FROM analytics.v_activation
    WHERE signup_week >= p.starts AND signup_week + 6 <= p.ends AND is_fully_mature
) a
CROSS JOIN LATERAL (
    SELECT AVG(stickiness_wau_mau) AS stickiness
    FROM analytics.v_engagement_weekly
    WHERE week_start >= p.starts AND week_end_exclusive <= p.ends + 1
) e
CROSS JOIN LATERAL (
    SELECT SUM(retained_users)::numeric / NULLIF(SUM(cohort_users), 0) AS retention
    FROM analytics.v_retention_daily
    WHERE day_number = 7 AND cohort_date >= p.starts AND cohort_date <= p.ends
) r
CROSS JOIN LATERAL (
    SELECT SUM(successful_attempts)::numeric / NULLIF(SUM(resolved_attempts), 0) AS success_rate
    FROM analytics.v_reliability_daily
    WHERE payment_date BETWEEN p.starts AND p.ends
) q
"""

ACQUISITION_FILTERS = """
SELECT ARRAY(SELECT DISTINCT acquisition_channel FROM raw.users ORDER BY acquisition_channel) AS channels,
       ARRAY(SELECT DISTINCT device_os FROM raw.users ORDER BY device_os) AS operating_systems
"""

FUNNEL = """
WITH RECURSIVE steps(step_no, event_name) AS (
    VALUES (1, 'app_install'), (2, 'signup_started'), (3, 'otp_verified'), (4, 'signup_completed'),
           (5, 'kyc_started'), (6, 'kyc_doc_uploaded'), (7, 'kyc_submitted'), (8, 'kyc_approved'),
           (9, 'bank_account_linked'), (10, 'upi_pin_set'), (11, 'payment_initiated'), (12, 'payment_success')
), installs AS (
    SELECT DISTINCT ON (e.properties ->> 'install_id')
           e.properties ->> 'install_id' AS install_id, e.event_ts
    FROM raw.events e
    WHERE e.event_name = 'app_install'
      AND e.event_ts >= (CAST(:start AS date)::timestamp AT TIME ZONE 'Asia/Kolkata')
      AND e.event_ts < ((CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'Asia/Kolkata')
      AND (CAST(:channel AS text) IS NULL OR e.properties ->> 'acquisition_channel' = :channel)
      AND (CAST(:os AS text) IS NULL OR e.properties ->> 'device_os' = :os)
    ORDER BY e.properties ->> 'install_id', e.event_ts, e.event_id
), signup_attempts AS (
    SELECT e.properties ->> 'install_id' AS install_id,
           e.properties ->> 'signup_attempt_id' AS attempt_id,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'signup_started') AS start_ts,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'otp_verified') AS otp_ts,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'signup_completed') AS signup_ts,
           (ARRAY_AGG(e.user_id ORDER BY e.event_ts, e.event_id)
               FILTER (WHERE e.event_name = 'signup_completed'))[1] AS user_id
    FROM raw.events e JOIN installs i ON e.properties ->> 'install_id' = i.install_id
    WHERE e.event_name IN ('signup_started', 'otp_verified', 'signup_completed')
      AND e.event_ts >= i.event_ts
    GROUP BY 1, 2
), first_attempt AS (
    SELECT DISTINCT ON (install_id) *
    FROM signup_attempts WHERE start_ts IS NOT NULL
    ORDER BY install_id, start_ts, attempt_id
), ordered_signup AS MATERIALIZED (
    SELECT i.install_id, i.event_ts AS install_ts, s.start_ts, s.user_id,
           CASE WHEN s.otp_ts >= s.start_ts THEN s.otp_ts END AS otp_ts,
           CASE WHEN s.otp_ts >= s.start_ts AND s.signup_ts >= s.otp_ts
                     AND s.user_id IS NOT NULL THEN s.signup_ts END AS signup_ts
    FROM installs i LEFT JOIN first_attempt s USING (install_id)
), path AS (
    SELECT install_id, 4 AS step_no, signup_ts AS event_ts, user_id,
           NULL::text AS kyc_id, NULL::text AS bank_link_id
    FROM ordered_signup WHERE signup_ts IS NOT NULL
    UNION ALL
    SELECT p.install_id, s.step_no, hit.event_ts, p.user_id,
           CASE WHEN s.step_no = 5 THEN hit.properties ->> 'kyc_id' ELSE p.kyc_id END,
           CASE WHEN s.step_no = 9 THEN hit.properties ->> 'bank_link_id' ELSE p.bank_link_id END
    FROM path p
    JOIN steps s ON s.step_no = p.step_no + 1
    CROSS JOIN LATERAL (
        SELECT e.event_ts, e.properties
        FROM raw.events e
        WHERE e.user_id = p.user_id AND e.event_name = s.event_name AND e.event_ts >= p.event_ts
          AND (s.step_no NOT BETWEEN 6 AND 8 OR e.properties ->> 'kyc_id' = p.kyc_id)
          AND (s.step_no <> 10 OR e.properties ->> 'bank_link_id' = p.bank_link_id)
        ORDER BY e.event_ts, e.event_id
        LIMIT 1
    ) hit
), reach AS (
    SELECT steps.step_no
    FROM ordered_signup s
    CROSS JOIN LATERAL (VALUES (1, s.install_ts), (2, s.start_ts), (3, s.otp_ts)) steps(step_no, event_ts)
    WHERE steps.event_ts IS NOT NULL
    UNION ALL
    SELECT step_no FROM path
), reached AS (
    SELECT step_no, COUNT(*) AS reached FROM reach GROUP BY step_no
), totals AS (
    SELECT s.step_no, s.event_name, COALESCE(r.reached, 0) AS reached
    FROM steps s LEFT JOIN reached r USING (step_no)
)
SELECT *, LAG(reached) OVER (ORDER BY step_no) AS previous_reached
FROM totals
ORDER BY step_no
"""

KYC = """
WITH started AS (
    SELECT DISTINCT ON (e.properties ->> 'kyc_id')
           e.properties ->> 'kyc_id' AS kyc_id, e.user_id, e.event_ts,
           u.acquisition_channel, u.device_os
    FROM raw.events e JOIN raw.users u USING (user_id)
    WHERE e.event_name = 'kyc_started'
      AND e.event_ts >= (CAST(:start AS date)::timestamp AT TIME ZONE 'Asia/Kolkata')
      AND e.event_ts < ((CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'Asia/Kolkata')
      AND (CAST(:channel AS text) IS NULL OR u.acquisition_channel = :channel)
      AND (CAST(:os AS text) IS NULL OR u.device_os = :os)
    ORDER BY e.properties ->> 'kyc_id', e.event_ts
), paths AS (
    SELECT s.kyc_id, s.acquisition_channel, s.device_os,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'kyc_doc_uploaded') AS uploaded,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'kyc_submitted') AS submitted,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'kyc_approved') AS approved,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'kyc_rejected') AS rejected
    FROM started s
    LEFT JOIN raw.events e ON e.user_id = s.user_id AND e.event_ts >= s.event_ts
       AND e.properties ? 'kyc_id' AND e.properties ->> 'kyc_id' = s.kyc_id
       AND e.event_name IN ('kyc_doc_uploaded', 'kyc_submitted', 'kyc_approved', 'kyc_rejected')
    GROUP BY s.kyc_id, s.acquisition_channel, s.device_os
)
SELECT acquisition_channel, device_os, COUNT(*) AS started,
       COUNT(uploaded) AS uploaded,
       COUNT(*) FILTER (WHERE submitted >= uploaded) AS submitted,
       COUNT(*) FILTER (WHERE approved >= submitted AND submitted >= uploaded) AS approved,
       COUNT(*) FILTER (WHERE rejected >= submitted AND submitted >= uploaded) AS rejected
FROM paths
GROUP BY acquisition_channel, device_os
ORDER BY acquisition_channel, device_os
"""

RETENTION = """
SELECT cohort_week, activity_week, week_number, cohort_users,
       CASE WHEN week_number = 0 THEN cohort_users ELSE retained_users END AS retained_users,
       CASE WHEN week_number = 0 THEN 1::numeric ELSE retention_rate END AS retention_rate
FROM analytics.v_retention_weekly
WHERE cohort_week >= :start AND activity_week + 6 <= :end
ORDER BY cohort_week, week_number
"""

RELIABILITY_SEGMENTS = """
WITH selected AS (
    SELECT * FROM analytics.v_reliability_attempts WHERE local_date BETWEEN :start AND :end
)
SELECT g.dimension, g.label, g.bank_code, g.local_hour,
       COUNT(*) AS attempts, SUM(t.failed) AS failures,
       SUM(t.failed)::double precision / COUNT(*) AS failure_rate
FROM selected t
CROSS JOIN LATERAL (
    VALUES ('bank', t.bank_code, t.bank_code, NULL::integer),
           ('device', CONCAT_WS(' / ', t.device_os, t.os_version, t.device_tier), NULL, NULL),
           ('channel', t.channel, NULL, NULL),
           ('hour', LPAD(t.local_hour::text, 2, '0'), NULL, t.local_hour),
           ('bank_hour', CONCAT_WS(' / ', t.bank_code, LPAD(t.local_hour::text, 2, '0')), t.bank_code, t.local_hour)
) g(dimension, label, bank_code, local_hour)
GROUP BY g.dimension, g.label, g.bank_code, g.local_hour
ORDER BY g.dimension, g.label
"""

RELIABILITY_REASONS = """
SELECT failure_reason, COUNT(*) AS failures, COUNT(*)::numeric / SUM(COUNT(*)) OVER () AS share
FROM analytics.v_reliability_attempts
WHERE local_date BETWEEN :start AND :end AND failed = 1
GROUP BY failure_reason
ORDER BY failures DESC, failure_reason
"""

RELIABILITY_DAILY = """
WITH daily AS (
    SELECT local_date, COUNT(*) AS attempts, SUM(failed) AS failures,
           PERCENTILE_CONT(ARRAY[0.5, 0.95]::double precision[]) WITHIN GROUP (ORDER BY latency_ms) AS latency
    FROM analytics.v_reliability_attempts
    WHERE local_date BETWEEN :start AND :end
    GROUP BY local_date
)
SELECT local_date, attempts, failures, failures::double precision / attempts AS failure_rate,
       latency[1] AS p50_latency_ms, latency[2] AS p95_latency_ms
FROM daily
ORDER BY local_date
"""

RELIABILITY_BASELINE = """
SELECT local_date, resolved_attempts AS attempts, failed_attempts::double precision / resolved_attempts AS failure_rate
FROM analytics.v_reliability_baseline_days
WHERE local_date BETWEEN :start AND :end AND resolved_attempts >= :min_attempts
ORDER BY local_date
"""

EXPERIMENTS = """
WITH mature_windows AS (
    SELECT a.experiment_id,
           MIN((a.assigned_ts AT TIME ZONE 'Asia/Kolkata')::date) AS first_assignment,
           MAX((a.assigned_ts AT TIME ZONE 'Asia/Kolkata')::date) AS last_assignment
    FROM raw.experiment_assignments a
    CROSS JOIN analytics.v_observation_bounds b
    WHERE (a.experiment_id = CAST(:pin_id AS uuid) AND a.assigned_ts + make_interval(hours => :pin_hours) <= b.as_of_ts)
       OR (a.experiment_id = CAST(:retry_id AS uuid) AND a.assigned_ts + make_interval(mins => :retry_minutes) <= b.as_of_ts)
    GROUP BY a.experiment_id
)
SELECT r.experiment_name, r.metric, r.role, r.method, r.control_n, r.treatment_n, r.control_value,
       r.treatment_value, r.absolute_lift, r.relative_lift, r.p_value, r.holm_p_value,
       COALESCE(r.newcombe_low, r.ci_low) AS low, COALESCE(r.newcombe_high, r.ci_high) AS high,
       r.assignment_srm_p, r.analysis_srm_p, r.alpha, r.decision, w.first_assignment, w.last_assignment
FROM experiments.results r
JOIN mature_windows w USING (experiment_id)
WHERE w.first_assignment <= :end AND w.last_assignment >= :start
ORDER BY r.experiment_name, CASE r.role WHEN 'primary' THEN 1 WHEN 'secondary' THEN 2 ELSE 3 END, r.metric
"""

RELIABILITY_TOTAL = """
SELECT COUNT(*) AS attempts, COALESCE(SUM(failed), 0) AS failures,
       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM analytics.v_reliability_attempts
WHERE local_date BETWEEN :start AND :end
"""
