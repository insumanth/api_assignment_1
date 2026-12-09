# Machine Learning Model (extension of 1.4): Predicting Cancellations

Code: `src/hotel_dataops/pipeline/model.py`. The model turns the EDA findings into a score for each booking: the probability that it will be cancelled.

## Features

The model uses the 87,228 clean bookings from 1.3 and the following inputs. Every one of them is known when the booking is made; the leakage columns were removed in 1.3.

| Group | Features | Preparation |
|---|---|---|
| Numeric (18) | `lead_time`, `stays_in_weekend_nights`, `stays_in_week_nights`, `total_nights`, `adults`, `children`, `babies`, `total_guests`, `is_repeated_guest`, `previous_cancellations`, `previous_bookings_not_canceled`, `days_in_waiting_list`, `adr`, `required_car_parking_spaces`, `total_of_special_requests`, `has_agent`, `has_company`, `block_size` | Standardised (z-score) for Logistic Regression; used as-is for Random Forest |
| Ordinal (1) | `arrival_date_month` | January = 0 … December = 11 |
| One-hot (7) | `hotel`, `meal`, `market_segment`, `distribution_channel`, `reserved_room_type`, `deposit_type`, `customer_type` | One column per category; unseen categories are ignored |
| Frequency (2) | `country`, `agent` | Share of training bookings with that value (unseen → 0) |

All preparation steps sit inside a scikit-learn `Pipeline` together with the model, and are **fitted on the training split only**. Scaling statistics and category frequencies therefore never use test bookings, so the test score is not inflated by information from the test data. The same pipeline is saved, so the API can send it raw booking fields.

## Train/test split

| Item | Value |
|---|---|
| Method | `train_test_split(test_size=0.2, stratify=is_canceled, random_state=42)` |
| Training set | 69,782 bookings (27.5% cancelled) |
| Test set (held out) | 17,446 bookings (27.5% cancelled) |

Stratifying keeps the cancellation rate the same in both sets. Both models use class weights so that the minority class (cancelled) is not ignored.

## Models

| Model | Role | Configuration |
|---|---|---|
| Logistic Regression | Baseline: simple, linear, easy to explain | `max_iter=2000`, `class_weight="balanced"` |
| Random Forest | Improved model: captures non-linear effects and interactions | 150 trees, `min_samples_leaf=3`, `class_weight="balanced_subsample"`, `random_state=42` |

## Results on the held-out test set (threshold 0.5)

| Model | Accuracy | Precision | Recall | F1 | ROC-AUC | Train ROC-AUC | Fit time |
|---|---:|---:|---:|---:|---:|---:|---:|
| Logistic Regression | 0.748 | 0.528 | 0.797 | 0.635 | 0.840 | 0.833 | 0.3 s |
| **Random Forest (selected)** | **0.828** | **0.652** | **0.800** | **0.719** | **0.905** | 0.967 | 1.0 s |

[[chart: 14_model_comparison | Model comparison on the held-out test set]]

[[chart: 12_roc_curves | ROC curves on the held-out test set]]

[[chart: 13_confusion_matrices | Confusion matrices on the test set (threshold 0.5)]]

**Selection criterion:** the highest ROC-AUC on the held-out test set, with F1 to break ties. ROC-AUC measures how well a model ranks risky bookings above safe ones, whatever threshold the hotel later chooses. The **Random Forest** wins on every metric: ROC-AUC 0.905 vs 0.840, F1 0.719 vs 0.635.

**Confusion matrices (test set, 17,446 bookings)**

| | Predicted not cancelled | Predicted cancelled |
|---|---:|---:|
| **Random Forest**: actually not cancelled | 10,596 (84%) | 2,048 (16%) |
| actually cancelled | 960 (20%) | 3,842 (80%) |
| **Logistic Regression**: actually not cancelled | 9,218 (73%) | 3,426 (27%) |
| actually cancelled | 973 (20%) | 3,829 (80%) |

Both models catch about 80% of cancellations. The Random Forest wrongly flags far fewer bookings that will actually be kept: 2,048 vs 3,426.

**Overfitting check.** The Random Forest scores 0.967 ROC-AUC on its training data and 0.905 on unseen data. The gap shows some memorisation, but the test score is the one reported, and it is still clearly better than the baseline. Logistic Regression scores the same on both (0.833 vs 0.840), as expected from a simpler model.

## Choosing a threshold (business trade-off)

A booking is flagged when its predicted probability is at or above a threshold. A lower threshold catches more cancellations but also flags more bookings that will be kept.

| Threshold | Bookings flagged | Precision | Recall | F1 | Accuracy |
|---:|---:|---:|---:|---:|---:|
| 0.3 | 50.2% | 0.517 | 0.944 | 0.668 | 0.742 |
| 0.4 | 42.5% | 0.577 | 0.890 | 0.700 | 0.790 |
| **0.5** | **33.8%** | **0.652** | **0.800** | **0.719** | **0.828** |
| 0.6 | 25.8% | 0.727 | 0.681 | 0.703 | 0.842 |
| 0.7 | 19.7% | 0.781 | 0.559 | 0.651 | 0.835 |

- **For a cheap action, such as a reminder email or asking to confirm the booking**, use a low threshold (0.3–0.4) to catch about 90% of cancellations.
- **For a costly action, such as overbooking a room or asking for a deposit**, use a higher threshold (0.6–0.7). Then 73–78% of flagged bookings really do cancel.
- **Threshold 0.5** gives the best balance (highest F1) and is the default.

## Persistence and prediction

| Item | Value |
|---|---|
| Model file | `outputs/models/cancellation_model.joblib`: the whole pipeline, including preparation (about 30 MB, git-ignored) |
| Metrics file | `outputs/models/metrics.json`: selected model, criterion, split, features, both models' metrics, threshold table, timestamp |
| Prediction | `predict(model, [booking, ...])` takes raw booking fields and returns cancellation probabilities. Missing numeric fields default to 0, and `block_size` defaults to 1 |
| Runtime | Splitting, training both models and scoring take about 2 seconds, so the model is retrained in every scheduled run |

## Interpretation

The model confirms the EDA. Its strongest signals are who sold the booking (agent, online travel agent segment), where the guest is from, the lead time, the price and commitment signals (parking, special requests). In practice the hotel can:

1. Score every new booking and review the highest-risk ones daily.
2. Send reminders to medium-risk bookings, and ask high-risk bookings with long lead times for a deposit.
3. Set overbooking levels per arrival date from the sum of predicted probabilities, instead of one average cancellation rate.
