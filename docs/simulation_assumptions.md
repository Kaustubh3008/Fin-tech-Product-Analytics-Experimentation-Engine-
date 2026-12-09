# Simulation assumptions

**All data is synthetic (simulated data).** Users, devices, bank codes, activity, and outcomes have no real-world source. Parameters represent a designed scenario for product analytics and experimentation.

## Running and loading the data

Run from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m src.simulate
.\.venv\Scripts\python.exe -m pytest -q tests/test_simulation.py
$env:FINAA_VALIDATE_RAW = '1'
.\.venv\Scripts\python.exe -m pytest -q tests/test_simulation.py
Remove-Item Env:FINAA_VALIDATE_RAW
```

- The default run uses seed 42 and stops at 50,000 completed signups. Every preceding simulated installation remains in the acquisition data, including drop-offs. Install dates are sampled uniformly across the observation window, with the local time-of-day distribution below. One seed drives the whole simulation, including synthetic record IDs.
- The observation window starts on 2026-05-01 and ends before 2026-11-01 in India Standard Time (IST). Observed timestamps are exported in UTC, and signup cohorts use the UTC signup date required by the raw data model. A step falling beyond the observation window is censored.
- CSVs use UTF-8, headers, blank nullable values, ISO-formatted timestamps, and compact JSON for event properties. The writer flushes batches of 250 installation histories by default. CSV row order follows generation order. Use `event_ts` or `txn_ts` for chronological queries.
- [params.py](../src/simulate/params.py) defines all scenario parameters, including categorical weights and timing distributions. The command-line options set the output directory, signup count, seed, and write batch size. The default six files go to `data/raw/`. The same seed and parameters produce the same bytes across batch sizes on the tested runtime.

## Acquisition, devices, and onboarding

- Acquisition mixes organic, referral, paid search, and paid social. City tier is independently sampled. Each signup gets one device, one app version, and one OS version. Device tier and OS version distributions depend on OS. Device upgrades, reinstalls, and multiple devices per user are outside this scenario.
- Each installation has at most one signup attempt. OTP uses SMS. Preregistered events reference `install_id` and `signup_attempt_id`. The user and device keys are populated starting with `signup_completed`.
- Funnel probabilities are conditional on reaching the preceding step. The control probabilities are 87% for signup start after install, 90% for OTP verification, and 95% for completion after verification. After signup, probabilities are 87% for KYC start, 69% for upload, 94% for submission, 92% for approval, 88% for bank link, 64% for PIN completion, and 80% for initiating a first non-top-up payment after PIN completion. KYC upload and PIN setup have the largest designed losses. Step delays are drawn uniformly from the per-step inclusive minute ranges in `FUNNEL_DELAY_MINUTES`.
- Each user opens at most one KYC application and uploads at most one document. The document mix is PAN, driving licence, and passport. Submitted applications resolve to approval or a sampled rejection reason when a decision fits within the window. Applications between upload and submission still have status `started`. The user's KYC status mirrors the application's last observed state.
- Approved users may link one synthetic bank account. PIN setup uses that same link. Only users who initiate a first payment become eligible for ongoing payment and top-up activity. An initiated first payment can succeed, fail, or remain pending.

## Engagement and seasonality

- Weekly activity is a Bernoulli draw by acquisition channel and user cohort age. Its probability is `floor + (initial - floor) * exp(-decay * cohort_week)`. Referral users have the strongest retention, followed by organic, paid search, and paid social. A user can return after an inactive week. The simulation truncates cohort weeks at the observation boundary.
- Active weeks get a weighted draw of one to four active local dates. Dates are sampled without replacement with weekday and salary-day weights. Friday and Saturday have the largest weekday weights and Sunday has the smallest. The first three days of the month and the 28th get higher activity weights and a higher payment propensity.
- Each sampled day has one session. Local lunch and evening hours have the largest hourly weights. Session timestamps before the user's signup are discarded. The first-payment and retry timestamps follow their funnel and retry delays. Repeat payments and top-ups follow the session's timestamp.
- A session starts with an `app_open` and may include a sampled QR scan, contact search, bill-pay start, or reward view. These interactions are generated as engagement signals. Transaction type and channel are sampled separately. The code uses categorical sources, QR types and bill categories, a synthetic reward ID, and a random nonnegative contact-result count.
- After the first payment is initiated, a later session may produce one repeat payment and one top-up. Transaction type controls the channel mix and INR amount median. Amounts are log-normal, clipped to the configured range, and emitted to two decimal places. A top-up can have a blank channel.

## Reliability and latency

- Each attempt has a small variant-independent probability of remaining pending. A terminal outcome beyond the observation boundary also leaves the attempt pending. Pending attempts have blank latency and failure reason. Success and failure rates among resolved attempts use `success + failed` as the denominator. An all-attempts rate includes pending.
- On resolved attempts, the seven documented failure reason probabilities sum to a nominal 3.6% before modifiers. The simulator applies reason-specific multipliers and draws one mutually exclusive outcome. Remaining probability is success. The configured reasons are bank outage, insufficient funds, incorrect PIN, timeout, daily limit, network error, and risk decline.
- Bank outage risk varies by bank. Synthetic `bank_e` has an additional 4× outage multiplier during local peak hours. Peak hours are 12:00–13:59 and 18:00–21:59 IST.
- Timeout risk increases by 1.72× at peak hours, 1.85× on low-tier Android, and 1.28× on Android versions 11 and 12. Channel timeout multipliers are applied on top of those effects. The modifiers combine multiplicatively when several conditions apply.
- Terminal latency uses bounded log-normal draws with configured medians of 530 ms for success, 1,080 ms for non-timeout failure, and 3,600 ms for timeout. Successful payments authorize before completion. Bank outages, timeouts, and network errors can fail after authorization. Other failures occur before authorization. Top-ups emit initiation and successful-credit events, with failed outcomes represented in the transaction table.
- Every simulated payment and top-up links to one transaction row and the initiating user and device. Payment failure events share the transaction's reason. The transaction timestamp is the initiation time and latency is measured to the terminal event.

## Experiment design and injected effects

Experiment names map to stable UUIDs through `EXPERIMENT_IDS` in `params.py`, using UUIDv5 derived from each name. Both experiments use independent Bernoulli assignment with equal control and treatment probabilities.

| Experiment | Assignment and analysis population | True injected effect |
| --- | --- | --- |
| `exp_upi_pin_simplified_flow` | At bank link, 92% of newly linked users are eligible, flagged, and randomized before PIN setup. For a seven-day readout, use assignments with a complete follow-up window and use all assigned users in each arm as denominators. Measure PIN completion and first non-top-up payment initiation. | PIN completion changes from 64% to 68% (+4 percentage points). First-payment initiation conditional on PIN completion changes from 80% to 81%. The resulting assigned-user first-payment probabilities are 51.20% and 55.08% (+3.88 percentage points) before censoring or sampling noise. Payment failure has zero direct treatment effect. |
| `exp_retry_on_failure_prompt` | Assign at the first terminal non-top-up failure provided the entire retry window fits in the observation period. Use the same user, transaction type, channel, and amount to identify a new attempt within the configured retry window. The new attempt gets a fresh ID. | Both arms have a 31% retry probability within 2–16 minutes. The injected lift is zero. Retries use the same reliability model as other attempts. |

Use failed non-top-up attempts divided by resolved non-top-up attempts as the PIN experiment payment failure guardrail. A variant can change who transacts even with identical failure probabilities for equivalent attempts. Finite-sample estimates can differ from the injected effects. The single `is_experiment_eligible` flag tracks PIN experiment eligibility. Retry experiment eligibility is defined by the qualifying failure and represented by assignment.

The simulation models behavioral and operational patterns for discovery. It does not calibrate against any real platform, and PostgreSQL ingestion is outside this step.
