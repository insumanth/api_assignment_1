# 1.4 Exploratory Data Analysis

Code: `src/hotel_dataops/pipeline/eda.py` (analysis) and `src/hotel_dataops/pipeline/charts.py` (charts). Input: the 87,228 clean bookings from 1.3, of which 27.5% were cancelled. Every table is saved to `outputs/eda/` and every chart to `outputs/charts/`. The full analysis, including the charts, takes about 5 seconds.

Chart colours are fixed throughout: **blue = not cancelled**, **orange = cancelled**. The pair was checked for colour-blind separation with a palette validator. Rate charts show a dashed line at the overall rate (27.5%) for comparison.

## 1.4.1 Correlation coefficients (numeric features)

Pearson (linear) and Spearman (rank) correlations were calculated for 19 numeric features and the target.

[[chart: 09_pearson_heatmap | Pearson correlation between numeric features and the target]]

**Correlation with the target (`is_canceled`)**

| Feature | Pearson r | Spearman ρ | Direction |
|---|---:|---:|---|
| `lead_time` | 0.185 | 0.226 | Booked further ahead → cancels more |
| `required_car_parking_spaces` | −0.184 | −0.186 | Asked for parking → cancels less |
| `has_agent` | 0.133 | 0.133 | Booked through an agent → cancels more |
| `adr` | 0.133 | 0.142 | Higher price → cancels more |
| `total_of_special_requests` | −0.121 | −0.128 | More requests → cancels less |
| `total_guests` | 0.099 | 0.101 | |
| `has_company` | −0.094 | −0.094 | Company booking → cancels less |
| `is_repeated_guest` | −0.089 | −0.089 | Returning guest → cancels less |
| `block_size` | 0.075 | 0.076 | Part of a block → cancels more |
| `previous_cancellations` | 0.052 | 0.127 | Spearman higher: the effect is about having *any* previous cancellation |

No single numeric feature has a strong linear relationship with cancellation (all |r| < 0.2). Cancellation depends on several features together, which is why the model (next section) combines them.

**Strongest relationships between features** (redundancy to keep in mind for the model)

| Feature A | Feature B | Pearson r | Why |
|---|---|---:|---|
| `stays_in_week_nights` | `total_nights` | 0.95 | `total_nights` is built from it |
| `adults` | `total_guests` | 0.80 | `total_guests` is built from it |
| `stays_in_weekend_nights` | `total_nights` | 0.78 | Same |
| `has_agent` | `has_company` | −0.60 | Bookings come through an agent *or* a company, rarely both |
| `is_repeated_guest` | `previous_bookings_not_canceled` | 0.44 | Returning guests have a booking history |
| `total_guests` | `adr` | 0.40 | More guests → larger, more expensive rooms |

## 1.4.2 Numeric features vs the target (point-biserial correlation)

The point-biserial correlation is the correlation between a numeric feature and a 0/1 target. With a 0/1 target it is the same as Pearson r (small differences in the tables are rounding), and it comes with a significance test.

| Feature | r | p-value |
|---|---:|---|
| `lead_time` | 0.185 | < 0.001 |
| `required_car_parking_spaces` | −0.185 | < 0.001 |
| `has_agent` | 0.133 | < 0.001 |
| `adr` | 0.133 | < 0.001 |
| `total_of_special_requests` | −0.121 | < 0.001 |
| `days_in_waiting_list` | 0.005 | 0.16 (not significant) |
| `arrival_date_week_number` | 0.002 | 0.62 (not significant) |

Seventeen of the 19 features are significantly related to cancellation (p < 0.001). Time on the waiting list and the week of arrival are not.

## 1.4.3 Categorical features vs the target (Cramér's V and chi-square)

Cramér's V measures the association between two categorical variables, from 0 (none) to 1 (perfect). The bias-corrected version is used, so that `country`'s 178 categories do not inflate it.

| Feature | Categories | Cramér's V | Chi-square p |
|---|---:|---:|---|
| `market_segment` | 8 | 0.221 | < 0.001 |
| `country` | 178 | 0.193 | < 0.001 |
| `deposit_type` | 3 | 0.165 | < 0.001 |
| `distribution_channel` | 5 | 0.152 | < 0.001 |
| `customer_type` | 4 | 0.127 | < 0.001 |
| `arrival_date_month` | 12 | 0.085 | < 0.001 |
| `hotel` | 2 | 0.072 | < 0.001 |
| `meal` | 5 | 0.064 | < 0.001 |
| `reserved_room_type` | 9 | 0.056 | < 0.001 |

[[chart: 04_cancellation_by_category | Bivariate: cancellation rate by deposit type, market segment, customer type and hotel]]

