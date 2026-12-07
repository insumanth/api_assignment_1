"""1.4 charts: univariate and bivariate views, correlation heatmaps, feature importance.

Static PNGs for the report and the dashboard. Colours follow one fixed scheme:
blue = not cancelled, orange = cancelled (validated for colour-blind separation);
heatmaps use a blue sequential ramp (0 to 1) or a blue-grey-red diverging ramp (-1 to 1).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FuncFormatter, PercentFormatter

from hotel_dataops.pipeline.ingest import TARGET

if TYPE_CHECKING:
    from hotel_dataops.pipeline.eda import EdaResult
    from hotel_dataops.pipeline.model import ModelResult

logger = logging.getLogger(__name__)

BLUE = "#257de0"  # not cancelled / single series
ORANGE = "#f47230"  # cancelled
AQUA = "#00b894"  # second hotel line
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SEQUENTIAL = LinearSegmentedColormap.from_list(
    "seq_blue", ["#f4f9ff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
)
DIVERGING = LinearSegmentedColormap.from_list(
    "div_blue_red", ["#0e3d7e", "#338ced", "#cce3fd", "#efefef", "#fbd0d0", "#ec4647", "#a32627"]
)
OUTCOME_COLORS = {0: BLUE, 1: ORANGE}
OUTCOME_LABELS = {0: "Not cancelled", 1: "Cancelled"}
THOUSANDS = FuncFormatter(lambda v, _: f"{v:,.0f}")


def _style() -> None:
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.size": 9,
            "text.color": INK,
            "axes.labelcolor": INK_2,
            "axes.edgecolor": AXIS,
            "axes.linewidth": 0.8,
            "axes.titlesize": 10,
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "axes.axisbelow": True,
            "xtick.color": INK_2,
            "ytick.color": INK_2,
            "legend.frameon": False,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
            "savefig.dpi": 160,
            "savefig.bbox": "tight",
        }
    )


def _save(fig: plt.Figure, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    logger.info("Chart saved: %s", path.name)
    return path


def _rate_bars(
    ax: plt.Axes, rates: pd.Series, overall: float, title: str, counts: pd.Series
) -> None:
    """Horizontal bars of cancellation rate per category, with an overall reference line."""
    rates = rates.sort_values()
    ax.barh(rates.index.astype(str), rates.values, color=ORANGE, height=0.6, edgecolor="white")
    ax.axvline(overall, color=INK_2, linestyle="--", linewidth=1)
    for y, (label, v) in enumerate(rates.items()):
        n = int(counts[label])
        note = f"  (only {n:,} bookings)" if n < 500 else ""
        ax.text(v + 0.01, y, f"{v:.0%}{note}", va="center", fontsize=8, color=INK)
    ax.set_xlim(0, 1.08)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.grid(axis="y", visible=False)
    ax.set_title(title)


# --- Univariate ------------------------------------------------------------------------


def target_balance(df: pd.DataFrame, out: Path) -> Path:
    counts = df[TARGET].value_counts().sort_index()
    fig, ax = plt.subplots(figsize=(6, 3.2))
    labels = [OUTCOME_LABELS[i] for i in counts.index]
    ax.bar(labels, counts.values, color=[OUTCOME_COLORS[i] for i in counts.index], width=0.55)
    for x, v in enumerate(counts.values):
        ax.text(x, v, f"{v:,}\n({v / counts.sum():.1%})", ha="center", va="bottom", fontsize=9)
    ax.set_ylim(0, counts.max() * 1.25)
    ax.yaxis.set_major_formatter(THOUSANDS)
    ax.set_ylabel("Bookings")
    ax.grid(axis="x", visible=False)
    ax.set_title("Target balance: cancelled vs not cancelled (clean data)")
    return _save(fig, out / "01_target_balance.png")


def numeric_distributions(df: pd.DataFrame, out: Path) -> Path:
    specs = [
        ("lead_time", "Lead time (days)", None),
        ("adr", "Average daily rate", None),
        ("total_nights", "Total nights (up to 21)", 21),
        ("total_guests", "Total guests (up to 6)", 6),
        ("total_of_special_requests", "Special requests", None),
        ("previous_cancellations", "Previous cancellations (up to 5)", 5),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(11, 6))
    for ax, (col, title, cap) in zip(axes.flat, specs, strict=True):
        data = df[col] if cap is None else df[col].clip(upper=cap)
        if data.nunique() <= 25:
            counts = data.value_counts().sort_index()
            ax.bar(counts.index, counts.values, color=BLUE, width=0.8, edgecolor="white")
        else:
            ax.hist(data, bins=40, color=BLUE, edgecolor="white", linewidth=0.5)
        ax.axvline(data.median(), color=INK, linestyle="--", linewidth=1)
        ax.text(
            0.98,
            0.92,
            f"median {df[col].median():,.0f}\nskew {df[col].skew():.2f}",
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=8,
            color=INK_2,
        )
        ax.yaxis.set_major_formatter(THOUSANDS)
        ax.grid(axis="x", visible=False)
        ax.set_title(title)
    fig.suptitle("Univariate: distributions of key numeric features", x=0.01, ha="left", y=1.01)
    fig.tight_layout()
    return _save(fig, out / "02_numeric_distributions.png")


def categorical_counts(df: pd.DataFrame, out: Path) -> Path:
    cols = [
        ("hotel", "Hotel"),
        ("market_segment", "Market segment"),
        ("deposit_type", "Deposit type"),
        ("customer_type", "Customer type"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(11, 6))
    for ax, (col, title) in zip(axes.flat, cols, strict=True):
        counts = df[col].value_counts().sort_values()
        ax.barh(counts.index.astype(str), counts.values, color=BLUE, height=0.6)
        for y, v in enumerate(counts.values):
            ax.text(v, y, f" {v:,} ({v / len(df):.0%})", va="center", fontsize=8)
        ax.set_xlim(0, counts.max() * 1.3)
        ax.xaxis.set_major_formatter(THOUSANDS)
        ax.grid(axis="y", visible=False)
        ax.set_title(title)
    fig.suptitle("Univariate: bookings per category", x=0.01, ha="left", y=1.01)
    fig.tight_layout()
    return _save(fig, out / "03_categorical_counts.png")


# --- Bivariate -------------------------------------------------------------------------


def cancellation_by_category(df: pd.DataFrame, out: Path) -> Path:
    overall = df[TARGET].mean()
    cols = [
        ("deposit_type", "Deposit type"),
        ("market_segment", "Market segment"),
        ("customer_type", "Customer type"),
        ("hotel", "Hotel"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(11, 6))
    for ax, (col, title) in zip(axes.flat, cols, strict=True):
        grouped = df.groupby(col, observed=True)[TARGET]
        _rate_bars(ax, grouped.mean(), overall, title, grouped.count())
    fig.suptitle(
        f"Bivariate: cancellation rate by category (dashed line = overall {overall:.1%})",
        x=0.01,
        ha="left",
        y=1.01,
    )
    fig.tight_layout()
    return _save(fig, out / "04_cancellation_by_category.png")


def cancellation_by_bins(binned: pd.DataFrame, out: Path) -> Path:
    overall = binned[TARGET].mean()
    cols = [
        ("lead_time_bin", "Lead time"),
        ("adr_band", "Price band (ADR quintile)"),
        ("stay_length_bin", "Length of stay (nights)"),
        ("special_requests_bin", "Special requests"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.5))
    for ax, (col, title) in zip(axes.flat, cols, strict=True):
        rates = binned.groupby(col, observed=True)[TARGET].mean()
        ax.bar(rates.index.astype(str), rates.values, color=ORANGE, width=0.6)
        ax.axhline(overall, color=INK_2, linestyle="--", linewidth=1)
        for x, v in enumerate(rates.values):
            ax.text(x, v + 0.01, f"{v:.0%}", ha="center", fontsize=8)
        ax.set_ylim(0, max(0.6, rates.max() * 1.2))
        ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
        ax.tick_params(axis="x", labelsize=8)
        ax.grid(axis="x", visible=False)
        ax.set_title(title)
    fig.suptitle(
        f"Bivariate: cancellation rate by binned feature (dashed line = overall {overall:.1%})",
        x=0.01,
        ha="left",
        y=1.01,
    )
    fig.tight_layout()
    return _save(fig, out / "05_cancellation_by_bins.png")


def boxplots_by_target(df: pd.DataFrame, out: Path) -> Path:
    specs = [("lead_time", "Lead time (days)"), ("adr", "Average daily rate")]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for ax, (col, title) in zip(axes, specs, strict=True):
        data = [df.loc[df[TARGET] == k, col] for k in (0, 1)]
        box = ax.boxplot(
            data,
            tick_labels=[OUTCOME_LABELS[0], OUTCOME_LABELS[1]],
            patch_artist=True,
            widths=0.5,
            showfliers=False,
            medianprops={"color": INK, "linewidth": 1.5},
        )
        for patch, k in zip(box["boxes"], (0, 1), strict=True):
            patch.set_facecolor(OUTCOME_COLORS[k])
            patch.set_alpha(0.85)
            patch.set_edgecolor("white")
        for x, series in enumerate(data, start=1):
            ax.text(
                x + 0.3, series.median(), f"median {series.median():,.0f}", fontsize=8, va="center"
            )
        ax.grid(axis="x", visible=False)
        ax.set_title(title)
    fig.suptitle(
        "Bivariate: lead time and price by outcome (boxes = middle 50%, outliers hidden)",
        x=0.01,
        ha="left",
        y=1.02,
    )
    fig.tight_layout()
    return _save(fig, out / "06_boxplots_by_outcome.png")


def monthly_cancellation(df: pd.DataFrame, out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(10, 4))
    colors = {"City Hotel": BLUE, "Resort Hotel": AQUA}
    for hotel, color in colors.items():
        rates = df[df["hotel"] == hotel].groupby("arrival_date_month", observed=True)[TARGET].mean()
        labels = [m[:3] for m in rates.index]
        ax.plot(
            labels, rates.values, color=color, linewidth=2, marker="o", markersize=5, label=hotel
        )
        ax.text(len(labels) - 0.8, rates.values[-1], hotel, color=INK, fontsize=8, va="center")
    ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_ylim(0, None)
    ax.set_xlim(-0.5, 12.6)
    ax.legend(loc="lower left")
    ax.set_ylabel("Cancellation rate")
    ax.set_title("Bivariate: cancellation rate by arrival month and hotel")
    return _save(fig, out / "07_monthly_cancellation.png")


def lead_time_vs_adr(df: pd.DataFrame, out: Path, *, sample: int = 4_000, seed: int = 42) -> Path:
    pts = df.sample(min(sample, len(df)), random_state=seed)
    fig, ax = plt.subplots(figsize=(8, 5))
    for k in (0, 1):
        part = pts[pts[TARGET] == k]
        ax.scatter(
            part["lead_time"],
            part["adr"],
            s=9,
            alpha=0.45,
            color=OUTCOME_COLORS[k],
            edgecolors="none",
            label=OUTCOME_LABELS[k],
        )
    ax.set_xlabel("Lead time (days)")
    ax.set_ylabel("Average daily rate")
    ax.legend(loc="upper right", markerscale=2)
    ax.set_title(
        f"Bivariate: lead time vs price, coloured by outcome ({len(pts):,} sampled bookings)"
    )
    return _save(fig, out / "08_lead_time_vs_adr.png")


# --- Correlation heatmaps and importance ----------------------------------------------


def _heatmap(
    matrix: pd.DataFrame, title: str, cmap, vmin: float, vmax: float, min_label: float, path: Path
) -> Path:
    n = len(matrix)
    size = max(6.0, 0.45 * n + 2)
    fig, ax = plt.subplots(figsize=(size + 1, size))
    im = ax.imshow(matrix.values, cmap=cmap, vmin=vmin, vmax=vmax)
    ax.set_xticks(range(n), matrix.columns, rotation=60, ha="right", fontsize=8)
    ax.set_yticks(range(n), matrix.index, fontsize=8)
    ax.grid(False)
    for i in range(n):
        for j in range(n):
            v = matrix.values[i, j]
            if i != j and abs(v) >= min_label:
                # white text only on the dark ends of the ramp
                dark = v > 0.55 if vmin == 0 else abs(v) > 0.6
                ax.text(
                    j,
                    i,
                    f"{v:.2f}",
                    ha="center",
                    va="center",
                    fontsize=6.5,
                    color="white" if dark else INK,
                )
    fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    ax.set_title(title)
    return _save(fig, path)


def pearson_heatmap(pearson: pd.DataFrame, out: Path) -> Path:
    return _heatmap(
        pearson,
        "Pearson correlation: numeric features and target (labels where |r| >= 0.2)",
        DIVERGING,
        -1,
        1,
        0.2,
        out / "09_pearson_heatmap.png",
    )


def cramers_heatmap(matrix: pd.DataFrame, out: Path) -> Path:
    return _heatmap(
        matrix,
        "Cramér's V: association between categorical features",
        SEQUENTIAL,
        0,
        1,
        0.0,
        out / "10_cramers_v_heatmap.png",
    )


def importance_chart(importance: pd.DataFrame, out: Path, top: int = 15) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(16, 5.5))
    for ax, (col, title) in zip(
        axes,
        [
            ("rf_importance", "Random Forest (impurity)"),
            ("permutation_auc_drop", "Permutation: ROC-AUC drop"),
            ("mutual_info", "Mutual information"),
        ],
        strict=True,
    ):
        data = importance.nlargest(top, col).sort_values(col)
        ax.barh(data["feature"], data[col], color=BLUE, height=0.6)
        for y, v in enumerate(data[col]):
            ax.text(v, y, f" {v:.3f}", va="center", fontsize=7.5)
        ax.set_xlim(0, data[col].max() * 1.2)
        ax.tick_params(axis="y", labelsize=8)
        ax.grid(axis="y", visible=False)
        ax.set_title(f"{title} (top {top})")
    fig.suptitle("Feature importance for cancellation", x=0.01, ha="left", y=1.01)
    fig.tight_layout()
    return _save(fig, out / "11_feature_importance.png")


def draw_all(result: EdaResult, out: Path) -> list[Path]:
    """Draw every 1.4 chart. Returns the file paths."""
    _style()
    df = result.binned
    return [
        target_balance(df, out),
        numeric_distributions(df, out),
        categorical_counts(df, out),
        cancellation_by_category(df, out),
        cancellation_by_bins(df, out),
        boxplots_by_target(df, out),
        monthly_cancellation(df, out),
        lead_time_vs_adr(df, out),
        pearson_heatmap(result.pearson, out),
        cramers_heatmap(result.cramers_matrix, out),
        importance_chart(result.tables["feature_importance"], out),
    ]


__all__ = ["draw_all"]


# --- Model charts ----------------------------------------------------------------------

MODEL_COLORS = {"Logistic Regression": BLUE, "Random Forest": AQUA}


def roc_curves(result: ModelResult, out: Path) -> Path:
    fig, ax = plt.subplots(figsize=(6, 5.5))
    for name, (fpr, tpr) in result.roc.items():
        auc = float(result.metrics.set_index("model").loc[name, "roc_auc"])
        ax.plot(fpr, tpr, color=MODEL_COLORS[name], linewidth=2, label=f"{name} (AUC {auc:.3f})")
    ax.plot([0, 1], [0, 1], color=AXIS, linestyle="--", linewidth=1, label="Random guess (0.5)")
    ax.set_xlabel("False positive rate (kept bookings flagged)")
    ax.set_ylabel("True positive rate (cancellations caught)")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.01)
    ax.legend(loc="lower right")
    ax.set_title("ROC curves on the held-out test set")
    return _save(fig, out / "12_roc_curves.png")


def confusion_matrices(result: ModelResult, out: Path) -> Path:
    fig, axes = plt.subplots(1, len(result.confusion), figsize=(11, 4.5))
    labels = ["Not cancelled", "Cancelled"]
    for ax, (name, cm) in zip(np.atleast_1d(axes), result.confusion.items(), strict=True):
        ax.imshow(cm, cmap=SEQUENTIAL, vmin=0, vmax=cm.sum())
        for i in range(2):
            for j in range(2):
                share = cm[i, j] / cm[i].sum()
                ax.text(
                    j,
                    i,
                    f"{cm[i, j]:,}\n({share:.0%} of row)",
                    ha="center",
                    va="center",
                    fontsize=10,
                    color="white" if cm[i, j] > cm.sum() * 0.5 else INK,
                )
        ax.set_xticks([0, 1], labels)
        ax.set_yticks([0, 1], labels)
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual")
        ax.grid(False)
        ax.set_title(name + (" (selected)" if name == result.selected else ""))
    fig.suptitle("Confusion matrices on the test set (threshold 0.5)", x=0.01, ha="left", y=1.02)
    fig.tight_layout()
    return _save(fig, out / "13_confusion_matrices.png")


def model_comparison(result: ModelResult, out: Path) -> Path:
    metrics = ["accuracy", "precision", "recall", "f1", "roc_auc"]
    names = list(result.metrics["model"])
    table = result.metrics.set_index("model")
    x = np.arange(len(metrics))
    width = 0.38
    fig, ax = plt.subplots(figsize=(9, 4.2))
    for k, name in enumerate(names):
        values = table.loc[name, metrics].astype(float).values
        bars = ax.bar(
            x + (k - 0.5) * width,
            values,
            width,
            color=MODEL_COLORS[name],
            edgecolor="white",
            linewidth=1.5,
            label=name,
        )
        for bar, v in zip(bars, values, strict=True):
            ax.text(
                bar.get_x() + bar.get_width() / 2, v + 0.01, f"{v:.2f}", ha="center", fontsize=8
            )
    ax.set_xticks(x, ["Accuracy", "Precision", "Recall", "F1", "ROC-AUC"])
    ax.set_ylim(0, 1.1)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.1f}"))
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", ncols=2)
    ax.set_title("Model comparison on the held-out test set (threshold 0.5)")
    return _save(fig, out / "14_model_comparison.png")


def draw_model_charts(result: ModelResult, out: Path) -> list[Path]:
    _style()
    return [roc_curves(result, out), confusion_matrices(result, out), model_comparison(result, out)]
