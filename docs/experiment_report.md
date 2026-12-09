# Simulated experiment report

**All results use simulated data.** The rollout labels exercise the decision rules on synthetic assignments and outcomes. The known effects come from [the simulator assumptions](simulation_assumptions.md). The measured results come from PostgreSQL and are available in `experiments.results` and `data/exports/experiment_results.csv`.

## Decisions at a glance

| Experiment | Primary outcome | Control | Treatment | Absolute lift | Relative lift | 95% Wald CI for lift | Two-sided p | Decision |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | --- |
| Simplified UPI PIN flow | First non-top-up payment initiated within seven days | 5,148/9,965 (51.6608%) | 5,521/10,080 (54.7718%) | +3.1110 pp | +6.0220% | [+1.7302, +4.4919] pp | 0.00001016 | **SHIP** |
| Retry-on-failure prompt | Matching retry initiated 2–16 minutes after the triggering failure | 519/1,716 (30.2448%) | 544/1,781 (30.5446%) | +0.2999 pp | +0.9915% | [−2.7495, +3.3493] pp | 0.8472 | **INCONCLUSIVE** |

The PIN experiment's primary lift was positive and significant. Its guardrail interval ruled out the specified harm margin. The retry experiment's primary interval included zero, and its guardrail interval still allowed harm above the margin. The data leave uncertainty about the retry prompt's effect.

## Assignment and outcomes

| Experiment | All assigned, control / treatment | Assignment SRM χ², p | Mature, control / treatment | Mature SRM χ², p |
| --- | --- | --- | --- | --- |
| Simplified UPI PIN flow | 10,402 / 10,466 | 0.196281, 0.657739 | 9,965 / 10,080 | 0.659766, 0.416643 |
| Retry-on-failure prompt | 1,716 / 1,781 | 1.20818, 0.271693 | 1,716 / 1,781 | 1.20818, 0.271693 |

- The randomization and analysis unit is the user. Both experiments use an intended 50/50 split. The SRM checks use Pearson's chi-square test separately for all assignments and for assignments with a complete follow-up window. Neither experiment triggered the SRM threshold.
- The PIN flow starts at bank-link assignment. Mature users have 168 hours of follow-up before the event watermark. The outcome window includes assignment time and excludes its endpoint. The numerator for each binary metric counts assigned users with the event, and the denominator includes every mature assigned user in the arm.
- The retry prompt starts at the terminal failure that triggered assignment. A matching attempt must have the same user, amount, transaction type, channel, and bank, and its initiation must fall from two through 16 minutes after assignment. The successful-retry secondary also requires success to complete by the end of that window. Other post-assignment non-top-up attempts starting after the failure and through the end of the window contribute to the mean attempts and failure guardrail.
- Attempts per user include all non-top-up attempt statuses, including zero attempts for users who did not pay. The guardrail uses failed attempts divided by resolved attempts, with pending attempts excluded. Resolved status is the status observed in the extract for attempts initiated within the applicable window.

## Supporting metrics and guardrails

The continuous comparison uses attempts per assigned user. Other rows use rates. The intervals below are individually estimated. Holm correction applies to the two secondary p-values within each experiment.

| Experiment / role | Metric | Control | Treatment | Absolute lift | 95% CI for lift | Raw p | Holm p |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| PIN / secondary | PIN completion within seven days | 6,407/9,965 (64.2950%) | 6,820/10,080 (67.6587%) | +3.3637 pp | [+2.0526, +4.6748] pp | 0.00000050 | 0.00000100 |
| PIN / secondary | Attempts per user | 0.86984 | 0.91925 | +0.04940 | [+0.02108, +0.07765] | 0.000593 | 0.000593 |
| PIN / guardrail | Payment failure rate | 387/8,636 (4.4812%) | 379/9,221 (4.1102%) | −0.3711 pp | [−0.9716, +0.2295] pp | 0.2259 | |
| Retry / secondary | Matching retry succeeded | 460/1,716 (26.8065%) | 488/1,781 (27.4003%) | +0.5938 pp | [−2.3529, +3.5405] pp | 0.6929 | 1.0000 |
| Retry / secondary | Attempts per user | 0.30245 | 0.30545 | +0.00300 | [−0.02678, +0.03366] | 0.8472 | 1.0000 |
| Retry / guardrail | Payment failure rate | 26/517 (5.0290%) | 26/542 (4.7970%) | −0.2320 pp | [−2.8376, +2.3737] pp | 0.8615 | |

