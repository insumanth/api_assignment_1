# Insights and Recommendations

| # | Insight (from 1.4 and the model) | Recommendation for the hotel |
|---|---|---|
| 1 | **Lead time** is the clearest single driver: 8% of bookings made within a week cancel, about 40% of those made more than six months ahead | Ask for a deposit or a reconfirmation on long-lead bookings; overbook more for far-future dates |
| 2 | **How a booking is sold** matters most: online travel agents 35% cancelled, direct and corporate bookings 12–15%; the specific agent is the top feature | Track cancellation rates per agent; renegotiate or restrict free cancellation with the worst agents; promote direct booking |
| 3 | **Commitment signals** mark bookings that will be kept: no booking with a parking request cancelled (7,306 bookings), more special requests mean fewer cancellations, returning guests cancel 7.7% vs 28.3% | Treat these as low risk; encourage guests to add requests and preferences when booking |
| 4 | **Domestic bookings** cancel more: Portugal 35.8% vs 23.8% for other countries | Apply stricter terms or reminders for domestic bookings with long lead times |
| 5 | **Non-refundable blocks** cancel 95%, and large blocks of identical bookings cancel 53% | Manage group allotments separately (release dates, attrition clauses) rather than as individual guests |
| 6 | **The resort hotel is seasonal** (14% in January to 32% in August); the city hotel is steady at 25–34% | Set seasonal overbooking levels for the resort hotel |
| 7 | The Random Forest ranks risk well (ROC-AUC 0.905) and catches 80% of cancellations at threshold 0.5 | Score every new booking daily: send reminders at 0.3–0.4, and take costly actions (deposit request, overbooking) at 0.6–0.7 |

## Success measures: results

| Area | Measure (from 1.1) | Result | Met |
|---|---|---|---|
| Data quality | Checks pass; no missing values after imputation; rows removed per step recorded | 5 raw-data and 5 clean-data checks pass on every run; 0 missing values; row ledger 119,390 → 87,228 | ✓ |
| Analysis | Drivers ranked consistently by more than one method | Agent, country, lead time, parking and special requests lead under Random Forest, permutation and mutual information (1.4.8) | ✓ |
| Model | Improved model beats the baseline on ROC-AUC and F1 (held-out data) | Random Forest 0.905 / 0.719 vs Logistic Regression 0.840 / 0.635 | ✓ |
| DataOps | Runs every 2 minutes without manual action; status, logs and results in Prefect Cloud | Runs 2 minutes apart on the cron schedule; 27 task runs, logs and 24 artifacts per run in Prefect Cloud; failure alert tested | ✓ |
| API access | At least four details via the built-in API; every Postman test returns the expected status | 8 details (3.2); 49/49 Postman tests and 14/14 scripted checks pass (200, 201, 401, 404, 422) | ✓ |

# Limitations and Assumptions

- **Duplicates.** The dataset has no booking ID, so identical rows are treated as repeated records and removed (31,994 rows). This lowers the cancellation rate from 37.0% to 27.5%; `block_size` keeps the group-booking information.
- **Leakage.** Four columns known only after the outcome were removed (`reservation_status`, `reservation_status_date`, `assigned_room_type`, `booking_changes`). The model therefore uses only information available at booking time, which may lower its scores compared with a model given those columns, but matches what is known when a booking is made.
- **Scope.** The data covers two hotels in Portugal from July 2015 to August 2017. The results describe these hotels and are not claimed for every hotel.
- **Execution.** The scheduled flow runs on a local machine and reports to Prefect Cloud (Prefect's "serve" model), which keeps the free plan free. The schedule only runs while that machine is on and the serve process is running; the same flow could run on a Prefect-managed or cloud work pool without code changes.
- **Crashed runs.** Stopping the serve process while a run is in progress marks that run Crashed. This happened during testing: one such run appears in the run statistics captured for 3.2 and on the dashboard, and a later one triggered the failure-alert email shown in 1.5. Stopping the schedule between runs avoids this.
- **Retention.** Prefect Cloud's free plan keeps run history for 7 days, so the screenshots in this report were taken shortly before submission.
- **Overfitting.** The Random Forest scores 0.967 ROC-AUC on its training data and 0.905 on held-out data. The held-out score is the one reported.
- **Re-running on unchanged data.** The source file does not change between runs, so every run produces the same results. The schedule demonstrates automation and monitoring; with a live booking feed, each run would process new data.
