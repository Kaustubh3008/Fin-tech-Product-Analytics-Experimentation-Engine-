CREATE SCHEMA IF NOT EXISTS analytics;

-- A resolved non-top-up payment attempt, with dimensions at initiation (IST).
CREATE OR REPLACE VIEW analytics.v_reliability_attempts AS
SELECT t.txn_id, t.user_id,
       COALESCE(t.bank_code, '(unknown)') AS bank_code,
       d.os AS device_os, d.os_version, d.device_tier,
       t.channel, local_time.ts::date AS local_date,
       EXTRACT(HOUR FROM local_time.ts)::integer AS local_hour,
       EXTRACT(ISODOW FROM local_time.ts)::integer AS iso_weekday,
       (t.status = 'failed')::integer AS failed,
       t.failure_reason, t.latency_ms
FROM raw.transactions t
JOIN raw.devices d ON d.user_id = t.user_id AND d.device_id = t.device_id
CROSS JOIN LATERAL (VALUES (t.txn_ts AT TIME ZONE 'Asia/Kolkata')) local_time(ts)
WHERE t.txn_type <> 'topup' AND t.status IN ('success', 'failed');

-- Each attempt contributes once to every breakdown. A null failure reason is success.
CREATE OR REPLACE VIEW analytics.v_reliability_segment_reason_counts AS
SELECT s.segment_type, s.segment_key, s.bank_code, s.device_os, s.os_version, s.device_tier,
       s.channel, s.local_hour, s.iso_weekday, a.failure_reason, COUNT(*) AS attempts
FROM analytics.v_reliability_attempts a
CROSS JOIN LATERAL (
    VALUES
    ('platform', 'all', NULL::text, NULL::text, NULL::text, NULL::text, NULL::text, NULL::integer, NULL::integer),
    ('bank_code', a.bank_code, a.bank_code, NULL, NULL, NULL, NULL, NULL, NULL),
    ('device_os', a.device_os, NULL, a.device_os, NULL, NULL, NULL, NULL, NULL),
    ('os_version', CONCAT_WS(' / ', a.device_os, a.os_version), NULL, a.device_os, a.os_version, NULL, NULL, NULL, NULL),
    ('device_tier', a.device_tier, NULL, NULL, NULL, a.device_tier, NULL, NULL, NULL),
    ('device_profile', CONCAT_WS(' / ', a.device_os, a.os_version, a.device_tier),
        NULL, a.device_os, a.os_version, a.device_tier, NULL, NULL, NULL),
    ('channel', a.channel, NULL, NULL, NULL, NULL, a.channel, NULL, NULL),
    ('hour_of_day', LPAD(a.local_hour::text, 2, '0'), NULL, NULL, NULL, NULL, NULL, a.local_hour, NULL),
    ('day_of_week', TO_CHAR(a.local_date, 'FMDay'), NULL, NULL, NULL, NULL, NULL, NULL, a.iso_weekday),
    ('bank_hour', CONCAT_WS(' / ', a.bank_code, LPAD(a.local_hour::text, 2, '0')),
        a.bank_code, NULL, NULL, NULL, NULL, a.local_hour, NULL)
) s(segment_type, segment_key, bank_code, device_os, os_version, device_tier, channel, local_hour, iso_weekday)
GROUP BY s.segment_type, s.segment_key, s.bank_code, s.device_os, s.os_version,
         s.device_tier, s.channel, s.local_hour, s.iso_weekday, a.failure_reason;

CREATE OR REPLACE VIEW analytics.v_reliability_breakdown AS
SELECT segment_type, segment_key, bank_code, device_os, os_version, device_tier,
       channel, local_hour, iso_weekday,
       SUM(attempts)::bigint AS resolved_attempts,
       COALESCE(SUM(attempts) FILTER (WHERE failure_reason IS NOT NULL), 0)::bigint AS failed_attempts
FROM analytics.v_reliability_segment_reason_counts
GROUP BY segment_type, segment_key, bank_code, device_os, os_version, device_tier, channel, local_hour, iso_weekday;

-- Median benchmark input. Calendar boundary days are excluded using the KPI bounds.
CREATE OR REPLACE VIEW analytics.v_reliability_baseline_days AS
SELECT a.local_date, COUNT(*) AS resolved_attempts, SUM(a.failed)::bigint AS failed_attempts
FROM analytics.v_reliability_attempts a
CROSS JOIN analytics.v_observation_bounds b
WHERE a.local_date >= b.first_complete_date AND a.local_date < b.end_exclusive_date
GROUP BY a.local_date;
