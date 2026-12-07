"""FastAPI service and dashboard for the hotel-cancellation application.

    uv run uvicorn hotel_dataops.api.app:app --port 8000
    open http://127.0.0.1:8000        (dashboard)
    open http://127.0.0.1:8000/docs   (Swagger / OpenAPI)

Pipeline status and history come live from Prefect Cloud's built-in REST API (through
`PrefectCloudAPI`); dataset, EDA and model results come from the files the scheduled
pipeline writes to outputs/; predictions use the saved model.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from hotel_dataops import __version__
from hotel_dataops.api.prefect_client import (
    DEPLOYMENT_NAME,
    FLOW_NAME,
    REPORT_KEY,
    PrefectCloudAPI,
)
from hotel_dataops.config import KAGGLE_URL, get_settings
from hotel_dataops.pipeline import model as model_lib
from hotel_dataops.pipeline.preprocess import MONTHS

STATIC_DIR = Path(__file__).parent / "static"
CACHE_SECONDS = 10.0

app = FastAPI(
    title="Hotel Cancellation DataOps API",
    version=__version__,
    description=(
        "REST API and dashboard for the hotel booking cancellation pipeline. Pipeline "
        "status and run history are read live from Prefect Cloud's built-in REST API; "
        "dataset, EDA and model results come from the latest scheduled run."
    ),
    openapi_tags=[
        {"name": "Application", "description": "Application details and health"},
        {"name": "Pipeline", "description": "Live status from Prefect Cloud"},
        {"name": "Results", "description": "Outputs of the latest pipeline run"},
        {"name": "Model", "description": "Cancellation model metrics and predictions"},
    ],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount(
    "/charts",
    StaticFiles(directory=get_settings().outputs_dir / "charts", check_dir=False),
    name="charts",
)


# --- Dependencies and helpers -----------------------------------------------------------


def get_prefect() -> Iterator[PrefectCloudAPI]:
    """Prefect Cloud client; 503 if credentials are not configured."""
    try:
        api = PrefectCloudAPI()
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    with api:
        yield api


Prefect = Annotated[PrefectCloudAPI, Depends(get_prefect)]
_cache: dict[str, tuple[float, Any]] = {}


def _cached(key: str, producer) -> Any:
    """Keep Prefect Cloud answers for a few seconds so the dashboard's polling stays light."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = producer()
    _cache[key] = (time.monotonic(), value)
    return value


def _ok(response) -> Any:
    if response.status_code >= 400:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Prefect Cloud returned {response.status_code} for {response.request.url.path}",
        )
    return response.json()


def _outputs() -> Path:
    return get_settings().outputs_dir


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"{path.name} not found: run the pipeline first"
        )
    return pd.read_csv(path)


def _records(df: pd.DataFrame) -> list[dict]:
    return json.loads(df.to_json(orient="records"))


def _run_summary(run: dict) -> dict:
    return {
        "id": run["id"],
        "name": run["name"],
        "state": run["state_name"],
        "start_time": run.get("start_time"),
        "duration_seconds": round(run.get("total_run_time") or 0, 1),
        "trigger": "schedule" if "auto-scheduled" in (run.get("tags") or []) else "manual/API",
    }


def _prefect_ui_url(api: PrefectCloudAPI, deployment_id: str) -> str:
    acc_ws = api.base_url.split("/api/accounts/")[-1].replace("/workspaces/", "/workspace/")
    return f"https://app.prefect.cloud/account/{acc_ws}/deployments/deployment/{deployment_id}"


# --- Application -------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health", tags=["Application"], summary="Health check")
def health() -> dict:
    model_file = _outputs() / "models" / "cancellation_model.joblib"
    return {
        "status": "ok",
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "version": __version__,
        "model_available": model_file.exists(),
    }


@app.get("/api/application", tags=["Application"], summary="Application details")
def application() -> dict:
    return {
        "application": "Hotel Booking Cancellation - Cloud DataOps & API Platform",
        "version": __version__,
        "business_problem": "Predict and explain which hotel bookings will be cancelled",
        "dataset": {
            "name": "Hotel Booking Demand (Antonio, de Almeida & Nunes, 2019)",
            "repository": KAGGLE_URL,
            "download_url": get_settings().dataset_url,
        },
        "orchestration": {
            "tool": "Prefect 3 + Prefect Cloud",
            "flow": FLOW_NAME,
            "deployment": DEPLOYMENT_NAME,
            "schedule": "*/2 * * * * (every 2 minutes)",
        },
        "tech_stack": {
            "language": "Python 3.14",
            "data": "pandas, NumPy, SciPy",
            "ml": "scikit-learn (Logistic Regression, Random Forest)",
            "charts": "Matplotlib",
            "api": "FastAPI + Uvicorn + Pydantic",
            "api_testing": "Postman + Python client",
        },
        "endpoints": [
            {"method": ",".join(sorted(r.methods)), "path": r.path, "summary": r.summary}
            for r in app.routes
            if getattr(r, "include_in_schema", False) and r.path.startswith("/api")
        ],
    }


