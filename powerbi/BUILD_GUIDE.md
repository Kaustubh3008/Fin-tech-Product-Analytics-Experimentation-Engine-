# Power BI build guide

The package uses **simulated data**. Build the report in Power BI Desktop from the CSVs, relationships, and measures below.

## Import and type the tables

1. From the project root in PowerShell, refresh the complete CSV bundle against the loaded PostgreSQL database.

   ```powershell
   Set-Location -LiteralPath 'E:\FINAA'
   .\.venv\Scripts\python.exe -m src.export_powerbi
   ```

2. In Power BI Desktop, use **Home > Get data > Text/CSV**. Import each file under `E:\FINAA\data\exports\powerbi` separately and select **Transform data**. Use UTF-8, comma delimiters, and the first row as headers. Keep each query name exactly as the filename stem. If Power Query guessed column types, replace the automatic **Changed Type** step with the types below. 
3. Set decimal columns using a locale that parses a decimal point, such as **English (United States)**. Preserve nullable values. Empty numeric fields represent missing values, including pending latency, unavailable test statistics, and undefined transition rates.
4. Select **Close & Apply** after typing the tables. Replace the complete export bundle together when refreshing. The integer user, device, bank, and channel keys are generated from the same PostgreSQL snapshot.

| Table | Grain and key | Power Query column types |
| --- | --- | --- |
| `dim_date` | One local calendar date, `date_key` | **Whole Number** for `date_key`, `year`, `month_number`, `weekday_number` and all `is_*` flags. **Date** for `date`, `month_start`, and `week_start`. **Text** for `month_name`, `year_month`, and `weekday_name`. |
| `dim_user` | One user, `user_key` | **Whole Number** for `user_key` and `is_experiment_eligible`. **Date** for `signup_date_ist`. **Text** for the UUID and categorical columns. |
| `dim_bank` | One routing bank, `bank_key` | **Whole Number** for `bank_key`. **Text** for `bank_code` and `bank_label`. |
| `dim_device` | One device, `device_key` | **Whole Number** for `device_key`. **Text** for `device_id`, `device_os`, `os_version`, `device_tier`, and `app_version`. Keep version fields as text. |
| `dim_channel` | One payment channel, `channel_key` | **Whole Number** for `channel_key`. **Text** for `channel_code` and `channel_label`. |
| `fact_transactions` | One transaction attempt, `txn_id` | **Whole Number** for all `*_key` fields, `hour_ist`, and `latency_ms`. **Fixed Decimal Number** for `amount_inr`. **Text** for `txn_id`, `txn_timestamp_utc`, `transaction_type`, `status`, `failure_reason`, and `failure_group`. |
| `fact_events_daily` | One identified user and IST event date, `date_key` + `user_key` | **Whole Number** for both keys and all event count columns. |
| `fact_signup_outcomes` | One completed signup, `user_key` | **Whole Number** for both keys and the activation and D7 eligibility and outcome flags. `date_key` is the IST signup date. |
| `experiment_results` | One metric per experiment, `experiment_id` + `metric` | **Text** for `experiment_id`, `experiment_name`, `metric`, `role`, `method`, `decision`, `decision_reason`, `srm_status`, and `metric_unit`. **Whole Number** for sample sizes, numerators, denominators, `planned_minimum_per_arm`, `bootstrap_resamples`, and `bootstrap_seed`. **Decimal Number** for all other numeric columns, including rates, lifts, p-values, interval bounds, skew, SRM test statistics, power, and MDE. |
| `onboarding_funnel` | One stage per segment scope and channel/OS combination | **Text** for `segment_scope`, `acquisition_channel`, `device_os`, and `step_name`. **Whole Number** for `stage_no`, `reached`, `previous_reached`, and `dropoff_count`. **Decimal Number** for rates. |
| `kyc_dropoff` | One stage or terminal branch, `stage_no` | **Text** for `step_name`. **Whole Number** for stage number and all counts. **Decimal Number** for `stall_rate` and `median_hours_from_previous_step`. |
| `kyc_rejection_reasons` | One rejection reason, `rejection_reason` | **Text** for `rejection_reason`. **Whole Number** for `reason_rank` and `rejected_applications`. **Decimal Number** for `share_of_rejections`. |
| `payment_funnel` | One payment stage, `stage_no` | **Text** for `step_name`. **Whole Number** for stage number and all counts. **Decimal Number** for rates. |
| `weekly_cohort_retention` | One cell per cohort week and offset, `cohort_date_key` + `week_offset` | **Whole Number** for `cohort_date_key`, `week_offset`, `cohort_users`, and `retained_users`. **Date** for `cohort_week` and `activity_week`. **Decimal Number** for `retention_rate`. |

