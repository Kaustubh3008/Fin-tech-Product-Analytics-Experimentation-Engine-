# KPI definitions

These metrics describe **simulated data** from the UPI and wallet platform. The views are defined in [02_metrics_definitions.sql](../sql/02_metrics_definitions.sql).

## Reporting conventions

- Reporting dates use India Standard Time (`Asia/Kolkata`). Calendar weeks start on Monday and end immediately before the following Monday. Date and timestamp ranges include the start and exclude the end unless explicitly stated.
- `analytics.v_observation_bounds` has one row. Its extract watermark, `as_of_ts`, is the latest raw event timestamp. The extract is treated as continuous. For KPIs requiring complete calendar windows, use the dates strictly between the first and last observed local event dates. This conservative rule omits both boundary days.
- `analytics.v_signup` has one row per identified user with a `signup_completed` event. It uses the earliest such event and its local date. Signup cohorts use this local date.
- `analytics.v_user_activity_daily` has one row per active user and local date. Activity means at least one identified `app_open` event or one non-top-up transaction attempt. The row also counts non-top-up attempts. Success, failure, and pending attempts all qualify as activity. Anonymous events, other event types, and top-ups alone do not establish activity.
- Rates are fractions in SQL. A zero denominator yields NULL. A complete period with a positive denominator and zero qualifying outcomes has a zero rate. Top-ups mean wallet funding and are excluded from the payment KPIs.

## North Star · Weekly Successful Payers

View `analytics.v_weekly_successful_payers`, one row per complete local calendar week.

| Metric | Numerator | Denominator | Window and exclusions |
| --- | --- | --- | --- |
| Weekly Successful Payers | Distinct identified users with at least one `payment_success` event | None, count | Use the event's completion timestamp in the calendar week. Exclude anonymous events, failed attempts, pending attempts, top-ups, and incomplete weeks. A complete week with zero payers has a zero count. |

A successful payment delivers the app's core value. Counting each user once measures how broadly that value reaches users. The weekly cadence captures repeat use at a practical reporting interval and gives teams a consistent outcome to track alongside acquisition, onboarding, and reliability.

## Activation

View `analytics.v_activation`, one row per local signup week. A user is eligible once their signup timestamp plus 168 hours is at or before the extract watermark. Each eligible user's outcome window runs from signup up to, and excluding, signup plus 168 hours. The view shows all observed signups, eligible signups, and whether all observed signups in the row are mature. A recent signup week can contain a mix of mature and immature users. The first signup week can have partial acquisition coverage at the start of the extract.

| Metric | Numerator or input | Denominator | Window and exclusions |
| --- | --- | --- | --- |
| Signup-to-first-successful-payment rate | Eligible users with a first `payment_success` in the outcome window | All eligible completed signups in the signup week | Count each user once. Exclude immature signups, outcomes before signup or at/after the end, failed or pending attempts, and top-ups. |
| Median time to first successful payment | Elapsed hours from signup to the earliest qualifying `payment_success` per converter | No ratio. Sample is the eligible users who converted in the window | Continuous median. Users without a qualifying success and users whose first successful payment falls outside the outcome window are excluded. |
| KYC completion rate | Eligible signups with a `kyc_approved` in the outcome window | All eligible completed signups in the signup week | Completion means approval. An application start, upload, submission, or rejection alone contributes no completion. Apply the same maturity and event-time rules as payment activation. |

## Engagement

View `analytics.v_engagement_weekly`, one row per complete local calendar week with a complete trailing 30-day lookback. The trailing window ends at the same exclusive boundary as the reporting week, so WAU is a subset of MAU. A signed-up user may qualify on multiple dates and is counted once in each active-user count.

| Metric | Numerator | Denominator | Window and exclusions |
| --- | --- | --- | --- |
| WAU | Distinct active users | None, count | Seven local calendar days in the reporting week. Apply the shared activity definition. |
| MAU | Distinct active users | None, count | Trailing 30 local calendar days to the reporting week's end. Apply the shared activity definition. |
| Stickiness | WAU | Trailing 30-day MAU | Both share the same end boundary. Omit weeks with incomplete lookback. |
| Transactions per active user | Count of non-top-up transaction attempts at initiation | WAU | Seven-day reporting week. Include successful, failed, and pending attempts. Each transaction ID contributes one attempt. |
| Payment-use frequency | Count of distinct user-date pairs with at least one non-top-up attempt | WAU | Seven-day reporting week. A user contributes at most one payment-use day per date. Include all attempt statuses and active users who made no payment. Unit is payment-active days per weekly active user. |

## Retention

Retention uses the shared active-user definition. Membership stays tied to the original local signup cohort.

| Metric and view | Grain | Numerator | Denominator | Window and exclusions |
| --- | --- | --- | --- | --- |
| D1, D7, D30 retention · `analytics.v_retention_daily` | Local signup date and day number | Cohort users active on the exact local signup date plus the specified day offset | Distinct completed signups on the cohort date | Signup is D0. Activity on adjacent days does not qualify. Omit a cell if its signup date or target date falls outside complete calendar dates. |
| Weekly cohort retention · `analytics.v_retention_weekly` | Local signup week and eligible activity week | Distinct cohort users with activity in the target week on or after their local signup date | Completed signups in the original local cohort week | Week 0 is the signup calendar week. Later week numbers count calendar weeks since signup week. Omit partial signup weeks and incomplete target weeks. Week 0 gives later-week signups fewer days to qualify. |

## Payment reliability

View `analytics.v_reliability_daily`, one row per observed local date with at least one non-top-up attempt. Attribute outcomes and latency to initiation date (`txn_ts`). Include only the observed attempts on each date, including boundary days. Resolved attempts have status `success` or `failed`. Pending attempts appear in the volume counts and are excluded from rate and latency inputs.

| Metric | Numerator or percentile input | Denominator | Exclusions |
| --- | --- | --- | --- |
| Payment success rate | Successful non-top-up attempts | Resolved non-top-up attempts | Pending attempts and wallet top-ups |
| Technical failure rate | Failed attempts with a technical reason | Resolved non-top-up attempts | Pending attempts, top-ups, and other failure groups from the numerator |
| User-error failure rate | Failed attempts with a user or account reason | Resolved non-top-up attempts | Pending attempts, top-ups, and other failure groups from the numerator |
| Risk-policy failure rate | Failed attempts with a risk-policy reason | Resolved non-top-up attempts | Pending attempts, top-ups, and other failure groups from the numerator |
| p50 and p95 latency | Continuous 50th and 95th percentiles of elapsed milliseconds to terminal outcome | No ratio. Sample is resolved non-top-up attempts with recorded latency | Pending attempts, top-ups, and missing latency. Include successful and failed attempts. |

| Failure group | Reasons |
| --- | --- |
| Technical | `bank_server_down`, `timeout`, `network_error` |
| User or account | `insufficient_funds`, `wrong_upi_pin`, `daily_limit_exceeded` |
| Risk policy | `risk_declined` |

Risk declines are tracked separately because the platform's policy makes the decision. The three failure rates share the resolved-attempt denominator, and together with the success rate account for all resolved attempts. The North Star uses successful-completion time and distinct payers. Reliability uses initiation time and counts attempts.
