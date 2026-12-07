"""1.2 Data ingestion: download the Hotel Booking Demand CSV, cache it, validate it.

The functions here are plain Python so they can be tested on their own and
wrapped as Prefect tasks later. Run directly for a one-off ingestion:

    uv run python -m hotel_dataops.pipeline.ingest
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd

from hotel_dataops.config import KAGGLE_URL, get_settings

logger = logging.getLogger(__name__)

TARGET = "is_canceled"

# Markers the source file uses for missing values (agent/company use "NULL").
NA_VALUES = ["NULL", "NA"]

EXPECTED_COLUMNS: tuple[str, ...] = (
    "hotel",
    "is_canceled",
    "lead_time",
    "arrival_date_year",
    "arrival_date_month",
    "arrival_date_week_number",
    "arrival_date_day_of_month",
    "stays_in_weekend_nights",
    "stays_in_week_nights",
    "adults",
    "children",
    "babies",
    "meal",
    "country",
    "market_segment",
    "distribution_channel",
    "is_repeated_guest",
    "previous_cancellations",
    "previous_bookings_not_canceled",
    "reserved_room_type",
    "assigned_room_type",
    "booking_changes",
    "deposit_type",
    "agent",
    "company",
    "days_in_waiting_list",
    "customer_type",
    "adr",
    "required_car_parking_spaces",
    "total_of_special_requests",
    "reservation_status",
    "reservation_status_date",
)


class DownloadError(RuntimeError):
    """The dataset could not be downloaded after all retries."""


class DataValidationError(ValueError):
    """The ingested data failed a validation check."""


@dataclass(frozen=True)
class ValidationCheck:
    check: str
    passed: bool
    detail: str


@dataclass
class IngestionMetadata:
    source_repository: str
    download_url: str
    loaded_from: str  # "download" or "cache"
    download_attempts: int
    local_path: str
    file_size_bytes: int
    sha256: str
    rows: int
    columns: int
    numeric_columns: int
    categorical_columns: int
    target_positive_rate: float
    duration_seconds: float
    ingested_at: str
    checks: list[ValidationCheck] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def download_csv(
    url: str,
    dest: Path,
    *,
    retries: int = 3,
    backoff_seconds: float = 2.0,
    timeout: float = 60.0,
    client: httpx.Client | None = None,
) -> int:
    """Download `url` to `dest`, retrying on HTTP or network errors.

    The file is written to a temporary name first and then renamed, so a failed
    download never overwrites a good cached copy. Returns the number of attempts.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    own_client = client is None
    client = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        for attempt in range(1, retries + 1):
            try:
                logger.info("Downloading dataset (attempt %d/%d): %s", attempt, retries, url)
                response = client.get(url)
                response.raise_for_status()
                tmp.write_bytes(response.content)
                tmp.replace(dest)
                logger.info("Downloaded %s bytes to %s", f"{len(response.content):,}", dest)
                return attempt
            except httpx.HTTPError as exc:
                logger.warning("Download attempt %d/%d failed: %s", attempt, retries, exc)
                if attempt < retries:
                    time.sleep(backoff_seconds * attempt)
    finally:
        tmp.unlink(missing_ok=True)
        if own_client:
            client.close()
    raise DownloadError(f"Could not download {url} after {retries} attempts")


def read_raw(path: Path) -> pd.DataFrame:
    """Read the raw CSV, treating the source's NULL/NA markers as missing."""
    return pd.read_csv(path, na_values=NA_VALUES)


