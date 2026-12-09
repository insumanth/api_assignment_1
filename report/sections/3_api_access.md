# 3. API Access (Sub-Objective 2)

All application details come from **Prefect Cloud's built-in REST API**, which is the same API that Prefect's own dashboard uses. No custom API is needed for 3.1–3.3. (The project's own FastAPI layer (3.4) is built on top of these calls.)

| Item | Value |
|---|---|
| Base URL | `https://api.prefect.cloud/api/accounts/{account_id}/workspaces/{workspace_id}` |
| Authentication | Header `Authorization: Bearer <Prefect API key>` (key kept in `.env`, never committed) |
| Format | JSON request and response bodies |
| Code | `src/hotel_dataops/api/prefect_client.py` (client), `show_app_details.py` (3.2), `api_checks.py` (3.3) |
| API client tool | Postman collection in `postman/` (15 requests with tests) |

## 3.1 Retrieve key application details: endpoints and their purpose

| # | Method | Endpoint | Application detail it returns | Why we call it |
|---|---|---|---|---|
| 1 | GET | `/flows/name/{flow_name}` | The flow: id, name, created | Confirms the pipeline is registered and gives its id |
| 2 | GET | `/deployments/name/{flow}/{deployment}` | Deployment: status, paused, version, tags, concurrency limit, last polled, entrypoint | Shows how the pipeline is deployed and whether its runner is alive (last polled) |
| 3 | GET | `/deployments/{id}/schedules` | Schedule: cron `*/2 * * * *`, active | Proves the 2-minute schedule (1.5) |
| 4 | POST | `/flow_runs/filter` | Recent runs: name, state, start time, duration, trigger | Run history: shows runs every 2 minutes |
| 5 | POST | `/flow_runs/count` | Number of runs per state | Run statistics and success rate |
| 6 | GET | `/flow_runs/{id}` | One run in full | Drill into a single run |
| 7 | POST | `/flow_runs/filter` (by parent run) | The two sub-flow runs (1.3, 1.4) of a run | Finds the workflows inside a run |
| 8 | POST | `/task_runs/filter` | All 27 task runs of a run (25 steps + 2 sub-flows) with state and duration | Status of each pipeline stage |
| 9 | POST | `/logs/filter` | Activity logs of a run | The logged details of every step |
| 10 | GET | `/artifacts/{key}/latest` | Latest run report (markdown) | The pipeline's own summary of its latest run |
| 11 | POST | `/deployments/{id}/create_flow_run` | A new run (201 Created) | Triggers the pipeline on demand |

[[screenshot: vs_05_api_client | VS Code: the Prefect Cloud REST API client and its endpoint list (api/prefect_client.py)]]

## 3.2 Display application details

`uv run python -m hotel_dataops.api.show_app_details` calls the endpoints above and prints **eight application details**, more than the required four. It also saves every raw JSON response to `outputs/api/` as evidence.

| # | Detail | Value retrieved (2026-12-08) |
|---|---|---|
| 1 | Flow | `hotel-cancellation-pipeline`, id `fab04da8-…`, created 2026-12-07 23:42 |
| 2 | Deployment | `hotel-pipeline-every-2-min`, status READY, not paused, version 0.1.0, tags `hotel-cancellation, dataops, assignment-1`, concurrency limit 1, entrypoint `src/hotel_dataops/flows/pipeline_flow.py:hotel_pipeline` |
| 3 | Schedule | cron `*/2 * * * *` (UTC), active |
| 4 | Recent runs | The 10 latest runs, started by the schedule from 00:18 to 00:36 on 2026-12-08, exactly 2 minutes apart, all Completed in 28–30 s |
| 5 | Run statistics | 22 completed, 0 failed, 1 crashed (a run interrupted while stopping the schedule during testing), 61 scheduled ahead: 95.7% success at the time of capture |
| 6 | Task runs of the latest run | 27 task runs of `pipeline-20261208-003602` (1.2, the two sub-flows, 1.3.1–1.3.12, 1.4.1–1.4.10, model, report), all Completed; the slowest step is feature importance (5.0 s) |
| 7 | Logs of the latest run | 104 log records, ending "Pipeline finished in 27.3s: 119,390 -> 87,228 rows, selected Random Forest" |
| 8 | Latest run report | Markdown artifact `hotel-pipeline-run-report` with stage durations, row ledger, checks, drivers and model metrics |

[[screenshot: term_01_app_details | show_app_details (1/2): flow, deployment, schedule, recent runs and run statistics from the Prefect Cloud REST API]]

[[screenshot: term_01b_app_details | show_app_details (2/2): the 27 task runs, logs and latest run report]]

**Sample response: GET `/deployments/name/hotel-cancellation-pipeline/hotel-pipeline-every-2-min` → 200 OK (fields abridged)**

```json
{
  "id": "59876acb-8f10-44dd-8446-81941f006001",
  "name": "hotel-pipeline-every-2-min",
  "flow_id": "fab04da8-aa05-4c60-b826-9368e49b527e",
  "paused": false,
  "status": "READY",
  "version": "0.1.0",
  "tags": ["hotel-cancellation", "dataops", "assignment-1"],
  "global_concurrency_limit": {"limit": 1}
}
```

**Sample request: POST `/flow_runs/filter` (recent runs that have started)**

```json
{
  "flows": {"name": {"any_": ["hotel-cancellation-pipeline"]}},
  "flow_runs": {"state": {"type": {"any_": ["RUNNING", "COMPLETED", "FAILED", "CRASHED", "CANCELLED"]}}},
  "sort": "START_TIME_DESC",
  "limit": 10
}
```

Future scheduled runs have no start time yet, so the state filter keeps them out of the "recent runs" list.

## 3.3 API testing and documentation

### Scripted test client

`uv run python -m hotel_dataops.api.api_checks --trigger` runs 14 checks. Each check verifies the HTTP status code **and** a property of the response body. Results are saved to `outputs/api/api_checks.csv`.

| # | Check | Method | Expected | Actual | Body check | Result |
|---|---|---|---:|---:|---|---|
| 1 | Get flow by name | GET | 200 | 200 | name matches | PASS |
| 2 | Get deployment by name | GET | 200 | 200 | name matches | PASS |
| 3 | Get deployment schedules | GET | 200 | 200 | cron == `*/2 * * * *` | PASS |
| 4 | List recent flow runs | POST | 200 | 200 | non-empty list | PASS |
| 5 | Count completed flow runs | POST | 200 | 200 | integer ≥ 1 | PASS |
| 6 | Get one flow run by id | GET | 200 | 200 | same id, COMPLETED | PASS |
| 7 | List task runs of a run | POST | 200 | 200 | ≥ 20 task runs | PASS |
| 8 | Get logs of a run | POST | 200 | 200 | non-empty list | PASS |
| 9 | Get latest run-report artifact | GET | 200 | 200 | key matches, markdown | PASS |
| 10 | Trigger a flow run via API | POST | **201** | 201 | run created for the deployment | PASS |
| 11 | Unknown flow run id | GET | **404** | 404 | "not found" | PASS |
| 12 | Unknown artifact key | GET | **404** | 404 | "not found" | PASS |
| 13 | Invalid filter body | POST | **422** | 422 | error names field `limit` | PASS |
| 14 | Invalid API key | GET | **401** | 401 | request rejected | PASS |

**14/14 passed against Prefect Cloud.**

The flow run created by check 10 (tagged `triggered-via-api`) was then picked up by the serve process and Completed, like the scheduled runs.

[[screenshot: term_02_api_checks | api_checks: 14 status-code tests passing against Prefect Cloud]]

**Sample request and response: trigger a run → 201 Created**

```
POST https://api.prefect.cloud/api/accounts/{account_id}/workspaces/{workspace_id}/deployments/59876acb-8f10-44dd-8446-81941f006001/create_flow_run
Authorization: Bearer <Prefect API key>
Content-Type: application/json

{"tags": ["triggered-via-postman"]}
```

Response: **201 Created** (fields abridged)

```json
{
  "id": "06b17099-6633-7641-8000-24207d5d9658",
  "name": "daffy-skink",
  "flow_id": "fab04da8-aa05-4c60-b826-9368e49b527e",
  "flow_name": "hotel-cancellation-pipeline",
  "deployment_id": "59876acb-8f10-44dd-8446-81941f006001",
  "deployment_version": "0.1.0",
  "parameters": {},
  "tags": ["hotel-cancellation", "assignment-1", "triggered-via-postman", "dataops"]
}
```

### Status codes verified

| Code | Meaning | When it occurs | Example response body |
|---|---|---|---|
| 200 OK | Success | Every read and filter request | JSON object or list |
| 201 Created | Resource created | `POST /deployments/{id}/create_flow_run` | The new flow run (`id`, `deployment_id`, `tags`, `state`) |
| 401 Unauthorized | Bad credentials | Wrong or missing API key | `{"detail": "Unauthorized"}` |
| 404 Not Found | No such resource | Unknown run id or artifact key | `{"detail": "Flow run not found"}` |
| 422 Unprocessable Entity | Invalid request body | `{"limit": "abc"}` sent to a filter endpoint | `{"exception_message": "Invalid request received.", "exception_detail": [{"loc": ["body", "limit"], "msg": "Input should be a valid integer, …"}]}` |

### Postman collection

`postman/hotel-dataops-prefect-cloud.postman_collection.json` (generated by `postman/build_collection.py`) contains the same tests as 15 Postman requests in three folders:

| Folder | Requests |
|---|---|
| 3.1 / 3.2 Application details (200 OK) | 1 flow · 2 deployment · 3 schedules · 4 recent runs · 5 count · 6 run by id · 7 sub-flow runs · 8 task runs · 9 logs · 10 latest run report |
| Trigger a run (201 Created) | 11 create flow run |
| 3.3 Error handling | 12 unknown run (404) · 13 unknown artifact (404) · 14 invalid body (422) · 15 invalid key (401) |

- Authentication is set once on the collection (Bearer `{{apiKey}}`). Request 15 overrides it with a wrong key.
- Requests are chained: request 2 stores `deploymentId`, request 4 stores `flowRunId`, and request 7 stores the run's family of ids for requests 8 and 9.
- Every request has Postman tests for its status code and response time (< 3 s), plus body checks.
- The environment file `postman/prefect-cloud.postman_environment.json` holds placeholders only. `baseUrl` and `apiKey` (a secret variable) are filled in inside Postman.

[[screenshot: pm_01_flow_200 | Postman: GET flow by name, 200 OK with tests passing]]

[[screenshot: pm_01b_deployment_200 | Postman: GET deployment by name, 200 OK (description, cron schedule, version), tests 4/4]]

[[screenshot: pm_01c_schedules_200 | Postman: GET deployment schedules, 200 OK: cron */2 * * * *, active]]

[[screenshot: pm_02_task_runs_200 | Postman: POST task runs filter, 200 OK, tests 4/4]]

[[screenshot: pm_03_create_run_201 | Postman: POST create flow run, 201 Created, tests 4/4]]

[[screenshot: pm_04_not_found_404 | Postman: unknown flow run id, 404 Not Found]]

[[screenshot: pm_05_invalid_body_422 | Postman: invalid filter body, 422 Unprocessable Entity]]

[[screenshot: pm_06_bad_key_401 | Postman: invalid API key, 401 Unauthorized]]

[[screenshot: pm_07_runner | Postman Collection Runner: all requests and tests passing]]
