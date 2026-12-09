-- export: onboarding_funnel
/*
Business question
How many installations reach each onboarding milestone, and where do the
largest step-to-step losses occur across channels and device operating systems?
Grain: installation, using its first started signup attempt. KYC and bank
steps stay on the first application and bank link in the ordered path.
All observed installations are included, so recent paths may be incomplete.
*/
WITH RECURSIVE steps(stage_no, step_name) AS (
    VALUES (1, 'app_install'), (2, 'signup_started'), (3, 'otp_verified'), (4, 'signup_completed'),
           (5, 'kyc_started'), (6, 'kyc_doc_uploaded'), (7, 'kyc_submitted'), (8, 'kyc_approved'),
           (9, 'bank_account_linked'), (10, 'upi_pin_set'), (11, 'payment_initiated'), (12, 'payment_success')
), installs AS MATERIALIZED (
    SELECT DISTINCT ON (properties ->> 'install_id')
           properties ->> 'install_id' AS install_id,
           properties ->> 'acquisition_channel' AS acquisition_channel,
           properties ->> 'device_os' AS device_os,
           event_ts AS install_ts
    FROM raw.events
    WHERE event_name = 'app_install'
    ORDER BY properties ->> 'install_id', event_ts, event_id
), signup_attempts AS (
    SELECT properties ->> 'install_id' AS install_id,
           properties ->> 'signup_attempt_id' AS attempt_id,
           MIN(event_ts) FILTER (WHERE event_name = 'signup_started') AS start_ts,
           MIN(event_ts) FILTER (WHERE event_name = 'otp_verified') AS otp_ts,
           MIN(event_ts) FILTER (WHERE event_name = 'signup_completed') AS signup_ts,
           (ARRAY_AGG(user_id ORDER BY event_ts, event_id)
               FILTER (WHERE event_name = 'signup_completed'))[1] AS user_id
    FROM raw.events
    WHERE event_name IN ('signup_started', 'otp_verified', 'signup_completed')
    GROUP BY 1, 2
), first_attempt AS (
    SELECT DISTINCT ON (i.install_id) s.*
    FROM installs i
    JOIN signup_attempts s ON s.install_id = i.install_id AND s.start_ts >= i.install_ts
    ORDER BY i.install_id, s.start_ts, s.attempt_id
), ordered_signup AS MATERIALIZED (
    SELECT i.install_id, i.install_ts, s.start_ts,
           CASE WHEN s.otp_ts >= s.start_ts THEN s.otp_ts END AS otp_ts,
           CASE WHEN s.otp_ts >= s.start_ts AND s.signup_ts >= s.otp_ts AND s.user_id IS NOT NULL
                THEN s.signup_ts END AS signup_ts,
           s.user_id
    FROM installs i
    LEFT JOIN first_attempt s USING (install_id)
), account_path AS (
    SELECT install_id, user_id, 4 AS stage_no, signup_ts AS reached_ts,
           NULL::text AS kyc_id, NULL::text AS bank_link_id
    FROM ordered_signup
    WHERE signup_ts IS NOT NULL
    UNION ALL
    SELECT a.install_id, a.user_id, s.stage_no, hit.event_ts,
           CASE WHEN s.step_name = 'kyc_started' THEN hit.properties ->> 'kyc_id' ELSE a.kyc_id END,
           CASE WHEN s.step_name = 'bank_account_linked'
                THEN hit.properties ->> 'bank_link_id' ELSE a.bank_link_id END
    FROM account_path a
    JOIN steps s ON s.stage_no = a.stage_no + 1
    CROSS JOIN LATERAL (
        SELECT e.event_ts, e.properties
        FROM raw.events e
        WHERE e.user_id = a.user_id
          AND e.event_name = s.step_name
          AND e.event_ts >= a.reached_ts
          AND (s.stage_no NOT BETWEEN 6 AND 8 OR e.properties ->> 'kyc_id' = a.kyc_id)
          AND (s.stage_no <> 10 OR e.properties ->> 'bank_link_id' = a.bank_link_id)
        ORDER BY e.event_ts, e.event_id
        LIMIT 1
    ) hit
), reach AS (
    SELECT o.install_id, t.stage_no
    FROM ordered_signup o
    CROSS JOIN LATERAL (VALUES (1, o.install_ts), (2, o.start_ts), (3, o.otp_ts)) t(stage_no, ts)
    WHERE t.ts IS NOT NULL
    UNION ALL
    SELECT install_id, stage_no FROM account_path
), step_counts AS (
    SELECT CASE GROUPING(i.acquisition_channel, i.device_os)
               WHEN 3 THEN 'overall'
               WHEN 1 THEN 'acquisition_channel'
               WHEN 2 THEN 'device_os'
               ELSE 'channel_and_os'
           END AS segment_scope,
           i.acquisition_channel, i.device_os, s.stage_no, s.step_name, COUNT(r.stage_no) AS reached
    FROM installs i CROSS JOIN steps s
    LEFT JOIN reach r ON r.install_id = i.install_id AND r.stage_no = s.stage_no
    GROUP BY GROUPING SETS (
        (s.stage_no, s.step_name),
        (i.acquisition_channel, s.stage_no, s.step_name),
        (i.device_os, s.stage_no, s.step_name),
        (i.acquisition_channel, i.device_os, s.stage_no, s.step_name)
    )
), with_baselines AS (
    SELECT *, FIRST_VALUE(reached) OVER path AS installed,
           LAG(reached) OVER path AS previous_reached
    FROM step_counts
    WINDOW path AS (PARTITION BY segment_scope, acquisition_channel, device_os ORDER BY stage_no)
)
SELECT segment_scope, acquisition_channel, device_os, stage_no, step_name, reached, previous_reached,
       previous_reached - reached AS dropoff_count,
       ROUND(reached::numeric / NULLIF(previous_reached, 0), 6) AS step_conversion_rate,
       ROUND((previous_reached - reached)::numeric / NULLIF(previous_reached, 0), 6) AS step_dropoff_rate,
       ROUND(reached::numeric / NULLIF(installed, 0), 6) AS install_conversion_rate
