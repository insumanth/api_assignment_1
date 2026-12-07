"""Unit tests for the cancellation model: encoder, training, selection, persistence."""

from pathlib import Path

import pandas as pd
import pytest

from hotel_dataops.pipeline.charts import draw_model_charts
from hotel_dataops.pipeline.model import (
    FEATURES,
    FrequencyEncoder,
    load_model,
    predict,
    save_model,
    train_and_evaluate,
)
from hotel_dataops.pipeline.preprocess import run_preprocessing


@pytest.fixture(scope="module")
def result(synthetic_raw: pd.DataFrame):
    clean = run_preprocessing(synthetic_raw).clean
    return train_and_evaluate(clean, n_estimators=30)


def test_frequency_encoder_uses_training_shares_only() -> None:
    enc = FrequencyEncoder().fit(pd.DataFrame({"country": ["PRT", "PRT", "PRT", "GBR"]}))
    out = enc.transform(pd.DataFrame({"country": ["PRT", "GBR", "XXX"]}))
    assert out[:, 0].tolist() == [0.75, 0.25, 0.0]  # unseen category -> 0
    assert enc.get_feature_names_out().tolist() == ["country_freq"]


def test_both_models_are_scored_on_held_out_data(result) -> None:
    metrics = result.metrics.set_index("model")
    assert set(metrics.index) == {"Logistic Regression", "Random Forest"}
    for col in ["accuracy", "precision", "recall", "f1", "roc_auc"]:
        assert metrics[col].between(0, 1).all()
    assert (metrics["roc_auc"] > 0.6).all()  # the synthetic data has a planted signal
    # every confusion matrix covers exactly the held-out rows
    assert all(cm.sum() == result.split["test_rows"] for cm in result.confusion.values())


def test_selected_model_has_highest_roc_auc(result) -> None:
    best = result.metrics.sort_values("roc_auc", ascending=False).iloc[0]["model"]
    assert result.selected == best
    assert result.metrics.loc[result.metrics["selected"], "model"].item() == best


def test_threshold_table_trades_precision_for_recall(result) -> None:
    t = result.thresholds.sort_values("threshold")
    assert t["recall"].is_monotonic_decreasing
    assert t["flagged_share"].is_monotonic_decreasing


def test_save_load_and_predict_round_trip(result, tmp_path: Path) -> None:
    payload = save_model(result, tmp_path)
    assert payload["selected_model"] == result.selected
    assert (tmp_path / "metrics.json").exists()
    model = load_model(tmp_path)
    booking = {
        "hotel": "City Hotel",
        "lead_time": 300,
        "arrival_date_month": "August",
        "adults": 2,
        "meal": "BB",
        "country": "PRT",
        "market_segment": "Online TA",
        "distribution_channel": "TA/TO",
        "reserved_room_type": "A",
        "deposit_type": "Non Refund",
        "customer_type": "Transient",
        "adr": 120.0,
        "agent": 9,
    }
    probs = predict(model, [booking, {**booking, "lead_time": 1, "deposit_type": "No Deposit"}])
    assert all(0 <= p <= 1 for p in probs)
    assert probs[0] > probs[1]  # long lead time + non-refundable is riskier
    assert set(FEATURES) >= set(booking)


def test_draw_model_charts(result, tmp_path: Path) -> None:
    paths = draw_model_charts(result, tmp_path)
    assert [p.name for p in paths] == [
        "12_roc_curves.png",
        "13_confusion_matrices.png",
        "14_model_comparison.png",
    ]
