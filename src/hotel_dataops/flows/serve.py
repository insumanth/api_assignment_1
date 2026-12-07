"""Run the pipeline from this machine, reporting to Prefect Cloud.

    uv run python -m hotel_dataops.flows.serve          # serve on the 2-minute schedule
    uv run python -m hotel_dataops.flows.serve --once   # run once now (no schedule)

`serve` registers the deployment in Prefect Cloud, then keeps polling for scheduled
runs and executes them here. Stop with Ctrl+C (the schedule is paused on shutdown).
"""

import argparse
import os

from dotenv import load_dotenv

from hotel_dataops.config import PROJECT_ROOT

# Must happen before Prefect is imported: Prefect reads these settings at import time.
load_dotenv(PROJECT_ROOT / ".env")
os.environ.setdefault("PREFECT_LOGGING_EXTRA_LOGGERS", "hotel_dataops")

from hotel_dataops import __version__
from hotel_dataops.flows.pipeline_flow import (
    CRON,
    DEPLOYMENT_NAME,
    TAGS,
    configure_file_logging,
    hotel_pipeline,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="run the flow once and exit")
    args = parser.parse_args()

    log_path = configure_file_logging()
    print(f"Prefect API: {os.environ.get('PREFECT_API_URL', '(not set)').split('/accounts')[0]}")
    print(f"Local log file: {log_path}")

    if args.once:
        hotel_pipeline()
        return

    hotel_pipeline.serve(
        name=DEPLOYMENT_NAME,
        cron=CRON,
        tags=TAGS,
        version=__version__,
        description=(
            "Every 2 minutes: ingest the Hotel Booking Demand dataset (1.2), pre-process it "
            "(1.3), run EDA (1.4), retrain the cancellation model and publish logs, tables "
            "and a run report to Prefect Cloud."
        ),
        global_limit=1,  # never two runs at once
        limit=1,
    )


if __name__ == "__main__":
    main()
