"""ML model: Logistic Regression baseline vs Random Forest for booking cancellation.

All encoding and scaling live inside a scikit-learn Pipeline that is fitted on the
training split only, so no information from the test split leaks into training. The
saved pipeline takes raw booking fields, so the API can call it directly.

    uv run python -m hotel_dataops.pipeline.model
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from hotel_dataops.pipeline.ingest import TARGET
from hotel_dataops.pipeline.preprocess import MONTHS

logger = logging.getLogger(__name__)

SEED = 42
TEST_SIZE = 0.2

NUMERIC = [
    "lead_time",
    "stays_in_weekend_nights",
    "stays_in_week_nights",
    "total_nights",
    "adults",
    "children",
    "babies",
    "total_guests",
    "is_repeated_guest",
    "previous_cancellations",
    "previous_bookings_not_canceled",
    "days_in_waiting_list",
    "adr",
    "required_car_parking_spaces",
    "total_of_special_requests",
    "has_agent",
    "has_company",
    "block_size",
]
ORDINAL = ["arrival_date_month"]
ONE_HOT = [
    "hotel",
    "meal",
    "market_segment",
    "distribution_channel",
    "reserved_room_type",
    "deposit_type",
    "customer_type",
]
FREQUENCY = ["country", "agent"]
FEATURES = NUMERIC + ORDINAL + ONE_HOT + FREQUENCY

THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7]


class FrequencyEncoder(BaseEstimator, TransformerMixin):
    """Replace each category with its share of the training rows (unseen -> 0)."""

    def fit(self, X: pd.DataFrame, y=None) -> FrequencyEncoder:
        X = pd.DataFrame(X)
        self.columns_ = list(X.columns)
        self.maps_ = {
            c: X[c].astype("string").value_counts(normalize=True).to_dict() for c in self.columns_
        }
        return self

    def transform(self, X: pd.DataFrame) -> np.ndarray:
        X = pd.DataFrame(X, columns=self.columns_)
        return np.column_stack(
            [
                X[c].astype("string").map(self.maps_[c]).astype("float64").fillna(0.0)
                for c in self.columns_
            ]
        )

    def get_feature_names_out(self, input_features=None) -> np.ndarray:
        return np.array([f"{c}_freq" for c in self.columns_])


def build_preprocessor(scale_numeric: bool) -> ColumnTransformer:
    return ColumnTransformer(
        [
            ("numeric", StandardScaler() if scale_numeric else "passthrough", NUMERIC),
            (
                "month",
                OrdinalEncoder(
                    categories=[MONTHS], handle_unknown="use_encoded_value", unknown_value=-1
                ),
                ORDINAL,
            ),
            (
                "one_hot",
                OneHotEncoder(handle_unknown="ignore", drop="if_binary", sparse_output=False),
                ONE_HOT,
            ),
            ("frequency", FrequencyEncoder(), FREQUENCY),
        ],
        verbose_feature_names_out=False,
    )


def build_models(seed: int = SEED, n_estimators: int = 150) -> dict[str, Pipeline]:
    return {
        "Logistic Regression": Pipeline(
            [
                ("prepare", build_preprocessor(scale_numeric=True)),
                (
                    "model",
                    LogisticRegression(max_iter=2000, class_weight="balanced", random_state=seed),
                ),
            ]
        ),
        "Random Forest": Pipeline(
            [
                ("prepare", build_preprocessor(scale_numeric=False)),
                (
                    "model",
                    RandomForestClassifier(
                        n_estimators=n_estimators,
                        min_samples_leaf=3,
                        class_weight="balanced_subsample",
                        n_jobs=-1,
                        random_state=seed,
                    ),
                ),
            ]
        ),
    }


@dataclass
class ModelResult:
    models: dict[str, Pipeline]
    selected: str
    metrics: pd.DataFrame
    confusion: dict[str, np.ndarray]
    roc: dict[str, tuple[np.ndarray, np.ndarray]]
    thresholds: pd.DataFrame
    split: dict[str, int]
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)

    @property
    def best(self) -> Pipeline:
        return self.models[self.selected]


def _scores(y_true: pd.Series, proba: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    pred = (proba >= threshold).astype(int)
    return {
        "accuracy": accuracy_score(y_true, pred),
        "precision": precision_score(y_true, pred, zero_division=0),
        "recall": recall_score(y_true, pred, zero_division=0),
        "f1": f1_score(y_true, pred, zero_division=0),
        "roc_auc": roc_auc_score(y_true, proba),
    }


def train_and_evaluate(
    clean: pd.DataFrame, *, seed: int = SEED, n_estimators: int = 150
) -> ModelResult:
    """Split 80/20 (stratified), fit both models on train, score on the held-out test."""
    X, y = clean[FEATURES], clean[TARGET].astype(int)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=TEST_SIZE, stratify=y, random_state=seed
    )
    split = {
        "train_rows": len(X_train),
        "test_rows": len(X_test),
        "train_cancel_rate": round(float(y_train.mean()), 4),
        "test_cancel_rate": round(float(y_test.mean()), 4),
    }
    logger.info(
        "Split: %s train / %s test (stratified, cancel rate %.1f%% / %.1f%%)",
        f"{len(X_train):,}",
        f"{len(X_test):,}",
        split["train_cancel_rate"] * 100,
        split["test_cancel_rate"] * 100,
    )

    models = build_models(seed, n_estimators)
    rows, confusion, roc = [], {}, {}
    probas = {}
    for name, pipe in models.items():
        start = time.perf_counter()
        pipe.fit(X_train, y_train)
        fit_seconds = time.perf_counter() - start
        proba = pipe.predict_proba(X_test)[:, 1]
        train_auc = roc_auc_score(y_train, pipe.predict_proba(X_train)[:, 1])
        scores = _scores(y_test, proba)
        rows.append(
            {
                "model": name,
                **{k: round(v, 4) for k, v in scores.items()},
                "train_roc_auc": round(train_auc, 4),
                "fit_seconds": round(fit_seconds, 2),
            }
        )
        confusion[name] = confusion_matrix(y_test, (proba >= 0.5).astype(int))
        fpr, tpr, _ = roc_curve(y_test, proba)
        roc[name] = (fpr, tpr)
        probas[name] = proba
        logger.info(
            "%s: ROC-AUC %.3f, F1 %.3f, precision %.3f, recall %.3f, accuracy %.3f (fit %.1fs)",
            name,
            scores["roc_auc"],
            scores["f1"],
            scores["precision"],
            scores["recall"],
            scores["accuracy"],
            fit_seconds,
        )

    metrics = pd.DataFrame(rows)
    # Selection criterion: highest ROC-AUC on the held-out test set (F1 breaks ties).
    selected = metrics.sort_values(["roc_auc", "f1"], ascending=False).iloc[0]["model"]
    metrics["selected"] = metrics["model"] == selected
    logger.info("Selected model: %s (highest test ROC-AUC)", selected)

    thresholds = pd.DataFrame(
        [
            {
                "threshold": t,
                **{k: round(v, 4) for k, v in _scores(y_test, probas[selected], t).items()},
            }
            for t in THRESHOLDS
        ]
    ).drop(columns="roc_auc")
    thresholds["flagged_share"] = [
        round(float((probas[selected] >= t).mean()), 4) for t in THRESHOLDS
    ]
    return ModelResult(models, selected, metrics, confusion, roc, thresholds, split)


def save_model(result: ModelResult, models_dir: Path) -> dict:
    """Persist the selected pipeline and a metrics JSON next to it."""
    models_dir.mkdir(parents=True, exist_ok=True)
    model_path = models_dir / "cancellation_model.joblib"
    joblib.dump(result.best, model_path, compress=3)
    payload = {
        "selected_model": result.selected,
        "selection_criterion": "Highest ROC-AUC on the held-out 20% test split (F1 breaks ties)",
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": result.split,
        "features": FEATURES,
        "metrics": result.metrics.to_dict(orient="records"),
        "thresholds": result.thresholds.to_dict(orient="records"),
        "model_file": model_path.name,
        "model_size_bytes": model_path.stat().st_size,
    }
    (models_dir / "metrics.json").write_text(json.dumps(payload, indent=2, default=str))
    logger.info(
        "Saved %s to %s (%.1f MB)", result.selected, model_path, payload["model_size_bytes"] / 1e6
    )
    return payload


def load_model(models_dir: Path) -> Pipeline:
    return joblib.load(models_dir / "cancellation_model.joblib")


def predict(model: Pipeline, bookings: list[dict]) -> list[float]:
    """Cancellation probability for raw booking records (missing fields -> defaults)."""
    frame = pd.DataFrame(bookings).reindex(columns=FEATURES)
    defaults = {c: 0 for c in NUMERIC} | {"block_size": 1, "agent": 0}
    frame = frame.fillna(defaults)
    return [round(float(p), 4) for p in model.predict_proba(frame)[:, 1]]


def main() -> None:
    from hotel_dataops.config import get_settings
    from hotel_dataops.pipeline.charts import draw_model_charts
    from hotel_dataops.pipeline.ingest import read_raw
    from hotel_dataops.pipeline.preprocess import run_preprocessing

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    settings = get_settings()
    clean = run_preprocessing(read_raw(settings.raw_csv_path)).clean
    result = train_and_evaluate(clean)
    save_model(result, settings.outputs_dir / "models")
    tables_dir = settings.outputs_dir / "model"
    tables_dir.mkdir(parents=True, exist_ok=True)
    result.metrics.to_csv(tables_dir / "model_comparison.csv", index=False)
    result.thresholds.to_csv(tables_dir / "threshold_tradeoff.csv", index=False)
    draw_model_charts(result, settings.outputs_dir / "charts")

    pd.set_option("display.width", 200)
    print("\nModel comparison (held-out test set)\n", result.metrics.to_string(index=False))
    print(f"\nThreshold trade-off ({result.selected})\n", result.thresholds.to_string(index=False))


if __name__ == "__main__":
    main()
