"""One-row-per-user outcome queries with complete follow-up."""

ASSIGNMENT_COUNTS = """
SELECT variant, COUNT(*) AS assigned
FROM raw.experiment_assignments
WHERE experiment_id = CAST(:experiment_id AS uuid)
GROUP BY variant
"""

PIN_OUTCOMES = """
WITH eligible AS (
    SELECT a.user_id, a.variant, a.assigned_ts, a.assigned_ts + INTERVAL '168 hours' AS window_end
    FROM raw.experiment_assignments a
    CROSS JOIN analytics.v_observation_bounds b
    WHERE a.experiment_id = CAST(:experiment_id AS uuid)
      AND a.assigned_ts + INTERVAL '168 hours' <= b.as_of_ts
)
SELECT a.user_id, a.variant, e.first_payment, e.pin_completed,
       t.attempts, t.resolved_attempts, t.failed_attempts
FROM eligible a
CROSS JOIN LATERAL (
    SELECT COUNT(*) FILTER (WHERE event_name = 'payment_initiated') > 0 AS first_payment,
           COUNT(*) FILTER (WHERE event_name = 'upi_pin_set') > 0 AS pin_completed
    FROM raw.events e
    WHERE e.user_id = a.user_id AND e.event_name IN ('payment_initiated', 'upi_pin_set')
      AND e.event_ts >= a.assigned_ts AND e.event_ts < a.window_end
) e
CROSS JOIN LATERAL (
    SELECT COUNT(*) AS attempts,
           COUNT(*) FILTER (WHERE status IN ('success', 'failed')) AS resolved_attempts,
           COUNT(*) FILTER (WHERE status = 'failed') AS failed_attempts
    FROM raw.transactions t
    WHERE t.user_id = a.user_id AND t.txn_type <> 'topup'
      AND t.txn_ts >= a.assigned_ts AND t.txn_ts < a.window_end
) t
ORDER BY a.variant, a.user_id
"""

RETRY_OUTCOMES = """
WITH eligible AS (
    SELECT a.user_id, a.variant, a.assigned_ts,
           a.assigned_ts + make_interval(mins => :min_minutes) AS retry_start,
           a.assigned_ts + make_interval(mins => :max_minutes) AS window_end
    FROM raw.experiment_assignments a
    CROSS JOIN analytics.v_observation_bounds b
    WHERE a.experiment_id = CAST(:experiment_id AS uuid)
      AND a.assigned_ts + make_interval(mins => :max_minutes) <= b.as_of_ts
)
SELECT a.user_id, a.variant, f.txn_id IS NOT NULL AS has_trigger,
       t.matching_retry, t.successful_retry, t.attempts, t.resolved_attempts, t.failed_attempts
FROM eligible a
LEFT JOIN LATERAL (
    SELECT t.txn_id, t.txn_type, t.amount, t.channel, t.bank_code
    FROM raw.transactions t
    WHERE t.user_id = a.user_id AND t.txn_type <> 'topup' AND t.status = 'failed'
      AND t.txn_ts <= a.assigned_ts
      AND t.txn_ts + t.latency_ms * INTERVAL '1 millisecond' = a.assigned_ts
    ORDER BY t.txn_ts, t.txn_id
    LIMIT 1
) f ON TRUE
CROSS JOIN LATERAL (
    SELECT COUNT(*) AS attempts,
           COUNT(*) FILTER (WHERE t.status IN ('success', 'failed')) AS resolved_attempts,
           COUNT(*) FILTER (WHERE t.status = 'failed') AS failed_attempts,
           COUNT(*) FILTER (WHERE same_payment.is_match) > 0 AS matching_retry,
           COUNT(*) FILTER (
               WHERE same_payment.is_match AND t.status = 'success'
                 AND t.txn_ts + t.latency_ms * INTERVAL '1 millisecond' <= a.window_end
           ) > 0 AS successful_retry
    FROM raw.transactions t
    CROSS JOIN LATERAL (
        SELECT t.txn_ts >= a.retry_start AND t.txn_type = f.txn_type AND t.amount = f.amount
           AND t.channel IS NOT DISTINCT FROM f.channel AND t.bank_code IS NOT DISTINCT FROM f.bank_code AS is_match
    ) same_payment
    WHERE t.user_id = a.user_id AND t.txn_type <> 'topup'
      AND t.txn_ts > a.assigned_ts AND t.txn_ts <= a.window_end
) t
ORDER BY a.variant, a.user_id
"""
