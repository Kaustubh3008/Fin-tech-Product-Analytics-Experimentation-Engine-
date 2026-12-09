# Progress

## 2026-11-29 — Initial environment check

- Inspected the project root, including hidden entries. The folder was empty before this log was created.
- Ran `python --version`. Output was `Python 3.12.6`.
- Ran `psql --version`. PowerShell did not recognize `psql`. The standard Program Files locations, Windows services, and uninstall registry entries yielded no PostgreSQL installation evidence.
- PostgreSQL installation and version remain unverified. No database connection was attempted. No project code was written.

## 2026-11-29 — Project setup

- Created the project folders, README, `.env.example`, and a Python 3.12.6 virtual environment. Verified all required directories exist. The README identifies the platform data as simulated.
- Added `src/config.py`, `src/db.py`, and `src/check_db_connection.py`. Verified the default database address, mapping of settings to the database URL, and creation of a SQLAlchemy engine. The local `.env` still needs the PostgreSQL connection settings.
- Added `sql/01_create_schemas.sql` for `raw`, `analytics`, and `experiments`. `psql` was unavailable on PATH and in the standard installation folders. No PostgreSQL Windows service was found. The database and schemas remain unprovisioned.
- Ran `.\.venv\Scripts\python.exe -m src.check_db_connection`. It exited with code 1 and reported `Connection refused` for `::1` and `127.0.0.1` on port `5432`. No PostgreSQL version was returned.
- Initialized Git and used `git check-ignore` to verify ignore rules for `.venv`, `.env`, generated CSVs under `data/raw`, and `__pycache__`.
- Installed all 11 requested packages into `.venv` and pinned their installed versions in `requirements.txt`. Verified each package imports and matches its pin. `pip check` returned `No broken requirements found.` The connection test was rerun after installation and returned the same refusal.

## 2026-11-29 — Event taxonomy and raw data model

- Drafted `docs/event_taxonomy.md` and `docs/data_model.md` for approval. Specified event triggers, required properties, attempt joins, table keys and types, indexes, and a shared transaction-failure vocabulary.
- Ran a document check with the project virtual environment. It verified the 22 requested events and their required fields, six table definitions, seven failure reasons, and both cross-links. Confirmed `data/raw` and `data/exports` are empty.
- The table specifications and indexes are design documentation. PostgreSQL provisioning and database-side validation remain pending. Paused before data generation for design approval.

## 2026-11-29 — Synthetic data simulation

- Implemented the seed-driven simulator with explicit scenario parameters, bounded CSV batches, and the two experiments. Documented the synthetic data, censoring rules, reliability patterns, experiment denominators, and injected effects in `docs/simulation_assumptions.md`.
- Ran `python -m src.simulate` with seed 42. It completed in 82.04 seconds and wrote 50,000 users, 50,000 devices, 1,849,878 events, 108,543 transactions, 43,356 KYC applications, and 24,365 experiment assignments.
- Read back the transaction CSV. Observed 103,433 successful, 4,661 failed, and 449 pending attempts. Success was 95.6880% among resolved transactions and 95.2922% among all attempts. The full-data validation also verified the higher peak bank outage and low-tier Android timeout rates.
- Ran `tests/test_simulation.py` on a generated sample and on the full CSVs. Both runs passed all three tests, covering counts, keys, timestamp ordering, reconciliations, failure-rate bounds, and byte-for-byte reproducibility on a smaller dataset across batch sizes. The full run took 44.37 seconds.
- The CSVs are local synthetic outputs under the ignored `data/raw/` directory. PostgreSQL ingestion has not been run.

## 2026-11-29 — PostgreSQL raw schema and CSV load

- Added `sql/01_schema.sql` and `src/load_data.py`. The loader validates CSV headers and record widths, serializes runs with a transaction-level lock, refreshes the six raw tables using `TRUNCATE` and psycopg2 `COPY`, reconciles, and runs `ANALYZE` before committing.
- Provisioned a localhost-only PostgreSQL 16.15 Docker container using the locally available official image. The `finaa` database persists in the `finaa-postgres-data` volume. Connection settings and a generated password are in the Git-ignored `.env` file. The Python connection check printed the server version.
- The first full load committed in 105.32 seconds. PostgreSQL matched all six CSV row counts, with zero orphans across seven foreign keys and zero orphaned or wrong-owner transaction and KYC event references. PostgreSQL catalogs confirmed `ANALYZE` on all six tables and all four requested indexes.
- Reran the full load in 101.69 seconds and got identical counts, date bounds, and orphan totals. A separate load of a fixture with an invalid event transaction reference failed reconciliation, and rollback preserved all six committed table counts.

