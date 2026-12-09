# Raw data model

This PostgreSQL design is for simulated data. All tables are in `raw`. Columns are required unless marked nullable. IDs use UUIDs, and timestamps use `TIMESTAMPTZ` normalized to UTC. `signup_date` is the UTC calendar date of `signup_completed`. Use event timestamps for step timing and convert to the reporting time zone when grouping by time of day.

## Tables and keys

### `raw.users`

One row per completed signup.

| Column | Type | Rule |
| --- | --- | --- |
| `user_id` | `UUID` | Primary key |
| `signup_date` | `DATE` | Date of completed signup |
| `acquisition_channel` | `TEXT` | Normalized acquisition category |
| `city_tier` | `TEXT` | Normalized city tier category |
| `device_os` | `TEXT` | OS at signup |
| `kyc_status` | `TEXT` | Current status, one of `not_started`, `started`, `submitted`, `approved`, `rejected` |
| `is_experiment_eligible` | `BOOLEAN` | Current eligibility flag |

### `raw.devices`

One row per user-device association. A user may have multiple devices.

| Column | Type | Rule |
| --- | --- | --- |
| `device_id` | `UUID` | Primary key |
| `user_id` | `UUID` | Foreign key to `users.user_id` |
| `os` | `TEXT` | Operating system |
| `os_version` | `TEXT` | Operating system version |
| `device_tier` | `TEXT` | Device tier category |
| `app_version` | `TEXT` | Recorded application version |

Unique key `(user_id, device_id)` supports device ownership checks from events and transactions.

### `raw.events`

One row per observed event. The [event taxonomy](event_taxonomy.md) defines permitted names and required JSON properties.

| Column | Type | Rule |
| --- | --- | --- |
| `event_id` | `UUID` | Primary key |
| `user_id` | `UUID` | Nullable foreign key to `users.user_id` |
| `event_name` | `TEXT` | Restricted to the names in the event taxonomy |
| `event_ts` | `TIMESTAMPTZ` | Time the event occurred |
| `session_id` | `UUID` | Nullable for asynchronous events without a known originating session |
| `device_id` | `UUID` | Nullable when an associated device is unknown |
| `properties` | `JSONB` | JSON object conforming to the event contract |

Composite foreign key `(user_id, device_id)` references `devices(user_id, device_id)`. A device ID requires a user ID. Validate JSON property keys, types, and references during ingestion. Where present, `txn_id` and `kyc_id` must resolve to a transaction or application owned by the event user.

### `raw.transactions`

One row per payment or top-up attempt.

| Column | Type | Rule |
| --- | --- | --- |
| `txn_id` | `UUID` | Primary key |
| `user_id` | `UUID` | Foreign key to `users.user_id` |
| `txn_ts` | `TIMESTAMPTZ` | Time the attempt began |
| `amount` | `NUMERIC(14,2)` | Positive amount in INR |
| `txn_type` | `TEXT` | `p2p`, `merchant`, `bill_pay`, or `topup` |
| `channel` | `TEXT` | `qr`, `contact`, `upi_id`, or `intent`. Nullable for a top-up with no applicable channel |
| `bank_code` | `TEXT` | Routing or funding bank category. Nullable when no bank applies or is known |
| `device_id` | `UUID` | Initiating device |
| `status` | `TEXT` | `success`, `failed`, or `pending` |
| `failure_reason` | `TEXT` | Required for `failed`. Null for `success` and `pending` |
| `latency_ms` | `INTEGER` | Nonnegative elapsed milliseconds from initiation to terminal outcome. Null while pending |

Composite foreign key `(user_id, device_id)` references `devices(user_id, device_id)`. Consistency rules require terminal event status and failure reason to match the transaction. Transaction-level analysis counts attempts by `txn_id`.

### `raw.kyc_applications`

One row per KYC attempt, created when the user starts the application.

| Column | Type | Rule |
| --- | --- | --- |
| `kyc_id` | `UUID` | Primary key |
| `user_id` | `UUID` | Foreign key to `users.user_id` |
| `submitted_ts` | `TIMESTAMPTZ` | Null until submission, then required |
| `status` | `TEXT` | `started`, `submitted`, `approved`, or `rejected` |
| `rejection_reason` | `TEXT` | Required for `rejected`. Null otherwise |
| `doc_type` | `TEXT` | Selected document category. May be null until submission |

### `raw.experiment_assignments`

One row per user per experiment. Use `assigned_ts` to scope post-assignment outcomes.

| Column | Type | Rule |
| --- | --- | --- |
| `experiment_id` | `UUID` | Part of the primary key |
| `user_id` | `UUID` | Part of the primary key and foreign key to `users.user_id` |
| `variant` | `TEXT` | Assigned experiment arm |
| `assigned_ts` | `TIMESTAMPTZ` | Time the assignment was made |

Composite primary key `(experiment_id, user_id)` makes assignments unique and stable for each user and experiment. Experiment IDs identify experiments within the assignment data.

## Transaction failure reasons

The same closed list applies to `transactions.failure_reason` and `payment_failed.properties.failure_reason`.

| Value | Meaning |
| --- | --- |
| `bank_server_down` | Bank endpoint reported or was classified as unavailable |
| `insufficient_funds` | Funding balance was too low |
| `wrong_upi_pin` | Bank rejected the entered PIN |
| `timeout` | The processing deadline passed without a definitive response |
| `daily_limit_exceeded` | The applicable daily transaction limit was reached |
| `network_error` | A connectivity failure interrupted the request |
| `risk_declined` | Risk controls declined the transaction |

Use the most specific known terminal reason. Use `timeout` when the deadline expires without a more specific cause and the service closes the attempt as failed. Use `pending` while the attempt remains open.

## Indexes

Primary and unique keys provide their own indexes. Add these B-tree indexes for the planned access patterns.

| Table | Index keys | Use |
| --- | --- | --- |
| `users` | `(signup_date)` | Signup cohorts |
| `devices` | Existing unique `(user_id, device_id)` | Devices by user and ownership checks |
| `events` | `(user_id, event_ts)`, `(event_name, event_ts)` | User timelines and event cohorts |
| `events` | Separate partial expression indexes on `properties ->> 'install_id'`, `properties ->> 'signup_attempt_id'`, `properties ->> 'kyc_id'`, and `properties ->> 'txn_id'`, each limited to rows containing its key | Acquisition, KYC, and payment attempt joins |
| `transactions` | `(txn_ts)`, `(user_id, txn_ts)`, `(bank_code, txn_ts)` | Time slices, user outcomes, and bank reliability |
| `kyc_applications` | `(user_id, submitted_ts)` | User application history |
| `experiment_assignments` | `(user_id)`, `(experiment_id, variant, assigned_ts)` | User joins and experiment arms |
