# 1.3 Data Pre-processing

Code: `src/hotel_dataops/pipeline/preprocess.py`. Each step below is a separate function, so it runs as its own task in the Prefect workflow (1.5) and publishes its table. Outputs: `data/processed/hotels_clean.csv`, `data/processed/hotels_normalised.csv` and one CSV per table in `outputs/preprocessing/`.

**Order of steps:** data types → summary statistics → missing-value check → count booking blocks → remove duplicates → remove invalid rows → impute missing values → remove target leakage → derive features → quality checks → normalisation.

[[screenshot: vs_03_preprocess | VS Code: run_preprocessing calls every 1.3 step in order (1.3.1 to 1.3.11)]]

## Row ledger (records before and after each step)


| Step | Rows before | Rows after | Removed | Rule |
|---|---:|---:|---:|---|
| Raw data (ingested) | 119,390 | 119,390 | 0 | Starting point |
| Remove exact duplicate rows | 119,390 | 87,396 | 31,994 | All 32 columns identical (no booking ID exists; see assumption below) |
| Remove bookings with zero guests | 87,396 | 87,230 | 166 | adults + children + babies = 0 |
| Remove negative ADR | 87,230 | 87,229 | 1 | Average daily rate below 0 |
| Remove extreme ADR | 87,229 | 87,228 | 1 | ADR above 1,000 (one booking at 5,400; the next highest is 510) |
| **Clean data** | | **87,228** | **32,162** | 33 columns |

**Assumption on duplicates.** The dataset has no booking ID, so two identical rows could be two real bookings (for example, rooms in one group booking) or one booking recorded twice. We treat them as repeated records and remove them, so that repeated records do not overweight some patterns.

**Effect on the target.** The removed duplicates are mostly cancellations (63.1% cancelled, and 13,549 of them are non-refundable bookings). Removing them lowers the cancellation rate from **37.0% to 27.5%**, and cuts the non-refundable bookings from 14,587 to 1,038 (1,037 after the invalid-row step). All later analysis uses the de-duplicated data, and the report states results on that basis: **37.0% of all records** and **27.5% of unique bookings** were cancelled.

### Keeping the group-booking signal: `block_size`

Most duplicates are blocks of rooms booked together (for example by a tour operator), and blocks cancel more often. Removing duplicates alone would hide this. So, **before** removing duplicates, each booking gets a `block_size`: the number of bookings that share every detail known at booking time (hotel, dates, lead time, stay, guests, channel, agent, room type, price, deposit, and so on). The outcome columns are left out of this count, so it uses only information available when the booking is made, and a block whose rooms had different outcomes still counts as one block.

| Block size | Clean bookings | Cancellation rate |
|---|---:|---:|
| 1 (single booking) | 76,371 | 26.3% |
| 2 | 6,038 | 33.5% |
| 3–5 | 2,423 | 32.7% |
| 6–10 | 950 | 36.6% |
| more than 10 | 1,446 | **53.0%** |

Bookings in large blocks are twice as likely to cancel as single bookings. `block_size` is kept as a feature for EDA and the model (largest block: 180 identical bookings).

## Data types

The raw file has 16 integer, 4 decimal and 12 text columns. Twelve columns change type in this step, and two more (`children`, `agent`) become whole numbers after imputation:

| Column(s) | Raw type | New type | Why |
|---|---|---|---|
| `hotel`, `meal`, `country`, `market_segment`, `distribution_channel`, `reserved_room_type`, `assigned_room_type`, `deposit_type`, `customer_type`, `reservation_status` | text (`str`) | `category` | Fixed set of labels; saves memory and enables category operations |
| `arrival_date_month` | text | ordered `category` (January … December) | Months have a natural order, not alphabetical |
| `reservation_status_date` | text | `datetime` | It is a date |
| `children` | decimal (because of missing values) | integer | Whole-number count, after imputation |
| `agent` | decimal (because of missing values) | integer | ID number, after imputation |

The clean dataset has 22 integer, 9 category, 1 decimal (`adr`) and 1 date (`arrival_date`) columns.