## Known injected effects and power

| Outcome | Injected absolute lift | Observed lift | 95% Newcombe CI |
| --- | ---: | ---: | --- |
| PIN flow first-payment initiation | +3.8800 pp | +3.1110 pp | [+1.7296, +4.4908] pp |
| PIN completion | +4.0000 pp | +3.3637 pp | [+2.0521, +4.6738] pp |
| Matching retry initiation | 0.0000 pp | +0.2999 pp | [−2.7494, +3.3451] pp |

All three injected lifts fall within the observed difference intervals. The simulator injects zero direct treatment effect into the payment failure model. Changing who makes a payment can still shift the observed failure rate. Both observed guardrail intervals include zero.

| Primary outcome | Planning baseline | Planned positive lift | Minimum per arm at equal allocation | Achieved positive MDE |
| --- | ---: | ---: | ---: | ---: |
| First-payment initiation | 51.20% | +3.88 pp | 2,596 | 1.9760 pp |
| Matching retry initiation | 31.00% | +4.00 pp | 2,168 | 4.4350 pp |

Power planning uses the simulator baseline, two-sided alpha 0.05, target power 80%, and Cohen's h in the normal approximation. The retry target is an illustrative planning threshold. Achieved MDE uses the observed control rate and actual mature arm sizes. It describes sensitivity to a positive lift under the same model.

## Statistical methods and rollout rules

- Absolute lift is treatment minus control. Relative lift divides that difference by the control estimate and is undefined if the control estimate is zero.
- Binary user outcomes use the pooled two-proportion z-test. The 95% Wald difference interval uses the unpooled standard error. The 95% Newcombe difference interval combines independent Wilson score limits for the two groups. The export contains both intervals. [statsmodels difference confidence intervals](https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.confint_proportions_2indep.html)
- Mean comparisons use the two-sided Welch t-test and independent user resampling within arms for a percentile bootstrap interval with 10,000 resamples and seed 42. Attempt counts were right-skewed. Sample skewness was 0.9723 and 0.8761 for PIN control and treatment, and 0.8610 and 0.8455 for retry control and treatment. These results estimate mean usage, which can be sensitive to high-activity users. [SciPy bootstrap documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html)
- The failure guardrail compares pooled failures per resolved attempt. Delta-method standard errors use one influence contribution per assigned user, so repeated attempts by a user are clustered. A higher failure rate is harm. The absolute harm margin was set at +2.00 pp for this simulation exercise.
- Secondary p-values use Holm correction per experiment. The primary and guardrail have separate decision roles. The reported confidence intervals are individual 95% intervals.

The decision function evaluates the rules in this order.

| Decision | Rule |
| --- | --- |
| **INCONCLUSIVE** | Either assignment SRM check has p < 0.05. |
| **DO NOT SHIP** | The guardrail CI lies entirely above the harm margin, or the primary declines with two-sided p < 0.05. |
| **SHIP** | The primary improves with two-sided p < 0.05 and the guardrail CI upper bound is below the harm margin. |
| **INCONCLUSIVE** | All other outcomes, including missing evidence to establish guardrail safety. |

## Validation

The seeded A/A check ran 2,000 synthetic experiments. The false-positive rate at alpha 0.05 was **4.90%**, and the empirical p-value CDF's Kolmogorov–Smirnov distance from uniform was **0.03751**. A separate seeded simulation of the PIN primary outcome estimated **+3.5675 pp** against a true **+3.8800 pp**. Both the Wald interval **[+2.8766, +4.2584] pp** and the Newcombe interval **[+2.8764, +4.2581] pp** covered the injected lift. The CSV exactly matched a fresh COPY export of the eight PostgreSQL result rows.