The transaction date key and hour use India Standard Time. The separate UTC timestamp is ISO text for audit and is unnecessary for the core visuals. To use it as a Date/Time field, add a custom Power Query column with `DateTimeZone.RemoveZone(DateTimeZone.FromText([txn_timestamp_utc]))`. The strings already carry the UTC offset. Unknown routing bank and payment channel have explicit dimension members with key zero. [Power Query timestamp parsing](https://learn.microsoft.com/en-us/powerquery-m/datetimezone-fromtext) · [Removing the zone from a UTC value](https://learn.microsoft.com/en-us/powerquery-m/datetimezone-removezone)

## Set model relationships

1. Open **Model** view and inspect **Manage relationships**. Remove auto-detected relationships outside the list below. Create each listed link with **One to many (1:*)**, **Single** cross-filter direction from dimension to fact, and **Make this relationship active** selected. For `fact_signup_outcomes[user_key]`, choose one to many explicitly if Desktop suggests one to one.
2. Mark `dim_date` as a date table using its `date` column. The exported calendar contains contiguous dates covering whole years. For observed-date slicers, use `dim_date[date]` and set the slicer's visual filter `is_observed_day` to one. Use **Sort by column** to sort `month_name` by `month_number` and `weekday_name` by `weekday_number`. [Relationship settings](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-relationships-understand) · [Mark as date table](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-date-tables)
3. Set numeric keys, date flags, ordinal fields, and `hour_ist` to **Don't summarize**. Hide join keys from report view after the relationships are created. Keep the measures and labeled fields visible.

| One side | Many side | Cardinality | Active filter direction |
| --- | --- | --- | --- |
| `dim_date[date_key]` | `fact_transactions[date_key]` | 1:* | Date → transactions |
| `dim_date[date_key]` | `fact_events_daily[date_key]` | 1:* | Date → events |
| `dim_date[date_key]` | `fact_signup_outcomes[date_key]` | 1:* | Date → signup outcomes |
| `dim_date[date_key]` | `weekly_cohort_retention[cohort_date_key]` | 1:* | Date → signup cohorts |
| `dim_user[user_key]` | `fact_transactions[user_key]` | 1:* | User → transactions |
| `dim_user[user_key]` | `fact_events_daily[user_key]` | 1:* | User → events |
| `dim_user[user_key]` | `fact_signup_outcomes[user_key]` | 1:* | User → signup outcomes |
| `dim_bank[bank_key]` | `fact_transactions[bank_key]` | 1:* | Bank → transactions |
| `dim_device[device_key]` | `fact_transactions[device_key]` | 1:* | Device → transactions |
| `dim_channel[channel_key]` | `fact_transactions[channel_key]` | 1:* | Payment channel → transactions |

Leave `experiment_results`, `onboarding_funnel`, `kyc_dropoff`, `kyc_rejection_reasons`, and `payment_funnel` disconnected as saved readouts or extract-wide summaries. Use their own columns for slicers. The cohort relationship filters signup weeks. Device, bank, and payment-channel filters apply to transaction measures. For user-grain metrics, use `dim_user[acquisition_channel]` and `dim_user[signup_os]`.

## Add the DAX measures

1. Open **DAX Query View** in Power BI Desktop. Paste all of [measures.dax](measures.dax) and select **Run**. The final `EVALUATE ROW` returns headline measures from the model.
2. Choose **Update model with changes** to save the query-scoped definitions to the model. If you prefer to add them individually, select **New measure** on the corresponding home table and paste each expression using `Measure Name = expression`. Paste supporting definitions before measures that reference them. [Using DAX Query View](https://learn.microsoft.com/en-us/power-bi/transform-model/dax-query-view)
3. Format rates as percentages. Label month-over-month success change as percentage-point change. Format the experiment measures ending in **pp** as decimal numbers because the formulas already multiply by one hundred. Format p-values as decimal or scientific notation and latency as milliseconds.

| Measure | Interpretation |
| --- | --- |
| **Weekly Successful Payers** | Distinct users with a positive `payment_success_count` during the latest complete Monday–Sunday week wholly visible in the current date context. On a weekly axis, use `dim_date[week_start]`. The user-date aggregate keeps the user key so repeat payers across dates are deduplicated. |
| **Weekly Successful Payers Rolling 4W** | Average of the four consecutive weekly distinct counts ending in the anchored week. The comparison can look back beyond the visible slicer boundary and returns blank until four complete extract weeks exist. |
| **Payment Success Rate / Payment Failure Rate** | Successful or failed non-top-up attempts divided by resolved non-top-up attempts. A zero resolved denominator yields blank. |
| **Payment Latency p95 ms** | `PERCENTILEX.INC` interpolates the 95th percentile over transaction-level latency within the selected slice. The eligible population includes resolved successful and failed payments. Pending attempts, top-ups, and blank latency are excluded. This avoids combining already-calculated segment percentiles. [PERCENTILEX.INC](https://learn.microsoft.com/en-us/dax/percentilex-inc-function-dax) |
| **Activation Rate** | Sum of activated flags divided by sum of eligibility flags. A signup is eligible after 168 hours of observation and converts on its first successful non-top-up payment in that window. |
| **D7 Retention** | Sum of retained flags divided by sum of eligible signup flags. D7 is activity on the exact seventh local calendar day after signup. Activity means an app open or a non-top-up payment attempt. |
| **Payment Success Rate MoM Delta** | Success rate in the latest wholly visible complete calendar month minus success rate in the prior complete calendar month, with other filters preserved. A missing comparison yields blank. |

## Build the report pages

Add the footer **Simulated data - not real transactions** to each page. Display numeric rates and counts in tooltips where they help interpret small segments.

### Transaction Failure Analysis

Add an observed-date slicer from `dim_date[date]`, plus slicers for bank, payment channel, and device OS. Keep `status` and `failure_reason` off denominator-sensitive KPI slicers. Use the requested failure dimensions as follows.

| Question | Recommended visual and fields |
| --- | --- |
| How reliable are payments in the selected slice? | Cards for **Resolved Payments**, **Payment Success Rate**, **Payment Failure Rate**, and **Payment Latency p95 ms**. |
| Which banks or channels have higher failure rates? | Separate horizontal bar charts using `dim_bank[bank_label]` or `dim_channel[channel_label]` and **Payment Failure Rate**. Sort by rate and add **Resolved Payments** and **Failed Payments** to the tooltip. |
| Which devices show friction? | Bar chart with drill-down through `dim_device[device_os]`, `os_version`, and `device_tier`. Use **Payment Failure Rate** and display the denominator. |
| When are failures concentrated? | Line chart with categorical `fact_transactions[hour_ist]` and **Payment Failure Rate**, or another line chart with the local date for the trend. A bank-by-hour matrix uses bank rows, hour columns, and **Payment Failure Rate** with a background-color scale. Apply the reliability screen of at least 200 resolved payments at the cell grain before coloring or highlighting comparisons. A visual filter on **Resolved Payments** can be used for the bar segments. In the matrix, add a local measure `Bank-Hour Screened Failure Rate = IF ( [Resolved Payments] >= 200, [Payment Failure Rate] )` and use it as the value so sparse cells are blank. |
| What causes failures, and how is latency changing? | Horizontal bars with `fact_transactions[failure_reason]` and **Failed Payments**, filtering out the blank reason. Add **Failure Reason Share** to tooltips. Use a separate line chart with `dim_date[date]` for **Payment Latency p95 ms**. |
| How is success changing month over month? | Column or line chart of **Payment Success Rate MoM Delta** by `dim_date[month_start]`. Label changes in percentage points. |

### Experiment Results

Add slicers for `experiment_results[experiment_name]` and `role`. Keep date slicers local to the pages that use date relationships.

| Question | Recommended visual and fields |
| --- | --- |
| What was measured and what is the rollout decision? | Table with experiment, metric, role, control/treatment counts and values, absolute and relative lift, CI, raw and Holm p-values, `srm_status`, and `decision`. Set numeric result columns to **Don't summarize**. Keep the effect unit visible when displaying rates and means together. |
| How uncertain are the primary lifts? | Clustered bar chart with experiment on the category axis and **Experiment Lift pp** as the value. In **Analytics > Error bars**, use **By field**, add **Experiment CI Lower pp** and **Experiment CI Upper pp**, and set the bounds to **Absolute**. Add a zero reference line. These measures use the Newcombe bounds where present and fall back to the stored CI. [Power BI Analytics pane and error bars](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-analytics-pane?azure-portal=true) |
| Did the sample split trigger SRM? | Include the supplied `srm_status`, `assignment_srm_p`, and `analysis_srm_p` in the readout table or tooltip. |

### Funnel/Retention

| Question | Recommended visual and fields |
| --- | --- |
| Where does onboarding lose users? | Native funnel or horizontal bar chart with `onboarding_funnel[step_name]` sorted by `stage_no` and Sum of `reached`. Filter this visual to `segment_scope = channel_and_os` and use the onboarding table's acquisition and OS slicers. Summing the leaf segments yields the overall funnel. Add **Onboarding Step Conversion** and drop-off counts to a detail table or tooltips. |
| Where do applications stall? | Stacked bar with **Sum of next_step_applications** and **Sum of stalled_applications** on the non-terminal KYC steps. Show approved and rejected counts in a separate decision bar. Add a table of rejection reasons ordered by `reason_rank`. |
| How many payments reached authorization and success? | Funnel with `payment_funnel[step_name]` sorted by `stage_no` and Sum of `reached`. Initiations include pending payments. |
| Which signup cohorts return? | Matrix with `weekly_cohort_retention[cohort_week]` on rows, `week_offset` on columns, and **Weekly Cohort Retention** with background conditional formatting. Turn off matrix totals across offsets. Week zero uses signup as the baseline, then later cells use observed activity and omit incomplete follow-up weeks. |
| Are activation and retention improving? | Cards for **Activation Rate** and **D7 Retention**, with slicers from `dim_date` and `dim_user`. Add a weekly line chart for **Weekly Successful Payers** and its rolling average. Isolate the snapshot funnel visuals from the date and user slicers as indicated by the model. |

## Validate and capture screenshots

Check the selected slices against these independent CSV calculations, which matched PostgreSQL. For the week starting **2026-09-14**, Weekly Successful Payers was **3,625** and activation was **25.0513%**. For the signup cohort on **2026-09-14**, D7 retention was **22.1477%**. On that payment date, success was **96.7611%**, failure was **3.2389%**, and p95 latency was **1,293 ms**.

After building the report, save screenshots under `E:\FINAA\powerbi\screenshots\`.

- [ ] `01_model.png` shows the active single-direction relationships and the disconnected snapshot exports.
- [ ] `02_transaction_failure.png` shows the selected dates, bank/device/channel comparisons, the bank-hour matrix, the failure mix, the latency unit, and the simulated-data footer.
- [ ] `03_experiment_results.png` shows the primary effects, interval bounds, SRM status, and decisions, with the simulated-data footer visible.
- [ ] `04_funnel_retention.png` shows the funnel segment scope, KYC drop-off, the cohort matrix, and the simulated-data footer.
- [ ] Before saving screenshots, check that axis labels and legends are readable and slicer selections are visible.