## Summary statistics (raw data, numeric columns)

| Column | Mean | Std | Min | Median | Max | Skew |
|---|---:|---:|---:|---:|---:|---:|
| `lead_time` (days) | 104.0 | 106.9 | 0 | 69 | 737 | 1.35 |
| `stays_in_weekend_nights` | 0.93 | 1.00 | 0 | 1 | 19 | 1.38 |
| `stays_in_week_nights` | 2.50 | 1.91 | 0 | 2 | 50 | 2.86 |
| `adults` | 1.86 | 0.58 | 0 | 2 | 55 | 18.32 |
| `children` | 0.10 | 0.40 | 0 | 0 | 10 | 4.11 |
| `babies` | 0.01 | 0.10 | 0 | 0 | 10 | 24.65 |
| `previous_cancellations` | 0.09 | 0.84 | 0 | 0 | 26 | 24.46 |
| `days_in_waiting_list` | 2.32 | 17.60 | 0 | 0 | 391 | 11.94 |
| `adr` (price per night) | 101.83 | 50.54 | −6.38 | 94.58 | 5,400 | 10.53 |
| `total_of_special_requests` | 0.57 | 0.79 | 0 | 0 | 5 | 1.35 |

Most count columns are strongly right-skewed: most bookings have no children, no previous cancellations and no waiting time, with a few large values. `adr` shows the invalid negative value and the extreme 5,400.

## Summary statistics (raw data, categorical columns)

| Column | Distinct values | Most common | Share |
|---|---:|---|---:|
| `hotel` | 2 | City Hotel | 66.4% |
| `arrival_date_month` | 12 | August | 11.6% |
| `meal` | 5 | BB (bed & breakfast) | 77.3% |
| `country` | 177 | PRT (Portugal) | 40.7% |
| `market_segment` | 8 | Online TA | 47.3% |
| `distribution_channel` | 5 | TA/TO | 82.0% |
| `deposit_type` | 3 | No Deposit | 87.6% |
| `customer_type` | 4 | Transient | 75.1% |

## Missing values

| Column | Type | Missing (raw) | % (raw) | Missing after cleaning rows | Missing after imputation |
|---|---|---:|---:|---:|---:|
| `company` | numeric ID | 112,593 | 94.31 | 81,991 | 0 (column replaced by flag) |
| `agent` | numeric ID | 16,340 | 13.69 | 12,141 | 0 |
| `country` | categorical | 488 | 0.41 | 447 | 0 |
| `children` | numeric | 4 | 0.00 | 4 | 0 |

## Imputation

| Column | Strategy | Fill value | Values filled | Reason |
|---|---|---|---:|---|
| `children` (numeric) | Median | 0 | 4 | Count variable, heavily skewed; the median keeps it a whole number, the mean (0.14) would not |
| `agent` (numeric ID) | Constant + flag | 0, plus `has_agent` | 12,141 | Missing means no travel agent was involved; 0 marks "no agent" and `has_agent` keeps that information |
| `company` (numeric ID) | Flag, then drop | `has_company` | 81,991 | 94% missing is too sparse to impute an ID; only whether a company booked/paid is kept |
| `country` (categorical) | Constant | "Unknown" | 447 | Country not recorded; a separate category avoids guessing |

After imputation, the dataset has **0 missing values** (checked automatically).

## Target leakage removed

| Column | Why it is removed |
|---|---|
| `reservation_status` | Final status (Canceled / Check-Out / No-Show) restates the target |
| `reservation_status_date` | Date the final status was set, recorded after the outcome |
| `assigned_room_type` | Room given at check-in. Bookings whose room changed cancel only 4.7% of the time vs 31.5% otherwise, because the change happens when the guest arrives |
| `booking_changes` | Counts changes until check-in or cancellation, so its final value is not known when the booking is made |

## Derived features

| Feature | Definition |
|---|---|
| `total_nights` | `stays_in_weekend_nights` + `stays_in_week_nights` |
| `total_guests` | `adults` + `children` + `babies` |
| `arrival_date` | Year, month and day of arrival as one date (for seasonality) |
| `has_agent` | 1 if a travel agent made the booking |
| `has_company` | 1 if a company made or paid for the booking |
| `block_size` | Number of bookings with identical booking-time details (rooms booked as a block); counted before duplicates are removed |

