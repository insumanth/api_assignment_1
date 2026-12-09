# 3.4 Application REST API and Web Dashboard (extension)

Besides Prefect Cloud's built-in API (section 3), the application has its own small REST API and a browser dashboard. Together they form the **presentation layer** and the **application API layer** of the architecture. The live pipeline information still comes from Prefect Cloud's built-in REST API: the service calls it through the same `PrefectCloudAPI` client used in 3.1–3.3.

Code: `src/hotel_dataops/api/app.py` (FastAPI) and `src/hotel_dataops/api/static/` (HTML, CSS, JavaScript).

```bash
uv run uvicorn hotel_dataops.api.app:app --port 8000
```

Then open `http://127.0.0.1:8000` (dashboard) and `/docs` (Swagger).

## Endpoint directory

| Method | Endpoint | Purpose | Data source | Success code |
|---|---|---|---|---|
| GET | `/api/health` | Health check, version, model available | Local | 200 |
| GET | `/api/application` | Application details: problem, dataset, orchestration, tech stack, endpoint list | Local | 200 |
| GET | `/api/pipeline/status` | Deployment, schedule, latest and latest completed run, next run, run counts, success rate, Prefect Cloud link | **Prefect Cloud API** | 200 |
| GET | `/api/pipeline/history?limit=10` | Recent runs: name, state, start, duration, trigger | **Prefect Cloud API** | 200 |
| GET | `/api/pipeline/runs/{run_id}/stages` | Status and duration of each stage (27 task runs) | **Prefect Cloud API** | 200 / 404 |
| POST | `/api/pipeline/trigger` | Start a pipeline run now | **Prefect Cloud API** (create flow run) | 202 Accepted |
| GET | `/api/dataset/summary` | Rows raw → clean, row ledger, missing values, imputation, quality checks | Latest run's outputs | 200 / 404 |
| GET | `/api/eda/summary` | Correlations with target, Cramér's V, bins, top 10 drivers, chart list | Latest run's outputs | 200 / 404 |
| GET | `/api/model/metrics` | Both models' metrics, selection criterion, split, thresholds | `outputs/models/metrics.json` | 200 / 404 |
| POST | `/api/predict` | Cancellation probability for one booking (Pydantic-validated) | Saved model pipeline | 200 / 422 |
| GET | `/api/report/latest` | The latest run report (markdown) | **Prefect Cloud API** (artifact) | 200 |

Swagger/OpenAPI documentation is generated automatically at `/docs`, grouped into Application, Pipeline, Results and Model. Calls to Prefect Cloud are cached for 10 seconds, so the dashboard's polling stays far below the free plan's rate limit. If Prefect Cloud credentials are missing, the pipeline endpoints return 503; if the pipeline has not produced outputs yet, the results endpoints return 404.

## Example prediction request

```http
POST /api/predict
Content-Type: application/json

{
  "hotel": "City Hotel",
  "lead_time": 120,
  "arrival_date_month": "August",
  "stays_in_weekend_nights": 1,
  "stays_in_week_nights": 3,
  "adults": 2,
  "country": "PRT",
  "market_segment": "Online TA",
  "deposit_type": "No Deposit",
  "customer_type": "Transient",
  "adr": 110
}
```

Response (200 OK):

```json
{
  "cancellation_probability": 0.715,
  "predicted_cancelled": true,
  "risk_band": "high",
  "threshold": 0.5,
  "model": "Random Forest"
}
```

Fields left out take sensible defaults (no children, no special requests, agent 9, block size 1). The API derives `total_nights`, `total_guests` and `has_agent` itself. Invalid input, such as `"lead_time": -5` or `"hotel": "Motel"`, returns **422** with the offending fields named.

## Dashboard

| Panel | What it shows | Endpoint |
|---|---|---|
| Header buttons | Run pipeline now · API documentation · Open in Prefect Cloud | `POST /api/pipeline/trigger`, `/docs`, status link |
| Tiles | Latest run state · cron and next-run countdown · runs completed/failed/crashed and success rate · clean records and cancellation rate · selected model's ROC-AUC and F1 | status, dataset, model |
| Scheduled run history | Latest 10 runs with state badge, start, duration, trigger; refreshes every 15 s | history |
| Stages of the latest completed run | All 27 task runs (1.2, both sub-flows, 1.3.x, 1.4.x, model, report) with state and duration | stages |
| 1.3 Data cleaning | Row ledger (119,390 → 87,228) and the five quality checks | dataset |
| 1.4 Top drivers | Top 10 features by three importance methods | eda |
| 1.4 EDA charts | 14 charts in tabs (univariate, bivariate, heatmaps, importance, ROC, confusion, comparison) | eda + `/charts/*.png` |
| Model comparison | Logistic Regression vs Random Forest, selected model marked | model |
| Cancellation risk estimator | Form → probability bar, risk band, prediction | predict |
| API endpoint directory | Every endpoint with method, description and a link for GET endpoints | application |

[[screenshot: db_01_overview | Dashboard: tiles, scheduled run history and stage status from Prefect Cloud (the one crashed run was interrupted while stopping the schedule during testing; see Limitations)]]

[[screenshot: db_02_cleaning_eda | Dashboard: row ledger, quality checks, top drivers and EDA chart tabs]]

[[screenshot: db_03_predict | Dashboard: model comparison and cancellation-risk estimator]]

[[screenshot: db_04_swagger | Swagger/OpenAPI documentation of the FastAPI service]]

States are shown as a badge with an icon and a word (✓ Completed, ✕ Failed/Crashed, ● Running), never colour alone.

## Testing

`tests/test_app.py` (8 tests) covers: the dashboard, static files and Swagger being served; health and application details; status, history, stages and report read from a **fake Prefect Cloud** (no network); trigger returning 202; the results endpoints reading pipeline outputs; prediction plus 422 validation; and 404s when no outputs exist. The dashboard was also checked in a browser against the real Prefect Cloud workspace: live run history, 27 stages, charts and a working prediction.
