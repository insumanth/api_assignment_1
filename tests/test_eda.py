"""Unit tests for 1.4 EDA: association measures, binning, encoding, importance, charts."""

from pathlib import Path

import pandas as pd
import pytest

from hotel_dataops.pipeline.charts import draw_all
from hotel_dataops.pipeline.eda import (
    add_bins,
    correlation_ratio,
    cramers_v,
    encode,
    feature_importance,
    point_biserial,
    run_eda,
)
from hotel_dataops.pipeline.ingest import TARGET
from hotel_dataops.pipeline.preprocess import run_preprocessing


@pytest.fixture(scope="module")
def clean(synthetic_raw: pd.DataFrame) -> pd.DataFrame:
    return run_preprocessing(synthetic_raw).clean


@pytest.fixture(scope="module")
def eda_result(clean: pd.DataFrame):
    return run_eda(clean)


def test_cramers_v_perfect_and_no_association() -> None:
    a = pd.Series(list("xy") * 200)
    assert cramers_v(a, a)[0] == pytest.approx(1.0, abs=0.01)
    b = pd.Series(list("xxyy") * 100)  # independent of a
    assert cramers_v(a, b)[0] == pytest.approx(0.0, abs=0.01)


def test_correlation_ratio_bounds() -> None:
    groups = pd.Series(["a"] * 4 + ["b"] * 4)
    assert correlation_ratio(pd.Series([1.0] * 4 + [9.0] * 4), groups) == pytest.approx(1.0)
    assert correlation_ratio(pd.Series([1.0, 9.0] * 4), groups) == pytest.approx(0.0)


def test_point_biserial_finds_planted_signal(clean: pd.DataFrame) -> None:
    table = point_biserial(clean).set_index("feature")
    assert table.loc["lead_time", "point_biserial_r"] > 0.2  # cancellation rises with lead time
    assert table.loc["lead_time", "p_value"] < 0.001


def test_add_bins_covers_every_booking(clean: pd.DataFrame) -> None:
    binned, table = add_bins(clean)
    for col in ["lead_time_bin", "stay_length_bin", "special_requests_bin", "adr_band"]:
        assert binned[col].notna().all()
        assert table.loc[table["binned_feature"] == col, "bookings"].sum() == len(clean)


def test_encode_returns_numeric_matrix_without_target(clean: pd.DataFrame) -> None:
    X, y, table = encode(add_bins(clean)[0])
    assert TARGET not in X.columns
    assert X.select_dtypes(exclude="number").empty
    assert len(X) == len(y) == len(clean)
    assert {"country_freq", "agent_freq", "hotel", "deposit_type=Non Refund"} <= set(X.columns)
    assert set(table["method"]) >= {"Binary (1/0)", "Ordinal", "Frequency", "One-hot"}


def test_feature_importance_ranks_every_feature(clean: pd.DataFrame) -> None:
    X, y, _ = encode(add_bins(clean)[0])
    table = feature_importance(X, y, n_estimators=20, mi_sample=500, permutation_sample=200)
    assert len(table) == X.shape[1]
    assert {"rf_importance", "permutation_auc_drop", "mutual_info", "mean_rank"} <= set(table)
    top = set(table["feature"].head(5))
    assert top & {"lead_time", "lead_time_bin", "deposit_type=Non Refund"}


def test_run_eda_collects_all_tables(eda_result) -> None:
    expected = {
        "correlation_with_target",
        "point_biserial",
        "categorical_vs_target",
        "numeric_vs_categorical_eta",
        "binning",
        "encoding",
        "feature_importance",
        "pearson_matrix",
        "cramers_v_matrix",
    }
    assert expected <= set(eda_result.tables)
    matrix = eda_result.cramers_matrix
    assert (matrix.values.diagonal() == 1).all()
    assert ((matrix.values >= 0) & (matrix.values <= 1)).all()


def test_draw_all_writes_every_chart(eda_result, tmp_path: Path) -> None:
    paths = draw_all(eda_result, tmp_path)
    assert len(paths) == 11
    assert all(p.exists() and p.stat().st_size > 10_000 for p in paths)
