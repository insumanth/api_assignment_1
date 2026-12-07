"""1.4 Exploratory data analysis: correlation coefficients, numeric and categorical
associations, binning, encoding and feature importance.

Each function returns tables so the Prefect workflow can publish them as artifacts.
Charts are drawn separately in `charts.py`. Run directly for a one-off pass:

    uv run python -m hotel_dataops.pipeline.eda
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import mutual_info_classif
from sklearn.inspection import permutation_importance
from sklearn.model_selection import train_test_split

from hotel_dataops.pipeline.ingest import TARGET
from hotel_dataops.pipeline.steps import StepRunner, run_directly

logger = logging.getLogger(__name__)

SEED = 42

NUMERIC_FEATURES = [
    "lead_time",
    "arrival_date_week_number",
    "stays_in_weekend_nights",
    "stays_in_week_nights",
    "total_nights",
    "adults",
    "children",
    "babies",
    "total_guests",
    "block_size",
    "is_repeated_guest",
    "previous_cancellations",
    "previous_bookings_not_canceled",
    "days_in_waiting_list",
    "adr",
    "required_car_parking_spaces",
    "total_of_special_requests",
    "has_agent",
    "has_company",
]

CATEGORICAL_FEATURES = [
    "hotel",
    "arrival_date_month",
    "meal",
    "country",
    "market_segment",
    "distribution_channel",
    "reserved_room_type",
    "deposit_type",
    "customer_type",
]

# Numeric x categorical pairs for the correlation ratio (eta).
ETA_NUMERIC = [
    "lead_time",
    "adr",
    "total_nights",
    "total_guests",
    "total_of_special_requests",
    "block_size",
]

BINS = {
    "lead_time": (
        [-1, 7, 30, 90, 180, 365, np.inf],
        ["0-7 days", "8-30 days", "31-90 days", "91-180 days", "181-365 days", "> 1 year"],
    ),
    "total_nights": (
        [-1, 0, 1, 3, 7, 14, np.inf],
        ["0 (day use)", "1", "2-3", "4-7", "8-14", "15+"],
    ),
    "total_of_special_requests": ([-1, 0, 1, 2, np.inf], ["0", "1", "2", "3+"]),
}
ADR_BAND_LABELS = ["Very low", "Low", "Medium", "High", "Very high"]

BINARY_ENCODE = {"hotel": "City Hotel"}  # 1 = City Hotel, 0 = Resort Hotel
ORDINAL_ENCODE = ["arrival_date_month", "lead_time_bin", "adr_band", "stay_length_bin"]
ONE_HOT_ENCODE = [
    "meal",
    "market_segment",
    "distribution_channel",
    "reserved_room_type",
    "deposit_type",
    "customer_type",
]
FREQUENCY_ENCODE = ["country", "agent"]
# Left out of the feature matrix: the raw date parts (the month is kept) and the date.
EXCLUDED_FROM_FEATURES = [
    "arrival_date_year",
    "arrival_date_week_number",
    "arrival_date_day_of_month",
    "arrival_date",
]


@dataclass
class EdaResult:
    binned: pd.DataFrame
    features: pd.DataFrame  # encoded feature matrix (X)
    target: pd.Series  # y
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    pearson: pd.DataFrame | None = None
    spearman: pd.DataFrame | None = None
    cramers_matrix: pd.DataFrame | None = None


# --- Correlation coefficients ----------------------------------------------------------


def correlation_matrices(
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Pearson and Spearman matrices for numeric features plus the target, and a
    table of each feature's correlation with the target."""
    cols = [c for c in NUMERIC_FEATURES if c in df.columns] + [TARGET]
    pearson = df[cols].corr(method="pearson").round(3)
    spearman = df[cols].corr(method="spearman").round(3)
    with_target = (
        pd.DataFrame({"pearson_r": pearson[TARGET], "spearman_rho": spearman[TARGET]})
        .drop(index=TARGET)
        .assign(abs_pearson=lambda t: t["pearson_r"].abs())
        .sort_values("abs_pearson", ascending=False)
        .drop(columns="abs_pearson")
        .reset_index(names="feature")
    )
    upper = pearson.drop(index=TARGET, columns=TARGET).where(
        np.triu(np.ones((len(cols) - 1, len(cols) - 1), dtype=bool), k=1)
    )
    strongest = upper.stack().rename("pearson_r").reset_index()
    strongest.columns = ["feature_a", "feature_b", "pearson_r"]
    top_pairs = strongest.reindex(
        strongest["pearson_r"].abs().sort_values(ascending=False).index
    ).head(8)
    logger.info(
        "Correlations: %d numeric features; strongest with target %s (r=%.3f)",
        len(cols) - 1,
        with_target.iloc[0]["feature"],
        with_target.iloc[0]["pearson_r"],
    )
    return pearson, spearman, with_target, top_pairs.reset_index(drop=True)