# --- Pipeline (live from Prefect Cloud) ------------------------------------------------


@app.get("/api/pipeline/status", tags=["Pipeline"], summary="Deployment, schedule, latest run")
def pipeline_status(api: Prefect) -> dict:
    def produce() -> dict:
        dep = _ok(api.deployment_by_name())
        schedules = _ok(api.deployment_schedules(dep["id"]))
        latest = _ok(api.flow_runs(limit=1))
        completed = _ok(api.flow_runs(limit=1, state_types=["COMPLETED"]))
        upcoming = _ok(
            api.flow_runs(limit=1, state_types=["SCHEDULED"], sort="EXPECTED_START_TIME_ASC")
        )
        counts = {
            s.lower(): _ok(api.count_flow_runs(state_types=[s]))
            for s in ["COMPLETED", "FAILED", "CRASHED"]
        }
        finished = sum(counts.values())
        return {
            "deployment": {
                "name": dep["name"],
                "status": dep.get("status"),
                "paused": dep.get("paused"),
                "version": dep.get("version"),
                "last_polled": dep.get("last_polled"),
                "concurrency_limit": (dep.get("global_concurrency_limit") or {}).get("limit"),
                "schedule": [s["schedule"].get("cron") for s in schedules],
                "prefect_ui": _prefect_ui_url(api, dep["id"]),
            },
            "latest_run": _run_summary(latest[0]) if latest else None,
            "latest_completed_run": _run_summary(completed[0]) if completed else None,
            "next_run_expected": upcoming[0]["expected_start_time"] if upcoming else None,
            "run_counts": counts,
            "success_rate": round(counts["completed"] / finished, 4) if finished else None,
        }

    return _cached("status", produce)


@app.get("/api/pipeline/history", tags=["Pipeline"], summary="Recent pipeline runs")
def pipeline_history(api: Prefect, limit: Annotated[int, Query(ge=1, le=50)] = 10) -> list[dict]:
    runs = _cached(f"history-{limit}", lambda: _ok(api.flow_runs(limit=limit)))
    return [_run_summary(r) for r in runs]


@app.get(
    "/api/pipeline/runs/{run_id}/stages",
    tags=["Pipeline"],
    summary="Status of each stage (task run) of a run",
)
def run_stages(run_id: str, api: Prefect) -> list[dict]:
    run = api.flow_run(run_id)
    if run.status_code == 404:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Flow run {run_id} not found")
    _ok(run)
    tasks = _ok(api.task_runs(api.run_family_ids(run_id)))
    return [
        {
            "stage": t["name"].rsplit("-", 1)[0],
            "state": t["state_name"],
            "start_time": t.get("start_time"),
            "duration_seconds": round(t.get("total_run_time") or 0, 2),
        }
        for t in tasks
    ]


