# Phase 4 · Airflow backfill and the 24-month dataset freeze

English · [한국어](phase-4-report.ko.md)

**Completed December 7, 2026.** The EC2 backfill collected and processed **24 months, 730 operating days and 17,520 hours** of New England demand data. It joined official forecasts, temperature forecasts for three cities and observed demand. The availability audit left **17,470 hours** eligible under the common rules. The final training set contained **8,675 hours** and the four-season final test contained **8,735 hours**. [Execution and freeze evidence](linux-replay-lab.md#twenty-four-month-run-and-november-recovery)

<a name="무엇을-만들었나요"></a>

## What the backfill does

Phase 3 verified time keys and transformation rules on two days. Phase 4 packaged those rules into an Airflow workflow for historical dates. The workflow reuses archived inputs, collects missing data, loads PostgreSQL, and uses dbt to build and validate hourly inputs. Per-day outcomes and source checksums make it possible to retry a failed date and verify that other results stayed the same.

Power inputs were ISO New England's official day-ahead forecast and five-minute actuals. Temperature came from NOAA GFS at 06:00 UTC on the previous day for Boston, Hartford and Burlington. Local operating dates define each run. UTC hour keys preserve the 23-hour spring day and 25-hour autumn day.

<a name="실제로-무엇을-검증했나요"></a>

## What was verified

| Check | Observed result |
| --- | --- |
| Ordinary-day rerun | Both EC2 runs for December 1, 2024 succeeded. The 24-hour result checksums matched. |
| Autumn transition recovery | The archive path was deliberately disabled for November 2, 2025. Restoring it recovered all 25 hours and preserved the failure record. |
| Seven-day partial recovery | The December 1–7, 2024 pilot joined 168 temperature hours and passed all 18 dbt checks with no warnings or errors. Only December 4 was rerun after the injected failure. The final result was 7 days and 168 hours. |
| Twenty-four-month backfill | The run processed 730 days and 17,520 hours. The final count showed zero failed and zero pending dates. Temperature was selected for every hour. The 30 GiB volume displayed 12G used and 17G available. |

For the last month, Airflow showed success while the database contained no November 2026 rows. An earlier scheduled run recorded success after skipping collection, and the default reprocessing option then skipped the existing run. The day-level database counts exposed the gap. Rerunning November alone restored **30 days and 721 hours**. [Seven-day recovery](linux-replay-lab.md#partial-recovery-results) · [November recovery](linux-replay-lab.md#twenty-four-month-run-and-november-recovery)

<a name="왜-수집한-시간과-학습평가-시간이-다른가요"></a>

## Why processed and evaluation counts differ

An archived official forecast needs evidence of availability by **noon Eastern time on the preceding day**. The audit compared 730 days of source records with 7,672 market notices. It excluded March 1, 2025 (24 hours, bidding deadline after noon), October 18, 2026 (24 hours, recovery before the bidding window could not be verified), and two missing source forecasts on autumn clock-change days. The audit retained an exclusion reason for each of the 50 hours.

| Stage | Period | Common hours in period | Model training hours | Model selection hours |
| --- | --- | ---: | ---: | ---: |
| Initial training period | Dec 2024–May 2025 | 4,343 | — | — |
| Validation 1 | Jun–Aug 2025 | 2,208 | 4,283 | 2,208 |
| Validation 2 | Sep–Nov 2025 | 2,184 | 6,491 | 2,124 |
| Final test | Dec 2025–Nov 2026 | 8,735 | 8,675 | — |

Expanding training windows overlap. The historical actuals use a 48-hour availability assumption after the observation interval ends. This leaves the final 60 hours of validation 2 eligible for later scoring but unavailable at the model-selection cutoff. The final year was held out from model selection. [Chronological splits](../MODEL_METHODOLOGY.md#chronological-splits-and-training-cutoffs)

<a name="데이터-고정은-어떻게-확인했나요"></a>

## Dataset freeze verification

The same SQL ran in preview and commit modes on EC2. Both runs returned `counts_match=t`, and the audit, calendar and training checksums matched. The preview ended in `ROLLBACK`, and the final run ended in `COMMIT`. PostgreSQL can therefore serve the training, selection and held-out samples separately. [Freeze evidence](linux-replay-lab.md#final-ec2-dataset-freeze)

<a name="남은-한계와-phase-5"></a>

## Limits and Phase 5

The normal market schedule supplies a conservative availability bound for the official forecast. The 48-hour actuals delay is a retrospective assumption. Exact first-publication times require independent evidence. Phase 5 compared the official forecast, the hourly residual baseline, and Ridge with and without forecast temperature on matching hours. Settings were fixed on validation, and the final year was reserved for evaluation. [Evaluation and adoption criteria](../MODEL_METHODOLOGY.md#missing-data-metrics-and-adoption)
