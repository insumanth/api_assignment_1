# 1.5 DataOps: Automated Workflow, 2-Minute Schedule, Logging and Cloud Dashboard

Code: `src/hotel_dataops/flows/pipeline_flow.py` (workflow) and `src/hotel_dataops/flows/serve.py` (schedule). Orchestration and monitoring use **Prefect 3** with **Prefect Cloud** (free Hobby plan) as the cloud dashboard.

## How it runs

```
Prefect Cloud (cloud dashboard, scheduler, logs, artifacts, REST API)
        ▲  run states, logs, artifacts             │  "a run is due" (cron */2 * * * *)
        │                                           ▼
This machine: python -m hotel_dataops.flows.serve    (polls Prefect Cloud and executes runs)
        │
        └── hotel-cancellation-pipeline (parent flow)
              ├── 1.2 Ingest data                          task
              ├── hotel-preprocessing-1-3                  sub-flow (1.3)
              │     ├── 1.3.1 Convert data types           task
              │     ├── 1.3.2 Summary statistics           task
              │     ├── 1.3.3 Check missing values         task
              │     ├── 1.3.4 Count booking blocks         task
              │     ├── 1.3.5 Remove duplicates            task
              │     ├── 1.3.6 Remove invalid rows          task
              │     ├── 1.3.7 Impute missing values        task
              │     ├── 1.3.8 Remove target leakage        task
              │     ├── 1.3.9 Derive features              task
              │     ├── 1.3.10 Quality checks              task (fails the run if a check fails)
              │     ├── 1.3.11 Normalise                   task
              │     └── 1.3.12 Publish pre-processing artifacts
              ├── hotel-eda-1-4                            sub-flow (1.4)
              │     ├── 1.4.1 Correlation coefficients     task
              │     ├── 1.4.2 Numeric vs target            task
              │     ├── 1.4.3 Categorical vs target        task
              │     ├── 1.4.4 Categorical vs categorical   task
              │     ├── 1.4.5 Numeric vs categorical       task
              │     ├── 1.4.6 Binning                      task
              │     ├── 1.4.7 Encoding                     task
              │     ├── 1.4.8 Feature importance           task
              │     ├── 1.4.9 Draw charts                  task
              │     └── 1.4.10 Publish EDA artifacts       task
              ├── Train and evaluate model                 task
              └── Publish run report                       task (markdown artifact)
```

- **Workflows:** the activities of 1.3 and 1.4 are two separate Prefect workflows (sub-flows) inside one pipeline. Every activity is its own Prefect task, so the dashboard shows the status and duration of each step.
- **Same code in and out of Prefect:** the step functions are plain Python. The flow passes a "runner" that executes each step as a named Prefect task, so the code tested on its own is the code that runs on the schedule.
- **Hand-off between stages:** the sub-flows receive file paths (`data/raw/hotels.csv`, `data/processed/hotels_clean.pkl`) rather than large in-memory tables, because Prefect records flow parameters in the cloud.

[[screenshot: vs_04_prefect_tasks | VS Code: Prefect tasks and artifact publishing in flows/pipeline_flow.py]]

## Deployment and schedule

| Setting | Value |
|---|---|
| Flow | `hotel-cancellation-pipeline` |
| Deployment | `hotel-pipeline-every-2-min` |
| Schedule | cron `*/2 * * * *` (every 2 minutes, on the even minute) |
| Execution | `flow.serve()` on this machine; Prefect Cloud schedules runs and stores everything |
| Concurrency limit | 1: a new run waits if the previous one is still running |
| Tags | `hotel-cancellation`, `dataops`, `assignment-1` |
| Version | 0.1.0 |
| Run time | about 30 seconds per run (about 25% of the 2-minute window) |
| Shutdown | Stopping the process (Ctrl+C) pauses the schedule in Prefect Cloud |

[[screenshot: pc_02_deployment | Prefect Cloud: deployment hotel-pipeline-every-2-min with its 2-minute cron schedule]]

[[screenshot: pc_03_runs | Prefect Cloud: run history, one completed run every 2 minutes]]