def point_biserial(df: pd.DataFrame) -> pd.DataFrame:
    """Numeric feature vs binary target: point-biserial r with p-value."""
    rows = []
    for col in [c for c in NUMERIC_FEATURES if c in df.columns]:
        if df[col].nunique() < 2:  # constant column: correlation is undefined
            continue
        r, p = stats.pointbiserialr(df[TARGET], df[col])
        rows.append({"feature": col, "point_biserial_r": round(r, 4), "p_value": p})
    table = pd.DataFrame(rows).sort_values("point_biserial_r", key=abs, ascending=False)
    logger.info("Point-biserial: computed for %d numeric features", len(table))
    return table.reset_index(drop=True)


def cramers_v(x: pd.Series, y: pd.Series) -> tuple[float, float]:
    """Bias-corrected Cramér's V (Bergsma 2013) and the chi-square p-value."""
    table = pd.crosstab(x, y)
    chi2, p, _, _ = stats.chi2_contingency(table, correction=False)
    n = table.to_numpy().sum()
    r, k = table.shape
    phi2 = chi2 / n
    phi2_corr = max(0.0, phi2 - (k - 1) * (r - 1) / (n - 1))
    r_corr = r - (r - 1) ** 2 / (n - 1)
    k_corr = k - (k - 1) ** 2 / (n - 1)
    denom = min(k_corr - 1, r_corr - 1)
    return (float(np.sqrt(phi2_corr / denom)) if denom > 0 else 0.0), float(p)


