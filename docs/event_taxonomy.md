# Event taxonomy

This design describes simulated data. Event names use lowercase snake_case and follow the requested object_action vocabulary. Each event row records one occurrence. See [raw data model](data_model.md) for the event envelope and table constraints.

## Event envelope and identity

- Every event has a unique `event_id`, an `event_name`, an occurrence timestamp `event_ts`, and a JSON object in `properties`. The tables below list required, non-null keys in that JSON object.
- Client events carry a `session_id`. Asynchronous outcomes carry the initiating session and device when known. Account-scoped events carry a `user_id`.
- `app_install`, `signup_started`, and `otp_verified` may occur before a user or device row exists. Their foreign keys may be null. Join acquisition events by `install_id` and signup steps by `signup_attempt_id`. `signup_completed` records both IDs and has a linked user and device.
- Correlation IDs in properties are UUID strings. Repeated signup, KYC, and payment attempts use fresh attempt IDs. A replay of an existing event keeps its original `event_id`.
- Use categorical values for metadata such as `otp_channel` and `rejection_reason`. Properties use synthetic identifiers, categorical metadata, and derived values such as result counts. For example, `upi_pin_set` records the linked account identifier.

## Acquisition and onboarding

| Event | Description | Trigger | Required properties |
| --- | --- | --- | --- |
| `app_install` | Initial observed launch of an installation | The app first launches and registers the installation | `install_id`, `acquisition_channel`, `device_os` |
| `signup_started` | Account creation attempt | The user submits the signup form and the service opens an attempt | `install_id`, `signup_attempt_id` |
| `otp_verified` | Signup verification completed | The verification service accepts the OTP for the attempt | `install_id`, `signup_attempt_id`, `otp_channel` |
| `signup_completed` | Account provisioned | The service creates the user after verification succeeds | `install_id`, `signup_attempt_id` |

## KYC

| Event | Description | Trigger | Required properties |
| --- | --- | --- | --- |
| `kyc_started` | KYC application opened | The service creates the application when the user starts KYC | `kyc_id` |
| `kyc_doc_uploaded` | Document accepted for upload | A document upload completes successfully | `kyc_id`, `doc_type` |
| `kyc_submitted` | Application queued for review | The service accepts the application submission | `kyc_id`, `doc_type` |
| `kyc_approved` | Application approved | The review service records approval | `kyc_id` |
| `kyc_rejected` | Application rejected | The review service records rejection and its reason | `kyc_id`, `rejection_reason` |

A KYC application can have multiple upload events. Submission records the selected `doc_type`. An application can receive one final decision.

## Wallet and bank setup

| Event | Description | Trigger | Required properties |
| --- | --- | --- | --- |
| `bank_account_linked` | A bank account is available for use | Bank account linking succeeds | `bank_link_id`, `bank_code` |
| `upi_pin_set` | Initial PIN setup completed for a link | The bank confirms successful PIN setup | `bank_link_id`, `bank_code` |
| `wallet_topup_initiated` | Wallet funding attempt opened | The service creates a top-up transaction | `txn_id` |
| `wallet_topup_success` | Wallet funds credited | The wallet confirms the credit | `txn_id` |

Top-up events reference transactions with `txn_type = topup`. A failed top-up is recorded on its transaction row.

## Payments

| Event | Description | Trigger | Required properties |
| --- | --- | --- | --- |
| `payment_initiated` | Payment attempt opened | The service accepts a request and creates the transaction | `txn_id` |
| `payment_authorized` | Payment authorization obtained | The authorizing system approves the attempt | `txn_id` |
| `payment_success` | Payment completed | The service confirms successful completion | `txn_id` |
| `payment_failed` | Payment ended in failure | The service marks the attempt failed and records the reason | `txn_id`, `failure_reason` |

Payment events reference `p2p`, `merchant`, or `bill_pay` transactions. Failure can occur before or after authorization. Each attempt has at most one terminal event. A pending attempt has no terminal event. The failure reason matches its transaction row.

## Engagement

| Event | Description | Trigger | Required properties |
| --- | --- | --- | --- |
| `app_open` | App foregrounded | The app enters the foreground from a closed or background state | `open_source` |
| `qr_scan` | Merchant or recipient QR read | The scanner decodes a supported QR | `qr_type` |
| `contact_search` | Contact search performed | The app sends a search request after the user enters a query | `result_count` |
| `bill_pay_started` | Bill payment flow opened | The app loads the bill payment flow for the selected category | `bill_category` |
| `reward_viewed` | Reward details seen | The reward detail screen becomes visible | `reward_id` |

Engagement can occur before signup when the app supports the action. Use `result_count` as a nonnegative JSON integer and categorical strings for `open_source`, `qr_type`, and `bill_category`. Reward IDs are synthetic UUID strings.
