# Fin-tech-Product-Analytics-Experimentation-Engine
Fintech Product Analytics &amp; Experimentation Engine — end-to-end UPI/wallet analytics using PostgreSQL, Python, SQL funnel &amp; cohort analysis, A/B testing, and Streamlit/Power BI dashboards.

## Project overview

FINAA is a portfolio project for a simulated UPI and wallet platform. It generates reproducible product events and payment attempts, loads them into PostgreSQL, and turns them into KPIs, experiment decisions, reliability diagnostics, and recommendations. All results use **simulated data**.

Start with the [business readout](docs/insights_and_recommendations.md) or the [résumé claim audit](docs/RESUME_CLAIM_AUDIT.md).

## Architecture

```mermaid
flowchart LR
    A["Seeded Python simulator"] --> B["Raw CSVs"]
    B --> C["PostgreSQL raw tables"]
    C --> D["Analytics views and SQL analyses"]
    C --> E["Experiment analysis"]
    E --> F["PostgreSQL experiment results"]
    D --> G["Reliability analysis and CSV exports"]
    D --> H["Streamlit dashboard"]
    F --> H
    C --> I["Power BI star-schema export"]
    D --> I
    F --> I
    I --> J["Power BI Desktop build guide and DAX"]
```

## Stack and project layout

PostgreSQL stores the raw and analytical datasets. Python orchestrates the load and exports through SQLAlchemy and psycopg2. pandas, NumPy, SciPy and statsmodels power the experiments and reliability checks. Streamlit and Plotly provide the interactive dashboard. Power BI uses the star-schema CSVs and DAX package. pytest covers simulation, SQL, experimentation, and reliability.

| Path | Purpose |
| --- | --- |
| `run_pipeline.py` | Run the full build or one named stage |
| `src/simulate/` and `src/load_data.py` | Generate the data and load it with PostgreSQL COPY |
| `sql/` | Raw schema, KPI views, funnel/cohort queries, and reliability views |
| `src/experiments/` | Experiment methods, PostgreSQL extraction, and saved readouts |
| `src/analysis/` | Funnel/cohort exporter and reliability analysis |
| `src/export_powerbi.py` | Power BI CSV export |
| `data/raw/` and `data/exports/` | Generated inputs and analysis outputs |
| `app/` | Streamlit home page and report pages |
| `powerbi/` | DAX, Desktop build guide, and screenshot destination |
| `tests/` and `docs/` | Validation, model definitions, business readout, and audit |

## Windows setup

Use PowerShell. The audit ran with the pinned dependencies in `requirements.txt`. Use a dedicated PostgreSQL database because the load stage replaces the raw table contents.

```powershell
$repoUrl = Read-Host 'Git repository URL'
git clone $repoUrl FINAA
Set-Location FINAA
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The repository URL is supplied at clone time. If you already have the project folder, start from its root.

If you have PostgreSQL, create a database named `finaa` owned by your local login. Copy `.env.example` to `.env` and set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`. The project connection reads credentials from this Git-ignored file.

On a new checkout with Docker Desktop running, the following creates a local PostgreSQL instance with a persistent volume. Run it once, with the target port available and before creating `.env`.

```powershell
if (Test-Path -LiteralPath '.env') { throw 'This checkout already has .env settings.' }
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
try {
    docker run --detach --name finaa-postgres --publish 127.0.0.1:5432:5432 --mount source=finaa-postgres-data,target=/var/lib/postgresql/data --env POSTGRES_DB=finaa --env POSTGRES_USER=finaa_loader --env POSTGRES_PASSWORD postgres:16-alpine
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL container setup failed.' }
    @(
        'DB_HOST=127.0.0.1'
        'DB_PORT=5432'
        'DB_NAME=finaa'
        'DB_USER=finaa_loader'
        "DB_PASSWORD=$env:POSTGRES_PASSWORD"
    ) | Set-Content -LiteralPath '.env' -Encoding utf8
} finally {
    Remove-Item Env:POSTGRES_PASSWORD -ErrorAction SilentlyContinue
}
```

