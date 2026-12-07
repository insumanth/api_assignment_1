"""Project settings: paths, dataset source and thresholds.

Values can be overridden with environment variables or the project `.env` file
(for example `DATASET_URL=...`).
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

KAGGLE_DATASET = "jessemostipak/hotel-booking-demand"
KAGGLE_URL = f"https://www.kaggle.com/datasets/{KAGGLE_DATASET}"
DEFAULT_DATASET_URL = (
    "https://raw.githubusercontent.com/rfordatascience/tidytuesday/"
    "master/data/2020/2020-02-11/hotels.csv"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    dataset_url: str = DEFAULT_DATASET_URL
    data_dir: Path = PROJECT_ROOT / "data"
    outputs_dir: Path = PROJECT_ROOT / "outputs"
    logs_dir: Path = PROJECT_ROOT / "logs"

    # Ingestion
    download_retries: int = 3
    download_backoff_seconds: float = 2.0
    download_timeout_seconds: float = 60.0
    min_rows: int = 50_000

    @property
    def raw_csv_path(self) -> Path:
        return self.data_dir / "raw" / "hotels.csv"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"


@lru_cache
def get_settings() -> Settings:
    return Settings()
