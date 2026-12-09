# Executive Summary

> **Project focus.** An automated, API-driven data-science application that predicts and explains hotel booking cancellations. A Prefect workflow ingests a public dataset, cleans and analyses it, and retrains a cancellation model every two minutes. Prefect Cloud acts as the cloud dashboard, and application details are read through Prefect Cloud's built-in REST API and tested with Postman.

| Item | Details |
|---|---|
| Course / assignment | AIMLCZG549 API-driven Cloud Native Solutions, Assignment I |
| Application | Hotel Booking Cancellation: Cloud DataOps Pipeline with API Access |
| Business problem | Which bookings will be cancelled, and why? (target `is_canceled`) |
| Data source | Hotel Booking Demand (Antonio, de Almeida & Nunes, 2019), Kaggle `jessemostipak/hotel-booking-demand`: 119,390 bookings × 32 columns |
| Pipeline | Ingestion → pre-processing (1.3) → EDA (1.4) → model training → run report |
| Orchestration and automation | Prefect 3 flow with two sub-flows and 25 tasks, deployed on cron `*/2 * * * *` (every 2 minutes) |
| Cloud dashboard and observability | Prefect Cloud: run states, logs, 24 artifacts per run, failure-alert automation |
| Built-in APIs (3.x) | Prefect Cloud REST API: flows, deployments, schedules, flow runs, task runs, logs, artifacts |
| API testing | Postman collection (15 requests with tests) + Python test client: 14/14 checks pass (200, 201, 401, 404, 422) |
| Application layer | FastAPI service (11 endpoints, Swagger) and web dashboard |
| Model | Random Forest, ROC-AUC 0.905 on held-out data (baseline Logistic Regression 0.840) |
| Code | Python 3.14, 68 automated tests, public GitHub repository (see Appendix) |

Hotels lose revenue when bookings are cancelled late, and they overbook to compensate. This project turns a public set of 119,390 real bookings from two Portuguese hotels into an automated, monitored analytics pipeline that answers which bookings are likely to cancel, and why.

**What the pipeline does on every run** (about 30 seconds, every 2 minutes):

1. **Ingests** the dataset from a public repository, with up to 3 download attempts and a cached fallback, and validates its schema and size.
2. **Pre-processes** it (1.3): converts data types, produces summary statistics, checks missing values and imputes numeric columns, removes 31,994 duplicates and 168 invalid rows, removes four columns that would leak the outcome, derives features and normalises numeric columns. The result is 87,228 clean bookings; a quality gate fails the run if anything is wrong.
3. **Explores** the data (1.4): Pearson and Spearman correlations, point-biserial correlation, Cramér's V, correlation ratio, binning, four encoding methods, feature importance by three methods, and 11 EDA charts (univariate, bivariate, correlation heatmaps and feature importance).
4. **Trains** a Logistic Regression baseline and a Random Forest, scores both on held-out bookings and saves the better one.
5. **Publishes** everything to Prefect Cloud: the state and duration of all 25 steps (27 task runs including the two sub-flows), every log line, 23 result tables and a markdown run report.

**What we found.** Lead time is the clearest single driver: bookings made within a week cancel 8% of the time, those made more than six months ahead about 40%. How a booking is sold matters most: online travel-agent bookings cancel 35%, direct and corporate bookings 12–15%. Commitment signals (a parking request, special requests, being a returning guest) mark bookings that will be kept, and domestic (Portuguese) bookings cancel more than foreign ones. The selected Random Forest ranks risky bookings well (ROC-AUC 0.905) and catches 80% of cancellations at the default threshold.

**API access.** Eight application details (flow, deployment, schedule, recent runs, run statistics, task runs, logs, latest run report) are retrieved through Prefect Cloud's built-in REST API. They are tested with Postman and a Python client for status codes 200, 201, 401, 404 and 422, and all tests pass.

> **End-to-end concept.** Public dataset → Prefect flow on a 2-minute schedule (ingest → 1.3 → 1.4 → model) → Prefect Cloud (dashboard, logs, artifacts) → Prefect Cloud REST API → Postman / Python client / FastAPI service → browser dashboard.