def validate_raw(df: pd.DataFrame, *, min_rows: int) -> list[ValidationCheck]:
    """Run schema and size checks. Raises DataValidationError if any check fails."""
    missing = [c for c in EXPECTED_COLUMNS if c not in df.columns]
    extra = [c for c in df.columns if c not in EXPECTED_COLUMNS]
    target_values = set(df[TARGET].dropna().unique()) if TARGET in df.columns else set()

    checks = [
        ValidationCheck(
            "expected columns present",
            not missing,
            f"{len(EXPECTED_COLUMNS) - len(missing)}/{len(EXPECTED_COLUMNS)} present"
            + (f"; missing: {', '.join(missing)}" if missing else ""),
        ),
        ValidationCheck(
            "no unexpected columns",
            not extra,
            "none" if not extra else f"unexpected: {', '.join(extra)}",
        ),
        ValidationCheck(
            "enough records",
            len(df) >= min_rows,
            f"{len(df):,} rows (minimum {min_rows:,})",
        ),
        ValidationCheck(
            "target is binary 0/1",
            bool(target_values) and target_values <= {0, 1},
            f"values: {sorted(int(v) for v in target_values)}"
            if target_values
            else "target missing",
        ),
        ValidationCheck(
            "target has no missing values",
            TARGET in df.columns and not df[TARGET].isna().any(),
            f"{int(df[TARGET].isna().sum()) if TARGET in df.columns else 'n/a'} missing",
        ),
    ]
    for c in checks:
        log = logger.info if c.passed else logger.error
        log("Validation %-30s %s (%s)", c.check, "PASS" if c.passed else "FAIL", c.detail)

    failed = [c.check for c in checks if not c.passed]
    if failed:
        raise DataValidationError(f"Raw data failed validation: {', '.join(failed)}")
    return checks


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ingest(
    url: str | None = None,
    cache_path: Path | None = None,
    *,
    min_rows: int | None = None,
    retries: int | None = None,
    backoff_seconds: float | None = None,
    client: httpx.Client | None = None,
) -> tuple[pd.DataFrame, IngestionMetadata]:
    """Download (or fall back to the cached copy), read and validate the dataset."""
    settings = get_settings()
    url = url or settings.dataset_url
    cache_path = cache_path or settings.raw_csv_path
    min_rows = settings.min_rows if min_rows is None else min_rows
    retries = settings.download_retries if retries is None else retries
    backoff = settings.download_backoff_seconds if backoff_seconds is None else backoff_seconds

    start = time.perf_counter()
    try:
        attempts = download_csv(
            url,
            cache_path,
            retries=retries,
            backoff_seconds=backoff,
            timeout=settings.download_timeout_seconds,
            client=client,
        )
        loaded_from = "download"
    except DownloadError:
        if not cache_path.exists():
            logger.error("Download failed and no cached copy exists at %s", cache_path)
            raise
        logger.warning("Download failed; using cached copy at %s", cache_path)
        attempts, loaded_from = retries, "cache"

    df = read_raw(cache_path)
    logger.info("Read %s rows x %d columns", f"{len(df):,}", df.shape[1])
    checks = validate_raw(df, min_rows=min_rows)

    numeric = df.select_dtypes(include="number").shape[1]
    metadata = IngestionMetadata(
        source_repository=f"Kaggle: {KAGGLE_URL}",
        download_url=url,
        loaded_from=loaded_from,
        download_attempts=attempts,
        local_path=str(cache_path),
        file_size_bytes=cache_path.stat().st_size,
        sha256=_sha256(cache_path),
        rows=len(df),
        columns=df.shape[1],
        numeric_columns=numeric,
        categorical_columns=df.shape[1] - numeric,
        target_positive_rate=round(float(df[TARGET].mean()), 4),
        duration_seconds=round(time.perf_counter() - start, 3),
        ingested_at=datetime.now(UTC).isoformat(timespec="seconds"),
        checks=checks,
    )
    logger.info(
        "Ingestion complete: %s rows, %d columns, cancellation rate %.1f%%, from %s in %.2fs",
        f"{metadata.rows:,}",
        metadata.columns,
        metadata.target_positive_rate * 100,
        metadata.loaded_from,
        metadata.duration_seconds,
    )
    return df, metadata


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    _, meta = ingest()
    print("\nIngestion metadata")
    for key, value in meta.as_dict().items():
        if key != "checks":
            print(f"  {key:<22} {value}")
    print("\nValidation checks")
    for c in meta.checks:
        print(f"  {'PASS' if c.passed else 'FAIL'}  {c.check:<30} {c.detail}")


if __name__ == "__main__":
    main()