FROM with_baselines
ORDER BY CASE WHEN segment_scope = 'overall' THEN 0 ELSE 1 END,
         segment_scope, acquisition_channel, device_os, stage_no;

-- export: weekly_cohort_retention
/*
Business question
How much of each signup cohort returns by calendar week?
This is a long-form matrix with one row per cohort/week offset. Signup
establishes membership and week-0 activity, making that cell 100%.
Later cells use the KPI activity definition (app open or payment attempt).
Only complete IST signup and activity weeks are evaluated.
*/
WITH signups AS MATERIALIZED (
    SELECT user_id, signup_local_date,
           DATE_TRUNC('week', signup_local_date::timestamp)::date AS cohort_week
    FROM analytics.v_signup
), cohort_sizes AS (
    SELECT s.cohort_week, COUNT(*) AS cohort_users
    FROM signups s
    CROSS JOIN analytics.v_observation_bounds b
    WHERE s.cohort_week >= b.first_complete_date
      AND s.cohort_week + 7 <= b.end_exclusive_date
    GROUP BY s.cohort_week
), cohort_activity AS (
    SELECT s.user_id, s.cohort_week, s.cohort_week AS activity_week
    FROM signups s JOIN cohort_sizes c USING (cohort_week)
    UNION ALL
    SELECT s.user_id, s.cohort_week,
           DATE_TRUNC('week', a.activity_date::timestamp)::date AS activity_week
    FROM signups s
    JOIN cohort_sizes c USING (cohort_week)
    JOIN analytics.v_user_activity_daily a ON a.user_id = s.user_id AND a.activity_date >= s.signup_local_date
), active_counts AS (
    SELECT cohort_week, activity_week, COUNT(DISTINCT user_id) AS retained_users
    FROM cohort_activity
    GROUP BY cohort_week, activity_week
), cells AS (
    SELECT c.cohort_week, series.activity_week::date AS activity_week, c.cohort_users
    FROM cohort_sizes c
    CROSS JOIN analytics.v_observation_bounds b
    CROSS JOIN LATERAL GENERATE_SERIES(c.cohort_week::timestamp, (b.end_exclusive_date - 7)::timestamp,
                                      INTERVAL '1 week') AS series(activity_week)
)
SELECT c.cohort_week, c.activity_week, (c.activity_week - c.cohort_week) / 7 AS week_offset,
       c.cohort_users, COALESCE(a.retained_users, 0) AS retained_users,
       ROUND(COALESCE(a.retained_users, 0)::numeric / c.cohort_users, 6) AS retention_rate
FROM cells c
LEFT JOIN active_counts a USING (cohort_week, activity_week)
ORDER BY c.cohort_week, week_offset;

