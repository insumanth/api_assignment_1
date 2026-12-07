"""3.2 Display application details retrieved through Prefect Cloud's built-in REST API.

    uv run python -m hotel_dataops.api.show_app_details

Prints eight details (flow, deployment, schedule, recent runs, run statistics, task runs,
logs, latest run report) and saves every raw JSON response to outputs/api/ as evidence.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from hotel_dataops.api.prefect_client import PrefectCloudAPI
from hotel_dataops.config import get_settings

WIDTH = 92


def _local(ts: str | None) -> str:
    if not ts:
        return "-"
    return datetime.fromisoformat(ts).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _heading(n: int, title: str, method: str, path: str, status: int) -> None:
    print()
    print("=" * WIDTH)
    print(f"{n}. {title}")
    print(f"   {method} {path}  ->  HTTP {status}")
    print("-" * WIDTH)


def _kv(pairs: list[tuple[str, Any]]) -> None:
    for key, value in pairs:
        print(f"   {key:<22} {value}")


class Evidence:
    """Collects every response so the JSON can go in the report."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.items: dict[str, Any] = {}

    def keep(self, name: str, response: httpx.Response) -> Any:
        response.raise_for_status()
        body = response.json()
        self.items[name] = {
            "request": f"{response.request.method} {response.request.url.path.split('/workspaces/')[-1]}",
            "status": response.status_code,
            "body": body,
        }
        return body

    def save(self) -> Path:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for name, item in self.items.items():
            (self.out_dir / f"{name}.json").write_text(json.dumps(item, indent=2, default=str))
        return self.out_dir


def show(api: PrefectCloudAPI, out_dir: Path) -> dict[str, Any]:
    ev = Evidence(out_dir)
    summary: dict[str, Any] = {}

    flow = ev.keep("01_flow", r := api.flow_by_name())
    _heading(1, "Flow", "GET", "/flows/name/{name}", r.status_code)
    _kv([("name", flow["name"]), ("id", flow["id"]), ("created", _local(flow["created"]))])

    dep = ev.keep("02_deployment", r := api.deployment_by_name())
    _heading(2, "Deployment", "GET", "/deployments/name/{flow}/{deployment}", r.status_code)
    limit = (dep.get("global_concurrency_limit") or {}).get("limit")
    _kv(
        [
            ("name", dep["name"]),
            ("id", dep["id"]),
            ("status", dep.get("status")),
            ("paused", dep.get("paused")),
            ("version", dep.get("version")),
            ("tags", ", ".join(dep.get("tags") or [])),
            ("concurrency limit", limit),
            ("last polled", _local(dep.get("last_polled"))),
            ("entrypoint", dep.get("entrypoint")),
        ]
    )

    schedules = ev.keep("03_schedules", r := api.deployment_schedules(dep["id"]))
    _heading(3, "Schedule", "GET", "/deployments/{id}/schedules", r.status_code)
    for s in schedules:
        _kv(
            [
                ("cron", s["schedule"].get("cron")),
                ("timezone", s["schedule"].get("timezone") or "UTC"),
                ("active", s.get("active")),
                (
                    "meaning",
                    "every 2 minutes" if s["schedule"].get("cron") == "*/2 * * * *" else "",
                ),
            ]
        )

    runs = ev.keep("04_flow_runs", r := api.flow_runs(limit=10))
    _heading(4, "Recent flow runs (latest 10)", "POST", "/flow_runs/filter", r.status_code)
    print(f"   {'run name':<28} {'state':<11} {'started (local)':<20} {'seconds':>8}  trigger")
    for run in runs:
        trigger = "schedule" if "auto-scheduled" in (run.get("tags") or []) else "manual/API"
        secs = run.get("total_run_time") or 0
        print(
            f"   {run['name']:<28} {run['state_name']:<11} {_local(run.get('start_time')):<20} "
            f"{secs:>8.1f}  {trigger}"
        )

    counts = {}
    for label, states in [
        ("total", None),
        ("completed", ["COMPLETED"]),
        ("failed", ["FAILED"]),
        ("crashed", ["CRASHED"]),
        ("scheduled/pending", ["SCHEDULED", "PENDING"]),
        ("running", ["RUNNING"]),
    ]:
        counts[label] = ev.keep(
            f"05_count_{label.split('/')[0]}", r := api.count_flow_runs(state_types=states)
        )
    finished = counts["completed"] + counts["failed"] + counts["crashed"]
    rate = f"{counts['completed'] / finished:.1%}" if finished else "n/a"
    _heading(5, "Run statistics", "POST", "/flow_runs/count", r.status_code)
    _kv([*counts.items(), ("success rate", rate)])
    summary["run_counts"] = counts

    latest = next((x for x in runs if x["state_type"] == "COMPLETED"), None)
    if latest is None:
        print("\nNo completed run yet: details 6-8 need one.")
        ev.save()
        return summary
    family = api.run_family_ids(latest["id"])
    tasks = ev.keep("06_task_runs", r := api.task_runs(family))
    _heading(
        6,
        f"Task runs of the latest completed run ({latest['name']}, incl. sub-flows)",
        "POST",
        "/task_runs/filter",
        r.status_code,
    )
    print(f"   {len(tasks)} task runs")
    for t in tasks:
        name = t["name"].rsplit("-", 1)[0]
        print(f"   {name:<44} {t['state_name']:<10} {t.get('total_run_time') or 0:>6.2f}s")

    logs = ev.keep("07_logs", r := api.logs(family, limit=200))
    _heading(7, f"Logs of run {latest['name']}", "POST", "/logs/filter", r.status_code)
    print(f"   {len(logs)} log records; the last 8:")
    for log in logs[-8:]:
        print(f"   {_local(log['timestamp'])[11:]}  {log['name'][:28]:<28} {log['message'][:60]}")

    report = ev.keep("08_latest_run_report", r := api.latest_artifact())
    _heading(8, "Latest run report artifact", "GET", "/artifacts/{key}/latest", r.status_code)
    _kv(
        [
            ("key", report.get("key")),
            ("type", report.get("type")),
            ("produced by run", report.get("flow_run_id")),
            ("description", report.get("description")),
        ]
    )
    lines = [ln for ln in str(report.get("data", "")).splitlines() if ln.strip()][:8]
    for ln in lines:
        print(f"   | {ln[:84]}")

    path = ev.save()
    print("\n" + "=" * WIDTH)
    print(f"Saved {len(ev.items)} raw JSON responses to {path}")
    summary.update({"flow": flow["name"], "deployment": dep["name"], "latest_run": latest["name"]})
    return summary


def main() -> None:
    out_dir = get_settings().outputs_dir / "api"
    with PrefectCloudAPI() as api:
        print(f"Prefect Cloud API: {api.base_url.split('/accounts/')[0]}/accounts/…/workspaces/…")
        show(api, out_dir)


if __name__ == "__main__":
    main()
