# Solution Architecture

## Logical layers

| Layer | Components | Responsibility |
|---|---|---|
| Presentation | Web dashboard (HTML, CSS, JavaScript); Prefect Cloud UI | Show pipeline status, run history, stage status, cleaning results, EDA charts, model results; risk estimator form |
| API | Prefect Cloud built-in REST API; FastAPI + Pydantic service (Swagger at `/docs`) | Expose application details (flow, deployment, schedule, runs, task runs, logs, artifacts), results and predictions as JSON |
| Orchestration | Prefect 3 flow + 2 sub-flows + 27 tasks; deployment on cron `*/2 * * * *`, served from this machine | Run the pipeline every 2 minutes, one run at a time; retries, state tracking |
| Data / ML pipeline | `ingest`, `preprocess`, `eda`, `charts`, `model` modules (pandas, SciPy, scikit-learn, Matplotlib) | Turn the raw CSV into validated, clean, analysed data and a trained model |
| Artifacts | CSV / pickle (data), CSV / JSON (tables), PNG (charts), joblib (model); Prefect table and markdown artifacts | Store every output of every run, locally and in Prefect Cloud |
| Observability | Prefect Cloud run states, run logs, automations; local rotating `logs/pipeline.log` | Log all activity, show it on the cloud dashboard, alert on failure |

## End-to-end data flow

1. Prefect Cloud's scheduler creates a run of deployment `hotel-pipeline-every-2-min` every 2 minutes.
2. The serve process on this machine polls Prefect Cloud, picks up the run and executes flow `hotel-cancellation-pipeline` in a fresh process.
3. **1.2 Ingest data** downloads the CSV (3 attempts, cached fallback), validates it (5 checks) and records source metadata.
4. Sub-flow **hotel-preprocessing-1-3** runs 11 step tasks: data types → summary statistics → missing values → booking blocks → duplicates → invalid rows → imputation → leakage removal → derived features → quality gate → normalisation. It writes the clean data and publishes 10 tables.
5. Sub-flow **hotel-eda-1-4** runs 8 analysis tasks (correlations, associations, binning, encoding, feature importance), draws the charts and publishes 9 tables.
6. **Train and evaluate model** fits Logistic Regression and Random Forest on 80% of bookings, scores both on the held-out 20%, saves the better model and publishes 2 tables.
7. **Publish run report** writes a markdown summary of the run (durations, row ledger, checks, drivers, model) to Prefect Cloud.
8. Every state change and log line is sent to Prefect Cloud, which is the cloud dashboard. A Prefect automation sends an email if a run fails or crashes.
9. Postman, the Python scripts and the FastAPI service read application details through Prefect Cloud's REST API. The dashboard shows them together with the latest results and serves predictions.

## Pipeline flow diagram

[[diagram: architecture | Figure: architecture and data flow of the application]]

[[diagram: pipeline | Figure: the Prefect flow: one task per step, with 1.3 and 1.4 as sub-flows]]

# Technology Stack

| Technology | Role in the project |
|---|---|
| Python 3.14 | Language and runtime |
| uv | Dependency management and lock file (`uv.lock`) |
| pandas, NumPy | Data loading, cleaning and transformation |
| SciPy | Statistical tests: point-biserial correlation, chi-square |
| scikit-learn | Min-Max scaling, encoding, Random Forest, Logistic Regression, mutual information, permutation importance, metrics |
| Matplotlib | Univariate, bivariate, correlation, importance and model charts (PNG) |
| joblib | Saving the trained model pipeline |
| Prefect 3 | Workflow orchestration: flows, sub-flows, tasks, deployment, cron schedule, artifacts, logging |
| Prefect Cloud (free Hobby plan) | Cloud dashboard, run history, logs, artifacts, automations, built-in REST API |
| httpx | HTTP client for Prefect Cloud's REST API |
| FastAPI, Uvicorn, Pydantic | Application REST API, request validation, Swagger/OpenAPI documentation |
| HTML, CSS, JavaScript | Web dashboard |
| Postman | API client for testing the REST API (collection + environment) |
| pytest, Ruff | 68 automated tests; linting and formatting |
| python-docx | Generating this report from the repository |
| Git, GitHub | Version control and code access |

# Project Structure

```
api_assignment_1/
├── src/hotel_dataops/
│   ├── config.py                 settings: paths, dataset URL, thresholds (.env overrides)
│   ├── pipeline/
│   │   ├── ingest.py             1.2 download, cache fallback, validation, metadata
│   │   ├── preprocess.py         1.3 data types, statistics, missing values, imputation,
│   │   │                             duplicates, invalid rows, leakage, features, normalisation
│   │   ├── eda.py                1.4 correlations, Cramér's V, correlation ratio, binning,
│   │   │                             encoding, feature importance
│   │   ├── charts.py             14 charts
│   │   ├── model.py              Logistic Regression vs Random Forest, metrics, persistence
│   │   └── steps.py              runner hook: plain call or Prefect task
│   ├── flows/
│   │   ├── pipeline_flow.py      1.5 Prefect flow, sub-flows, tasks, artifacts, logging
│   │   └── serve.py              deployment and 2-minute schedule
│   └── api/
│       ├── prefect_client.py     3.1 Prefect Cloud REST API client
│       ├── show_app_details.py   3.2 display 8 application details
│       ├── api_checks.py         3.3 status-code tests
│       ├── app.py                FastAPI service (11 endpoints)
│       └── static/               dashboard: index.html, style.css, app.js
├── postman/                      Postman collection, environment and generator
├── tests/                        68 pytest tests
├── report/                       report sections and generator
├── data/raw, data/processed      dataset copies (git-ignored, recreated by the pipeline)
├── outputs/                      tables, charts, model, API evidence (git-ignored)
├── logs/pipeline.log             local log file (git-ignored)
├── .env.example                  Prefect Cloud settings template (real .env is git-ignored)
├── pyproject.toml, uv.lock       dependencies
└── README.md                     how to set up and run
```

Each data-science step is a plain Python function in `pipeline/`. The Prefect layer in `flows/` runs the same functions as tasks, so the code tested on its own is the code that runs on the schedule.

[[screenshot: vs_01_project | VS Code: project structure and pipeline code]]

[[screenshot: vs_02_tests | VS Code terminal: the automated test suite passing]]
