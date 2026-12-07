# 1.1 Business Understanding

## Business problem

Hotels take bookings weeks or months before guests arrive, and many of those bookings are cancelled. In the dataset used here, **44,224 of 119,390 bookings (37.0%) were cancelled**: 41.7% at the city hotel and 27.8% at the resort hotel.

Each cancellation creates a problem for the hotel:

- **Lost revenue.** A room held for a booking that is later cancelled may stay empty if it is too late to resell it.
- **Overbooking risk.** To protect against empty rooms, hotels accept more bookings than they have rooms. If they overestimate cancellations, guests arrive to find no room, which costs compensation and reputation.
- **Poor planning.** Staffing, food purchasing and pricing depend on how many guests will actually arrive.

Today these decisions rely on a single average cancellation rate. A hotel that knows **which** bookings are likely to cancel, and **why**, can act on each booking: ask for a deposit, send a reminder, offer a flexible rate, or overbook by the right amount.

## Data-science question

> Given the details known when a booking is made, how likely is it to be cancelled, and which booking characteristics drive cancellation?

- **Type:** binary classification with explanation (feature importance and association analysis).
- **Target variable:** `is_canceled` (1 = cancelled, 0 = not cancelled).
- **Unit of analysis:** one booking.
- **Candidate drivers** to examine: lead time, deposit type, market segment and distribution channel, previous cancellations, special requests, car-parking requests, average daily rate (ADR), customer type and hotel type.

## Stakeholders

| Stakeholder | What they need from this project |
|---|---|
| Revenue management | Expected cancellations per arrival date, to set overbooking levels and prices |
| Reservations / front office | A list of high-risk bookings to confirm, remind or ask for a deposit |
| Hotel management | The main drivers of cancellation, to adjust policies (deposits, rate rules, channels) |
| Data / IT team | A repeatable, monitored pipeline whose status can be read through APIs |

## Project objectives

1. Ingest a public, real-world booking dataset automatically and validate it on every run (1.2).
2. Profile and clean the data: data types, summary statistics, missing values, imputation of numeric columns, duplicates, invalid values, target leakage and normalisation (1.3).
3. Explore the data: correlation coefficients, numeric and categorical associations, binning, encoding, feature importance, univariate and bivariate charts (1.4).
4. Train and compare a baseline and an improved cancellation model.
5. Automate steps 1.3 and 1.4 as Prefect workflows scheduled every 2 minutes, with all activity logged and shown on the Prefect Cloud dashboard (1.5).
6. Retrieve and display application details (flow, deployment, schedule, runs, logs, artifacts) through Prefect Cloud's built-in REST API, and test those APIs with Postman (3.1–3.3).

## Success measures

| Area | Measure |
|---|---|
| Data quality | Every run passes schema, row-count and target checks; zero missing values remain after imputation; the number of rows removed at each cleaning step is recorded |
| Analysis | The main cancellation drivers are identified and ranked consistently by more than one method (statistical association, Random Forest importance, mutual information) |
| Model | The improved model beats the baseline on ROC-AUC and F1 on a held-out test set |
| DataOps | The workflow runs every 2 minutes without manual action; each run's status, logs and results are visible in Prefect Cloud |
| API access | At least four application details are retrieved through the built-in API; every Postman test returns the expected HTTP status code |

## Scope and assumptions

- The data covers two hotels in Portugal (a city hotel and a resort hotel) with arrivals from 1 July 2015 to 31 August 2017. Results describe these hotels and are not claimed to hold for every hotel.
- The dataset has no booking ID. Exact duplicate rows are treated as duplicate records and removed (decision D11); this assumption is stated where the counts are reported.
- Only information available at booking time is used to explain or predict cancellation. Columns recorded after the outcome (`reservation_status`, `reservation_status_date`) are removed as target leakage.
