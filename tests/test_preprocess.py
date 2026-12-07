"""Unit tests for 1.3 pre-processing steps on a small hand-made dataset."""

import itertools

import numpy as np
import pandas as pd
import pytest

from hotel_dataops.pipeline.ingest import EXPECTED_COLUMNS, DataValidationError
from hotel_dataops.pipeline.preprocess import (
    LEAKAGE_COLUMNS,
    add_block_size,
    convert_data_types,
    derive_features,
    impute_missing,
    missing_values,
    normalise,
    remove_duplicates,
    remove_invalid_rows,
    remove_leakage,
    run_preprocessing,
    summary_statistics,
    validate_clean,
)


def raw_frame() -> pd.DataFrame:
    """Eight bookings: one exact duplicate, one with no guests, one negative and one
    extreme price, and missing children/agent/company/country values."""
    n = 8
    df = pd.DataFrame(
        {
            "hotel": ["City Hotel", "Resort Hotel"] * 4,
            "is_canceled": [0, 1, 0, 1, 0, 1, 0, 1],
            "lead_time": [10, 200, 30, 5, 60, 90, 0, 45],
            "arrival_date_year": [2016] * n,
            "arrival_date_month": ["July", "August", "January", "March"] * 2,
            "arrival_date_week_number": [27] * n,
            "arrival_date_day_of_month": [1, 2, 3, 4, 5, 6, 7, 8],
            "stays_in_weekend_nights": [1, 2, 0, 1, 2, 0, 1, 2],
            "stays_in_week_nights": [2, 3, 1, 0, 4, 2, 1, 5],
            "adults": [2, 2, 1, 0, 2, 2, 1, 2],
            "children": [0.0, np.nan, 1.0, 0.0, 0.0, 2.0, 0.0, 0.0],
            "babies": [0] * n,
            "meal": ["BB"] * n,
            "country": ["PRT", "GBR", np.nan, "PRT", "ESP", "FRA", "PRT", "DEU"],
            "market_segment": ["Online TA"] * n,
            "distribution_channel": ["TA/TO"] * n,
            "is_repeated_guest": [0] * n,
            "previous_cancellations": [0, 1, 0, 0, 0, 0, 0, 2],
            "previous_bookings_not_canceled": [0] * n,
            "reserved_room_type": ["A"] * n,
            "assigned_room_type": ["A", "A", "C", "A", "A", "A", "A", "A"],
            "booking_changes": [0, 1, 0, 0, 0, 0, 0, 0],
            "deposit_type": ["No Deposit"] * n,
            "agent": [9.0, np.nan, 240.0, 9.0, np.nan, 9.0, 9.0, 9.0],
            "company": [np.nan] * 7 + [40.0],
            "days_in_waiting_list": [0] * n,
            "customer_type": ["Transient"] * n,
            "adr": [100.0, 120.0, 80.0, 90.0, -5.0, 5400.0, 0.0, 150.0],
            "required_car_parking_spaces": [0, 0, 1, 0, 0, 0, 0, 1],
            "total_of_special_requests": [1, 0, 2, 0, 0, 1, 0, 3],
            "reservation_status": ["Check-Out", "Canceled"] * 4,
            "reservation_status_date": ["2016-07-03"] * n,
        }
    )
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)  # exact duplicate of row 0
    df["hotel"] = df["hotel"].astype("str")
    assert list(df.columns) == list(EXPECTED_COLUMNS)
    return df


def test_convert_data_types_sets_categories_and_month_order() -> None:
    df, table = convert_data_types(raw_frame())
    assert df["hotel"].dtype == "category"
    assert df["arrival_date_month"].cat.ordered
    assert list(df["arrival_date_month"].cat.categories[:2]) == ["January", "February"]
    assert pd.api.types.is_datetime64_any_dtype(df["reservation_status_date"])
    assert set(table.columns) == {"column", "raw_dtype", "dtype"}


def test_summary_statistics_include_skew_and_missing() -> None:
    num, cat = summary_statistics(convert_data_types(raw_frame())[0])
    assert {"mean", "std", "skew", "missing"} <= set(num.columns)
    assert num.set_index("column").loc["children", "missing"] == 1
    assert {"unique", "top", "freq"} <= set(cat.columns)


