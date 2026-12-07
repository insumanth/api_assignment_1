"""Unit tests for 1.2 ingestion: download retries, cache fallback and validation."""

from pathlib import Path

import httpx
import pandas as pd
import pytest

from hotel_dataops.pipeline.ingest import (
    EXPECTED_COLUMNS,
    DataValidationError,
    DownloadError,
    download_csv,
    ingest,
    read_raw,
    validate_raw,
)

URL = "https://example.test/hotels.csv"


def make_frame(rows: int = 4) -> pd.DataFrame:
    data = {col: [1] * rows for col in EXPECTED_COLUMNS}
    data["hotel"] = ["City Hotel"] * rows
    data["is_canceled"] = [i % 2 for i in range(rows)]
    data["agent"] = ["NULL"] + ["9"] * (rows - 1)
    data["company"] = ["NULL"] * rows
    return pd.DataFrame(data)


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode()


def client_with(*responses: httpx.Response | Exception) -> httpx.Client:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_read_raw_treats_null_marker_as_missing(tmp_path: Path) -> None:
    path = tmp_path / "hotels.csv"
    path.write_bytes(csv_bytes(make_frame()))
    df = read_raw(path)
    assert df["agent"].isna().sum() == 1
    assert df["company"].isna().all()


def test_validate_passes_on_good_frame() -> None:
    checks = validate_raw(make_frame(), min_rows=2)
    assert all(c.passed for c in checks)


def test_validate_fails_on_missing_column() -> None:
    with pytest.raises(DataValidationError, match="expected columns"):
        validate_raw(make_frame().drop(columns=["adr"]), min_rows=2)


def test_validate_fails_on_too_few_rows() -> None:
    with pytest.raises(DataValidationError, match="enough records"):
        validate_raw(make_frame(rows=4), min_rows=10)


def test_validate_fails_on_non_binary_target() -> None:
    df = make_frame()
    df.loc[0, "is_canceled"] = 2
    with pytest.raises(DataValidationError, match="target is binary"):
        validate_raw(df, min_rows=2)


def test_download_retries_then_succeeds(tmp_path: Path) -> None:
    dest = tmp_path / "raw" / "hotels.csv"
    client = client_with(httpx.Response(500), httpx.Response(200, content=b"a,b\n1,2\n"))
    attempts = download_csv(URL, dest, retries=3, backoff_seconds=0, client=client)
    assert attempts == 2
    assert dest.read_bytes() == b"a,b\n1,2\n"


def test_download_failure_keeps_existing_cache(tmp_path: Path) -> None:
    dest = tmp_path / "hotels.csv"
    dest.write_bytes(b"cached")
    client = client_with(httpx.ConnectError("down"), httpx.ConnectError("down"))
    with pytest.raises(DownloadError):
        download_csv(URL, dest, retries=2, backoff_seconds=0, client=client)
    assert dest.read_bytes() == b"cached"
    assert not (tmp_path / "hotels.csv.part").exists()


def test_ingest_downloads_and_validates(tmp_path: Path) -> None:
    dest = tmp_path / "hotels.csv"
    client = client_with(httpx.Response(200, content=csv_bytes(make_frame())))
    df, meta = ingest(URL, dest, min_rows=2, retries=1, backoff_seconds=0, client=client)
    assert meta.loaded_from == "download"
    assert (meta.rows, meta.columns) == (4, len(EXPECTED_COLUMNS))
    assert meta.target_positive_rate == 0.5
    assert len(df) == 4


def test_ingest_falls_back_to_cache(tmp_path: Path) -> None:
    dest = tmp_path / "hotels.csv"
    dest.write_bytes(csv_bytes(make_frame()))
    client = client_with(httpx.ConnectError("down"))
    _, meta = ingest(URL, dest, min_rows=2, retries=1, backoff_seconds=0, client=client)
    assert meta.loaded_from == "cache"


def test_ingest_without_cache_raises(tmp_path: Path) -> None:
    client = client_with(httpx.ConnectError("down"))
    with pytest.raises(DownloadError):
        ingest(
            URL, tmp_path / "hotels.csv", min_rows=2, retries=1, backoff_seconds=0, client=client
        )
