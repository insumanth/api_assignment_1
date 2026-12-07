"""Unit tests for the Prefect Cloud API client and the Postman collection (no network)."""

import json
from pathlib import Path

import httpx
import pytest

from hotel_dataops.api import prefect_client
from hotel_dataops.api.prefect_client import PrefectCloudAPI

BASE = "https://api.prefect.cloud/api/accounts/acc/workspaces/ws"
POSTMAN = Path(__file__).parents[1] / "postman"


def recording_api() -> tuple[PrefectCloudAPI, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/flow_runs/filter"):
            return httpx.Response(200, json=[{"id": "child-1"}, {"id": "child-2"}])
        return httpx.Response(200, json={"ok": True})

    return PrefectCloudAPI(BASE, "pnu_test", transport=httpx.MockTransport(handler)), seen


def test_every_call_sends_bearer_key_to_the_workspace_url() -> None:
    api, seen = recording_api()
    api.flow_by_name()
    api.deployment_by_name()
    api.latest_artifact()
    assert [r.url.path.split("/ws")[-1] for r in seen] == [
        "/flows/name/hotel-cancellation-pipeline",
        "/deployments/name/hotel-cancellation-pipeline/hotel-pipeline-every-2-min",
        "/artifacts/hotel-pipeline-run-report/latest",
    ]
    assert all(r.headers["Authorization"] == "Bearer pnu_test" for r in seen)


def test_recent_runs_exclude_future_scheduled_runs() -> None:
    api, seen = recording_api()
    api.flow_runs(limit=5)
    body = json.loads(seen[0].content)
    assert body["flows"]["name"]["any_"] == ["hotel-cancellation-pipeline"]
    assert "SCHEDULED" not in body["flow_runs"]["state"]["type"]["any_"]
    assert body["sort"] == "START_TIME_DESC" and body["limit"] == 5


def test_run_family_includes_sub_flows() -> None:
    api, seen = recording_api()
    assert api.run_family_ids("parent") == ["parent", "child-1", "child-2"]
    body = json.loads(seen[0].content)
    assert body["flow_runs"]["parent_flow_run_id"]["any_"] == ["parent"]


def test_create_flow_run_posts_tags() -> None:
    api, seen = recording_api()
    api.create_flow_run("dep-1", tags=["triggered-via-api"])
    assert seen[0].method == "POST"
    assert seen[0].url.path.endswith("/deployments/dep-1/create_flow_run")
    assert json.loads(seen[0].content) == {"tags": ["triggered-via-api"]}


def test_credentials_must_point_at_prefect_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prefect_client, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("PREFECT_API_URL", "http://127.0.0.1:4200/api")
    monkeypatch.setenv("PREFECT_API_KEY", "pnu_x")
    with pytest.raises(RuntimeError, match="Prefect Cloud"):
        prefect_client.load_credentials()


def test_postman_collection_covers_all_status_codes() -> None:
    collection = json.loads(
        (POSTMAN / "hotel-dataops-prefect-cloud.postman_collection.json").read_text()
    )
    requests = [item for folder in collection["item"] for item in folder["item"]]
    assert len(requests) == 15
    scripts = "\n".join(
        line
        for r in requests
        for e in r["event"]
        if e["listen"] == "test"
        for line in e["script"]["exec"]
    )
    for code in (200, 201, 401, 404, 422):
        assert f"to.have.status({code})" in scripts
    assert collection["auth"]["bearer"][0]["value"] == "{{apiKey}}"


def test_postman_environment_holds_no_secrets() -> None:
    env = json.loads((POSTMAN / "prefect-cloud.postman_environment.json").read_text())
    values = {v["key"]: v for v in env["values"]}
    assert values["apiKey"]["value"] == "" and values["apiKey"]["type"] == "secret"
    assert "<ACCOUNT_ID>" in values["baseUrl"]["value"]