def test_missing_values_lists_only_columns_with_gaps() -> None:
    table = missing_values(raw_frame())
    assert set(table["column"]) == {"children", "country", "agent", "company"}
    assert table.set_index("column").loc["company", "missing_count"] == 8


def test_remove_duplicates_counts_removed_rows() -> None:
    df, entry = remove_duplicates(raw_frame())
    assert (entry.rows_before, entry.rows_after, entry.removed) == (9, 8, 1)
    assert not df.duplicated().any()


def test_remove_invalid_rows_applies_each_rule() -> None:
    df, entries = remove_invalid_rows(remove_duplicates(raw_frame())[0])
    assert [e.removed for e in entries] == [1, 1, 1]  # zero guests, negative, extreme
    assert df["adr"].between(0, 1000).all()
    assert len(df) == 5


def test_impute_missing_leaves_no_gaps() -> None:
    df = convert_data_types(raw_frame())[0]
    out, log = impute_missing(df)
    assert out.drop(columns=["reservation_status_date"]).isna().sum().sum() == 0
    assert out["children"].dtype == "int64"
    assert "company" not in out.columns
    assert out["has_company"].sum() == 1
    assert (out["agent"] == 0).sum() == 2 and out["has_agent"].sum() == 7
    assert "Unknown" in set(out["country"])
    assert set(log["column"]) == {"children", "agent", "company", "country"}


def test_remove_leakage_drops_outcome_columns() -> None:
    out, table = remove_leakage(raw_frame())
    assert not set(LEAKAGE_COLUMNS) & set(out.columns)
    assert len(table) == len(LEAKAGE_COLUMNS)


def test_derive_features_totals_and_date() -> None:
    df = convert_data_types(raw_frame())[0]
    df["children"] = df["children"].fillna(0)
    out, _ = derive_features(df)
    assert out.loc[0, "total_nights"] == 3
    assert out.loc[0, "total_guests"] == 2
    assert out.loc[0, "arrival_date"] == pd.Timestamp("2016-07-01")


def test_normalise_scales_to_unit_range() -> None:
    df = pd.DataFrame({"lead_time": [0, 50, 100], "adr": [10.0, 20.0, 30.0]})
    scaled, table = normalise(df, ["lead_time", "adr"])
    assert scaled["lead_time"].tolist() == [0.0, 0.5, 1.0]
    assert (table["normalised_min"] == 0).all() and (table["normalised_max"] == 1).all()


def test_validate_clean_rejects_missing_values() -> None:
    result = run_preprocessing(raw_frame())
    broken = result.clean.copy()
    broken.loc[0, "adr"] = np.nan
    with pytest.raises(DataValidationError, match="no missing values"):
        validate_clean(broken)


def test_run_preprocessing_end_to_end() -> None:
    result = run_preprocessing(raw_frame())
    ledger = result.ledger
    assert ledger[0].rows_before == 9 and ledger[-1].rows_after == len(result.clean) == 5
    for prev, nxt in itertools.pairwise(ledger):
        assert prev.rows_after == nxt.rows_before
    assert sum(e.removed for e in ledger) == 9 - 5
    assert all(c.passed for c in result.checks)
    assert result.clean.isna().sum().sum() == 0
    assert result.normalised.min().min() >= 0 and result.normalised.max().max() <= 1
    assert "missing_values_after_imputation" in result.tables
    assert result.tables["missing_values_after_imputation"].empty


def test_add_block_size_counts_identical_bookings() -> None:
    df, table = add_block_size(convert_data_types(raw_frame())[0])
    assert df.loc[0, "block_size"] == 2 and df.loc[8, "block_size"] == 2  # row 8 copies row 0
    assert (df.drop(index=[0, 8])["block_size"] == 1).all()
    assert table["records"].sum() == len(df)


def test_block_size_ignores_outcome_columns() -> None:
    """Two rooms booked together, one cancelled: still one block of 2, and both rows kept."""
    pair = raw_frame().iloc[[1, 1]].reset_index(drop=True)
    pair.loc[1, ["is_canceled", "reservation_status"]] = [0, "Check-Out"]
    df, _ = add_block_size(convert_data_types(pair)[0])
    assert df["block_size"].tolist() == [2, 2]
    assert len(remove_duplicates(df)[0]) == 2


def test_block_size_survives_into_clean_data() -> None:
    result = run_preprocessing(raw_frame())
    assert "block_size" in result.clean.columns
    assert "block_size" in result.normalised.columns
