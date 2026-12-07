"""End-to-end test of the Prefect flow on a temporary local Prefect server.

The test harness points Prefect at a throwaway local API, so nothing is sent to
Prefect Cloud. The download is replaced by the synthetic dataset.
"""

from pathlib import Path

import pytest
from prefect.client.orchestration import get_client
from prefect.client.schemas.filters import ArtifactFilter, ArtifactFilterKey
from prefect.settings import PREFECT_API_URL
from prefect.testing.utilities import prefect_test_harness

from hotel_dataops import config
from hotel_dataops.flows import pipeline_flow
from hotel_dataops.pipeline import ingest


@pytest.fixture
def isolated_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synthetic_raw):
    """Send data, outputs and logs to a temp dir and serve the synthetic CSV."""
    for var, sub in [("DATA_DIR", "data"), ("OUTPUTS_DIR", "outputs"), ("LOGS_DIR", "logs")]:
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("MIN_ROWS", "100")
    config.get_settings.cache_clear()

    def fake_download(url, dest, **kwargs):
        dest.parent.mkdir(parents=True, exist_ok=True)
        synthetic_raw.to_csv(dest, index=False)
        return 1

    monkeypatch.setattr(ingest, "download_csv", fake_download)
    yield tmp_path
    config.get_settings.cache_clear()


def test_pipeline_flow_runs_end_to_end(isolated_project: Path) -> None:
    with prefect_test_harness():
        assert PREFECT_API_URL.value().startswith("http://127.0.0.1")  # never Prefect Cloud
        result = pipeline_flow.hotel_pipeline(n_estimators=10)

        assert result["rows_raw"] == 600
        assert 0 < result["rows_clean"] <= 600
        assert result["selected"] in {"Logistic Regression", "Random Forest"}

        with get_client(sync_client=True) as client:
            runs = client.read_flow_runs()
            names = {r.name.split("-")[0] for r in runs}
            assert {"pipeline", "preprocessing", "eda"} <= names  # parent + two sub-flows
            assert all(r.state.is_completed() for r in runs)

            task_runs = client.read_task_runs()
            task_names = {t.name.rsplit("-", 1)[0] for t in task_runs}
            for expected in [
                "1.2 Ingest data",
                "1.3.1 Convert data types",
                "1.3.7 Impute missing values",
                "1.3.11 Normalise",
                "1.4.1 Correlation coefficients",
                "1.4.8 Feature importance",
                "1.4.9 Draw charts",
                "Train and evaluate model",
                "Publish run report",
            ]:
                assert expected in task_names, expected
            assert len(task_runs) >= 25

            report = client.read_artifacts(
                artifact_filter=ArtifactFilter(
                    key=ArtifactFilterKey(any_=[pipeline_flow.REPORT_KEY])
                )
            )
            assert report and "row ledger" in report[0].data

    log_file = isolated_project / "logs" / "pipeline.log"
    text = log_file.read_text()
    assert "hotel_dataops.pipeline.preprocess" in text and "Finished in state" in text

    charts = list((isolated_project / "outputs" / "charts").glob("*.png"))
    assert len(charts) == 14
    outputs = isolated_project / "outputs"
    assert (outputs / "models" / "metrics.json").exists()
    assert (outputs / "preprocessing" / "row_ledger.csv").exists()
    assert (outputs / "eda" / "feature_importance.csv").exists()
