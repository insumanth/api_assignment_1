"""3.3 API testing: call each Prefect Cloud endpoint and check the HTTP status code and body.

    uv run python -m hotel_dataops.api.api_checks            # 13 checks (read-only)
    uv run python -m hotel_dataops.api.api_checks --trigger  # + 201: create a flow run

The same requests are in the Postman collection (postman/). This client is the
scripted equivalent, and saves the results to outputs/api/api_checks.csv.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import httpx
import pandas as pd

from hotel_dataops.api.prefect_client import (
    DEPLOYMENT_NAME,
    FLOW_NAME,
    REPORT_KEY,
    PrefectCloudAPI,
    load_credentials,
)
from hotel_dataops.config import get_settings

UNKNOWN_ID = "00000000-0000-0000-0000-000000000000"


@dataclass
class CheckResult:
    number: int
    name: str
    method: str
    endpoint: str
    expected: int
    actual: int
    body_check: str
    ms: float
    result: str


def _run(
    number: int,
    name: str,
    method: str,
    endpoint: str,
    expected: int,
    call: Callable[[], httpx.Response],
    body_ok: Callable[[Any], bool] = lambda _: True,
    body_desc: str = "-",
) -> tuple[CheckResult, httpx.Response]:
    start = time.perf_counter()
    response = call()
    ms = round((time.perf_counter() - start) * 1000, 1)
    try:
        body = response.json()
    except ValueError:
        body = response.text
    passed = response.status_code == expected and body_ok(body)
    result = CheckResult(
        number,
        name,
        method,
        endpoint,
        expected,
        response.status_code,
        body_desc,
        ms,
        "PASS" if passed else "FAIL",
    )
    return result, response


def run_checks(api: PrefectCloudAPI, bad_key_api: PrefectCloudAPI, *, trigger: bool) -> list:
    results: list[CheckResult] = []

    def add(*args, **kwargs) -> httpx.Response:
        result, response = _run(len(results) + 1, *args, **kwargs)
        results.append(result)
        return response

    add(
        "Get flow by name",
        "GET",
        "/flows/name/{flow}",
        200,
        api.flow_by_name,
        lambda b: b["name"] == FLOW_NAME,
        f"name == {FLOW_NAME}",
    )
    dep = add(
        "Get deployment by name",
        "GET",
        "/deployments/name/{flow}/{deployment}",
        200,
        api.deployment_by_name,
        lambda b: b["name"] == DEPLOYMENT_NAME,
        f"name == {DEPLOYMENT_NAME}",
    ).json()
    add(
        "Get deployment schedules",
        "GET",
        "/deployments/{id}/schedules",
        200,
        lambda: api.deployment_schedules(dep["id"]),
        lambda b: b[0]["schedule"]["cron"] == "*/2 * * * *",
        "cron == */2 * * * *",
    )
    runs = add(
        "List recent flow runs",
        "POST",
        "/flow_runs/filter",
        200,
        lambda: api.flow_runs(limit=10),
        lambda b: isinstance(b, list) and len(b) > 0,
        "non-empty list",
    ).json()
    add(
        "Count completed flow runs",
        "POST",
        "/flow_runs/count",
        200,
        lambda: api.count_flow_runs(state_types=["COMPLETED"]),
        lambda b: isinstance(b, int) and b >= 1,
        "integer >= 1",
    )
    completed = next(r for r in runs if r["state_type"] == "COMPLETED")
    add(
        "Get one flow run by id",
        "GET",
        "/flow_runs/{id}",
        200,
        lambda: api.flow_run(completed["id"]),
        lambda b: b["id"] == completed["id"] and b["state_type"] == "COMPLETED",
        "same id, state COMPLETED",
    )
    family = api.run_family_ids(completed["id"])
    add(
        "List task runs of a run (incl. sub-flows)",
        "POST",
        "/task_runs/filter",
        200,
        lambda: api.task_runs(family),
        lambda b: len(b) >= 20,
        ">= 20 task runs",
    )
    add(
        "Get logs of a run",
        "POST",
        "/logs/filter",
        200,
        lambda: api.logs(family),
        lambda b: len(b) > 0,
        "non-empty list",
    )
    add(
        "Get latest run-report artifact",
        "GET",
        "/artifacts/{key}/latest",
        200,
        api.latest_artifact,
        lambda b: b["key"] == REPORT_KEY and b["type"] == "markdown",
        "key matches, type markdown",
    )
    if trigger:
        add(
            "Trigger a flow run via API",
            "POST",
            "/deployments/{id}/create_flow_run",
            201,
            lambda: api.create_flow_run(dep["id"], tags=["triggered-via-api"]),
            lambda b: b["deployment_id"] == dep["id"] and "triggered-via-api" in b["tags"],
            "run created for deployment",
        )
    add(
        "Unknown flow run id -> 404",
        "GET",
        "/flow_runs/{unknown id}",
        404,
        lambda: api.flow_run(UNKNOWN_ID),
        lambda b: "not found" in str(b).lower(),
        "detail: not found",
    )
    add(
        "Unknown artifact key -> 404",
        "GET",
        "/artifacts/{unknown key}/latest",
        404,
        lambda: api.latest_artifact("no-such-artifact"),
        lambda b: "not found" in str(b).lower(),
        "detail: not found",
    )
    add(
        "Invalid filter body -> 422",
        "POST",
        "/flow_runs/filter",
        422,
        lambda: api.raw("POST", "/flow_runs/filter", json={"limit": "abc"}),
        lambda b: "limit" in str(b),
        "error names field 'limit'",
    )
    add(
        "Invalid API key -> 401",
        "GET",
        "/flows/name/{flow}",
        401,
        bad_key_api.flow_by_name,
        body_desc="request rejected",
    )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Test the Prefect Cloud REST API")
    parser.add_argument(
        "--trigger", action="store_true", help="also create a flow run (checks 201 Created)"
    )
    args = parser.parse_args()

    url, key = load_credentials()
    with PrefectCloudAPI(url, key) as api, PrefectCloudAPI(url, "pnu_invalid_key") as bad:
        results = run_checks(api, bad, trigger=args.trigger)

    table = pd.DataFrame([asdict(r) for r in results])
    out = get_settings().outputs_dir / "api"
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "api_checks.csv", index=False)

    print(f"{'#':>2}  {'check':<42} {'method':<6} {'expected':>8} {'actual':>6} {'ms':>7}  result")
    for r in results:
        print(
            f"{r.number:>2}  {r.name:<42} {r.method:<6} {r.expected:>8} {r.actual:>6} "
            f"{r.ms:>7.1f}  {r.result}"
        )
    passed = sum(r.result == "PASS" for r in results)
    print(f"\n{passed}/{len(results)} passed. Results saved to {out / 'api_checks.csv'}")
    if passed != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
