"""Generate the Postman collection and environment for the Prefect Cloud REST API tests.

    uv run python postman/build_collection.py

Writes postman/hotel-dataops-prefect-cloud.postman_collection.json and
postman/prefect-cloud.postman_environment.json (placeholders only: no IDs, no key).
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
FLOW = "hotel-cancellation-pipeline"
DEPLOYMENT = "hotel-pipeline-every-2-min"
REPORT_KEY = "hotel-pipeline-run-report"
UNKNOWN_ID = "00000000-0000-0000-0000-000000000000"


def status_test(code: int) -> list[str]:
    return [
        f'pm.test("Status code is {code}", () => pm.response.to.have.status({code}));',
        'pm.test("Response time < 3000 ms", () => pm.expect(pm.response.responseTime).to.be.below(3000));',
    ]


def request(
    name: str,
    method: str,
    path: str,
    tests: list[str],
    *,
    body: dict | str | None = None,
    description: str = "",
    pre_request: list[str] | None = None,
    bad_key: bool = False,
) -> dict:
    req: dict = {
        "method": method,
        "header": [{"key": "Accept", "value": "application/json"}],
        "url": "{{baseUrl}}" + path,
        "description": description,
    }
    if body is not None:
        raw = body if isinstance(body, str) else json.dumps(body, indent=2)
        req["header"].append({"key": "Content-Type", "value": "application/json"})
        req["body"] = {"mode": "raw", "raw": raw, "options": {"raw": {"language": "json"}}}
    if bad_key:
        req["auth"] = {
            "type": "bearer",
            "bearer": [{"key": "token", "value": "pnu_invalid_key", "type": "string"}],
        }
    events = [{"listen": "test", "script": {"type": "text/javascript", "exec": tests}}]
    if pre_request:
        events.insert(
            0, {"listen": "prerequest", "script": {"type": "text/javascript", "exec": pre_request}}
        )
    return {"name": name, "event": events, "request": req}


details = [
    request(
        "1. Get flow by name",
        "GET",
        "/flows/name/{{flowName}}",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Flow name matches", () => pm.expect(j.name).to.eql(pm.collectionVariables.get("flowName")));',
            'pm.collectionVariables.set("flowId", j.id);',
        ],
        description="Application detail 1: the Prefect flow (id, name, created).",
    ),
    request(
        "2. Get deployment by name",
        "GET",
        "/deployments/name/{{flowName}}/{{deploymentName}}",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Deployment name matches", () => pm.expect(j.name).to.eql(pm.collectionVariables.get("deploymentName")));',
            'pm.test("Concurrency limit is 1", () => pm.expect(j.global_concurrency_limit.limit).to.eql(1));',
            'pm.collectionVariables.set("deploymentId", j.id);',
        ],
        description="Application detail 2: deployment status, paused flag, version, tags, concurrency limit, last polled.",
    ),
    request(
        "3. Get deployment schedules",
        "GET",
        "/deployments/{{deploymentId}}/schedules",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Cron is every 2 minutes", () => pm.expect(j[0].schedule.cron).to.eql("*/2 * * * *"));',
        ],
        description="Application detail 3: the cron schedule (*/2 * * * *).",
    ),
    request(
        "4. List recent flow runs",
        "POST",
        "/flow_runs/filter",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("At least one run", () => pm.expect(j.length).to.be.above(0));',
            'const done = j.find(r => r.state_type === "COMPLETED");',
            'pm.test("A completed run exists", () => pm.expect(done).to.not.be.undefined);',
            'if (done) pm.collectionVariables.set("flowRunId", done.id);',
        ],
        body={
            "flows": {"name": {"any_": ["{{flowName}}"]}},
            "flow_runs": {
                "state": {"type": {"any_": ["RUNNING", "COMPLETED", "FAILED", "CRASHED"]}}
            },
            "sort": "START_TIME_DESC",
            "limit": 10,
        },
        description="Application detail 4: the latest runs with state, start time and duration.",
    ),
    request(
        "5. Count completed flow runs",
        "POST",
        "/flow_runs/count",
        status_test(200)
        + [
            'pm.test("Count is a positive integer", () => pm.expect(pm.response.json()).to.be.above(0));'
        ],
        body={
            "flows": {"name": {"any_": ["{{flowName}}"]}},
            "flow_runs": {"state": {"type": {"any_": ["COMPLETED"]}}},
        },
        description="Application detail 5: run statistics (number of completed runs).",
    ),
    request(
        "6. Get one flow run by id",
        "GET",
        "/flow_runs/{{flowRunId}}",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Same run id", () => pm.expect(j.id).to.eql(pm.collectionVariables.get("flowRunId")));',
            'pm.test("State is COMPLETED", () => pm.expect(j.state_type).to.eql("COMPLETED"));',
        ],
        description="One run in detail: state, timings, parameters.",
    ),
    request(
        "7. List sub-flow runs of a run",
        "POST",
        "/flow_runs/filter",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Two sub-flows (1.3 and 1.4)", () => pm.expect(j.length).to.eql(2));',
            'const ids = [pm.collectionVariables.get("flowRunId")].concat(j.map(r => r.id));',
            'pm.collectionVariables.set("runFamilyIds", JSON.stringify(ids));',
        ],
        body={"flow_runs": {"parent_flow_run_id": {"any_": ["{{flowRunId}}"]}}},
        description="The pre-processing (1.3) and EDA (1.4) workflows started by the run.",
    ),
    request(
        "8. List task runs of a run",
        "POST",
        "/task_runs/filter",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("At least 20 pipeline steps", () => pm.expect(j.length).to.be.at.least(20));',
            'pm.test("All steps completed", () => pm.expect(j.every(t => t.state_type === "COMPLETED")).to.be.true);',
        ],
        body='{\n  "flow_runs": {"id": {"any_": {{runFamilyIds}}}},\n  "sort": "EXPECTED_START_TIME_ASC",\n  "limit": 100\n}',
        description="Application detail 6: every pipeline step (task run) with state and duration.",
    ),
    request(
        "9. Get logs of a run",
        "POST",
        "/logs/filter",
        status_test(200)
        + ['pm.test("Logs returned", () => pm.expect(pm.response.json().length).to.be.above(0));'],
        body='{\n  "logs": {"flow_run_id": {"any_": {{runFamilyIds}}}},\n  "sort": "TIMESTAMP_ASC",\n  "limit": 200\n}',
        description="Application detail 7: activity logs of the run.",
    ),
    request(
        "10. Get latest run-report artifact",
        "GET",
        "/artifacts/{{reportKey}}/latest",
        status_test(200)
        + [
            "const j = pm.response.json();",
            'pm.test("Markdown run report", () => { pm.expect(j.key).to.eql(pm.collectionVariables.get("reportKey")); pm.expect(j.type).to.eql("markdown"); });',
        ],
        description="Application detail 8: the latest run report published by the pipeline.",
    ),
]

trigger = [
    request(
        "11. Trigger a flow run (201 Created)",
        "POST",
        "/deployments/{{deploymentId}}/create_flow_run",
        status_test(201)
        + [
            "const j = pm.response.json();",
            'pm.test("Run belongs to the deployment", () => pm.expect(j.deployment_id).to.eql(pm.collectionVariables.get("deploymentId")));',
            'pm.test("Tagged as triggered via Postman", () => pm.expect(j.tags).to.include("triggered-via-postman"));',
        ],
        body={"tags": ["triggered-via-postman"]},
        description="Creates a real flow run. It executes when the serve process is running.",
    )
]

errors = [
    request(
        "12. Unknown flow run id (404)",
        "GET",
        f"/flow_runs/{UNKNOWN_ID}",
        status_test(404)
        + [
            'pm.test("Says not found", () => pm.expect(pm.response.json().detail).to.match(/not found/i));'
        ],
    ),
    request(
        "13. Unknown artifact key (404)",
        "GET",
        "/artifacts/no-such-artifact/latest",
        status_test(404)
        + [
            'pm.test("Says not found", () => pm.expect(pm.response.json().detail).to.match(/not found/i));'
        ],
    ),
    request(
        "14. Invalid filter body (422)",
        "POST",
        "/flow_runs/filter",
        status_test(422)
        + [
            'pm.test("Error names the limit field", () => pm.expect(pm.response.text()).to.include("limit"));'
        ],
        body={"limit": "abc"},
    ),
    request(
        "15. Invalid API key (401)",
        "GET",
        "/flows/name/{{flowName}}",
        status_test(401),
        bad_key=True,
        description="Same request as 1, with a wrong API key.",
    ),
]

collection = {
    "info": {
        "name": "Hotel DataOps - Prefect Cloud REST API",
        "description": (
            "Assignment 1, items 3.1-3.3: application details of the hotel-cancellation "
            "pipeline read from Prefect Cloud's built-in REST API, with status-code tests "
            "(200, 201, 401, 404, 422). Set baseUrl and apiKey in the environment."
        ),
        "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    },
    "auth": {
        "type": "bearer",
        "bearer": [{"key": "token", "value": "{{apiKey}}", "type": "string"}],
    },
    "variable": [
        {"key": "flowName", "value": FLOW},
        {"key": "deploymentName", "value": DEPLOYMENT},
        {"key": "reportKey", "value": REPORT_KEY},
        {"key": "flowId", "value": ""},
        {"key": "deploymentId", "value": ""},
        {"key": "flowRunId", "value": ""},
        {"key": "runFamilyIds", "value": "[]"},
    ],
    "item": [
        {"name": "3.1 / 3.2 Application details (200 OK)", "item": details},
        {"name": "Trigger a run (201 Created)", "item": trigger},
        {"name": "3.3 Error handling (404, 422, 401)", "item": errors},
    ],
}

environment = {
    "name": "Prefect Cloud",
    "values": [
        {
            "key": "baseUrl",
            "value": "https://api.prefect.cloud/api/accounts/<ACCOUNT_ID>/workspaces/<WORKSPACE_ID>",
            "type": "default",
            "enabled": True,
        },
        {"key": "apiKey", "value": "", "type": "secret", "enabled": True},
    ],
    "_postman_variable_scope": "environment",
}

(HERE / "hotel-dataops-prefect-cloud.postman_collection.json").write_text(
    json.dumps(collection, indent=2) + "\n"
)
(HERE / "prefect-cloud.postman_environment.json").write_text(
    json.dumps(environment, indent=2) + "\n"
)
print(f"Wrote {sum(len(f['item']) for f in collection['item'])} requests to {HERE}")
