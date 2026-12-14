# Demonstrations and interview walkthrough

English · [한국어](demo-and-interview.ko.md)

These examples use archived execution evidence. The first shows how an identical rerun avoids duplicate results. The second shows how a backfill can recover a single failed day. Start with the [system diagram](implemented-system.md#system-diagram).

<a name="시연-1--하루치-파이프라인을-두-번-실행"></a>

## Demo 1: replay the same day twice

On ISO-NE's January 15, 2026 operating day, Airflow loaded EBS archives into PostgreSQL. dbt checked timestamps and availability, then the application stored the official forecast and scored it against actuals. The second run used identical inputs and cutoffs.

| EC2 evidence | First run | Identical replay |
| --- | ---: | ---: |
| Airflow state | Success | Success |
| Forecast / evaluation hours in DB | 24 / 24 | 24 / 24 |
| Stored forecast / evaluation runs | 1 / 1 | 1 / 1 |
| Daily MAE | 650.65 MW | 650.65 MW |

Airflow recorded two successful attempts. PostgreSQL identified the identical result using the run ID and time keys. Local Windows logs additionally confirmed 50 receipts and 18 dbt checks per run, and new predictions and scores each went from **24 rows to zero** on rerun. [EC2 results](../phase-8/execution-plan.md#83-ec2-demonstration-results) · [Local evidence](../phase-8/execution-plan.md#82-local-verification-results)

<a name="시연-2--7일-중-12월-4일만-복구"></a>

## Demo 2: recover December 4 only

The seven-day archive backfill covered December 1–7, 2024. A failure was deliberately injected at the `archive` step for December 4. After removing that condition, Airflow was told to reprocess failed runs.

| EC2 evidence | After the initial run | After recovery |
| --- | --- | --- |
| Dec 1–3 and 5–7 | Six successes | Same six results without new attempts |
| Dec 4 | Archive step failed | One extra successful attempt, original failure retained |
| Latest successful results | 6 days · 144 hours | 7 days · 168 hours |

The six earlier success checksums matched before and after recovery. Both outcomes for December 4 remained available for inspection. [Recovery execution log](../phase-4/linux-replay-lab.md#partial-recovery-results)

<a name="면접에서-말하는-순서"></a>

## Interview sequence

1. **Question and pipeline, about 20 seconds.** I tested whether residuals and temperature could improve New England's official forecast. I fixed a noon cutoff, aligned sources hourly with Airflow and dbt, and recorded forecasts and results in PostgreSQL.
2. **Repeatable replay, about 30 seconds.** Two Airflow successes left 24 hours of forecasts and scores and one stored result of each kind. Stable run IDs and target-hour keys make identical retries safe.
3. **Failed-day recovery, about 30 seconds.** The first seven-day run succeeded on six days. Only December 4 gained a new attempt after recovery. The other six results matched, the original failure was still visible, and the final count was 168 hours.
4. **Forecast adoption, about 20 seconds.** On the same 8,735 hours in the final year, weather Ridge increased MAE by 14.07 MW. The prespecified rule retained the official forecast. The 650.65 MW shown in the demo describes one day. [Four-season evaluation](../phase-5/phase-5-report.md)

<a name="자주-나올-질문"></a>

## Interview questions

**Can the same date ever create more than one stored run?** Yes. The run ID incorporates input and code versions and the cutoff. A revised actual can add a new evaluation for the same original prediction. [ERD](implemented-system.md#physical-erd-for-forecasts-and-evaluations) · [Revision experiment](../phase-6/phase-6-report.md)

**How was targeted recovery verified?** Only December 4 acquired a new attempt, the other six checksums matched, and the latest successful date and hour counts agreed with Airflow. [Recovery log](../phase-4/linux-replay-lab.md#partial-recovery-results)

**Why noon on the preceding day?** A fixed decision time allows the pipeline to distinguish forecast creation from evidence that the forecast was available. Ordinary days use the market schedule; actuals use a 48-hour retrospective availability assumption. [Dataset freeze and availability](../phase-4/phase-4-report.md#why-processed-and-evaluation-counts-differ)

**What does the demonstration establish?** It verifies one archived day from source to scoring, repeatability under identical conditions, and date-level recovery under a controlled failure. Continuous operations and live incident response are outside its scope. [Demonstration scope](../phase-8/phase-8-report.md#scope-and-next-steps)
