# FINAA insights and recommendations

## Context

FINAA evaluates onboarding, engagement, retention, payment failures, and proposed product changes on a simulated UPI and wallet platform. The extract covers May 1 through October 31, 2026 in IST. The simulator injected the reliability and treatment patterns by design. The findings demonstrate the analysis methodology on simulated data and establish no claims about live banks or customers. [Observation dates and source queries](insights_evidence.txt) · [Simulation assumptions](simulation_assumptions.md)

## North Star & KPIs

**Weekly Successful Payers** counts distinct users who completed at least one non-top-up payment in a complete local calendar week. It measures how broadly the platform delivered a successful payment, with each user contributing once per week.

| KPI | Observed value and measurement scope | Source |
| --- | --- | --- |
| Weekly Successful Payers | **4,175** in the week starting October 19, 2026, compared with **4,002** in the preceding week. | [Latest two weeks from `analytics.v_weekly_successful_payers`](insights_evidence.txt) |
| Activation | **23.72%** made a successful payment within seven days, **11,391 of 48,014** eligible signups. KYC approval in the same window was **52.08%**. | [Pooled mature counts from `analytics.v_activation`](insights_evidence.txt) |
| Engagement | **25,356 WAU** and **43,455 trailing-30-day MAU** in the latest full reporting week. WAU/MAU was **58.35%**. | [Latest `analytics.v_engagement_weekly` row](insights_evidence.txt) |
| Retention | **23.95% D7 retention**, with **11,365 of 47,454** eligible signup users active on the exact seventh local day. | [Pooled cells from `analytics.v_retention_daily`](insights_evidence.txt) |
| Reliability | **95.69%** success among **100,592** resolved non-top-up payments. The **96,258** successful attempts are counted by initiation date. | [Pooled counts from `analytics.v_reliability_daily`](insights_evidence.txt) |

The [KPI definitions](kpi_definitions.md) specify activity, denominators, time windows, and exclusions. The complete-week count and the pooled extract rates answer different questions. Use weekly trends to monitor recent movement and pooled rates to describe the extract.

## Key Findings

| Area | Finding and business implication | Source |
| --- | --- | --- |
| Reliability | The worst supported bank-hour segment was `bank_e` at **21:00 IST**. It recorded **65 failures in 786 resolved attempts (8.27%)**, compared with a **4.42%** median daily platform failure rate. The adjusted outage interaction OR was **3.11**. Peak-hour timeout odds were **1.75×** off-peak odds and low-tier Android timeout odds were **1.83×** those of mid-tier Android. These were injected reliability patterns. | [Excess failures](insights_evidence.txt) from `data/exports/reliability_excess_failures.csv` · [Cause-specific pattern checks](insights_evidence.txt) from `data/exports/reliability_pattern_checks.csv` |
| Reliability | The `bank_b` off-peak outage contrast, QR timeout contrast, and UPI ID timeout contrast moved in the expected direction and fell short of the Holm-adjusted significance threshold. | [Simulator pattern checks and corrected p-values](insights_evidence.txt) from `data/exports/reliability_pattern_checks.csv` |
| Onboarding and KYC | **50,000** of **67,444** installs reached signup completion. Upload was the largest KYC stall, with **13,436 of 43,356** started applications reaching no upload by the cutoff (**30.99%**). After bank linking, **34.47%** of the onboarding paths dropped before PIN setup. These are the clearest friction points to investigate in the scenario. | [Overall onboarding rows](insights_evidence.txt) from `data/exports/onboarding_funnel.csv` · [KYC transitions](insights_evidence.txt) from `data/exports/kyc_dropoff.csv` |
| Retention | The signup cohort starting **May 4, 2026** had **1,926** users. Activity came from **1,638** users in week one (**85.05%**) and **1,371** in week four (**71.18%**). This weekly cohort metric counts return on any eligible day in the week. D7 measures an exact day. | [Long-form weekly cohort export](insights_evidence.txt) from `data/exports/weekly_cohort_retention.csv` · [D7 definition](kpi_definitions.md) |

## Experiment Results and rollout decisions

