CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.users (
    user_id UUID PRIMARY KEY,
    signup_date DATE NOT NULL,
    acquisition_channel TEXT NOT NULL,
    city_tier TEXT NOT NULL,
    device_os TEXT NOT NULL,
    kyc_status TEXT NOT NULL CHECK (kyc_status IN ('not_started', 'started', 'submitted', 'approved', 'rejected')),
    is_experiment_eligible BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.devices (
    device_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES raw.users (user_id),
    os TEXT NOT NULL,
    os_version TEXT NOT NULL,
    device_tier TEXT NOT NULL,
    app_version TEXT NOT NULL,
    UNIQUE (user_id, device_id)
);

CREATE TABLE IF NOT EXISTS raw.events (
    event_id UUID PRIMARY KEY,
    user_id UUID REFERENCES raw.users (user_id),
    event_name TEXT NOT NULL,
    event_ts TIMESTAMPTZ NOT NULL,
    session_id UUID,
    device_id UUID,
    properties JSONB NOT NULL,
    FOREIGN KEY (user_id, device_id) REFERENCES raw.devices (user_id, device_id),
    CHECK (user_id IS NOT NULL OR device_id IS NULL),
    CHECK (jsonb_typeof(properties) = 'object'),
    CHECK (COALESCE(jsonb_strip_nulls(properties) ?& CASE event_name
        WHEN 'app_install' THEN ARRAY['install_id', 'acquisition_channel', 'device_os']
        WHEN 'signup_started' THEN ARRAY['install_id', 'signup_attempt_id']
        WHEN 'otp_verified' THEN ARRAY['install_id', 'signup_attempt_id', 'otp_channel']
        WHEN 'signup_completed' THEN ARRAY['install_id', 'signup_attempt_id']
        WHEN 'kyc_started' THEN ARRAY['kyc_id']
        WHEN 'kyc_doc_uploaded' THEN ARRAY['kyc_id', 'doc_type']
        WHEN 'kyc_submitted' THEN ARRAY['kyc_id', 'doc_type']
        WHEN 'kyc_approved' THEN ARRAY['kyc_id']
        WHEN 'kyc_rejected' THEN ARRAY['kyc_id', 'rejection_reason']
        WHEN 'bank_account_linked' THEN ARRAY['bank_link_id', 'bank_code']
        WHEN 'upi_pin_set' THEN ARRAY['bank_link_id', 'bank_code']
        WHEN 'wallet_topup_initiated' THEN ARRAY['txn_id']
        WHEN 'wallet_topup_success' THEN ARRAY['txn_id']
        WHEN 'payment_initiated' THEN ARRAY['txn_id']
        WHEN 'payment_authorized' THEN ARRAY['txn_id']
        WHEN 'payment_success' THEN ARRAY['txn_id']
        WHEN 'payment_failed' THEN ARRAY['txn_id', 'failure_reason']
        WHEN 'app_open' THEN ARRAY['open_source']
        WHEN 'qr_scan' THEN ARRAY['qr_type']
        WHEN 'contact_search' THEN ARRAY['result_count']
        WHEN 'bill_pay_started' THEN ARRAY['bill_category']
        WHEN 'reward_viewed' THEN ARRAY['reward_id']
    END, FALSE))
);

CREATE TABLE IF NOT EXISTS raw.transactions (
    txn_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES raw.users (user_id),
    txn_ts TIMESTAMPTZ NOT NULL,
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0 AND amount <> 'NaN'::numeric),
    txn_type TEXT NOT NULL CHECK (txn_type IN ('p2p', 'merchant', 'bill_pay', 'topup')),
    channel TEXT CHECK (channel IN ('qr', 'contact', 'upi_id', 'intent')),
    bank_code TEXT,
    device_id UUID NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('success', 'failed', 'pending')),
    failure_reason TEXT CHECK (failure_reason IN (
        'bank_server_down', 'insufficient_funds', 'wrong_upi_pin', 'timeout',
        'daily_limit_exceeded', 'network_error', 'risk_declined'
    )),
    latency_ms INTEGER CHECK (latency_ms >= 0),
    FOREIGN KEY (user_id, device_id) REFERENCES raw.devices (user_id, device_id),
    CHECK (channel IS NOT NULL OR txn_type = 'topup'),
    CHECK ((status = 'failed') = (failure_reason IS NOT NULL)),
    CHECK ((status = 'pending') = (latency_ms IS NULL))
);

CREATE TABLE IF NOT EXISTS raw.kyc_applications (
    kyc_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES raw.users (user_id),
    submitted_ts TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('started', 'submitted', 'approved', 'rejected')),
    rejection_reason TEXT,
    doc_type TEXT,
    CHECK ((status = 'started') = (submitted_ts IS NULL)),
    CHECK (status = 'started' OR doc_type IS NOT NULL),
    CHECK ((status = 'rejected') = (rejection_reason IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS raw.experiment_assignments (
    experiment_id UUID NOT NULL,
    user_id UUID NOT NULL REFERENCES raw.users (user_id),
    variant TEXT NOT NULL,
    assigned_ts TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (experiment_id, user_id)
);

CREATE INDEX IF NOT EXISTS users_signup_date_idx ON raw.users (signup_date);
CREATE INDEX IF NOT EXISTS events_user_ts_idx ON raw.events (user_id, event_ts);
CREATE INDEX IF NOT EXISTS events_name_idx ON raw.events (event_name);
CREATE INDEX IF NOT EXISTS events_name_ts_idx ON raw.events (event_name, event_ts);
CREATE INDEX IF NOT EXISTS events_install_id_idx ON raw.events ((properties ->> 'install_id'))
    WHERE properties ? 'install_id';
CREATE INDEX IF NOT EXISTS events_signup_attempt_id_idx ON raw.events ((properties ->> 'signup_attempt_id'))
    WHERE properties ? 'signup_attempt_id';
CREATE INDEX IF NOT EXISTS events_kyc_id_idx ON raw.events ((properties ->> 'kyc_id'))
    WHERE properties ? 'kyc_id';
CREATE INDEX IF NOT EXISTS events_txn_id_idx ON raw.events ((properties ->> 'txn_id'))
    WHERE properties ? 'txn_id';
CREATE INDEX IF NOT EXISTS transactions_ts_idx ON raw.transactions (txn_ts);
CREATE INDEX IF NOT EXISTS transactions_bank_code_idx ON raw.transactions (bank_code);
CREATE INDEX IF NOT EXISTS transactions_user_ts_idx ON raw.transactions (user_id, txn_ts);
CREATE INDEX IF NOT EXISTS transactions_bank_ts_idx ON raw.transactions (bank_code, txn_ts);
CREATE INDEX IF NOT EXISTS kyc_user_submitted_ts_idx ON raw.kyc_applications (user_id, submitted_ts);
CREATE INDEX IF NOT EXISTS assignments_user_idx ON raw.experiment_assignments (user_id);
CREATE INDEX IF NOT EXISTS assignments_experiment_variant_ts_idx
    ON raw.experiment_assignments (experiment_id, variant, assigned_ts);