-- export: kyc_dropoff
/*
Business question
At which KYC step do applications stall, and how long do transitions take?
Take the first occurrence of each step per KYC ID. LAG measures the time
from the expected predecessor and LEAD identifies the next valid step.
Approval and rejection are terminal branches. A stall is an open path
at the extract cutoff, which also includes applications still in progress.
*/
WITH steps(stage_no, event_name) AS (
    VALUES (1, 'kyc_started'), (2, 'kyc_doc_uploaded'), (3, 'kyc_submitted'),
           (4, 'kyc_approved'), (5, 'kyc_rejected')
), deduplicated AS (
    SELECT e.user_id, e.properties ->> 'kyc_id' AS kyc_id, e.event_name, s.stage_no, e.event_ts,
           ROW_NUMBER() OVER (
               PARTITION BY e.properties ->> 'kyc_id', e.event_name ORDER BY e.event_ts, e.event_id
           ) AS occurrence
    FROM raw.events e JOIN steps s USING (event_name)
), transitions AS (
    SELECT *, LAG(stage_no) OVER path AS previous_stage, LAG(event_ts) OVER path AS previous_ts,
           LEAD(stage_no) OVER path AS next_stage
    FROM deduplicated
    WHERE occurrence = 1
    WINDOW path AS (PARTITION BY kyc_id ORDER BY event_ts, stage_no)
), classified AS (
    SELECT *,
           (stage_no = 1 AND next_stage = 2) OR (stage_no = 2 AND next_stage = 3)
           OR (stage_no = 3 AND next_stage IN (4, 5)) AS progressed,
           CASE WHEN (stage_no = 2 AND previous_stage = 1) OR (stage_no = 3 AND previous_stage = 2)
                  OR (stage_no IN (4, 5) AND previous_stage = 3)
                THEN EXTRACT(EPOCH FROM event_ts - previous_ts)::double precision / 3600 END AS transition_hours
    FROM transitions
), step_counts AS (
    SELECT s.stage_no, s.event_name AS step_name, COUNT(t.kyc_id) AS reached_applications,
           COUNT(DISTINCT t.user_id) AS reached_users,
           COUNT(*) FILTER (WHERE t.progressed) AS progressed,
           PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY transition_hours) AS median_transition_hours
    FROM steps s LEFT JOIN classified t USING (stage_no)
    GROUP BY s.stage_no, s.event_name
)
SELECT stage_no, step_name, reached_applications, reached_users,
       CASE WHEN stage_no <= 3 THEN progressed END AS next_step_applications,
       CASE WHEN stage_no <= 3 THEN reached_applications - progressed END AS stalled_applications,
       CASE WHEN stage_no <= 3
            THEN ROUND((reached_applications - progressed)::numeric / NULLIF(reached_applications, 0), 6)
       END AS stall_rate,
       ROUND(median_transition_hours::numeric, 4) AS median_hours_from_previous_step
FROM step_counts
ORDER BY stage_no;

-- export: kyc_rejection_reasons
/*
Business question
Which recorded KYC rejection reasons contribute the most rejected applications?
Use terminal rejected applications as the denominator. Equal counts share the
same dense rank. Document type is available on the source applications.
*/
WITH reasons AS (
    SELECT rejection_reason, COUNT(*) AS rejected_applications
    FROM raw.kyc_applications
    WHERE status = 'rejected'
    GROUP BY rejection_reason
)
SELECT rejection_reason, rejected_applications,
       DENSE_RANK() OVER (ORDER BY rejected_applications DESC) AS reason_rank,
       ROUND(rejected_applications::numeric / SUM(rejected_applications) OVER (), 6) AS share_of_rejections
FROM reasons
ORDER BY reason_rank, rejection_reason;

