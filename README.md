# Hotel Booking Cancellation: Cloud DataOps Pipeline with API Access

AIMLCZG549 API-driven Cloud Native Solutions, Assignment I.

The application predicts and explains hotel booking cancellations, using the public Hotel Booking Demand dataset (119,390 bookings). A Prefect workflow ingests the data, pre-processes it (1.3), runs exploratory analysis (1.4) and retrains a cancellation model **every 2 minutes**. Logs, run states and results go to **Prefect Cloud**, and application details are read back through Prefect Cloud's **built-in REST API** (3.1–3.3). A FastAPI service and dashboard present it all in the browser.

```
Hotel Booking Demand CSV (public; Kaggle dataset jessemostipak/hotel-booking-demand)
        │
        ▼
Prefect flow "hotel-cancellation-pipeline"  (cron */2 * * * *, run from this machine)
  1.2 ingest ─► 1.3 pre-processing workflow ─► 1.4 EDA workflow ─► model ─► run report
        │ states, logs, 24 artifacts per run
        ▼
Prefect Cloud: dashboard, logs, artifacts, REST API ◄── show_app_details · api_checks · Postman
        │
        ▼
FastAPI service + web dashboard (http://127.0.0.1:8000, Swagger at /docs)
```

## Results at a glance

| | |
|---|---|
| Data | 119,390 bookings × 32 columns → **87,228** clean bookings after de-duplication, invalid-row removal, imputation and leakage removal |
| Cancellation rate | 37.0% of all records, 27.5% of unique bookings |
| Main drivers | Booking agent, guest country, lead time, parking request, special requests, price |
| Model | Random Forest: **ROC-AUC 0.905**, F1 0.719 (baseline Logistic Regression: 0.840 / 0.635) |
| Pipeline | 27 tasks per run (parent flow + two sub-flows), about 30 s, every 2 minutes |
| API tests | 14/14 checks pass against Prefect Cloud (200, 201, 401, 404, 422) |

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
uv sync
cp .env.example .env
```

Fill in `.env` with your Prefect Cloud API key, account ID and workspace ID (Prefect Cloud → profile → API keys; the IDs are in the workspace URL). `.env` is git-ignored.

## Run

| What | Command |
|---|---|
| Pipeline once (no schedule) | `uv run python -m hotel_dataops.flows.serve --once` |
| Pipeline every 2 minutes (keep running; Ctrl+C pauses the schedule) | `uv run python -m hotel_dataops.flows.serve` |
| 3.2: show 8 application details from the Prefect Cloud API | `uv run python -m hotel_dataops.api.show_app_details` |
| 3.3: run 14 API checks (`--trigger` adds the 201 check) | `uv run python -m hotel_dataops.api.api_checks --trigger` |
| Dashboard + REST API | `uv run uvicorn hotel_dataops.api.app:app --port 8000` |
| Tests (no network; Prefect tests use a temporary local server) | `uv run pytest` |
| Individual stages without Prefect | `uv run python -m hotel_dataops.pipeline.ingest` (also `.preprocess`, `.eda`, `.model`) |

**Postman:** import `postman/hotel-dataops-prefect-cloud.postman_collection.json` and `postman/prefect-cloud.postman_environment.json`. Set `baseUrl` and `apiKey` in the environment, then run the collection (15 requests with tests). Regenerate the files with `uv run python postman/build_collection.py`.

## Project structure

```
├── src/hotel_dataops/
│   ├── config.py                 settings (paths, dataset URL, thresholds; .env overrides)
│   ├── pipeline/                 plain-Python steps, usable with or without Prefect
│   │   ├── ingest.py             1.2 download (3 attempts, cache fallback) + 5 validation checks
│   │   ├── preprocess.py         1.3 types, statistics, missing values, imputation, cleaning, normalisation
│   │   ├── eda.py                1.4 correlations, Cramér's V, correlation ratio, binning, encoding, importance
│   │   ├── charts.py             14 PNG charts
│   │   ├── model.py              Logistic Regression vs Random Forest pipelines, metrics, persistence
│   │   └── steps.py              runner hook: plain call or Prefect task
│   ├── flows/
│   │   ├── pipeline_flow.py      1.5 Prefect flow, sub-flows, tasks, artifacts, logging
│   │   └── serve.py              deployment + 2-minute schedule
│   └── api/
│       ├── prefect_client.py     3.1 Prefect Cloud REST API client
│       ├── show_app_details.py   3.2 display 8 application details
│       ├── api_checks.py         3.3 status-code tests
│       ├── app.py                FastAPI service (11 endpoints, Swagger)
│       └── static/               dashboard (HTML, CSS, JS)
├── postman/                      collection, environment, generator
├── tests/                        68 tests (pytest)
├── report/sections/              report text (Markdown)
├── data/                         raw and processed data (git-ignored, recreated by the pipeline)
├── outputs/                      tables, charts, model, API evidence (git-ignored)
└── logs/pipeline.log             local copy of the run logs (git-ignored)
```

## Dataset

Antonio, N., de Almeida, A. & Nunes, L. (2019). *Hotel booking demand datasets*. Data in Brief, 22, 41–49. <https://doi.org/10.1016/j.dib.2018.11.126>. Published on Kaggle as [`jessemostipak/hotel-booking-demand`](https://www.kaggle.com/datasets/jessemostipak/hotel-booking-demand). The pipeline downloads the public [TidyTuesday mirror](https://raw.githubusercontent.com/rfordatascience/tidytuesday/master/data/2020/2020-02-11/hotels.csv), so no login is needed.
