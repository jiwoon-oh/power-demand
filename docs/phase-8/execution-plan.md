# One-day integrated replay · public execution log

English · [한국어](execution-plan.ko.md)

The next replay uses Airflow 3.4.1. The results below were measured with 3.3.1. Before upgrading, back up the Airflow metadata database, update `compose.yaml` in the original Phase 2 directory, and rebuild the scheduler image from the patched project root with `docker build --pull -f airflow/Dockerfile.phase4 -t grid-phase4-airflow:3.4.1 .`. Start with the updated replay package, then verify migration, DAG loading and a one-day replay.

<a name="원본부터-평가까지-연결하는-방법"></a>

## Source to evaluation

```mermaid
flowchart LR
    A["ISO-NE and NOAA artifacts on EBS"] --> B["Verify receipts and checksums"]
    B --> C["Load isolated PostgreSQL"]
    C --> D["dbt time and availability checks"]
    D --> E["Store 24 official forecasts"]
    D --> F["Select 24 actuals at the evaluation cutoff"]
    E --> G["Store hourly errors and MAE"]
    F --> G
    H["Manual Airflow run"] -.-> B
```

The Phase 4 DAG loads and transforms data, and the Phase 6 CLI reads a frozen export. Phase 8.2 connected fresh dbt results from the current run to the prediction and evaluation writers.

1. **Prepare and load.** Verify receipts and checksums for the operating day in the existing EBS archive and load them into `grid_phase8_demo`. Import the availability evidence and actual versions for January 15. [Phase 4 results](../phase-4/linux-replay-lab.md#twenty-four-month-run-and-november-recovery)
2. **Transform and check.** dbt aligns forecasts, three temperature series and complete actuals on 24 UTC keys. Forecast and temperature use the decision cutoff; actuals use the evaluation cutoff. Missing or duplicate rows, late inputs and version mismatches stop the run with a recorded reason.
3. **Save and evaluate.** The Phase 6 writers store the validated official forecast and score it with explicitly selected actual versions, forecast run IDs and target hours. The frozen export serves as a cross-check.

<a name="예상-비용과-실제-확인-방법"></a>

## Cost estimate and verification

The compute estimate was based on expected session duration. Actual charges and credit usage remain unverified. [Evidence and limitations](phase-8-report.md#access-and-costs)

<a name="82-로컬-검증-결과"></a>

## 8.2 Local verification results

On December 14, 2026, the Windows run used archived ISO-NE data and the January 15 files from NOAA's public archive. It verified 50 receipt and artifact pairs, loaded one ISO-NE chart and 72 temperature rows across the sites into temporary PostgreSQL, and compared UTC keys, values, source versions and availability evidence against the frozen reference.

| Measure | First run | Identical replay |
| --- | ---: | ---: |
| dbt pass / warn / error | 18 / 0 / 0 | 18 / 0 / 0 |
| Evaluated hours | 24 | 24 |
| New predictions | 24 | 0 |
| New evaluations | 24 | 0 |
| MAE | 650.65 MW | 650.65 MW |

A negative test rejected temperature data available one second after the decision cutoff, even though it matched the reference. All 23 unit tests passed. Section 8.3 covers the Linux containers and Airflow scheduler on EC2.

<a name="83-사용자-ec2-시연-절차"></a>

## 8.3 EC2 demonstration procedure

Use the EBS archive and the demonstration-only database on the existing EC2 instance. Manually run the same operating day twice in Airflow. Compare the two run states, then query PostgreSQL for prediction and evaluation counts and MAE. [Results](#83-ec2-demonstration-results)

<a name="83-ec2-시연-결과"></a>

## 8.3 EC2 demonstration results

EC2 output shared on December 14, 2026 covered the ISO-NE operating day January 15, 2026.

| Measure | First run | Identical replay |
| --- | ---: | ---: |
| `phase8_integrated_demo` | `phase8-first` succeeded | `phase8-repeat` succeeded |
| DAG duration | 19.13 seconds | 12.07 seconds |
| Prediction / evaluation hours in PostgreSQL | 24 / 24 | 24 / 24 |
| Stored prediction / evaluation runs | 1 / 1 | 1 / 1 |
| Daily MAE | 650.65 MW | 650.65 MW |

At 05:00 UTC the forecast was 11,610 MW and the actual was 11,443.96 MW, giving 166.04 MW absolute error. The database counts stayed unchanged after the second successful DAG. The shared output did not include the remote task's `PHASE8_RESULT`, so the task-level inserted row count remains unverified. DAG timing is separate from instance uptime and billing.

<a name="84-결과-대조와-남은-증거"></a>

## 8.4 Reconciliation and outstanding evidence

Windows logs showed 24 new rows of each kind on the first run and zero on repeat. The EC2 aggregate stayed the same across both runs. [Scope and remaining checks](phase-8-report.md#scope-and-next-steps)