-- export: payment_funnel
/*
Business question
What share of non-top-up attempts moves from initiation to authorization and success?
Join events to their transaction and owner. Stages must be in chronological order
within one transaction. Pending payments are included in the initiation base.
*/
WITH attempt_events AS (
    SELECT t.txn_id,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'payment_initiated') AS initiated_ts,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'payment_authorized') AS authorized_ts,
           MIN(e.event_ts) FILTER (WHERE e.event_name = 'payment_success') AS success_ts
    FROM raw.events e
    JOIN raw.transactions t ON t.txn_id = (e.properties ->> 'txn_id')::uuid AND t.user_id = e.user_id
    WHERE e.event_name IN ('payment_initiated', 'payment_authorized', 'payment_success')
      AND e.properties ? 'txn_id' AND t.txn_type <> 'topup'
    GROUP BY t.txn_id
), totals AS (
    SELECT COUNT(initiated_ts) AS initiated,
           COUNT(*) FILTER (WHERE authorized_ts >= initiated_ts) AS authorized,
           COUNT(*) FILTER (WHERE authorized_ts >= initiated_ts AND success_ts >= authorized_ts) AS succeeded
    FROM attempt_events
), steps AS (
    SELECT s.* FROM totals
    CROSS JOIN LATERAL (VALUES (1, 'payment_initiated', initiated), (2, 'payment_authorized', authorized),
                               (3, 'payment_success', succeeded)) s(stage_no, step_name, reached)
), baseline AS (
    SELECT *, LAG(reached) OVER (ORDER BY stage_no) AS previous_reached,
           FIRST_VALUE(reached) OVER (ORDER BY stage_no) AS total_initiated
    FROM steps
)
SELECT stage_no, step_name, reached, previous_reached, previous_reached - reached AS dropoff_count,
       ROUND(reached::numeric / NULLIF(previous_reached, 0), 6) AS step_conversion_rate,
       ROUND((previous_reached - reached)::numeric / NULLIF(previous_reached, 0), 6) AS step_dropoff_rate,
       ROUND(reached::numeric / NULLIF(total_initiated, 0), 6) AS initiation_conversion_rate
FROM baseline
ORDER BY stage_no;

-- export: payment_failure_reasons
/*
Business question
Which reasons explain failed non-top-up payments, and were those attempts authorized?
Count failed transaction IDs by their stored reason. Authorization must be
observed between initiation and failure for the same transaction owner.
*/
WITH failed AS (
    SELECT t.*,
           EXISTS (
               SELECT 1
               FROM raw.events e
               WHERE e.user_id = t.user_id AND e.event_name = 'payment_authorized'
                 AND e.properties ? 'txn_id' AND e.properties ->> 'txn_id' = t.txn_id::text
                 AND e.event_ts >= t.txn_ts
                 AND e.event_ts <= t.txn_ts + t.latency_ms * INTERVAL '1 millisecond'
           ) AS was_authorized
    FROM raw.transactions t
    WHERE t.status = 'failed' AND t.txn_type <> 'topup'
), reasons AS (
    SELECT failure_reason, COUNT(*) AS failed_attempts,
           COUNT(*) FILTER (WHERE NOT was_authorized) AS before_authorization,
           COUNT(*) FILTER (WHERE was_authorized) AS after_authorization
    FROM failed
    GROUP BY failure_reason
)
SELECT *, ROUND(failed_attempts::numeric / SUM(failed_attempts) OVER (), 6) AS share_of_failures
FROM reasons
ORDER BY failed_attempts DESC, failure_reason;

-- export: payment_retry_recovery
/*
Business question
What share of users with an eligible failure recover via the immediate next
matching non-top-up attempt within 10 minutes of the failure?
LEAD observes the next attempt by user in (initiation time, transaction ID)
order. Match type, channel, bank, and amount. The next initiation must follow
failure, and success must complete within 10 minutes. Failures with less
than 10 minutes of observable follow-up are excluded.
*/
WITH sequenced AS (
    SELECT t.*,
           LEAD(txn_ts) OVER sequence AS next_ts,
           LEAD(amount) OVER sequence AS next_amount,
           LEAD(txn_type) OVER sequence AS next_type,
           LEAD(channel) OVER sequence AS next_channel,
           LEAD(bank_code) OVER sequence AS next_bank,
           LEAD(status) OVER sequence AS next_status,
           LEAD(latency_ms) OVER sequence AS next_latency_ms
    FROM raw.transactions t
    WHERE txn_type <> 'topup'
    WINDOW sequence AS (PARTITION BY user_id ORDER BY txn_ts, txn_id)
), failed AS (
    SELECT *, txn_ts + latency_ms * INTERVAL '1 millisecond' AS failed_at,
           next_ts + next_latency_ms * INTERVAL '1 millisecond' AS next_completed_at
    FROM sequenced
    WHERE status = 'failed'
), eligible AS (
    SELECT f.*, next_ts > failed_at AND next_ts <= failed_at + INTERVAL '10 minutes'
             AND next_type = txn_type AND next_amount = amount
             AND next_channel IS NOT DISTINCT FROM channel AND next_bank IS NOT DISTINCT FROM bank_code AS retried
    FROM failed f
    CROSS JOIN analytics.v_observation_bounds b
    WHERE failed_at + INTERVAL '10 minutes' <= b.as_of_ts
), totals AS (
    SELECT COUNT(*) AS eligible_failures, COUNT(DISTINCT user_id) AS users_with_eligible_failure,
           COUNT(DISTINCT user_id) FILTER (WHERE retried) AS users_who_retried_10m,
           COUNT(DISTINCT user_id) FILTER (
               WHERE retried AND next_status = 'success' AND next_completed_at <= failed_at + INTERVAL '10 minutes'
           ) AS users_who_retried_and_succeeded_10m
    FROM eligible
)
SELECT *, ROUND(users_who_retried_and_succeeded_10m::numeric / NULLIF(users_with_eligible_failure, 0), 6)
           AS share_users_retried_and_succeeded_10m
