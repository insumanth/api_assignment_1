"""1.3 Data pre-processing: data types, summary statistics, missing values, imputation,
cleaning (duplicates, invalid rows, target leakage) and normalisation.

Each step is a plain function that returns the transformed data plus a small table
describing what it did, so the same functions can be wrapped as Prefect tasks and
their tables published as artifacts. Run directly for a one-off pass:

    uv run python -m hotel_dataops.pipeline.preprocess
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd
from sklearn.preprocessing import MinMaxScaler

from hotel_dataops.config import get_settings
from hotel_dataops.pipeline.ingest import TARGET, DataValidationError, ValidationCheck, read_raw
from hotel_dataops.pipeline.steps import StepRunner, run_directly

logger = logging.getLogger(__name__)

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

CATEGORICAL_COLUMNS = [
    "hotel",
    "meal",
    "country",
    "market_segment",
    "distribution_channel",
    "reserved_room_type",
    "assigned_room_type",
    "deposit_type",
    "customer_type",
    "reservation_status",
]

# Columns that are only known after the outcome (or at arrival), with the reason.
LEAKAGE_COLUMNS = {
    "reservation_status": "Final booking status (Canceled / Check-Out / No-Show): restates the target",
    "reservation_status_date": "Date the final status was set: recorded after the outcome",
    "assigned_room_type": (
        "Room given at check-in; bookings whose room changed cancel 4.7% vs 31.5%, "
        "because the change happens on arrival"
    ),
    "booking_changes": "Counts changes up to check-in or cancellation, so its final value is not known at booking time",
}

NORMALISE_COLUMNS = [
    "lead_time",
    "stays_in_weekend_nights",
    "stays_in_week_nights",
    "total_nights",
    "adults",
    "children",
    "babies",
    "total_guests",
    "block_size",
    "previous_cancellations",
    "previous_bookings_not_canceled",
    "days_in_waiting_list",
    "adr",
    "required_car_parking_spaces",
    "total_of_special_requests",
]

ADR_CAP = 1_000.0


@dataclass(frozen=True)
class LedgerEntry:
    step: str
    rows_before: int
    rows_after: int
    removed: int
    rule: str


@dataclass
class PreprocessResult:
    clean: pd.DataFrame
    normalised: pd.DataFrame
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    ledger: list[LedgerEntry] = field(default_factory=list)
    checks: list[ValidationCheck] = field(default_factory=list)

    def ledger_table(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(e) for e in self.ledger])

    def checks_table(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(c) for c in self.checks])


# --- 1.3 steps -----------------------------------------------------------------------


def convert_data_types(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Give each column a type that matches its meaning. Returns (df, dtype table)."""
    before = df.dtypes.astype(str)
    out = df.copy()
    for col in CATEGORICAL_COLUMNS:
        if col in out.columns:
            out[col] = out[col].astype("category")
    if "arrival_date_month" in out.columns:
        out["arrival_date_month"] = pd.Categorical(
            out["arrival_date_month"], categories=MONTHS, ordered=True
        )
    if "reservation_status_date" in out.columns:
        out["reservation_status_date"] = pd.to_datetime(out["reservation_status_date"])
    after = out.dtypes.astype(str)
    table = pd.DataFrame({"column": df.columns, "raw_dtype": before.values, "dtype": after.values})
    changed = int((table["raw_dtype"] != table["dtype"]).sum())
    logger.info("Data types: %d columns converted (%d total)", changed, len(table))
    return out, table


