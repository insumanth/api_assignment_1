"""Draw the architecture and pipeline diagrams for the report (PNG).

uv run python report/diagrams.py   ->  report/build/figures/{architecture,pipeline}.png
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).parent / "build" / "figures"
INK, INK_2 = "#191919", "#5f6368"
FILLS = {
    "source": ("#f4f9ff", "#84b9f3"),
    "orch": ("#eaf3fd", "#257de0"),
    "cloud": ("#e6f8f3", "#00a888"),
    "api": ("#fff2ea", "#f47230"),
    "store": ("#f4f4f5", "#9a9a9a"),
}


def box(ax, x, y, w, h, title, lines=(), kind="orch", title_size=10):
    fill, edge = FILLS[kind]
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.02,rounding_size=0.08",
            facecolor=fill,
            edgecolor=edge,
            linewidth=1.6,
        )
    )
    ty, va = (y + h - 0.18, "top") if lines or h > 1.2 else (y + h / 2, "center")
    ax.text(
        x + w / 2, ty, title, ha="center", va=va, fontsize=title_size, fontweight="bold", color=INK
    )
    for i, line in enumerate(lines):
        ax.text(
            x + w / 2, y + h - 0.52 - i * 0.27, line, ha="center", va="top", fontsize=8, color=INK_2
        )


def arrow(ax, x1, y1, x2, y2, label="", dashed=False):
    ax.add_patch(
        FancyArrowPatch(
            (x1, y1),
            (x2, y2),
            arrowstyle="-|>",
            mutation_scale=14,
            linewidth=1.4,
            color=INK_2,
            linestyle="--" if dashed else "-",
        )
    )
    if label:
        ax.text(
            (x1 + x2) / 2,
            (y1 + y2) / 2 + 0.12,
            label,
            ha="center",
            va="bottom",
            fontsize=7.5,
            color=INK_2,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1},
        )


def architecture() -> Path:
    fig, ax = plt.subplots(figsize=(13, 6.4))
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 6.4)
    ax.axis("off")

    box(
        ax,
        0.2,
        3.9,
        2.3,
        1.7,
        "Data source",
        ["Hotel Booking Demand", "119,390 bookings", "Kaggle / public CSV"],
        "source",
    )
    box(
        ax,
        3.1,
        3.2,
        3.4,
        3.0,
        "Orchestration (this machine)",
        [
            "serve: deployment, cron */2 * * * *",
            "flow hotel-cancellation-pipeline",
            "1.2 ingest  →  1.3 sub-flow",
            "→  1.4 sub-flow  →  model",
            "→  run report",
            "27 tasks · ~30 s per run",
        ],
        "orch",
    )
    box(
        ax,
        7.2,
        3.2,
        2.9,
        3.0,
        "Prefect Cloud",
        [
            "scheduler + run states",
            "logs of every step",
            "24 artifacts per run",
            "automation: alert on failure",
            "built-in REST API",
            "(cloud dashboard)",
        ],
        "cloud",
    )
    box(ax, 10.6, 4.6, 2.2, 1.5, "Postman", ["15 requests + tests", "200 201 401 404 422"], "api")
    box(
        ax,
        10.6,
        2.9,
        2.2,
        1.5,
        "Python scripts",
        ["show_app_details (3.2)", "api_checks (3.3)"],
        "api",
    )
    box(
        ax,
        7.2,
        0.3,
        2.9,
        2.2,
        "FastAPI service",
        ["11 endpoints · Swagger /docs", "status/history via Cloud API", "results · predictions"],
        "api",
    )
    box(ax, 10.6, 0.3, 2.2, 2.2, "Browser", ["web dashboard", "Prefect Cloud UI"], "source")
    box(
        ax,
        3.1,
        0.3,
        3.4,
        2.2,
        "Artifacts (local)",
        ["data/raw, data/processed", "outputs/: tables, charts, model", "logs/pipeline.log"],
        "store",
    )

    arrow(ax, 2.5, 4.75, 3.1, 4.75, "download")
    arrow(ax, 7.2, 5.4, 6.5, 5.4, "run due")
    arrow(ax, 6.5, 4.2, 7.2, 4.2, "states, logs, artifacts")
    arrow(ax, 10.1, 5.35, 10.6, 5.35)
    arrow(ax, 10.1, 3.65, 10.6, 3.65, "REST")
    arrow(ax, 8.65, 3.2, 8.65, 2.5, "REST API")
    arrow(ax, 4.8, 3.2, 4.8, 2.5, "writes")
    arrow(ax, 6.5, 1.4, 7.2, 1.4, "reads")
    arrow(ax, 10.1, 1.4, 10.6, 1.4, "HTTP")

    legend = [
        ("Orchestration", "orch"),
        ("Cloud / observability", "cloud"),
        ("API layer", "api"),
        ("Artifacts", "store"),
    ]
    for i, (label, kind) in enumerate(legend):
        fill, edge = FILLS[kind]
        ax.add_patch(
            FancyBboxPatch(
                (0.25, 2.9 - i * 0.42),
                0.28,
                0.22,
                boxstyle="round,pad=0.01",
                facecolor=fill,
                edgecolor=edge,
                linewidth=1.4,
            )
        )
        ax.text(0.65, 3.01 - i * 0.42, label, va="center", fontsize=8, color=INK_2)

    return save(fig, "architecture")


def pipeline() -> Path:
    fig, ax = plt.subplots(figsize=(11, 10.5))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 10.5)
    ax.axis("off")

    box(ax, 0.6, 9.4, 5.2, 0.8, "Prefect Cloud scheduler: cron */2 * * * *", kind="cloud")
    box(ax, 0.6, 8.2, 5.2, 0.8, "1.2 Ingest data (task)", kind="orch")
    steps13 = [
        "1.3.1 Convert data types",
        "1.3.2 Summary statistics",
        "1.3.3 Check missing values",
        "1.3.4 Count booking blocks",
        "1.3.5 Remove duplicates",
        "1.3.6 Remove invalid rows",
        "1.3.7 Impute missing values",
        "1.3.8 Remove target leakage",
        "1.3.9 Derive features",
        "1.3.10 Quality checks (gate)",
        "1.3.11 Normalise",
        "1.3.12 Publish artifacts",
    ]
    left, right = steps13[:6], steps13[6:]
    box(ax, 0.6, 5.3, 5.2, 2.5, "Sub-flow hotel-preprocessing-1-3", kind="orch")
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        ax.text(0.85, 7.25 - i * 0.3, a, fontsize=7.8, color=INK_2)
        ax.text(3.3, 7.25 - i * 0.3, b, fontsize=7.8, color=INK_2)
    steps14 = [
        "1.4.1 Correlation coefficients",
        "1.4.2 Numeric vs target",
        "1.4.3 Categorical vs target",
        "1.4.4 Categorical vs categorical",
        "1.4.5 Numeric vs categorical",
        "1.4.6 Binning",
        "1.4.7 Encoding",
        "1.4.8 Feature importance",
        "1.4.9 Draw charts",
        "1.4.10 Publish artifacts",
    ]
    box(ax, 0.6, 2.6, 5.2, 2.3, "Sub-flow hotel-eda-1-4", kind="orch")
    for i, (a, b) in enumerate(zip(steps14[:5], steps14[5:], strict=True)):
        ax.text(0.85, 4.35 - i * 0.3, a, fontsize=7.8, color=INK_2)
        ax.text(3.3, 4.35 - i * 0.3, b, fontsize=7.8, color=INK_2)
    box(ax, 0.6, 1.4, 5.2, 0.8, "Train and evaluate model (task)", kind="orch")
    box(ax, 0.6, 0.2, 5.2, 0.8, "Publish run report (task)", kind="orch")

    for y1, y2 in [(9.4, 9.0), (8.2, 7.8), (5.3, 4.9), (2.6, 2.2), (1.4, 1.0)]:
        arrow(ax, 3.2, y1, 3.2, y2)

    outputs = [
        (8.6, "raw CSV (cached) · source metadata · 5 validation checks"),
        (
            6.55,
            "clean data 87,228 rows · normalised data · 10 tables\n(row ledger, missing values, imputation, quality checks …)",
        ),
        (3.75, "9 tables · 11 charts\n(correlations, Cramér's V, bins, encoding, importance)"),
        (1.8, "Random Forest vs Logistic Regression · model.joblib · metrics"),
        (0.6, "markdown run report (durations, ledger, drivers, model)"),
    ]
    for y, text in outputs:
        arrow(ax, 5.8, y, 6.4, y, dashed=True)
        ax.text(6.5, y, text, va="center", fontsize=8.2, color=INK)
    ax.text(
        6.5,
        9.8,
        "Outputs (local files + Prefect Cloud artifacts)",
        fontsize=9,
        fontweight="bold",
        color=INK,
        va="center",
    )
    return save(fig, "pipeline")


def save(fig, name: str) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.png"
    fig.savefig(path, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def main() -> list[Path]:
    return [architecture(), pipeline()]


if __name__ == "__main__":
    for p in main():
        print(p)