For a container already provisioned with matching `.env` settings, use `docker start finaa-postgres` if it is stopped. Check the connection after PostgreSQL finishes starting. [PostgreSQL Docker image configuration](https://hub.docker.com/_/postgres)

```powershell
.\.venv\Scripts\python.exe -m src.check_db_connection
.\.venv\Scripts\python.exe run_pipeline.py
```

## Reproduce the stages

The full runner executes these targets in order and exits nonzero if a target fails. Run a single target when its inputs are already available.

| Target | PowerShell command | Output |
| --- | --- | --- |
| simulate | `.\.venv\Scripts\python.exe run_pipeline.py --stage simulate` | Seeded raw CSVs in `data/raw/` |
| load | `.\.venv\Scripts\python.exe run_pipeline.py --stage load` | Reconciled PostgreSQL raw tables and statistics |
| views | `.\.venv\Scripts\python.exe run_pipeline.py --stage views` | KPI and reliability views |
| sql | `.\.venv\Scripts\python.exe run_pipeline.py --stage sql` | Onboarding, KYC, payment, activity, and cohort CSVs |
| experiments | `.\.venv\Scripts\python.exe run_pipeline.py --stage experiments` | PostgreSQL experiment results and CSV |
| reliability | `.\.venv\Scripts\python.exe run_pipeline.py --stage reliability` | Failure segments, confidence intervals, adjusted odds ratios, and benchmark estimates |
| exports | `.\.venv\Scripts\python.exe run_pipeline.py --stage exports` | Power BI star-schema CSVs in `data/exports/powerbi/` |

Run the full test suite after loading the data and views. This invocation also checks the full generated raw CSVs.

```powershell
$env:FINAA_VALIDATE_RAW = '1'
try {
    .\.venv\Scripts\python.exe -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'pytest failed.' }
} finally {
    Remove-Item Env:FINAA_VALIDATE_RAW
}
```

## Dashboard and Power BI

```powershell
.\.venv\Scripts\python.exe -m streamlit run app/Home.py --server.headless=true --server.address=127.0.0.1 --server.port=8501 --browser.gatherUsageStats=false
```

Open [the local Streamlit dashboard](http://127.0.0.1:8501). It covers executive KPIs, onboarding and KYC, cohort retention, payment reliability, experiments, and recommendations.

Use the [Power BI build guide](powerbi/BUILD_GUIDE.md) to import the exported tables, add relationships, apply DAX, and assemble the report in Power BI Desktop.

### Screenshot placeholders

| Page | Capture destination |
| --- | --- |
| Streamlit executive overview | `docs/screenshots/streamlit_overview.png` |
| Streamlit payment reliability | `docs/screenshots/streamlit_reliability.png` |
| Power BI model and report pages | `powerbi/screenshots/`, with filenames in the build guide |

## KPI summary

| Pillar | Definition |
| --- | --- |
| North Star | Weekly Successful Payers counts distinct users completing at least one payment in a complete local calendar week. |
| Activation | First successful payment and KYC approval are measured against mature signup cohorts using the documented follow-up window. Median time to first success uses converters. |
| Engagement | WAU and trailing MAU use identified app opens or non-top-up payment attempts. Stickiness divides WAU by MAU. |
| Retention | Daily retention checks activity on the exact cohort-day offset. The exported weekly matrix uses signup as the baseline for week zero. |
| Reliability | Success and failure rates use resolved non-top-up attempts. Failure reasons separate technical, user or account, and risk-policy causes. Latency percentiles use attempt-level latency. |

Definitions, grain, and exclusions are in [KPI definitions](docs/kpi_definitions.md). The [event taxonomy](docs/event_taxonomy.md) and [data model](docs/data_model.md) define the underlying records.

## Limitations

- The simulator injects failure and treatment patterns by design. The resulting estimates illustrate analytical methods under those assumptions. They provide no evidence about live banks, payment customers, or production interventions.
- Snapshot boundaries limit follow-up. Funnel stalls may include applications still in progress. Excess failures and KYC uplift are benchmark scenarios at fixed volume and downstream rates.
- The Streamlit dashboard was exercised headlessly. The Power BI package requires manual assembly and DAX-engine validation in Power BI Desktop. The screenshot paths above are placeholders.
- The pipeline audit records the tested environment, clean-state run, and remaining gaps. [Résumé claim audit](docs/RESUME_CLAIM_AUDIT.md)
