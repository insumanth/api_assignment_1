"""1.5 DataOps: the Prefect workflow that automates ingestion (1.2), pre-processing (1.3),
EDA (1.4) and model training, with every step logged and published to Prefect Cloud.

Structure (one parent flow, two sub-flows, one task per step):

    hotel-cancellation-pipeline
    ├── 1.2 Ingest data                       (task)
    ├── hotel-preprocessing-1-3               (sub-flow: 11 step tasks + publish task)
    ├── hotel-eda-1-4                         (sub-flow: 8 step tasks + charts + publish task)
    ├── Train and evaluate model              (task)
    └── Publish run report                    (task, markdown artifact)

Sub-flows receive file paths, not DataFrames, because Prefect records flow parameters
in the API. The stages hand data to each other through `data/raw` and `data/processed`.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import pandas as pd
from prefect import flow, get_run_logger, task
from prefect.artifacts import create_markdown_artifact, create_table_artifact
from prefect.cache_policies import NO_CACHE
from prefect.context import FlowRunContext, TaskRunContext
from prefect.logging.handlers import APILogHandler
from prefect.runtime import flow_run

from hotel_dataops import __version__
from hotel_dataops.config import get_settings
from hotel_dataops.pipeline import charts, eda, ingest, model, preprocess

FLOW_NAME = "hotel-cancellation-pipeline"
PREPROCESSING_FLOW_NAME = "hotel-preprocessing-1-3"
EDA_FLOW_NAME = "hotel-eda-1-4"
DEPLOYMENT_NAME = "hotel-pipeline-every-2-min"
REPORT_KEY = "hotel-pipeline-run-report"
CRON = "*/2 * * * *"
TAGS = ["hotel-cancellation", "dataops", "assignment-1"]

MAX_ARTIFACT_ROWS = 60


# --- Helpers ---------------------------------------------------------------------------


class RunLogHandler(APILogHandler):
    """Prefect's API log handler, but silent for records logged outside a flow/task run
    (for example when the pipeline modules are used directly or in tests)."""

    def emit(self, record: logging.LogRecord) -> None:
        if FlowRunContext.get() is None and TaskRunContext.get() is None:
            return
        super().emit(record)


def configure_logging(log_dir: Path | None = None) -> Path:
    """Send pipeline logs to Prefect Cloud and to logs/pipeline.log (rotating, 3 x 5 MB).

    Called at the start of every flow run, because scheduled runs execute in a fresh
    subprocess: logger levels and handlers set in the serving process do not carry over.
    """
    log_dir = log_dir or get_settings().logs_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "pipeline.log"
    file_handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s")
    )
    for name in ("hotel_dataops", "prefect.flow_runs", "prefect.task_runs"):
        lg = logging.getLogger(name)
        if not any(getattr(h, "baseFilename", None) == str(path) for h in lg.handlers):
            lg.addHandler(file_handler)
        lg.setLevel(logging.INFO)
    pipeline_logger = logging.getLogger("hotel_dataops")
    if not any(isinstance(h, APILogHandler) for h in pipeline_logger.handlers):
        pipeline_logger.addHandler(RunLogHandler())  # step logs appear in the Cloud run logs
    return path


def prefect_runner(name: str, fn, *args: Any, **kwargs: Any) -> Any:
    """Execute one pipeline step as a named Prefect task (no caching: data changes)."""
    return task(name=name, cache_policy=NO_CACHE)(fn)(*args, **kwargs)


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """JSON-safe rows for a table artifact (NaN -> null, numpy types -> Python)."""
    out = df.head(MAX_ARTIFACT_ROWS).copy()
    for col in out.select_dtypes(include="float").columns:
        out[col] = out[col].round(4)
    return json.loads(out.to_json(orient="records", date_format="iso"))


def publish_table(key: str, df: pd.DataFrame, description: str) -> None:
    create_table_artifact(table=_records(df), key=key, description=description)


def _run_name(prefix: str):
    return lambda: f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}"


# --- 1.2 Ingestion ---------------------------------------------------------------------


@task(name="1.2 Ingest data", cache_policy=NO_CACHE)
def ingest_data(url: str) -> dict[str, Any]:
    """Download (3 attempts, cache fallback) and validate; publish source metadata."""
    log = get_run_logger()
    _, meta = ingest.ingest(url)
    info = meta.as_dict()
    checks = pd.DataFrame(info.pop("checks"))
    publish_table(
        "ingestion-metadata",
        pd.DataFrame({"item": list(info), "value": [str(v) for v in info.values()]}),
        "1.2 Source, size, checksum and timing of the ingested dataset",
    )
    publish_table("ingestion-validation", checks, "1.2 Schema and size checks on the raw data")
    log.info(
        "Ingested %s rows x %d columns from %s (%d attempt(s), %.2fs)",
        f"{meta.rows:,}",
        meta.columns,
        meta.loaded_from,
        meta.download_attempts,
        meta.duration_seconds,
    )
    return {"raw_path": meta.local_path, "rows": meta.rows, "columns": meta.columns}


# --- 1.3 Pre-processing sub-flow -------------------------------------------------------

PREPROCESSING_ARTIFACTS = {
    "data_types_conversion": ("pre-data-types", "1.3 Raw vs converted data type per column"),
    "summary_numeric_raw": ("pre-summary-numeric", "1.3 Summary statistics, numeric (raw)"),
    "summary_categorical_raw": (
        "pre-summary-categorical",
        "1.3 Summary statistics, categorical (raw)",
    ),
    "missing_values_raw": ("pre-missing-values", "1.3 Missing values per column (raw)"),
    "imputation": ("pre-imputation", "1.3 Imputation strategy and values filled per column"),
    "leakage_removed": ("pre-leakage-removed", "1.3 Columns removed as target leakage"),
    "block_size_raw": ("pre-block-size", "1.3 Booking blocks and their cancellation rate"),
    "normalisation": ("pre-normalisation", "1.3 Min-Max normalisation: ranges before/after"),
}


@task(name="1.3.12 Publish pre-processing artifacts", cache_policy=NO_CACHE)
def publish_preprocessing(result: preprocess.PreprocessResult) -> int:
    for table, (key, description) in PREPROCESSING_ARTIFACTS.items():
        publish_table(key, result.tables[table], description)
    publish_table("pre-row-ledger", result.ledger_table(), "1.3 Rows before/after every step")
    publish_table("pre-quality-checks", result.checks_table(), "1.3 Quality gate results")
    count = len(PREPROCESSING_ARTIFACTS) + 2
    get_run_logger().info("Published %d pre-processing table artifacts", count)
    return count


@flow(name=PREPROCESSING_FLOW_NAME, flow_run_name=_run_name("preprocessing"), log_prints=True)
def preprocessing_workflow(raw_path: str, processed_dir: str) -> preprocess.PreprocessResult:
    """1.3: data types, summary statistics, missing values, imputation, cleaning, normalisation."""
    raw = ingest.read_raw(Path(raw_path))
    result = preprocess.run_preprocessing(raw, runner=prefect_runner)
    out = Path(processed_dir)
    out.mkdir(parents=True, exist_ok=True)
    result.clean.to_pickle(out / "hotels_clean.pkl")  # keeps dtypes for the EDA hand-off
    # Clean/normalised CSVs + every 1.3 table, read by the FastAPI dashboard
    preprocess.save_outputs(result, out, get_settings().outputs_dir / "preprocessing")
    publish_preprocessing(result)
    return result


# --- 1.4 EDA sub-flow ------------------------------------------------------------------

EDA_ARTIFACTS = {
    "correlation_with_target": ("eda-correlation-with-target", "1.4 Pearson/Spearman vs target"),
    "strongest_feature_pairs": ("eda-strongest-pairs", "1.4 Most correlated feature pairs"),
    "point_biserial": ("eda-point-biserial", "1.4 Numeric features vs target (r, p-value)"),
    "categorical_vs_target": ("eda-categorical-vs-target", "1.4 Cramér's V + chi-square p"),
    "cramers_v_matrix": ("eda-cramers-v-matrix", "1.4 Categorical vs categorical (Cramér's V)"),
    "numeric_vs_categorical_eta": ("eda-correlation-ratio", "1.4 Numeric vs categorical (eta)"),
    "binning": ("eda-binning", "1.4 Bins with booking counts and cancellation rate"),
    "encoding": ("eda-encoding", "1.4 Encoding methods and resulting features"),
    "feature_importance": (
        "eda-feature-importance",
        "1.4 RF, permutation and mutual-information importance",
    ),
}


@task(name="1.4.9 Draw charts", cache_policy=NO_CACHE)
def draw_charts(result: eda.EdaResult, charts_dir: str) -> list[str]:
    paths = charts.draw_all(result, Path(charts_dir))
    get_run_logger().info("Drew %d univariate/bivariate/correlation charts", len(paths))
    return [p.name for p in paths]


@task(name="1.4.10 Publish EDA artifacts", cache_policy=NO_CACHE)
def publish_eda(result: eda.EdaResult) -> int:
    for table, (key, description) in EDA_ARTIFACTS.items():
        publish_table(key, result.tables[table], description)
    get_run_logger().info("Published %d EDA table artifacts", len(EDA_ARTIFACTS))
    return len(EDA_ARTIFACTS)


@flow(name=EDA_FLOW_NAME, flow_run_name=_run_name("eda"), log_prints=True)
def eda_workflow(clean_path: str, charts_dir: str) -> eda.EdaResult:
    """1.4: correlations, associations, binning, encoding, feature importance, charts."""
    clean = pd.read_pickle(clean_path)
    result = eda.run_eda(clean, runner=prefect_runner)
    draw_charts(result, charts_dir)
    eda.save_tables(result, get_settings().outputs_dir / "eda")  # read by the FastAPI dashboard
    publish_eda(result)
    return result


# --- Model and report ------------------------------------------------------------------


@task(name="Train and evaluate model", cache_policy=NO_CACHE)
def train_model(clean: pd.DataFrame, models_dir: str, charts_dir: str, n_estimators: int) -> dict:
    log = get_run_logger()
    result = model.train_and_evaluate(clean, n_estimators=n_estimators)
    payload = model.save_model(result, Path(models_dir))
    charts.draw_model_charts(result, Path(charts_dir))
    publish_table(
        "model-comparison",
        result.metrics,
        "Logistic Regression vs Random Forest on the held-out 20% test set",
    )
    publish_table(
        "model-thresholds",
        result.thresholds,
        f"{result.selected}: precision/recall at different thresholds",
    )
    best = result.metrics[result.metrics["selected"]].iloc[0]
    log.info("Selected %s: ROC-AUC %.3f, F1 %.3f", result.selected, best["roc_auc"], best["f1"])
    return {"selected": result.selected, "metrics": payload["metrics"]}


def build_report(
    ingested: dict,
    pre: preprocess.PreprocessResult,
    eda_result: eda.EdaResult,
    model_summary: dict,
    durations: dict[str, float],
) -> str:
    clean = pre.clean
    ledger = pre.ledger_table()
    checks = pre.checks_table()
    importance = eda_result.tables["feature_importance"].head(5)
    metrics = pd.DataFrame(model_summary["metrics"])

    def md_table(df: pd.DataFrame) -> str:
        cols = list(df.columns)
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.to_numpy()]
        return "\n".join(lines)

    header = (
        f"**Flow run:** `{flow_run.get_name()}` · "
        f"**Scheduled start:** {flow_run.get_scheduled_start_time()} · **Version:** {__version__}"
    )
    stage_table = pd.DataFrame({"stage": list(durations), "seconds": list(durations.values())})
    clean_line = (
        f"Clean data: **{len(clean):,} bookings**, cancellation rate "
        f"**{clean[preprocess.TARGET].mean():.1%}**."
    )
    drivers = importance[["feature", "rf_importance", "permutation_auc_drop", "mutual_info"]]
    model_cols = ["model", "accuracy", "precision", "recall", "f1", "roc_auc"]
    sections = [
        "# Hotel cancellation pipeline: run report",
        header,
        "## Stage durations (seconds)\n\n" + md_table(stage_table),
        f"## 1.2 Ingestion\n\n{ingested['rows']:,} rows x {ingested['columns']} columns, "
        + "validated.",
        "## 1.3 Pre-processing: row ledger\n\n"
        + md_table(ledger[["step", "rows_before", "rows_after", "removed"]]),
        "## 1.3 Quality checks\n\n" + md_table(checks),
        clean_line,
        "## 1.4 Top 5 cancellation drivers (mean rank of 3 methods)\n\n" + md_table(drivers),
        "## Model (held-out test set)\n\n"
        + md_table(metrics[model_cols])
        + f"\n\nSelected: **{model_summary['selected']}**.",
    ]
    return "\n\n".join(sections)


@task(name="Publish run report", cache_policy=NO_CACHE)
def publish_report(markdown: str) -> None:
    create_markdown_artifact(
        markdown=markdown,
        key=REPORT_KEY,
        description="Summary of one pipeline run: durations, row ledger, checks, drivers, model",
    )
    get_run_logger().info("Published run report artifact '%s'", REPORT_KEY)


# --- Parent flow -----------------------------------------------------------------------


@flow(name=FLOW_NAME, flow_run_name=_run_name("pipeline"), log_prints=True)
def hotel_pipeline(dataset_url: str | None = None, n_estimators: int = 150) -> dict:
    """Ingest, pre-process (1.3), analyse (1.4) and model hotel booking cancellations."""
    configure_logging()
    log = get_run_logger()
    settings = get_settings()
    durations: dict[str, float] = {}

    def timed(stage: str, fn, *args, **kwargs):
        start = time.perf_counter()
        out = fn(*args, **kwargs)
        durations[stage] = round(time.perf_counter() - start, 2)
        log.info("Stage '%s' finished in %.2fs", stage, durations[stage])
        return out

    ingested = timed("1.2 Ingestion", ingest_data, dataset_url or settings.dataset_url)
    pre = timed(
        "1.3 Pre-processing",
        preprocessing_workflow,
        raw_path=ingested["raw_path"],
        processed_dir=str(settings.processed_dir),
    )
    charts_dir = str(settings.outputs_dir / "charts")
    eda_result = timed(
        "1.4 EDA",
        eda_workflow,
        clean_path=str(settings.processed_dir / "hotels_clean.pkl"),
        charts_dir=charts_dir,
    )
    model_summary = timed(
        "Model",
        train_model,
        pre.clean,
        str(settings.outputs_dir / "models"),
        charts_dir,
        n_estimators,
    )
    durations["Total"] = round(sum(durations.values()), 2)
    publish_report(build_report(ingested, pre, eda_result, model_summary, durations))
    log.info(
        "Pipeline finished in %.1fs: %s -> %s rows, selected model %s",
        durations["Total"],
        f"{ingested['rows']:,}",
        f"{len(pre.clean):,}",
        model_summary["selected"],
    )
    return {"rows_raw": ingested["rows"], "rows_clean": len(pre.clean), **model_summary}
