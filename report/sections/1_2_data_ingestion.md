# 1.2 Data Ingestion

## Source dataset

| Item | Value |
|---|---|
| Dataset | Hotel Booking Demand |
| Public repository | Kaggle: <https://www.kaggle.com/datasets/jessemostipak/hotel-booking-demand> |
| Original publication | Antonio, N., de Almeida, A. & Nunes, L. (2019). *Hotel booking demand datasets*. Data in Brief, 22, 41–49. <https://doi.org/10.1016/j.dib.2018.11.126> (open access, Creative Commons Attribution licence) |
| Download URL used by the pipeline | <https://raw.githubusercontent.com/rfordatascience/tidytuesday/master/data/2020/2020-02-11/hotels.csv> (public mirror of the same file; no login needed) |
| Hotels | City Hotel 79,330 bookings; Resort Hotel 40,060 bookings |
| Arrival dates | 1 July 2015 to 31 August 2017 (26 months) |
| Records × columns | **119,390 × 32** (20 numeric, 12 text/categorical) |
| Target | `is_canceled`: 44,224 cancelled (37.0%), 75,166 not cancelled |
| File size | 16,855,599 bytes (SHA-256 `7c2ae42a…7b1fc06`) |

The two hotel files described in the paper (31 variables each) are combined in this file, with an extra `hotel` column, giving 32 columns.

**Why this dataset is suitable.** It holds real bookings rather than synthetic data, has almost 120,000 records (far more than a meaningful classification experiment needs), and contains the data-quality problems the pre-processing step must handle: missing values in four columns, about 32,000 duplicate rows, invalid and extreme prices, bookings with no guests, and two columns that leak the outcome.

### Column groups

| Group | Columns |
|---|---|
| Hotel and target | `hotel`, `is_canceled` |
| Booking timing | `lead_time`, `arrival_date_year`, `arrival_date_month`, `arrival_date_week_number`, `arrival_date_day_of_month` |
| Stay and guests | `stays_in_weekend_nights`, `stays_in_week_nights`, `adults`, `children`, `babies`, `meal` |
| Customer and channel | `country`, `market_segment`, `distribution_channel`, `is_repeated_guest`, `customer_type`, `agent`, `company` |
| Booking history | `previous_cancellations`, `previous_bookings_not_canceled`, `booking_changes`, `days_in_waiting_list` |
| Room and price | `reserved_room_type`, `assigned_room_type`, `deposit_type`, `adr`, `required_car_parking_spaces`, `total_of_special_requests` |
| Outcome (leakage, removed in 1.3) | `reservation_status`, `reservation_status_date` |

## How ingestion works

Code: `src/hotel_dataops/pipeline/ingest.py`.

1. **Download** the CSV over HTTPS with up to **3 attempts** and an increasing wait between attempts. The file is written to a temporary name and renamed only when complete, so a failed download never damages the cached copy.
2. **Cache** the file at `data/raw/hotels.csv`. If every download attempt fails, the pipeline **falls back to the cached copy** and records that it did so; with no cache, the run fails.
3. **Read** it with pandas, treating the source's `NULL` and `NA` markers as missing values.
4. **Validate** the data. Any failed check stops the run:

| Check | Result (2026-12-07) |
|---|---|
| All 32 expected columns present | PASS (32/32) |
| No unexpected columns | PASS |
| Enough records (minimum 50,000) | PASS (119,390) |
| Target is binary 0/1 | PASS |
| Target has no missing values | PASS (0 missing) |

5. **Record metadata** for the run: source, URL, whether the data came from download or cache, number of attempts, file size, SHA-256 checksum, rows, columns, cancellation rate, duration and timestamp. Every step is logged.

## Ingestion run (evidence)

```
INFO    Downloading dataset (attempt 1/3): https://raw.githubusercontent.com/.../hotels.csv
INFO    Downloaded 16,855,599 bytes to data/raw/hotels.csv
INFO    Read 119,390 rows x 32 columns
INFO    Validation expected columns present       PASS (32/32 present)
INFO    Validation no unexpected columns          PASS (none)
INFO    Validation enough records                 PASS (119,390 rows (minimum 50,000))
INFO    Validation target is binary 0/1           PASS (values: [0, 1])
INFO    Validation target has no missing values   PASS (0 missing)
INFO    Ingestion complete: 119,390 rows, 32 columns, cancellation rate 37.0%, from download in 2.21s
```

## First look at data quality (handled in 1.3)

| Issue | Count |
|---|---|
| Missing `children` | 4 |
| Missing `country` | 488 |
| Missing `agent` | 16,340 |
| Missing `company` | 112,593 (94.3%) |
| Exact duplicate rows | 31,994 (119,390 → 87,396 after removal) |
| Negative `adr` | 1 (minimum −6.38) |
| Extreme `adr` | maximum 5,400 |
| Bookings with zero guests | 180 |
| Outcome-leaking columns | 2 |
