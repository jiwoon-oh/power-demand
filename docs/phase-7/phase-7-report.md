# Phase 7 · Failure detection and targeted recovery

English · [한국어](phase-7-report.ko.md)

**Local verification is complete.** Controlled collection and forecast failures tested whether incomplete results could reach storage and whether recovery affected a different operating date. Failure reasons and recovered results can be queried together in PostgreSQL.

<a name="무엇을-시험했나요"></a>

## Failure cases

January 15 used recorded power data. January 16 was stored first as a control. Mock responses injected timeouts, copies of frozen inputs simulated missing and late forecasts, and a failure immediately before commit tested rollback.

| Experiment | Result |
| --- | --- |
| First collection request timed out | The second request succeeded. One source object and one receipt were stored. A later run reused the archive. |
| Persistent collection timeout | The run stopped after two failures. No source object or receipt was stored. |
| One missing official forecast or release one second after noon | Forecasting for the date was held. Restoring valid inputs saved all 24 hours. |
| Failure just before commit | The failed run stored no forecast rows. A valid rerun restored 24 rows. |

All three forecast-related recoveries matched the healthy baseline and inserted zero rows on repeat. January 16 remained unchanged. An independent reproduction covered the five cases and also found no partial results after disconnecting PostgreSQL before commit.

<a name="마감-검증에서-무엇을-확인했나요"></a>

## Final verification

After a failed save rolls back, the runner records the failure separately. A successful rerun links that failure to the recovered run and recovery time in the transaction that saves the results. Each of the three cases linked one failure to 24 recovered forecasts and retained the original linkage on repeat.

Collection logs recorded each attempt. Aggregate failures matched the injected counts: **one** transient failure and **two** exhausted retries. All **22** unit tests passed.

<a name="다음-단계"></a>

## Scope and next steps

The new failure/recovery records were verified in isolated PostgreSQL on Windows. Phase 4 verified targeted Airflow backfill on EC2, and Phase 8 demonstrated the integrated replay. Production retry policy and fallback forecast performance were outside this experiment. [EC2 partial recovery](../phase-4/linux-replay-lab.md#partial-recovery-results)