[[screenshot: pc_04_run_graph | Prefect Cloud: a run's graph with the 1.3 and 1.4 sub-flows and every task]]

Start the schedule:

```bash
uv run python -m hotel_dataops.flows.serve
```

Run once without the schedule:

```bash
uv run python -m hotel_dataops.flows.serve --once
```

## Logging (all activity details)

| Where | What |
|---|---|
| Prefect Cloud: run logs | Every step's own log lines (row counts, values imputed, checks passed, correlations found, model scores), plus Prefect's state changes for every flow and task run. Pipeline loggers are forwarded with `PREFECT_LOGGING_EXTRA_LOGGERS=hotel_dataops` |
| Prefect Cloud: run and task states | Scheduled → Pending → Running → Completed/Failed, with start time and duration for each of the 3 flow runs and 27 task runs (25 steps + 2 sub-flows) of every pipeline execution |
| Local file `logs/pipeline.log` | The same pipeline and run logs, rotating at 5 MB × 3 files |

[[screenshot: pc_06_logs | Prefect Cloud: logs of a scheduled run, including the pipeline's own step logs]]

Example log lines from one scheduled run:

```
Flow run 'pipeline-…'      - Stage '1.2 Ingestion' finished in …s
hotel_dataops…ingest       - Validation enough records PASS (119,390 rows (minimum 50,000))
hotel_dataops…preprocess   - Duplicates: removed 31,994 rows (119390 -> 87396)
hotel_dataops…preprocess   - Quality check no missing values remain PASS (0 missing cells)
Task run '1.3.11 Normalise-…' - Finished in state Completed()
hotel_dataops…eda          - Feature importance: top 5 by mean rank of 3 methods: agent_freq, country_freq, …
hotel_dataops…model        - Random Forest: ROC-AUC 0.905, F1 0.719, …
Flow run 'pipeline-…'      - Pipeline finished in …s: 119,390 -> 87,228 rows, selected model Random Forest
```

## Results on the dashboard (artifacts)

Every run publishes **24 artifacts** to Prefect Cloud: 23 tables and 1 markdown run report. Each key keeps its history, so results can be compared across runs.

| Stage | Artifact keys |
|---|---|
| 1.2 | `ingestion-metadata`, `ingestion-validation` |
| 1.3 | `pre-data-types`, `pre-summary-numeric`, `pre-summary-categorical`, `pre-missing-values`, `pre-imputation`, `pre-leakage-removed`, `pre-block-size`, `pre-normalisation`, `pre-row-ledger`, `pre-quality-checks` |
| 1.4 | `eda-correlation-with-target`, `eda-strongest-pairs`, `eda-point-biserial`, `eda-categorical-vs-target`, `eda-cramers-v-matrix`, `eda-correlation-ratio`, `eda-binning`, `eda-encoding`, `eda-feature-importance` |
| Model | `model-comparison`, `model-thresholds` |
| Run report | `hotel-pipeline-run-report`: stage durations, row ledger, quality checks, top 5 drivers, model metrics |

[[screenshot: pc_07_artifacts | Prefect Cloud: artifacts published by the pipeline]]

[[screenshot: pc_08_run_report | Prefect Cloud: run report artifact (20 versions, one per run): stage durations, row ledger, quality checks]]

[[screenshot: pc_08b_run_report_model | Prefect Cloud: run report continued: top drivers and model comparison]]

[[screenshot: pc_01_dashboard | Prefect Cloud: workspace dashboard (cloud dashboard of the application)]]

Charts (PNG) are written to `outputs/charts/` on every run and appear in this report and the web dashboard. Prefect's image artifacts need a publicly hosted image URL, so the cloud dashboard holds the tables and the markdown summary instead.

## Reliability and data-quality controls

| Control | Behaviour |
|---|---|
| Download retries | 3 attempts with increasing wait; then the cached copy is used (logged as `loaded_from=cache`) |
| Raw-data validation | 5 checks (schema, row count, binary target, no missing target). A failure stops the run, and Prefect marks it **Failed** |
| Clean-data quality gate | 5 checks after 1.3. A failure stops the run, and Prefect marks it **Failed** |
| Concurrency | Limit 1, so runs never overlap |
| Failure alert | A Prefect Cloud automation emails when a run of this flow ends in Failed or Crashed. It fired for real when a run was interrupted by stopping the schedule (figures below) |
| Built-in automations | Prefect Cloud's default "Unresponsive run detection" and "Cancellation recovery" are enabled |

[[screenshot: pc_09_automation | Prefect Cloud: automation that emails on a failed or crashed run]]

[[screenshot: pc_10_alert_email | The alert email Prefect Cloud sent when a run was interrupted (state Crashed), with the flow run name, IDs, link and state message]]

## Testing

`tests/test_flow.py` runs the whole flow end to end on a temporary local Prefect server, using the synthetic dataset. It checks that the parent flow and both sub-flows complete, that every expected task ran, that the run report artifact exists, and that all 14 charts and the model files are written. Nothing is sent to Prefect Cloud during tests.