def summary_statistics(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Numeric summary (with skew and missing count) and categorical summary."""
    numeric = df.select_dtypes(include="number")
    num = numeric.describe().T
    num["skew"] = numeric.skew()
    num["missing"] = numeric.isna().sum()
    num = num.round(3).reset_index(names="column")

    categorical = df.select_dtypes(include=["category", "string", "object"])
    cat = categorical.describe().T
    cat["missing"] = categorical.isna().sum()
    cat = cat.reset_index(names="column")
    logger.info(
        "Summary statistics: %d numeric and %d categorical columns, %s rows",
        len(num),
        len(cat),
        f"{len(df):,}",
    )
    return num, cat


def missing_values(df: pd.DataFrame) -> pd.DataFrame:
    """Missing count and percentage for every column that has missing values."""
    counts = df.isna().sum()
    table = pd.DataFrame(
        {
            "column": counts.index,
            "missing_count": counts.values,
            "missing_pct": (counts.values / len(df) * 100).round(2),
        }
    )
    table = table[table["missing_count"] > 0].sort_values("missing_count", ascending=False)
    total = int(counts.sum())
    logger.info(
        "Missing values: %s cells in %d columns (%s)",
        f"{total:,}",
        len(table),
        ", ".join(f"{r.column}={r.missing_count:,}" for r in table.itertuples()) or "none",
    )
    return table.reset_index(drop=True)


def add_block_size(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Count how many bookings share every booking-time detail (a block of rooms).

    Must run before duplicates are removed, so that collapsing identical rows does not
    lose the group-booking signal. Outcome and leakage columns are excluded, so the
    count only uses information known when the booking was made.
    """
    booking_cols = [c for c in df.columns if c not in set(LEAKAGE_COLUMNS) | {TARGET}]
    out = df.copy()
    out["block_size"] = (
        out.groupby(booking_cols, dropna=False, observed=True)[TARGET]
        .transform("size")
        .astype("int64")
    )
    bands = pd.cut(
        out["block_size"],
        [0, 1, 2, 5, 10, float("inf")],
        labels=["1 (single)", "2", "3-5", "6-10", "more than 10"],
    )
    table = (
        out.groupby(bands, observed=True)[TARGET]
        .agg(records="count", cancellation_rate="mean")
        .round(3)
        .reset_index(names="block_size")
    )
    logger.info(
        "Block size: %s records belong to blocks of 2 or more identical bookings (max %d)",
        f"{int((out['block_size'] > 1).sum()):,}",
        out["block_size"].max(),
    )
    return out, table


def remove_duplicates(df: pd.DataFrame) -> tuple[pd.DataFrame, LedgerEntry]:
    before = len(df)
    out = df.drop_duplicates().reset_index(drop=True)
    entry = LedgerEntry(
        "Remove exact duplicate rows",
        before,
        len(out),
        before - len(out),
        "All columns identical; no booking ID exists, so identical rows are treated as "
        "repeated records (assumption D11)",
    )
    logger.info("Duplicates: removed %s rows (%s -> %s)", f"{entry.removed:,}", before, len(out))
    return out, entry


def remove_invalid_rows(
    df: pd.DataFrame, *, adr_cap: float = ADR_CAP
) -> tuple[pd.DataFrame, list[LedgerEntry]]:
    """Drop bookings with no guests, a negative price or an extreme price."""
    rules = [
        (
            "Remove bookings with zero guests",
            lambda d: (d["adults"] + d["children"].fillna(0) + d["babies"]) == 0,
            "adults + children + babies = 0: no one would stay",
        ),
        (
            "Remove negative ADR",
            lambda d: d["adr"] < 0,
            "Average daily rate below 0 is not a valid price",
        ),
        (
            "Remove extreme ADR",
            lambda d: d["adr"] > adr_cap,
            f"ADR above {adr_cap:,.0f} (one booking at 5,400; the next highest is 510)",
        ),
    ]
    entries = []
    out = df
    for step, mask_fn, rule in rules:
        before = len(out)
        out = out[~mask_fn(out)].reset_index(drop=True)
        entries.append(LedgerEntry(step, before, len(out), before - len(out), rule))
        logger.info("%s: removed %d rows", step, before - len(out))
    return out, entries


def impute_missing(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fill missing values; numeric columns are imputed, as the brief requires."""
    out = df.copy()
    log = []

    def record(column: str, kind: str, strategy: str, value, filled: int, reason: str) -> None:
        log.append(
            {
                "column": column,
                "type": kind,
                "strategy": strategy,
                "fill_value": value,
                "values_filled": filled,
                "reason": reason,
            }
        )
        logger.info("Imputation: %s %s -> %s (%d filled)", column, strategy, value, filled)

    n = int(out["children"].isna().sum())
    median = float(out["children"].median())
    out["children"] = out["children"].fillna(median).astype("int64")
    record(
        "children",
        "numeric",
        "median",
        median,
        n,
        "Count variable, heavily skewed (most bookings have none); the median keeps it a "
        f"whole number, the mean ({df['children'].mean():.2f}) would not",
    )

    n = int(out["agent"].isna().sum())
    out["has_agent"] = out["agent"].notna().astype("int64")
    out["agent"] = out["agent"].fillna(0).astype("int64")
    record(
        "agent",
        "numeric (ID)",
        "constant",
        0,
        n,
        "Missing means the booking was not made through a travel agent; 0 marks 'no agent' "
        "and has_agent keeps the information",
    )

    n = int(out["company"].isna().sum())
    out["has_company"] = out["company"].notna().astype("int64")
    out = out.drop(columns=["company"])
    record(
        "company",
        "numeric (ID)",
        "flag, then drop",
        "has_company",
        n,
        f"{n / len(out):.0%} missing: too sparse to impute an ID; keep only whether a company "
        "paid (has_company)",
    )

    n = int(out["country"].isna().sum())
    out["country"] = out["country"].cat.add_categories("Unknown").fillna("Unknown")
    record(
        "country",
        "categorical",
        "constant",
        "Unknown",
        n,
        "Country not recorded; a separate category avoids guessing a country",
    )
    return out, pd.DataFrame(log)


def remove_leakage(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    present = [c for c in LEAKAGE_COLUMNS if c in df.columns]
    out = df.drop(columns=present)
    table = pd.DataFrame({"column": present, "reason": [LEAKAGE_COLUMNS[c] for c in present]})
    logger.info("Target leakage: dropped %s", ", ".join(present))
    return out, table


def derive_features(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    out = df.copy()
    out["total_nights"] = out["stays_in_weekend_nights"] + out["stays_in_week_nights"]
    out["total_guests"] = out["adults"] + out["children"] + out["babies"]
    out["arrival_date"] = pd.to_datetime(
        {
            "year": out["arrival_date_year"],
            "month": out["arrival_date_month"].cat.codes + 1,
            "day": out["arrival_date_day_of_month"],
        }
    )
    table = pd.DataFrame(
        [
            ("total_nights", "stays_in_weekend_nights + stays_in_week_nights"),
            ("total_guests", "adults + children + babies"),
            ("arrival_date", "year + month + day of month as a date (for seasonality)"),
            ("has_agent", "1 if a travel agent made the booking (from imputation)"),
            ("has_company", "1 if a company made or paid for the booking (from imputation)"),
            (
                "block_size",
                (
                    "Number of bookings with identical booking-time details (rooms booked "
                    "as a block); counted before duplicates are removed"
                ),
            ),
        ],
        columns=["feature", "definition"],
    )
    logger.info("Derived features: %s", ", ".join(table["feature"]))
    return out, table


def normalise(
    df: pd.DataFrame, columns: list[str] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Min-Max scale numeric columns to [0, 1]. Returns (normalised columns, range table)."""
    columns = columns or [c for c in NORMALISE_COLUMNS if c in df.columns]
    scaled = MinMaxScaler().fit_transform(df[columns].astype("float64"))
    normalised = pd.DataFrame(scaled, columns=columns, index=df.index)
    table = pd.DataFrame(
        {
            "column": columns,
            "original_min": df[columns].min().values,
            "original_max": df[columns].max().values,
            "original_mean": df[columns].mean().round(3).values,
            "normalised_min": normalised.min().round(3).values,
            "normalised_max": normalised.max().round(3).values,
            "normalised_mean": normalised.mean().round(3).values,
        }
    )
    logger.info("Normalisation: Min-Max scaled %d columns to [0, 1]", len(columns))
    return normalised, table


def validate_clean(df: pd.DataFrame, *, adr_cap: float = ADR_CAP) -> list[ValidationCheck]:
    """Quality gate after cleaning. Raises DataValidationError if any check fails."""
    missing = int(df.isna().sum().sum())
    leaked = [c for c in LEAKAGE_COLUMNS if c in df.columns]
    checks = [
        ValidationCheck("no missing values remain", missing == 0, f"{missing} missing cells"),
        ValidationCheck(
            "no leakage columns remain",
            not leaked,
            "none" if not leaked else ", ".join(leaked),
        ),
        ValidationCheck(
            "ADR within valid range",
            bool(df["adr"].between(0, adr_cap).all()),
            f"min {df['adr'].min():.2f}, max {df['adr'].max():.2f}",
        ),
        ValidationCheck(
            "every booking has a guest",
            bool((df["total_guests"] > 0).all()),
            f"min total_guests {df['total_guests'].min()}",
        ),
        ValidationCheck(
            "target is binary 0/1",
            set(df[TARGET].unique()) <= {0, 1},
            f"cancellation rate {df[TARGET].mean():.1%}",
        ),
    ]
    for c in checks:
        (logger.info if c.passed else logger.error)(
            "Quality check %-28s %s (%s)", c.check, "PASS" if c.passed else "FAIL", c.detail
        )
    failed = [c.check for c in checks if not c.passed]
    if failed:
        raise DataValidationError(f"Clean data failed quality checks: {', '.join(failed)}")
    return checks


# --- Orchestration -------------------------------------------------------------------


def run_preprocessing(
    raw: pd.DataFrame, *, adr_cap: float = ADR_CAP, runner: StepRunner = run_directly
) -> PreprocessResult:
    """Run every 1.3 step in order and collect the evidence tables.

    `runner` decides how each step executes: a plain call by default, a Prefect task
    when called from the flow.
    """
    run = runner
    tables: dict[str, pd.DataFrame] = {}
    ledger = [LedgerEntry("Raw data (ingested)", len(raw), len(raw), 0, "Starting point")]

    df, tables["data_types_conversion"] = run("1.3.1 Convert data types", convert_data_types, raw)
    tables["summary_numeric_raw"], tables["summary_categorical_raw"] = run(
        "1.3.2 Summary statistics", summary_statistics, df
    )
    tables["missing_values_raw"] = run("1.3.3 Check missing values", missing_values, df)

    df, tables["block_size_raw"] = run("1.3.4 Count booking blocks", add_block_size, df)
    df, entry = run("1.3.5 Remove duplicates", remove_duplicates, df)
    ledger.append(entry)
    df, entries = run("1.3.6 Remove invalid rows", remove_invalid_rows, df, adr_cap=adr_cap)
    ledger.extend(entries)

    tables["missing_values_before_imputation"] = missing_values(df)
    df, tables["imputation"] = run("1.3.7 Impute missing values", impute_missing, df)
    tables["missing_values_after_imputation"] = missing_values(df)

    df, tables["leakage_removed"] = run("1.3.8 Remove target leakage", remove_leakage, df)
    df, tables["derived_features"] = run("1.3.9 Derive features", derive_features, df)

    checks = run("1.3.10 Quality checks", validate_clean, df, adr_cap=adr_cap)
    normalised, tables["normalisation"] = run("1.3.11 Normalise", normalise, df)

    tables["data_types_final"] = pd.DataFrame(
        {"column": df.columns, "dtype": df.dtypes.astype(str).values}
    )
    tables["summary_numeric_clean"], tables["summary_categorical_clean"] = summary_statistics(df)
    ledger.append(
        LedgerEntry("Clean data (output of 1.3)", len(df), len(df), 0, f"{df.shape[1]} columns")
    )
    logger.info(
        "Pre-processing complete: %s -> %s rows (%s removed), %d -> %d columns",
        f"{len(raw):,}",
        f"{len(df):,}",
        f"{len(raw) - len(df):,}",
        raw.shape[1],
        df.shape[1],
    )
    return PreprocessResult(df, normalised, tables, ledger, checks)


def save_outputs(result: PreprocessResult, processed_dir: Path, tables_dir: Path) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    tables_dir.mkdir(parents=True, exist_ok=True)
    result.clean.to_csv(processed_dir / "hotels_clean.csv", index=False)
    result.normalised.to_csv(processed_dir / "hotels_normalised.csv", index=False)
    for name, table in result.tables.items():
        table.to_csv(tables_dir / f"{name}.csv", index=False)
    result.ledger_table().to_csv(tables_dir / "row_ledger.csv", index=False)
    result.checks_table().to_csv(tables_dir / "quality_checks.csv", index=False)
    summary = {
        "rows_raw": result.ledger[0].rows_before,
        "rows_clean": len(result.clean),
        "columns_clean": result.clean.shape[1],
        "cancellation_rate": round(float(result.clean[TARGET].mean()), 4),
        "ledger": [asdict(e) for e in result.ledger],
    }
    (tables_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    logger.info(
        "Saved clean data to %s and %d tables to %s", processed_dir, len(result.tables), tables_dir
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    settings = get_settings()
    raw = read_raw(settings.raw_csv_path)
    result = run_preprocessing(raw)
    save_outputs(result, settings.processed_dir, settings.outputs_dir / "preprocessing")

    pd.set_option("display.width", 200, "display.max_columns", 20, "display.max_colwidth", 70)
    print("\nRow ledger\n", result.ledger_table().drop(columns="rule").to_string(index=False))
    print(
        "\nImputation\n", result.tables["imputation"].drop(columns="reason").to_string(index=False)
    )
    print("\nLeakage removed\n", result.tables["leakage_removed"].to_string(index=False))
    print("\nQuality checks\n", result.checks_table().to_string(index=False))


if __name__ == "__main__":
    main()
