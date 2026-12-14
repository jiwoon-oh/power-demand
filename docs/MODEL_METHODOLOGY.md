# Model methodology draft

English · [한국어](MODEL_METHODOLOGY.ko.md)

<a name="예측-과제와-기준선"></a>

## Forecast tasks and baselines

| Candidate | Target | Baselines | Primary evaluation |
| --- | --- | --- | --- |
| Option 1 | Next operating day’s hourly residual, `actual_mw - official_forecast_mw`, as of noon ET on the preceding day | Official forecast and historical mean residual by local hour | Paired hourly MAE, large underprediction and overprediction |
| Option 2 | Same-day rise `net_load_19 - net_load_16` as of noon PT, subject to checking the sample and target hours | Prior week and seasonal day-of-week averages | Ramp MAE, sunset and seasonal breakdowns |
| Base option | Next operating day's demand at a predefined cutoff | Prior-week demand for the same hour, with availability evidence | MAE, peak magnitude and timing errors |

The correction is `official_forecast_mw + predicted_residual_mw`. Linear regression or a GAM were initial candidates, with tree-based models as more complex alternatives. The net-load option predicts the increase directly. Any classification of underprediction or steep ramps would require checking event counts and preregistering MW, percentage or quantile thresholds.

<a name="검증-설계"></a>

## Validation design

- Split training, validation and final test chronologically and inspect seasonal results in rolling evaluation. Check training-label availability and exclude or separate targets that cross split boundaries.
- Pair predictions on region, origin, target time and actual version. Report excluded hours and reasons.
- Fix the model, thresholds and correction policy on validation. Estimate uncertainty using daily or weekly blocks to account for serial dependence.
- A future risk classifier would report event counts, PR-AUC, precision and recall at a given alert volume, and the Brier score. Prediction intervals would report coverage, width and pinball loss.
- Compare models with and without weather on identical rows. Use the [data contract](DATA_CONTRACT.md) to judge availability of weather observations and later revisions.

Retain the baseline when an improvement is uncertain. Report seasonal differences and the effect of delays.

<a name="1안-평가-설계"></a>

## Option 1 evaluation design

**Adopted December 4, 2026.** The historical design uses 24 months and reserves the final year for testing. [Phase 5 results](phase-5/phase-5-report.md)

<a name="예측-시각과-입력"></a>

### Forecast cutoff and inputs

For operating day D, the cutoff is **D−1 at 12:00 in `America/New_York`**. Local dates determine calendar features; UTC interval starts join inputs and results. The target is the mean of 12 valid five-minute ISO-NE `Actual.Mw` observations in the hour. Freeze the actual snapshot, retrieval time and checksum before scoring and record the version used.

| Input | Evidence required by noon |
| --- | --- |
| ISO-NE official `Prior-Day` forecast | Prefer direct publication evidence. On ordinary days, the product definition and customary 10:30 a.m. ET bidding deadline supply a schedule-based bound. A deadline after noon or unclear applicability requires direct version evidence; exclude hours that lack it. Preserve `CreationDate` as creation time. |
| Calendar | Local hour, weekday and month are known at decision time. |
| NOAA GFS temperature | Use two-metre forecasts in °C from the nearest grid points for Boston, Hartford and Burlington, from the D−1 06:00 UTC run. The run and target must match, and both GRIB and index archive times must meet the cutoff. The evidence is the public AWS archive timestamp. |

Actual demand and residuals are training labels and evaluation targets. Verify version and availability before adding lagged demand or rolling averages. [ISO-NE product definition](https://www.iso-ne.com/isoexpress/web/guest/charts) · [ISO-NE market rules, III.1.10.1A](https://www.iso-ne.com/static-assets/documents/2014/12/mr1_sec_1_12.pdf#page=74)

<a name="비교-모델과-같은-표본-원칙"></a>

### Models and common sample

| Method | Prediction |
| --- | --- |
| Official forecast | The original `Prior-Day` value in MW |
| Mean residual correction | Official forecast plus the training-period mean residual for the same local hour |
| Ridge without weather | Official forecast plus a residual estimated from the forecast and calendar |
| Ridge with weather | The same Ridge selection procedure, adding the three temperature inputs |

Use identical eligible training rows for corrections and score all four predictions on identical target times and actual versions. Evaluate the incremental effect of weather in a paired comparison. Report separate samples and rules for analyses that allow missing weather or use a fallback.

<a name="날짜순-분할과-학습-경계"></a>

### Chronological splits and training cutoffs

Use the first six months for initial training, two successive three-month windows for validation, and the second year for a four-season final test. Refit at each validation cutoff with earlier eligible rows. A 12/6/6 split gives more initial training but leaves winter and spring out of the final test. Compare training lengths on the same validation periods before obtaining earlier data.

| Split | Operating dates (ET, inclusive) | Expected hours | Hours with paired power and NOAA inventory evidence |
| --- | --- | ---: | ---: |
| Initial training | Dec 1, 2024–May 31, 2025 | 4,367 | 4,367 |
| Validation 1 | Jun 1–Aug 31, 2025 | 2,208 | 2,208 |
| Validation 2 | Sep 1–Nov 30, 2025 | 2,185 | 2,184 |
| Final test | Dec 1, 2025–Nov 30, 2026 | 8,760 | 8,759 |
| **Total** | **24 months** | **17,520** | **17,518** |

The table represents the preliminary power and NOAA inventory audit. The [Phase 4 freeze](phase-4/phase-4-report.md#why-processed-and-evaluation-counts-differ) adds day-specific forecast availability evidence.

- Fit preprocessing and models using only data available by noon on the day before each validation window. Use **2025-11-30 12:00 ET** for model selection and final training. Validation 2 labels unavailable by then are excluded from model selection. Freeze settings for the final test.
- When historical actual versions are difficult to establish, assume a minimum **48-hour delay** after interval end. Later evidence or revisions can require withholding rows. Elapsed time alone does not prove publication of a particular version. Report these results as retrospective.
- Under those rules, the prospective training caps for validation 1, validation 2 and the final model were **4,283 / 6,491 / 8,675 hours**. Up to **2,124 hours** from validation 2 were available for model selection.

<a name="결측-지표와-채택-기준"></a>

### Missing data, metrics and adoption

- The denominator is all expected operating hours, including 23-hour and 25-hour DST days and the missing first 01:00 forecast. Freeze the common sample before fitting using the official forecast, frozen actuals, three temperature inputs and publication evidence. Report model failures on that sample and their effect. Track exclusion reasons by month and split, counting each excluded hour once in the total.
- The primary metric is **MAE in MW**. `ΔMAE = candidate MAE − baseline MAE`; negative is better. Report absolute and relative change, season and local-hour MAE, and the magnitude of under- and overpredictions. Use seven consecutive local operating days per block to estimate the paired 95% interval.
- Choose a candidate on validation and evaluate the final test once. Adopt a correction only if its entire 95% interval for ΔMAE against the official forecast is below zero. Compare added weather against the matching no-weather model using the same rule. Retain the existing baseline when improvement remains uncertain.

<a name="누출-확인-사례"></a>

### Leakage checks

November 1, 2026 had 25 hours. The two 01:00 observations are 05:00 and 06:00 UTC. The first hour lacked a `Prior-Day` forecast and was excluded even though temperature and actuals existed. For July 21, 2026, a later 18:00 UTC NOAA run must never replace the 06:00 UTC run chosen as of 16:00 UTC. At the first final-test forecast cutoff (noon ET on November 30, 2025), actuals younger than 48 hours by even one second are ineligible for training or selection.