## 2026-11-29 — KPI definitions and analytics views

- Added `sql/02_metrics_definitions.sql` and `docs/kpi_definitions.md`. Defined Weekly Successful Payers and supporting activation, engagement, retention, and reliability KPIs. Documented India Standard Time, maturity and boundary rules, payment-use frequency, and the separate risk-policy failure category.
- Applied the SQL on PostgreSQL 16.15 and queried all eight views. The full-domain checks returned zero violations across the six reporting views for window coverage, denominators, and reliability reconciliation.
- Independently recalculated sampled KPIs from the raw CSVs in pandas. SQL and pandas agreed on 3,625 Weekly Successful Payers, the 25.0513% activation rate, 61.1594% stickiness, 22.1477% D7 retention, and 96.7611% daily payment success for the sample anchored on 2026-09-14. The remaining sampled KPIs and observation bounds also matched.
- The calendar completeness rule assumes a continuous extract and omits both boundary days from views that require complete windows. Activation retains recent cohorts with user-level maturity counts. Daily reliability includes observed attempts on boundary dates.

## 2026-11-29 — Funnel, cohort, and lifecycle SQL

- Added nine commented PostgreSQL queries in `sql/03_funnel_cohort.sql` and ran them through `python -m src.analysis.export_funnel_cohort`. The Python runner prints the head of each query result and writes the CSVs in `data/exports/`. It also pivots a wide cohort matrix from the long SQL result.
- Verified 10 CSV exports and confirmed that all 325 populated retention cells match across the two layouts. Signup establishes the 100% week-0 baseline. Later weeks use the KPI activity definition, with incomplete weeks excluded.
- Ran `python -m pytest -q tests/test_sql.py tests/test_simulation.py`. All seven tests passed, including the live SQL funnel monotonicity, cohort bounds, and week-0 checks.
- The simulated 10-minute recovery result was 519 of 3,497 eligible users (14.8413%). The retry query uses the immediate next matching payment and measures from failure completion to successful retry completion. KYC stalls describe the extract cutoff and can include applications still in progress.

## 2026-11-30 — A/B analysis and experiment report

- Verified the installed SciPy and statsmodels signatures and implemented A/B analysis in `src/experiments/`. Added SRM, two-proportion inference with Wald and Wilson/Newcombe intervals, Welch and seeded bootstrap comparisons, user-clustered guardrail inference, Holm correction for secondaries, power and MDE, and explicit rollout rules.
- Ran `python -m src.experiments.run` for both PostgreSQL experiments. It stored eight results in `experiments.results` and exported them to `data/exports/experiment_results.csv`. A fresh PostgreSQL COPY exactly matched the CSV. The second analysis run reproduced the bytes.
- Documented the method and observed results in `docs/experiment_report.md`. The simulated PIN rollout was SHIP and the retry rollout was INCONCLUSIVE. All three injected binary lifts fell inside both observed interval estimates. The guardrail margin is a design choice for this simulated exercise.
- The full test suite reported 14 passed. The seeded A/A validation produced 4.90% false positives over 2,000 simulations and a KS distance of 0.03751. The injected-effect simulation covered the known lift with both intervals.

## 2026-11-30 — Transaction failure reliability

- Added `sql/04_reliability.sql`, `src/analysis/reliability.py`, and `tests/test_reliability.py`. Ran `python -m src.analysis.reliability` on 100,592 resolved non-top-up payments with 4,334 failures. The six reliability CSVs cover the requested bank, device, channel, weekday, hour, and bank-hour groups in IST.
- Reconciled 195 segment rows to the source and verified 1,365 reason rows, with all seven reason categories represented for each segment. Wilson 95% intervals are displayed for observed segment rates. A descriptive flag requires at least 200 resolved attempts and a lower interval bound above the platform's median supported daily failure rate. All 22 segments below the minimum were excluded from flagging.
- Ran adjusted logistic models with user-clustered covariance and Holm correction. Inferential flags require 200 resolved attempts and at least five events and five non-events on each applicable side. Recovered the `bank_e` peak outage interaction and all injected peak, low-tier Android, and legacy Android timeout contrasts. Intent versus contact also cleared adjustment. The off-peak `bank_b`, QR, and UPI ID contrasts were directionally consistent without clearing adjustment.
- Observed 65 failures in 786 resolved attempts for `bank_e` at 21:00 IST, the worst supported segment. At the median of 161 supported complete platform days (4.4248%), the estimate was 30.22 fewer failures at the same volume. This is a benchmark comparison, with segment selection and overlap limiting causal interpretation.
- Verified the six exports and ran the full test suite. All 18 tests passed, including four reliability tests.

