"""3.1 Built-in API access: a thin client for Prefect Cloud's REST API.

Every application detail (flow, deployment, schedule, runs, task runs, logs, artifacts)
is read from Prefect Cloud's own REST API:

    base URL:  https://api.prefect.cloud/api/accounts/{account_id}/workspaces/{workspace_id}
    auth:      Authorization: Bearer <PREFECT_API_KEY>

Each method maps to one documented endpoint and returns the raw `httpx.Response`, so
callers can inspect the HTTP status code as well as the JSON body.
"""

from __future__ import annotations

import os
from typing import Any, Self

import httpx
from dotenv import load_dotenv

from hotel_dataops.config import PROJECT_ROOT

FLOW_NAME = "hotel-cancellation-pipeline"
DEPLOYMENT_NAME = "hotel-pipeline-every-2-min"
REPORT_KEY = "hotel-pipeline-run-report"
STARTED_STATES = ["RUNNING", "COMPLETED", "FAILED", "CRASHED", "CANCELLED"]

# Every endpoint this project uses: (method, path template, purpose).
ENDPOINTS: list[tuple[str, str, str]] = [
    ("GET", "/flows/name/{flow_name}", "Flow details: id, name, created"),
    (
        "GET",
        "/deployments/name/{flow_name}/{deployment_name}",
        "Deployment: status, paused, version, tags, concurrency limit, last polled",
    ),
    ("GET", "/deployments/{id}/schedules", "Schedule: cron expression, active"),
    ("POST", "/flow_runs/filter", "Recent runs with state, start time and duration"),
    ("POST", "/flow_runs/count", "Run statistics: runs per state"),
    ("GET", "/flow_runs/{id}", "One run in detail"),
    ("POST", "/task_runs/filter", "The task runs (pipeline steps) of a run"),
    ("POST", "/logs/filter", "Activity logs of a run"),
    ("GET", "/artifacts/{key}/latest", "Latest version of a published artifact (run report)"),
    ("POST", "/deployments/{id}/create_flow_run", "Trigger a run on demand (201 Created)"),
]


def load_credentials() -> tuple[str, str]:
    """Read PREFECT_API_URL and PREFECT_API_KEY from the environment or the project .env."""
    load_dotenv(PROJECT_ROOT / ".env")
    url, key = os.environ.get("PREFECT_API_URL"), os.environ.get("PREFECT_API_KEY")
    if not url or not key:
        raise RuntimeError("Set PREFECT_API_URL and PREFECT_API_KEY in .env (see .env.example)")
    if "api.prefect.cloud" not in url:
        raise RuntimeError(f"PREFECT_API_URL does not point at Prefect Cloud: {url}")
    return url.rstrip("/"), key


class PrefectCloudAPI:
    """Small wrapper over Prefect Cloud's REST API. Use as a context manager."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        if base_url is None or api_key is None:
            base_url, api_key = load_credentials()
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # --- Endpoints ---------------------------------------------------------------------

    def flow_by_name(self, flow_name: str = FLOW_NAME) -> httpx.Response:
        return self._client.get(f"/flows/name/{flow_name}")

    def deployment_by_name(
        self, flow_name: str = FLOW_NAME, deployment_name: str = DEPLOYMENT_NAME
    ) -> httpx.Response:
        return self._client.get(f"/deployments/name/{flow_name}/{deployment_name}")

    def deployment_schedules(self, deployment_id: str) -> httpx.Response:
        return self._client.get(f"/deployments/{deployment_id}/schedules")

    def flow_runs(
        self,
        *,
        flow_name: str = FLOW_NAME,
        limit: int = 10,
        parent_run_id: str | None = None,
        state_types: list[str] | None = None,
        sort: str = "START_TIME_DESC",
    ) -> httpx.Response:
        """Flow runs, newest first. By default only runs that have started; future
        scheduled runs have no start time and would otherwise sort first."""
        body: dict[str, Any] = {"sort": sort, "limit": limit}
        run_filter: dict[str, Any] = {}
        if parent_run_id:
            run_filter["parent_flow_run_id"] = {"any_": [parent_run_id]}
        else:
            body["flows"] = {"name": {"any_": [flow_name]}}
            run_filter["state"] = {"type": {"any_": state_types or STARTED_STATES}}
        body["flow_runs"] = run_filter
        return self._client.post("/flow_runs/filter", json=body)

    def count_flow_runs(
        self, *, flow_name: str = FLOW_NAME, state_types: list[str] | None = None
    ) -> httpx.Response:
        body: dict[str, Any] = {"flows": {"name": {"any_": [flow_name]}}}
        if state_types:
            body["flow_runs"] = {"state": {"type": {"any_": state_types}}}
        return self._client.post("/flow_runs/count", json=body)

    def flow_run(self, flow_run_id: str) -> httpx.Response:
        return self._client.get(f"/flow_runs/{flow_run_id}")

    def task_runs(self, flow_run_ids: list[str], limit: int = 100) -> httpx.Response:
        body = {
            "flow_runs": {"id": {"any_": flow_run_ids}},
            "sort": "EXPECTED_START_TIME_ASC",
            "limit": limit,
        }
        return self._client.post("/task_runs/filter", json=body)

    def logs(self, flow_run_ids: list[str], limit: int = 200) -> httpx.Response:
        body = {
            "logs": {"flow_run_id": {"any_": flow_run_ids}},
            "sort": "TIMESTAMP_ASC",
            "limit": limit,
        }
        return self._client.post("/logs/filter", json=body)

    def latest_artifact(self, key: str = REPORT_KEY) -> httpx.Response:
        return self._client.get(f"/artifacts/{key}/latest")

    def create_flow_run(self, deployment_id: str, tags: list[str] | None = None) -> httpx.Response:
        body = {"tags": tags or ["triggered-via-api"]}
        return self._client.post(f"/deployments/{deployment_id}/create_flow_run", json=body)

    def raw(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Any other call (used by the tests for error cases)."""
        return self._client.request(method, path, **kwargs)

    # --- Convenience -------------------------------------------------------------------

    def run_family_ids(self, flow_run_id: str) -> list[str]:
        """The parent run plus its sub-flow runs (pre-processing and EDA)."""
        response = self.flow_runs(parent_run_id=flow_run_id, limit=10)
        response.raise_for_status()
        return [flow_run_id] + [r["id"] for r in response.json()]