| Experiment | Primary result | Decision and evidence | Source |
| --- | --- | --- | --- |
| Simplified UPI PIN | First-payment initiation increased from **51.66%** to **54.77%**, a **+3.11 pp** lift. The Newcombe interval was **[+1.73, +4.49] pp**, and **p = 0.00001016**. The interval covered the injected **+3.88 pp** lift. | **SHIP in the simulation.** The guardrail's upper bound was **+0.23 pp**, below the **+2.00 pp** allowed increase in payment failures. | [Experiment primary and guardrail rows](insights_evidence.txt) from `data/exports/experiment_results.csv` · [Injected effects and exact query](insights_evidence.txt) |
| Retry-on-failure prompt | Matching retry initiation moved from **30.24%** to **30.54%**, a **+0.30 pp** lift with interval **[−2.75, +3.35] pp** and **p = 0.8472**. The interval covered the injected **zero** lift. | **INCONCLUSIVE.** The primary interval includes zero and the guardrail's upper bound of **+2.37 pp** exceeds the **+2.00 pp** harm margin. | [Experiment primary and guardrail rows](insights_evidence.txt) from `data/exports/experiment_results.csv` · [Injected effects and exact query](insights_evidence.txt) |

Both assignment checks passed the configured sample-ratio threshold. The [experiment report](experiment_report.md) documents eligibility, test methods, secondary correction, power, and the rollout rules.

## Recommendations

Priorities, effort, and risks are planning judgments. Estimated impacts use the observed extract volume or the analyzed treatment cohort as the scenario scale.

| Priority | Recommendation | Evidence | Expected impact and formula | Effort | Risk | Source |
| --- | --- | --- | --- | --- | --- | --- |
| High | Stage the simplified PIN flow rollout in the simulated scenario and monitor payment failure. | First-payment initiation lift **+3.11 pp**. The payment-failure guardrail cleared the margin. | About **314 additional first-payment initiations** at the observed treatment scale. Treatment users × unrounded absolute lift = **10,080 × 3.1110% ≈ 313.59**. | Medium. Change the PIN flow and monitor the same guardrail during expansion. | Treatment response and payment mix may change at a different rollout scale. | [Experiment results](insights_evidence.txt) from `data/exports/experiment_results.csv` · [Exact projection query](insights_evidence.txt) |
| High | Investigate peak-hour routing and outage handling for `bank_e`. | At **21:00 IST**, its failure rate was **8.27%** across **786** resolved attempts. | About **30 fewer failures** if the segment matched the daily platform median at the same volume. Max of zero and observed failures minus expected failures = **65 − 786 × 4.4248% ≈ 30.22**. | Medium. Review routing and bank-service behavior before changing fallback rules. | A routing change can displace traffic or move failures to a different segment. | [Worst segment and benchmark estimate](insights_evidence.txt) from `data/exports/reliability_excess_failures.csv` |
| Medium | Pilot clearer document-upload guidance and save-and-resume for referral signups on iOS. | **983 of 1,437** started applications uploaded (**68.41%**) versus **69.01%** platform-wide. This was the lowest observed channel/OS group meeting the volume threshold. | About **7 additional approvals** at observed volume if upload conversion reached the platform rate and approvals per upload held. Starts × upload-rate gap × approvals per upload = **1,437 × (69.0101% − 68.4064%) × 85.0458% ≈ 7.38**. | Medium. Test upload guidance and recovery behavior in one segment. | The observed peer gap may reflect sample variation. More uploads may change the downstream approval rate. | [KYC query and projection output](insights_evidence.txt) · [Dashboard implementation](../app/pages/05_Recommendations.py) |

## Limitations

- Model effects were deliberately injected. Recovering them shows the pipeline can surface simulated signals. Observational segment gaps and benchmark scenarios provide no causal estimate of operational impact.
- The observation cutoff can leave recent KYC and payment paths open. Calendar retention and mature-cohort activation use explicit eligibility rules. The two retention grains answer different questions.
- Distinct failure groups, eligible segment thresholds, and model adjustments are documented in the source outputs. The worst segment was selected on observed performance, so its benchmark estimate may be optimistic.
- Experiment estimates apply to the simulated assignment populations and observed horizons. An inconclusive prompt result leaves uncertainty about the size and direction of its effect.