@app.post(
    "/api/pipeline/trigger",
    tags=["Pipeline"],
    summary="Start a pipeline run now",
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_pipeline(api: Prefect) -> dict:
    dep = _ok(api.deployment_by_name())
    run = _ok(api.create_flow_run(dep["id"], tags=["triggered-via-dashboard"]))
    _cache.clear()
    return {
        "message": "Run created in Prefect Cloud; it starts when the serve process picks it up",
        "flow_run_id": run["id"],
        "flow_run_name": run["name"],
        "state": run["state_name"],
        "deployment_paused": dep.get("paused"),
    }


# --- Results of the latest run ---------------------------------------------------------


@app.get("/api/dataset/summary", tags=["Results"], summary="Ingestion and 1.3 pre-processing")
def dataset_summary() -> dict:
    pre = _outputs() / "preprocessing"
    summary_file = pre / "summary.json"
    if not summary_file.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No pre-processing results yet")
    summary = json.loads(summary_file.read_text())
    return {
        "rows_raw": summary["rows_raw"],
        "rows_clean": summary["rows_clean"],
        "columns_clean": summary["columns_clean"],
        "cancellation_rate": summary["cancellation_rate"],
        "row_ledger": _records(_read_csv(pre / "row_ledger.csv").drop(columns="rule")),
        "missing_values_raw": _records(_read_csv(pre / "missing_values_raw.csv")),
        "imputation": _records(_read_csv(pre / "imputation.csv").drop(columns="reason")),
        "quality_checks": _records(_read_csv(pre / "quality_checks.csv")),
        "updated": datetime.fromtimestamp(summary_file.stat().st_mtime, UTC).isoformat(
            timespec="seconds"
        ),
    }


@app.get("/api/eda/summary", tags=["Results"], summary="1.4 EDA highlights and charts")
def eda_summary() -> dict:
    out = _outputs()
    eda_dir = out / "eda"
    importance = _read_csv(eda_dir / "feature_importance.csv")
    charts = sorted(p.name for p in (out / "charts").glob("*.png"))
    return {
        "correlation_with_target": _records(_read_csv(eda_dir / "correlation_with_target.csv")),
        "categorical_vs_target": _records(
            _read_csv(eda_dir / "categorical_vs_target.csv").drop(columns="p_value")
        ),
        "binning": _records(_read_csv(eda_dir / "binning.csv")),
        "top_features": _records(
            importance[["feature", "rf_importance", "permutation_auc_drop", "mutual_info"]].head(10)
        ),
        "charts": [{"name": c, "url": f"/charts/{c}"} for c in charts],
    }


# --- Model --------------------------------------------------------------------------------


@app.get("/api/model/metrics", tags=["Model"], summary="Model comparison and selection")
def model_metrics() -> dict:
    path = _outputs() / "models" / "metrics.json"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No trained model yet")
    return json.loads(path.read_text())


@lru_cache(maxsize=2)
def _load_model(path: str, mtime: float):
    return model_lib.load_model(Path(path).parent)


class BookingRequest(BaseModel):
    """A booking as known at booking time (the model never sees the outcome)."""

    hotel: Literal["City Hotel", "Resort Hotel"] = "City Hotel"
    lead_time: int = Field(90, ge=0, le=800, description="Days between booking and arrival")
    arrival_date_month: Literal[tuple(MONTHS)] = "August"  # type: ignore[valid-type]
    stays_in_weekend_nights: int = Field(1, ge=0, le=30)
    stays_in_week_nights: int = Field(3, ge=0, le=60)
    adults: int = Field(2, ge=0, le=10)
    children: int = Field(0, ge=0, le=10)
    babies: int = Field(0, ge=0, le=10)
    meal: Literal["BB", "HB", "FB", "SC", "Undefined"] = "BB"
    country: str = Field("PRT", min_length=2, max_length=10, description="ISO-3 code")
    market_segment: Literal[
        "Online TA",
        "Offline TA/TO",
        "Direct",
        "Groups",
        "Corporate",
        "Complementary",
        "Aviation",
    ] = "Online TA"
    distribution_channel: Literal["TA/TO", "Direct", "Corporate", "GDS"] = "TA/TO"
    is_repeated_guest: Literal[0, 1] = 0
    previous_cancellations: int = Field(0, ge=0, le=30)
    previous_bookings_not_canceled: int = Field(0, ge=0, le=80)
    reserved_room_type: Literal["A", "B", "C", "D", "E", "F", "G", "H", "L", "P"] = "A"
    deposit_type: Literal["No Deposit", "Non Refund", "Refundable"] = "No Deposit"
    agent: int = Field(9, ge=0, description="Travel agent ID; 0 = no agent")
    has_company: Literal[0, 1] = 0
    days_in_waiting_list: int = Field(0, ge=0, le=400)
    customer_type: Literal["Transient", "Transient-Party", "Contract", "Group"] = "Transient"
    adr: float = Field(110.0, ge=0, le=1000, description="Average daily rate")
    required_car_parking_spaces: int = Field(0, ge=0, le=8)
    total_of_special_requests: int = Field(0, ge=0, le=5)
    block_size: int = Field(1, ge=1, le=200, description="Identical bookings in the same block")


class PredictionResponse(BaseModel):
    cancellation_probability: float
    predicted_cancelled: bool
    risk_band: Literal["low", "medium", "high"]
    threshold: float
    model: str


@app.post(
    "/api/predict",
    tags=["Model"],
    summary="Cancellation probability for one booking",
    response_model=PredictionResponse,
)
def predict(booking: BookingRequest) -> PredictionResponse:
    models_dir = _outputs() / "models"
    model_file = models_dir / "cancellation_model.joblib"
    if not model_file.exists():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "No trained model yet")
    record = booking.model_dump()
    record["total_nights"] = record["stays_in_weekend_nights"] + record["stays_in_week_nights"]
    record["total_guests"] = record["adults"] + record["children"] + record["babies"]
    record["has_agent"] = int(record["agent"] > 0)
    pipe = _load_model(str(model_file), model_file.stat().st_mtime)
    probability = model_lib.predict(pipe, [record])[0]
    selected = json.loads((models_dir / "metrics.json").read_text())["selected_model"]
    threshold = 0.5
    band = "high" if probability >= 0.6 else "medium" if probability >= 0.3 else "low"
    return PredictionResponse(
        cancellation_probability=probability,
        predicted_cancelled=probability >= threshold,
        risk_band=band,
        threshold=threshold,
        model=selected,
    )


@app.get("/api/report/latest", tags=["Results"], summary="Latest run report from Prefect Cloud")
def latest_report(api: Prefect) -> dict:
    artifact = _ok(api.latest_artifact(REPORT_KEY))
    return {
        "key": artifact["key"],
        "flow_run_id": artifact.get("flow_run_id"),
        "markdown": artifact.get("data"),
    }
