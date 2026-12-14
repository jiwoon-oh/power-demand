# Phase 5 · Forecast correction and four-season evaluation

English · [한국어](phase-5-report.ko.md)

**Decision: retain the ISO-NE official forecast.** On the final test, the prespecified weather Ridge candidate had an MAE of 323.42 MW, compared with 309.35 MW for the official forecast. Its error rose **14.07 MW (4.55%)**, with a paired 95% interval of **+5.98 to +20.41 MW** from seven-day block resampling. The prespecified rule required the whole interval to fall below zero. [Execution evidence](execution-plan.md#54-final-evaluation-results) · [Adoption rule](../MODEL_METHODOLOGY.md#missing-data-metrics-and-adoption)

<a name="무엇을-비교했나요"></a>

## What was compared

The cutoff was noon Eastern time on the preceding day. Corrections learned the residual, `actual − official forecast`, and added the predicted residual to the official forecast. The hourly baseline used historical mean residuals for the same local hour. Both Ridge models used the official forecast and calendar features. Weather Ridge added GFS temperatures for three cities.

Two chronological validation windows in the first year (4,332 hours total) selected weather Ridge as the primary candidate and fixed Ridge `alpha` at 10 with weather and 100 without it. An independent audit reproduced the scores and boundaries. The final models were fitted on 8,675 hours. All four methods were scored on the same 8,735 hours and actual versions from December 1, 2025 through November 30, 2026. One missing forecast hour and 24 hours of uncertain noon availability were excluded.

| Method | Final MAE (MW) | ΔMAE against official (MW) |
| --- | ---: | ---: |
| ISO-NE official forecast | 309.35 | Baseline |
| Hourly mean correction | 309.20 | −0.16 |
| Ridge without weather | 321.54 | +12.19 |
| Ridge with weather | 323.42 | +14.07 |

The hourly mean had the lowest observed MAE. Its 0.16 MW advantage was descriptive, and superiority was outside the prespecified comparison. Adding weather to Ridge changed MAE by +1.88 MW (95% interval −1.77 to +5.07 MW).

<a name="어느-계절과-시간대에서-차이가-났나요"></a>

## Errors by season and local hour

| Season | Common hours | Official MAE (MW) | Weather Ridge MAE (MW) | Difference (MW) |
| --- | ---: | ---: | ---: | ---: |
| Winter, Dec–Feb | 2,160 | 323.05 | 349.08 | +26.03 |
| Spring, Mar–May | 2,207 | 310.10 | 318.43 | +8.33 |
| Summer, Jun–Aug | 2,208 | 363.84 | 386.05 | +22.21 |
| Autumn, Sep–Nov | 2,160 | 239.19 | 238.83 | −0.36 |

December and July increased by 41.86 and 27.32 MW. Autumn combined lower error in September and October with higher error in November. Weather Ridge beat the official forecast by 7.74 MW in the first validation summer, then trailed by 22.21 MW in the test summer. The cause of that change remains undetermined.

At 04:00 and 05:00 local time, candidate error rose 27.94 and 27.66 MW. At 11:00 and noon it fell 2.62 and 1.98 MW. The official forecast underpredicted 4,566 hours and overpredicted 4,169. The candidate underpredicted 4,285 hours and overpredicted 4,450. A policy that uses a correction only at selected hours would need a separate evaluation.

<a name="후속-실험에서-확인한-비선형-보정과-계절별-오차"></a>

## Exploratory tree boosting

A shallow tree-boosting model learned residuals from the official forecast and calendar. A second configuration added the same three temperature forecasts. All six approaches used the same hours and actuals within each evaluation period. [Run record](execution-plan.md#phase-5-follow-up-exploration)

| Method | Development: 4,332 hours (MW) | Final year: 8,735 hours (MW) |
| --- | ---: | ---: |
| Official | 320.63 | 309.35 |
| Hourly mean | 319.03 | 309.20 |
| Ridge without weather | 317.44 | 321.54 |
| Ridge with weather | 316.76 | 323.42 |
| Tree boosting without weather | 313.53 | 316.91 |
| Tree boosting with weather | **312.41** | **312.46** |

Weather boosting beat weather Ridge by 10.96 MW but trailed the official forecast by 3.11 MW (exploratory 95% interval −3.09 to +8.17 MW). Adding temperature to the tree model reduced MAE by 4.45 MW (exploratory 95% interval −6.13 to −2.74 MW).

| Final-year subset | Hours / operating days | Official MAE (MW) | Weather boosting MAE (MW) | Difference (MW) |
| --- | ---: | ---: | ---: | ---: |
| Winter | 2,160 / 90 | 323.05 | 330.60 | +7.55 |
| Spring | 2,207 / 92 | 310.10 | 308.06 | −2.04 |
| Summer | 2,208 / 92 | 363.84 | 377.75 | +13.91 |
| Autumn | 2,160 / 90 | 239.19 | 232.08 | −7.12 |
| Hot summer afternoons | 99 / 20 | 789.75 | 791.96 | +2.21 |
| Cold winter hours | 671 / 48 | 322.26 | 321.62 | −0.64 |

Hot afternoons used the top-quintile boundary of training-year forecast temperatures for local noon through 18:00 (at least 28.49°C). The official forecast exceeded observed demand by 463.16 MW on average in those 99 hours. Weather boosting did not improve that subset. The hourly mean correction reached 749.02 MW, making it worth retaining in follow-up comparisons. The 99 hours span only 20 days. Cold hours used the bottom-quintile boundary (at or below −6.32°C) and showed a 0.64 MW difference.

Weather boosting beat the official forecast by 8.38 MW in the first development summer and trailed it by 13.91 MW in the next summer. This follow-up reused a year whose results were already known. A conditional correction would need a prespecified rule and a fresh test covering both the selected hours and all hours.

<a name="결과의-범위와-다음-단계"></a>

## Scope and next steps

The December 8, 2026 review checked the frozen primary candidate and rule, uniqueness of all 8,735 region/UTC keys, and full prediction coverage. It recalculated the four MAEs and two paired intervals independently. Mean shortfalls on underprediction hours were 308.91 MW for the official forecast and 323.29 MW for the candidate. Mean excesses on overprediction hours were 309.84 and 323.55 MW. The candidate produced fewer underpredictions but larger average misses in both directions.

The decision applies to the frozen New England sample, the specified Ridge configurations and the prespecified rule. The schedule-based forecast availability bound and the assumed 48-hour actuals delay qualify this historical reconstruction. Repeated runs produced byte-identical summaries and hourly predictions and verified time keys, actual versions and checksums. [Read-only export and evaluation](execution-plan.md#54-final-evaluation-procedure)

Phase 6 uses the official forecast as its operating baseline and links it to the actual version used for each evaluation. The correction candidates’ inputs, settings and scores remain available for comparison. [Versioned forecasts and evaluations](../phase-6/phase-6-report.md)
