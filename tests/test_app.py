"""Tests for the FastAPI service. Prefect Cloud is replaced by a fake HTTP transport and
the pipeline outputs are produced from the synthetic dataset in a temp directory."""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from hotel_dataops import config
from hotel_dataops.api import app as app_module
from hotel_dataops.api.prefect_client import PrefectCloudAPI
from hotel_dataops.pipeline import eda, model, preprocess

BASE = "https://api.prefect.cloud/api/accounts/acc/workspaces/ws"
RUN = {
    "id": "run-1",
    "name": "pipeline-20261208-100000",
    "state_name": "Completed",
    "state_type": "COMPLETED",
    "start_time": "2026-12-08T04:30:00Z",
    "total_run_time": 30.5,
    "tags": ["auto-scheduled"],
}


def fake_prefect(request: httpx.Request) -> httpx.Response:
    path = request.url.path.split("/workspaces/ws")[-1]
    body = json.loads(request.content) if request.content else {}
    if path.startswith("/deployments/name/"):
        return httpx.Response(
            200,
            json={
                "id": "dep-1",
                "name": "hotel-pipeline-every-2-min",
                "status": "READY",
                "paused": False,
                "version": "0.1.0",
                "last_polled": "2026-12-08T04:31:00Z",
                "global_concurrency_limit": {"limit": 1},
            },
        )
    if path == "/deployments/dep-1/schedules":
        return httpx.Response(200, json=[{"schedule": {"cron": "*/2 * * * *"}, "active": True}])
    if path == "/deployments/dep-1/create_flow_run":
        return httpx.Response(201, json={**RUN, "id": "run-2", "state_name": "Scheduled"})
    if path == "/flow_runs/filter":
        flow_runs = body.get("flow_runs", {})
        if "parent_flow_run_id" in flow_runs:
            return httpx.Response(200, json=[{"id": "sub-1"}])
        if flow_runs.get("state", {}).get("type", {}).get("any_") == ["SCHEDULED"]:
            return httpx.Response(200, json=[{"expected_start_time": "2026-12-08T04:32:00Z"}])
        return httpx.Response(200, json=[RUN])
    if path == "/flow_runs/count":
        return httpx.Response(200, json=3)
    if path == "/flow_runs/run-1":
        return httpx.Response(200, json=RUN)
    if path.startswith("/flow_runs/"):
        return httpx.Response(404, json={"detail": "Flow run not found"})
    if path == "/task_runs/filter":
        task = {"name": "1.3.1 Convert data types-abc", "state_name": "Completed"}
        return httpx.Response(200, json=[{**task, "total_run_time": 0.05}])
    if path.endswith("/latest"):
        return httpx.Response(200, json={"key": "hotel-pipeline-run-report", "data": "# Report"})
    return httpx.Response(404, json={"detail": "not mocked"})


@pytest.fixture(scope="module")
def outputs(tmp_path_factory, synthetic_raw) -> Path:
    out = tmp_path_factory.mktemp("outputs")
    pre = preprocess.run_preprocessing(synthetic_raw)
    preprocess.save_outputs(pre, out / "processed", out / "preprocessing")
    eda.save_tables(eda.run_eda(pre.clean), out / "eda")
    model.save_model(model.train_and_evaluate(pre.clean, n_estimators=20), out / "models")
    return out


@pytest.fixture
def client(outputs: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OUTPUTS_DIR", str(outputs))
    config.get_settings.cache_clear()
    app_module._cache.clear()

    def override():
        with PrefectCloudAPI(BASE, "pnu_test", transport=httpx.MockTransport(fake_prefect)) as api:
            yield api

    app_module.app.dependency_overrides[app_module.get_prefect] = override
    yield TestClient(app_module.app)
    app_module.app.dependency_overrides.clear()
    config.get_settings.cache_clear()


def test_dashboard_and_docs_are_served(client: TestClient) -> None:
    assert "Hotel Booking Cancellation Pipeline" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/docs").status_code == 200
    assert "/api/predict" in client.get("/openapi.json").json()["paths"]


def test_health_and_application(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["model_available"] is True
    info = client.get("/api/application").json()
    assert info["orchestration"]["schedule"].startswith("*/2")
    assert {e["path"] for e in info["endpoints"]} >= {"/api/pipeline/status", "/api/predict"}


def test_pipeline_status_comes_from_prefect_cloud(client: TestClient) -> None:
    body = client.get("/api/pipeline/status").json()
    assert body["deployment"]["schedule"] == ["*/2 * * * *"]
    assert body["deployment"]["concurrency_limit"] == 1
    assert body["latest_run"]["state"] == "Completed"
    assert body["latest_run"]["trigger"] == "schedule"
    assert body["latest_completed_run"]["id"] == "run-1"
    assert body["next_run_expected"] == "2026-12-08T04:32:00Z"
    assert body["success_rate"] == pytest.approx(1 / 3, abs=1e-3)
    assert body["deployment"]["prefect_ui"].startswith("https://app.prefect.cloud/account/acc/")


def test_history_stages_and_report(client: TestClient) -> None:
    assert client.get("/api/pipeline/history?limit=5").json()[0]["name"] == RUN["name"]
    stages = client.get("/api/pipeline/runs/run-1/stages").json()
    assert stages[0]["stage"] == "1.3.1 Convert data types"
    assert client.get("/api/pipeline/runs/unknown/stages").status_code == 404
    assert client.get("/api/report/latest").json()["markdown"] == "# Report"


def test_trigger_returns_202(client: TestClient) -> None:
    response = client.post("/api/pipeline/trigger")
    assert response.status_code == 202
    assert response.json()["flow_run_id"] == "run-2"


def test_results_endpoints_read_pipeline_outputs(client: TestClient) -> None:
    data = client.get("/api/dataset/summary").json()
    assert data["rows_raw"] == 600 and data["rows_clean"] > 0
    assert all(c["passed"] for c in data["quality_checks"])
    e = client.get("/api/eda/summary").json()
    assert len(e["top_features"]) == 10
    m = client.get("/api/model/metrics").json()
    assert m["selected_model"] in {"Logistic Regression", "Random Forest"}


def test_predict_returns_probability_and_validates_input(client: TestClient) -> None:
    ok = client.post("/api/predict", json={"lead_time": 300, "deposit_type": "Non Refund"})
    assert ok.status_code == 200
    body = ok.json()
    assert 0 <= body["cancellation_probability"] <= 1
    assert body["risk_band"] in {"low", "medium", "high"}
    bad = client.post("/api/predict", json={"lead_time": -5, "hotel": "Motel"})
    assert bad.status_code == 422
    fields = {err["loc"][-1] for err in bad.json()["detail"]}
    assert {"lead_time", "hotel"} <= fields


def test_missing_outputs_give_404(client: TestClient, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OUTPUTS_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    assert client.get("/api/dataset/summary").status_code == 404
    assert client.get("/api/model/metrics").status_code == 404