## 2026-11-30 — Streamlit dashboard

- Added the executive home page and five pages in `app/pages/` for funnels and KYC, retention, reliability, experiments, and recommendations. Shared PostgreSQL reads use bound parameters and a 300-second Streamlit data cache. All pages use the same session date range in IST and display the simulated-data footer.
- Used complete reporting weeks for the North Star and an equal-length preceding period for executive deltas. Funnel and KYC dates select entry cohorts. The Experiments date filter selects overlapping analyzed assignment windows and displays full saved readouts. The Recommendations page computes benchmark projections from scoped PostgreSQL evidence and labels the full-cohort experiment projection.
- Launched a loopback-only headless Streamlit server and verified HTTP 200 from its health endpoint. AppTest passed for all six pages at the default and a one-day range, with all four executive deltas rendered at the default. Also verified incomplete range handling, navigation date persistence, both experiment chart scales, a full-range funnel, all 15 channel/OS combinations on a boundary date, and low-volume heatmap suppression.
- Reworked signup stitching after the first funnel query ran slowly. The final full-period AppTest matched the SQL export from 67,444 installs to 11,895 installations reaching payment success. Three recommendations rendered on the default date range. The tests exercised rendering and filter behavior through Streamlit's headless test harness.

## 2026-11-30 — Power BI-ready package

- Added `src/export_powerbi.py` and ran `python -m src.export_powerbi`. It used one PostgreSQL snapshot and wrote 14 CSVs totaling 43,330,171 bytes. A full rerun reproduced all CSVs byte for byte.
- Verified every export grain and all 10 documented dimension-to-fact relationships. The checks found zero orphan keys. The aggregated event fact reconciled to 1,671,173 identified raw events, and the attempt fact reconciled to 108,543 raw transactions.
- Recalculated KPI inputs directly from the exports and matched the PostgreSQL results for Weekly Successful Payers, activation, D7 retention, daily success and failure rates, p95 latency, the latest rolling four-week payer average, and the latest complete-month success delta.
- Added `powerbi/measures.dax`, `powerbi/BUILD_GUIDE.md`, and the `powerbi/screenshots/` directory. Cross-checked DAX references against the CSV headers and consulted Microsoft documentation for syntax and build steps. Power BI Desktop or a DAX engine was unavailable locally, so DAX engine validation and screenshots remain part of the Desktop build.

## 2026-11-30 — Final documentation and clean-state audit

- Added `run_pipeline.py` with ordered stages and explicit error reporting. The views-only negative check on a fresh database exited nonzero. The full run then completed against a new PostgreSQL database and an isolated directory with no generated data.
- The clean run generated 50,000 users, 1,849,878 events, and 108,543 transactions. Load reconciliation found zero foreign-key orphans, and the final stage wrote 14 Power BI CSVs.
- Ran the full pytest suite with `FINAA_VALIDATE_RAW=1`. All 18 tests passed in 105.75 seconds. AppTest rendered all six Streamlit pages against the fresh load. Pipeline and test output is in `docs/pipeline_audit.log`.
- Added `docs/insights_and_recommendations.md`, `docs/insights_evidence.txt`, and `docs/RESUME_CLAIM_AUDIT.md`. Expanded `README.md` with architecture, Windows setup, target commands, dashboard instructions, screenshots placeholders, and KPI definitions. Checked the relative evidence links in all three documents.
- The Power BI dashboard claim is partial. The package is reproducible from PostgreSQL, and the report still requires manual assembly and DAX-engine verification in Desktop.

## 2026-11-30 — GitHub publication

- Published the approved project files to `origin/main` at `cb0f583` and checked that GitHub returned the same commit. The original remote commit and README introduction were preserved.
- Reviewed the staged content and fetched history before publication. The matches were configuration references and an empty placeholder. The pushed tree contained the example configuration and the two data-directory placeholders. Credentials, virtual environments, and all generated CSVs stayed local.