def categorical_vs_target(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in [c for c in CATEGORICAL_FEATURES if c in df.columns]:
        v, p = cramers_v(df[col], df[TARGET])
        rows.append(
            {
                "feature": col,
                "categories": df[col].nunique(),
                "cramers_v": round(v, 4),
                "p_value": p,
            }
        )
    table = pd.DataFrame(rows).sort_values("cramers_v", ascending=False).reset_index(drop=True)
    logger.info(
        "Cramér's V vs target: strongest %s (V=%.3f)",
        table.iloc[0]["feature"],
        table.iloc[0]["cramers_v"],
    )
    return table


def categorical_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Cramér's V between every pair of categorical features."""
    cols = [c for c in CATEGORICAL_FEATURES if c in df.columns]
    matrix = pd.DataFrame(1.0, index=cols, columns=cols)
    for i, a in enumerate(cols):
        for b in cols[i + 1 :]:
            matrix.loc[a, b] = matrix.loc[b, a] = round(cramers_v(df[a], df[b])[0], 3)
    logger.info("Cramér's V matrix: %d categorical features", len(cols))
    return matrix


def correlation_ratio(numeric: pd.Series, groups: pd.Series) -> float:
    """Correlation ratio eta: share of a numeric column's spread explained by a category."""
    total = ((numeric - numeric.mean()) ** 2).sum()
    if total == 0:
        return 0.0
    grouped = numeric.groupby(groups, observed=True)
    between = (grouped.count() * (grouped.mean() - numeric.mean()) ** 2).sum()
    return float(np.sqrt(between / total))


def numeric_vs_categorical(df: pd.DataFrame) -> pd.DataFrame:
    nums = [c for c in ETA_NUMERIC if c in df.columns]
    cats = [c for c in CATEGORICAL_FEATURES if c in df.columns]
    matrix = pd.DataFrame(
        [[round(correlation_ratio(df[n], df[c]), 3) for c in cats] for n in nums],
        index=nums,
        columns=cats,
    )
    logger.info("Correlation ratio (eta): %d numeric x %d categorical", len(nums), len(cats))
    return matrix.reset_index(names="numeric_feature")


# --- Binning ---------------------------------------------------------------------------


def add_bins(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Bin lead time, stay length, special requests (fixed edges) and ADR (quintiles)."""
    out = df.copy()
    names = {
        "lead_time": "lead_time_bin",
        "total_nights": "stay_length_bin",
        "total_of_special_requests": "special_requests_bin",
    }
    for col, (edges, labels) in BINS.items():
        out[names[col]] = pd.cut(out[col], edges, labels=labels, ordered=True)
    out["adr_band"] = pd.qcut(out["adr"], 5, labels=ADR_BAND_LABELS)

    rows = []
    for col in [*names.values(), "adr_band"]:
        grouped = out.groupby(col, observed=True)
        summary = grouped[TARGET].agg(bookings="count", cancellation_rate="mean")
        if col == "adr_band":
            summary["range"] = grouped["adr"].agg(lambda s: f"{s.min():.0f}-{s.max():.0f}")
        for label, row in summary.iterrows():
            rows.append(
                {
                    "binned_feature": col,
                    "bin": str(label),
                    "adr_range": row.get("range", ""),
                    "bookings": int(row["bookings"]),
                    "share_pct": round(row["bookings"] / len(out) * 100, 1),
                    "cancellation_rate": round(float(row["cancellation_rate"]), 3),
                }
            )
    table = pd.DataFrame(rows)
    logger.info(
        "Binning: %d binned features, %d bins", table["binned_feature"].nunique(), len(table)
    )
    return out, table


# --- Encoding --------------------------------------------------------------------------


def encode(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Turn the binned clean data into a numeric feature matrix. Returns (X, y, table)."""
    X = df.drop(columns=[TARGET, *[c for c in EXCLUDED_FROM_FEATURES if c in df.columns]])
    if "special_requests_bin" in X.columns:  # duplicate of the raw count; kept for EDA only
        X = X.drop(columns="special_requests_bin")
    y = df[TARGET].astype("int64")
    log = []

    for col, positive in BINARY_ENCODE.items():
        X[col] = (X[col] == positive).astype("int64")
    log.append(("Binary (1/0)", "hotel (City Hotel = 1)", 1, "Two categories"))
    log.append(
        (
            "Binary (already 0/1)",
            "is_repeated_guest, has_agent, has_company",
            3,
            "Kept as they are",
        )
    )

    for col in ORDINAL_ENCODE:
        X[col] = X[col].cat.codes.astype("int64") + 1
    log.append(
        (
            "Ordinal",
            ", ".join(ORDINAL_ENCODE),
            len(ORDINAL_ENCODE),
            "Categories have a natural order (month, or bins of a number)",
        )
    )

    for col in FREQUENCY_ENCODE:
        freq = X[col].astype("object").map(X[col].astype("object").value_counts(normalize=True))
        X[f"{col}_freq"] = freq.astype("float64").round(6)
        X = X.drop(columns=col)
    log.append(
        (
            "Frequency",
            "country (178 values), agent (ID)",
            2,
            "Too many categories for one-hot; share of bookings keeps the size information",
        )
    )

    before = X.shape[1]
    X = pd.get_dummies(X, columns=ONE_HOT_ENCODE, prefix_sep="=", dtype="int64")
    log.append(
        (
            "One-hot",
            ", ".join(ONE_HOT_ENCODE),
            X.shape[1] - before + len(ONE_HOT_ENCODE),
            "No natural order and few categories",
        )
    )
    table = pd.DataFrame(log, columns=["method", "columns", "resulting_features", "why"])
    non_numeric = X.select_dtypes(exclude="number").columns.tolist()
    if non_numeric:
        raise TypeError(f"Encoding left non-numeric columns: {non_numeric}")
    logger.info("Encoding: %d rows x %d numeric features", len(X), X.shape[1])
    return X, y, table


# --- Feature importance ----------------------------------------------------------------


def feature_importance(
    X: pd.DataFrame,
    y: pd.Series,
    *,
    n_estimators: int = 100,
    mi_sample: int = 20_000,
    permutation_sample: int = 8_000,
    seed: int = SEED,
) -> pd.DataFrame:
    """Three views of feature importance, side by side.

    - Random Forest impurity importance: fast, but inflated for features with many
      distinct values (here the frequency-encoded country and agent).
    - Permutation importance: drop in ROC-AUC on held-out bookings when one feature is
      shuffled; not affected by that bias.
    - Mutual information: model-free dependence between each feature and the target.
    """
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=seed
    )
    forest = RandomForestClassifier(
        n_estimators=n_estimators,
        min_samples_leaf=5,
        n_jobs=-1,
        random_state=seed,
        class_weight="balanced",
    )
    forest.fit(X_train, y_train)
    rf = pd.Series(forest.feature_importances_, index=X.columns)

    held_out = X_test.sample(min(permutation_sample, len(X_test)), random_state=seed)
    perm = permutation_importance(
        forest,
        held_out,
        y_test.loc[held_out.index],
        scoring="roc_auc",
        n_repeats=3,
        n_jobs=-1,
        random_state=seed,
    )
    perm_mean = pd.Series(perm.importances_mean, index=X.columns)

    sample = X.sample(min(mi_sample, len(X)), random_state=seed)
    discrete = [not pd.api.types.is_float_dtype(X[c]) for c in X.columns]
    mi = pd.Series(
        mutual_info_classif(
            sample, y.loc[sample.index], discrete_features=discrete, random_state=seed
        ),
        index=X.columns,
    )
    table = pd.DataFrame(
        {
            "rf_importance": rf.round(4),
            "permutation_auc_drop": perm_mean.round(4),
            "mutual_info": mi.round(4),
        }
    )
    for col, rank in [
        ("rf_importance", "rf_rank"),
        ("permutation_auc_drop", "perm_rank"),
        ("mutual_info", "mi_rank"),
    ]:
        table[rank] = table[col].rank(ascending=False, method="min").astype(int)
    table["mean_rank"] = table[["rf_rank", "perm_rank", "mi_rank"]].mean(axis=1).round(1)
    table = table.sort_values("mean_rank").reset_index(names="feature")
    logger.info(
        "Feature importance: top 5 by mean rank of 3 methods: %s",
        ", ".join(table["feature"].head(5)),
    )
    return table


# --- Orchestration ---------------------------------------------------------------------


def run_eda(clean: pd.DataFrame, *, runner: StepRunner = run_directly) -> EdaResult:
    """Run every 1.4 analysis step on the clean data and collect the tables.

    `runner` decides how each step executes: a plain call by default, a Prefect task
    when called from the flow.
    """
    run = runner
    tables: dict[str, pd.DataFrame] = {}
    pearson, spearman, tables["correlation_with_target"], tables["strongest_feature_pairs"] = run(
        "1.4.1 Correlation coefficients", correlation_matrices, clean
    )
    tables["point_biserial"] = run("1.4.2 Numeric vs target", point_biserial, clean)
    tables["categorical_vs_target"] = run(
        "1.4.3 Categorical vs target", categorical_vs_target, clean
    )
    cramers = run("1.4.4 Categorical vs categorical", categorical_matrix, clean)
    tables["numeric_vs_categorical_eta"] = run(
        "1.4.5 Numeric vs categorical", numeric_vs_categorical, clean
    )

    binned, tables["binning"] = run("1.4.6 Binning", add_bins, clean)
    X, y, tables["encoding"] = run("1.4.7 Encoding", encode, binned)
    tables["feature_importance"] = run("1.4.8 Feature importance", feature_importance, X, y)

    tables["pearson_matrix"] = pearson.reset_index(names="feature")
    tables["spearman_matrix"] = spearman.reset_index(names="feature")
    tables["cramers_v_matrix"] = cramers.reset_index(names="feature")
    return EdaResult(binned, X, y, tables, pearson, spearman, cramers)


def save_tables(result: EdaResult, tables_dir: Path) -> None:
    tables_dir.mkdir(parents=True, exist_ok=True)
    for name, table in result.tables.items():
        table.to_csv(tables_dir / f"{name}.csv", index=False)
    logger.info("Saved %d EDA tables to %s", len(result.tables), tables_dir)


def main() -> None:
    from hotel_dataops.config import get_settings
    from hotel_dataops.pipeline.charts import draw_all
    from hotel_dataops.pipeline.ingest import read_raw
    from hotel_dataops.pipeline.preprocess import run_preprocessing

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    settings = get_settings()
    pre = run_preprocessing(read_raw(settings.raw_csv_path))
    result = run_eda(pre.clean)
    save_tables(result, settings.outputs_dir / "eda")
    paths = draw_all(result, settings.outputs_dir / "charts")
    print(f"\n{len(paths)} charts written to {settings.outputs_dir / 'charts'}")


if __name__ == "__main__":
    main()