- **Deposit type:** non-refundable bookings cancel **95%** of the time (1,037 bookings after cleaning) vs 27% with no deposit. Most non-refundable bookings belong to large blocks of identical bookings (correlation ratio 0.37 between `block_size` and deposit type, 1.4.5), which suggests group allotments released in bulk rather than individual guests who prepaid and then cancelled.
- **Market segment:** online travel agents (Online TA, 59% of bookings) cancel 35%, while corporate and direct bookings cancel 12–15%. "Undefined" (100%) covers only 2 bookings.
- **Customer type:** transient (individual) bookings cancel 30%, group bookings 10%.
- **Hotel:** City Hotel 30%, Resort Hotel 23%.
- **Country:** Portugal (31% of bookings) cancels 35.8% vs 23.8% for all other countries. Guests from the UK, France and Germany cancel about 19–20%.

## 1.4.4 Categorical vs categorical (Cramér's V matrix)

[[chart: 10_cramers_v_heatmap | Cramér's V between categorical features]]

| Pair | Cramér's V | Meaning |
|---|---:|---|
| `market_segment` – `distribution_channel` | 0.72 | Two views of the same sales channel (overlapping information) |
| `hotel` – `country` | 0.37 | The two hotels attract different nationalities |
| `hotel` – `meal` | 0.35 | Meal plans differ between the resort and city hotels |
| `market_segment` – `customer_type` | 0.33 | Group segments go with group customer types |
| `hotel` – `reserved_room_type` | 0.31 | Each hotel has its own room types |

Every other pair is weak (V < 0.22).

## 1.4.5 Numeric vs categorical (correlation ratio η)

The correlation ratio η (0 to 1) measures how much of a numeric feature's variation is explained by a category.

| Numeric | Category | η | Meaning |
|---|---|---:|---|
| `adr` | `arrival_date_month` | 0.51 | Prices are seasonal (highest in summer) |
| `total_guests` | `reserved_room_type` | 0.48 | Larger parties book larger rooms |
| `adr` | `reserved_room_type` | 0.44 | Room type drives price |
| `adr` | `market_segment` | 0.39 | Segments pay different prices |
| `block_size` | `deposit_type` | 0.37 | Large blocks tend to be non-refundable |
| `lead_time` | `market_segment` | 0.32 | Groups and tour operators book far ahead |

## 1.4.6 Binning

Four features were binned to show how the cancellation rate changes across their range. Lead time, stay length and special requests use fixed, meaningful edges. ADR uses quintiles (five equal-sized price bands).

[[chart: 05_cancellation_by_bins | Bivariate: cancellation rate by binned lead time, price, stay length and special requests]]

| Feature | Bin | Bookings | Share | Cancellation rate |
|---|---|---:|---:|---:|
| Lead time | 0–7 days | 18,203 | 20.9% | 8.4% |
| | 8–30 days | 16,326 | 18.7% | 25.4% |
| | 31–90 days | 22,719 | 26.0% | 32.0% |
| | 91–180 days | 18,224 | 20.9% | 35.0% |
| | 181–365 days | 11,192 | 12.8% | 39.7% |
| | > 1 year | 564 | 0.6% | 40.8% |
| Price band (ADR) | Very low (0–65) | 17,463 | 20.0% | 17.4% |
| | Low (65–88) | 17,517 | 20.1% | 24.1% |
| | Medium (88–110) | 17,395 | 19.9% | 28.8% |
| | High (111–144) | 17,625 | 20.2% | 32.9% |
| | Very high (144–510) | 17,228 | 19.8% | 34.5% |
| Length of stay | 0 nights (day use) | 591 | 0.7% | 3.9% |
| | 1 night | 17,168 | 19.7% | 18.4% |
| | 2–3 nights | 33,561 | 38.5% | 28.4% |
| | 4–7 nights | 31,077 | 35.6% | 31.0% |
| | 8–14 nights | 4,467 | 5.1% | 32.8% |
| | 15+ nights | 364 | 0.4% | 52.2% |
| Special requests | 0 | 43,787 | 50.2% | 33.3% |
| | 1 | 28,976 | 33.2% | 22.4% |
| | 2 | 11,795 | 13.5% | 21.3% |
| | 3+ | 2,670 | 3.1% | 16.2% |

- Bookings made in the last week almost never cancel (8%). After about three months, roughly one in three does.
- Cancellation rises steadily with price, from 17% in the cheapest band to 35% in the most expensive.
- Guests who make special requests are more committed: each extra request lowers the rate.

## 1.4.7 Encoding

All features are turned into numbers for feature importance and the model. The method depends on the type of feature:

| Method | Columns | Resulting features | Why |
|---|---|---:|---|
| Binary (1/0) | `hotel` (City Hotel = 1) | 1 | Two categories |
| Binary (already 0/1) | `is_repeated_guest`, `has_agent`, `has_company` | 3 | Kept as they are |
| Ordinal (1, 2, 3 …) | `arrival_date_month`, `lead_time_bin`, `adr_band`, `stay_length_bin` | 4 | Categories have a natural order |
| Frequency | `country` (178 values), `agent` (ID) | 2 | Too many categories for one-hot; each value is replaced by its share of bookings |
| One-hot | `meal`, `market_segment`, `distribution_channel`, `reserved_room_type`, `deposit_type`, `customer_type` | 35 | No natural order and few categories |

**Result:** 87,228 bookings × **60 numeric features**: the 45 encoded columns above plus 15 numeric columns used as they are (e.g. `lead_time`, `adr`, `total_nights`, `block_size`). The separate date parts (year, week, day of month) and the arrival date are left out of the features; the month is kept.

## 1.4.8 Feature importance

Feature importance was measured three ways, because each method has a known weakness:

- **Random Forest impurity importance** is fast but favours features with many distinct values.
- **Permutation importance** measures how much the model's ROC-AUC drops on held-out bookings when one feature is shuffled. It does not have that bias.
- **Mutual information** is a model-free measure of how much a feature tells us about the target.

[[chart: 11_feature_importance | Feature importance by three methods]]

| Feature | RF importance | Permutation (AUC drop) | Mutual info | Mean rank |
|---|---:|---:|---:|---:|
| `agent_freq` (which agent) | 0.117 | 0.095 | 0.042 | 2.0 |
| `country_freq` (guest country) | 0.159 | 0.109 | 0.024 | 2.7 |
| `lead_time` | 0.099 | 0.025 | 0.045 | 3.0 |
| `required_car_parking_spaces` | 0.075 | 0.045 | 0.028 | 4.0 |
| `lead_time_bin` | 0.064 | 0.011 | 0.031 | 6.0 |
| `adr` | 0.051 | 0.005 | 0.035 | 7.0 |
| `market_segment=Online TA` | 0.039 | 0.012 | 0.023 | 7.3 |
| `total_of_special_requests` | 0.072 | 0.044 | 0.008 | 8.0 |
| `customer_type=Transient` | 0.024 | 0.017 | 0.009 | 9.7 |
| `previous_cancellations` | 0.017 | 0.006 | 0.009 | 12.7 |

The permutation test confirms that `country` and `agent` are genuinely informative, and are not just favoured by the Random Forest because they take many values. All three methods agree on the same group of drivers: **who sold the booking** (agent, online travel agent segment), **where the guest is from**, **how far ahead it was booked**, **the price**, and **signs of commitment** (parking, special requests).

## 1.4.9 Univariate and bivariate charts

| Figure | Type | What it shows |
|---|---|---|
| `01_target_balance.png` | Univariate | 63,220 not cancelled (72.5%) vs 24,008 cancelled (27.5%): moderately imbalanced |
| `02_numeric_distributions.png` | Univariate | Lead time, ADR, nights, guests, requests and previous cancellations are all right-skewed; median lead time 49 days, median ADR 98 |
| `03_categorical_counts.png` | Univariate | City Hotel 61%, Online TA 59%, No Deposit 99%, Transient 82% of bookings |
| `04_cancellation_by_category.png` | Bivariate | Cancellation rate by deposit type, market segment, customer type and hotel |
| `05_cancellation_by_bins.png` | Bivariate | Cancellation rate by lead-time, price, stay-length and special-request bins |
| `06_boxplots_by_outcome.png` | Bivariate | Cancelled bookings have a longer median lead time (80 vs 38 days) and a higher median price (110 vs 95) |
| `07_monthly_cancellation.png` | Bivariate | Seasonality: Resort Hotel ranges from 14% (January) to 32% (August); City Hotel stays at 25–34% all year |
| `08_lead_time_vs_adr.png` | Bivariate | Scatter of lead time vs price: cancellations concentrate at long lead times |
| `09_pearson_heatmap.png` | Correlation | Numeric correlation matrix |
| `10_cramers_v_heatmap.png` | Correlation | Categorical association matrix |
| `11_feature_importance.png` | Importance | Three importance methods side by side |

[[chart: 01_target_balance | Univariate: target balance]]

[[chart: 02_numeric_distributions | Univariate: distributions of key numeric features]]

[[chart: 03_categorical_counts | Univariate: bookings per category]]

[[chart: 06_boxplots_by_outcome | Bivariate: lead time and price by outcome]]

[[chart: 07_monthly_cancellation | Bivariate: cancellation rate by arrival month and hotel]]

[[chart: 08_lead_time_vs_adr | Bivariate: lead time vs price, coloured by outcome]]

## Key insights

1. **Lead time is the clearest single driver.** Bookings made within a week cancel 8% of the time; those made more than six months ahead cancel about 40%.
2. **How a booking is sold matters most.** Online travel agent bookings cancel 35%, direct and corporate bookings 12–15%. The specific agent is the top feature overall.
3. **Commitment signals predict who will stay.** Requesting a parking space (0% cancelled among 7,306 bookings), making special requests and being a returning guest (7.7% vs 28.3%) all mark low-risk bookings.
4. **Domestic guests cancel more.** Bookings from Portugal cancel 35.8% vs 23.8% from other countries.
5. **Non-refundable blocks are a special case.** They cancel 95% of the time, and large blocks of identical bookings cancel 53%. They should be handled as group allotments, not as individual guests.
6. **The resort hotel is seasonal; the city hotel is not.** Resort cancellations double from winter to summer.