## Quality checks (the run fails if any check fails)

| Check | Result |
|---|---|
| No missing values remain | PASS (0 missing cells) |
| No leakage columns remain | PASS |
| ADR within 0–1,000 | PASS (min 0.00, max 510.00) |
| Every booking has a guest | PASS (min total guests 1) |
| Target is binary 0/1 | PASS (cancellation rate 27.5%) |

## Normalisation

Numeric columns have very different ranges (for example `lead_time` 0–737 days, `adr` 0–510, `babies` 0–10). Min-Max scaling maps each to [0, 1] so that no column dominates because of its units. The scaled copy is saved as `hotels_normalised.csv`; the unscaled clean data is kept for EDA so values stay readable.

| Column | Original min | Original max | Original mean | Normalised min | Normalised max | Normalised mean |
|---|---:|---:|---:|---:|---:|---:|
| `lead_time` | 0 | 737 | 79.97 | 0 | 1 | 0.109 |
| `stays_in_weekend_nights` | 0 | 19 | 1.01 | 0 | 1 | 0.053 |
| `stays_in_week_nights` | 0 | 50 | 2.62 | 0 | 1 | 0.052 |
| `total_nights` | 0 | 69 | 3.63 | 0 | 1 | 0.053 |
| `adults` | 0 | 55 | 1.88 | 0 | 1 | 0.034 |
| `children` | 0 | 10 | 0.14 | 0 | 1 | 0.014 |
| `babies` | 0 | 10 | 0.01 | 0 | 1 | 0.001 |
| `total_guests` | 1 | 55 | 2.03 | 0 | 1 | 0.019 |
| `block_size` | 1 | 180 | 1.61 | 0 | 1 | 0.003 |
| `previous_cancellations` | 0 | 26 | 0.03 | 0 | 1 | 0.001 |
| `previous_bookings_not_canceled` | 0 | 72 | 0.18 | 0 | 1 | 0.003 |
| `days_in_waiting_list` | 0 | 391 | 0.75 | 0 | 1 | 0.002 |
| `adr` | 0 | 510 | 106.46 | 0 | 1 | 0.209 |
| `required_car_parking_spaces` | 0 | 8 | 0.08 | 0 | 1 | 0.011 |
| `total_of_special_requests` | 0 | 5 | 0.70 | 0 | 1 | 0.140 |

Min-Max scaling is sensitive to extreme values: a few very large values (for example 55 adults) squeeze most bookings close to 0. For the model (see Machine Learning Model), scaling is fitted on the training data only, so that no information from the test data leaks in.

## Run evidence

The full pass on 119,390 rows takes about 3 seconds. Every step is logged:

```
INFO  Data types: 12 columns converted (32 total)
INFO  Missing values: 129,425 cells in 4 columns (company=112,593, agent=16,340, country=488, children=4)
INFO  Block size: 42,867 records belong to blocks of 2 or more identical bookings (max 180)
INFO  Duplicates: removed 31,994 rows (119390 -> 87396)
INFO  Remove bookings with zero guests: removed 166 rows
INFO  Remove negative ADR: removed 1 rows
INFO  Remove extreme ADR: removed 1 rows
INFO  Imputation: children median -> 0.0 (4 filled)
INFO  Imputation: agent constant -> 0 (12141 filled)
INFO  Imputation: company flag, then drop -> has_company (81991 filled)
INFO  Imputation: country constant -> Unknown (447 filled)
INFO  Missing values: 0 cells in 0 columns (none)
INFO  Target leakage: dropped reservation_status, reservation_status_date, assigned_room_type, booking_changes
INFO  Quality check no missing values remain     PASS (0 missing cells)
INFO  Normalisation: Min-Max scaled 15 columns to [0, 1]
INFO  Pre-processing complete: 119,390 -> 87,228 rows (32,162 removed), 32 -> 33 columns
```
