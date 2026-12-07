"""Shared fixtures: a synthetic raw dataset with the real schema."""

import numpy as np
import pandas as pd
import pytest

from hotel_dataops.pipeline.ingest import EXPECTED_COLUMNS
from hotel_dataops.pipeline.preprocess import MONTHS


def make_synthetic_raw(n: int = 600, seed: int = 0) -> pd.DataFrame:
    """Random bookings with the 32 source columns; cancellation depends on lead time
    and deposit type so the analysis has a real signal to find."""
    rng = np.random.default_rng(seed)
    lead = rng.integers(0, 400, n)
    deposit = rng.choice(["No Deposit", "Non Refund", "Refundable"], n, p=[0.8, 0.15, 0.05])
    p_cancel = 0.1 + 0.5 * (lead / 400) + 0.3 * (deposit == "Non Refund")
    canceled = (rng.random(n) < p_cancel).astype(int)
    df = pd.DataFrame(
        {
            "hotel": rng.choice(["City Hotel", "Resort Hotel"], n),
            "is_canceled": canceled,
            "lead_time": lead,
            "arrival_date_year": rng.choice([2016, 2017], n),
            "arrival_date_month": rng.choice(MONTHS, n),
            "arrival_date_week_number": rng.integers(1, 53, n),
            "arrival_date_day_of_month": rng.integers(1, 29, n),
            "stays_in_weekend_nights": rng.integers(0, 3, n),
            "stays_in_week_nights": rng.integers(0, 6, n),
            "adults": rng.integers(1, 4, n),
            "children": rng.choice([0.0, 1.0, 2.0, np.nan], n, p=[0.85, 0.1, 0.04, 0.01]),
            "babies": rng.choice([0, 1], n, p=[0.98, 0.02]),
            "meal": rng.choice(["BB", "HB", "SC"], n),
            "country": rng.choice(["PRT", "GBR", "FRA", "ESP", None], n),
            "market_segment": rng.choice(["Online TA", "Offline TA/TO", "Direct", "Groups"], n),
            "distribution_channel": rng.choice(["TA/TO", "Direct", "Corporate"], n),
            "is_repeated_guest": rng.choice([0, 1], n, p=[0.95, 0.05]),
            "previous_cancellations": rng.choice([0, 1], n, p=[0.9, 0.1]),
            "previous_bookings_not_canceled": rng.choice([0, 1], n, p=[0.9, 0.1]),
            "reserved_room_type": rng.choice(["A", "D", "E"], n),
            "assigned_room_type": rng.choice(["A", "D", "E"], n),
            "booking_changes": rng.choice([0, 1], n),
            "deposit_type": deposit,
            "agent": rng.choice([9.0, 240.0, 14.0, np.nan], n),
            "company": rng.choice([40.0, np.nan], n, p=[0.05, 0.95]),
            "days_in_waiting_list": rng.choice([0, 5], n, p=[0.95, 0.05]),
            "customer_type": rng.choice(["Transient", "Contract", "Group"], n),
            "adr": rng.uniform(40, 250, n).round(2),
            "required_car_parking_spaces": rng.choice([0, 1], n, p=[0.9, 0.1]),
            "total_of_special_requests": rng.integers(0, 4, n),
            "reservation_status": np.where(canceled == 1, "Canceled", "Check-Out"),
            "reservation_status_date": "2017-01-01",
        }
    )
    assert list(df.columns) == list(EXPECTED_COLUMNS)
    return df


@pytest.fixture(scope="session")
def synthetic_raw() -> pd.DataFrame:
    return make_synthetic_raw()