FROM totals;

-- export: time_to_convert
/*
Business question
How long does first successful payment take among seven-day converters, and
how is the typical conversion time moving across signup cohorts?
Compute continuous percentiles per complete, mature IST signup week. The
four-row trailing window averages weekly medians and skips null medians.
*/
WITH weeks AS (
    SELECT series.week_start::date AS signup_week, b.as_of_ts
    FROM analytics.v_observation_bounds b
    CROSS JOIN LATERAL GENERATE_SERIES(
        DATE_TRUNC('week', (b.first_complete_date + 6)::timestamp),
        ((b.as_of_ts AT TIME ZONE 'Asia/Kolkata')::date - 14)::timestamp, INTERVAL '1 week'
    ) AS series(week_start)
), mature_signups AS (
    SELECT s.user_id, s.signup_ts, w.signup_week
    FROM weeks w JOIN analytics.v_signup s
      ON s.signup_local_date >= w.signup_week AND s.signup_local_date < w.signup_week + 7
    WHERE s.signup_ts + INTERVAL '168 hours' <= w.as_of_ts
), first_payments AS (
    SELECT s.signup_week, s.user_id,
           EXTRACT(EPOCH FROM (p.event_ts - s.signup_ts))::double precision / 3600 AS hours_to_convert
    FROM mature_signups s
    LEFT JOIN LATERAL (
        SELECT e.event_ts
        FROM raw.events e
        WHERE e.user_id = s.user_id AND e.event_name = 'payment_success'
          AND e.event_ts >= s.signup_ts AND e.event_ts < s.signup_ts + INTERVAL '168 hours'
        ORDER BY e.event_ts, e.event_id
        LIMIT 1
    ) p ON TRUE
), weekly AS (
    SELECT w.signup_week, COUNT(f.user_id) AS eligible_signups, COUNT(f.hours_to_convert) AS converters,
           PERCENTILE_CONT(ARRAY[0.25, 0.5, 0.75, 0.95]::double precision[]) WITHIN GROUP (
               ORDER BY f.hours_to_convert
           ) AS percentiles
    FROM weeks w LEFT JOIN first_payments f USING (signup_week)
    GROUP BY w.signup_week
)
SELECT signup_week, eligible_signups, converters,
       ROUND(percentiles[1]::numeric, 4) AS p25_hours, ROUND(percentiles[2]::numeric, 4) AS p50_hours,
       ROUND(percentiles[3]::numeric, 4) AS p75_hours, ROUND(percentiles[4]::numeric, 4) AS p95_hours,
       ROUND((AVG(percentiles[2]) OVER rolling_window)::numeric, 4) AS trailing_4_week_mean_of_medians_hours,
       COUNT(percentiles[2]) OVER rolling_window AS median_weeks_in_window
FROM weekly
WINDOW rolling_window AS (ORDER BY signup_week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)
ORDER BY signup_week;

-- export: first_last_event
/*
Business question
What is each identified user's first and last observed event and elapsed span?
FIRST_VALUE observes the first event across the user partition. ROW_NUMBER
selects one latest row per user, with event_id making timestamp ties stable.
All identified event types are included. Anonymous pre-signup events are excluded.
*/
WITH ordered AS (
    SELECT user_id, event_name AS last_event_name, event_ts AS last_event_ts,
           FIRST_VALUE(event_name) OVER first_seen AS first_event_name,
           FIRST_VALUE(event_ts) OVER first_seen AS first_event_ts,
           COUNT(*) OVER (PARTITION BY user_id) AS identified_events,
           ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY event_ts DESC, event_id DESC) AS last_position
    FROM raw.events
    WHERE user_id IS NOT NULL
    WINDOW first_seen AS (PARTITION BY user_id ORDER BY event_ts, event_id)
)
SELECT user_id, first_event_name, first_event_ts, last_event_name, last_event_ts, identified_events,
       ROUND(EXTRACT(EPOCH FROM last_event_ts - first_event_ts) / 86400, 4) AS observed_span_days
FROM ordered
WHERE last_position = 1
ORDER BY user_id;
