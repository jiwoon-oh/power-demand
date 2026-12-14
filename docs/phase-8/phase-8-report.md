# Phase 8 · End-to-end power-demand replay

English · [한국어](phase-8-report.ko.md)

**The technical demonstration passed. Actual AWS charges remain unverified.** The existing EC2 instance replayed January 15, 2026 from source artifacts through evaluation. Running the same day again left one stored set of results.

<a name="무엇을-시연했나요"></a>

## What the demonstration covers

Airflow reads ISO-NE load data and NOAA temperature forecasts from the existing EBS archive. It loads a dedicated PostgreSQL database, uses dbt to align UTC hours, and checks availability against the appropriate cutoff. It saves the official forecast selected in Phase 5 and scores it against actuals available at evaluation time. Temperature is used to check joins and availability in this demonstration. [Design and input checks](execution-plan.md#source-to-evaluation)

<a name="무엇을-확인했나요"></a>

## Verification results

The Windows execution logs were compared with EC2's `p8 status` and `p8 results` output.

| Check | Local Windows | EC2 |
| --- | --- | --- |
| Execution and quality | Both runs verified 50 source receipts and passed 18 dbt checks. | Both Airflow runs succeeded. |
| Storage and replay | First run inserted 24 forecast and 24 evaluation rows. The repeat inserted zero of each. | Both runs left 24 forecast hours and 24 evaluation hours, with one stored run of each kind. |
| Daily MAE | 650.65 MW | 650.65 MW on both runs. |

At 05:00 UTC the forecast was **11,610 MW** and the actual was **11,443.96 MW**, for an absolute error of **166.04 MW**. Airflow retained both attempts, while PostgreSQL retained one set of results for identical inputs and evaluation conditions. [Local evidence](execution-plan.md#82-local-verification-results) · [EC2 evidence](execution-plan.md#83-ec2-demonstration-results)

<a name="어떻게-접속했고-비용은-어디까지-확인했나요"></a>

## Access and costs

The operator used SSH from Windows and queried PostgreSQL inside its Compose container. The Airflow UI binds to loopback for access over an SSH tunnel. The remote evidence reviewed here was terminal output. [Demonstration procedure](execution-plan.md#83-ec2-demonstration-procedure)

| Item | Evidence |
| --- | --- |
| Pre-run estimate | One to two additional hours on the existing EC2 instance were estimated at $0.10–$0.20, with existing EBS storage accounted for separately. |
| Observed DAG timing | The first run took 19.13 seconds and the repeat 12.07 seconds. Instance startup, preparation and shutdown are outside those times. |
| Actual charges and credit usage | Unverified because the EC2 session times and billing records were unavailable. |

If billing evidence becomes available, compare the instance session with compute, storage and credit usage. Document cases where other work in the same billing period cannot be separated. [Cost verification](execution-plan.md#cost-estimate-and-verification)

<a name="시연-범위와-다음-단계"></a>

## Scope and next steps

The 650.65 MW figure describes this one 24-hour historical day. The [four-season evaluation](../phase-5/phase-5-report.md) was used for model adoption. Live collection, continuous operation, long-duration load and browser access were outside this demonstration. EC2 SQL confirmed stable result counts. The remote task's own inserted-row report remains unverified. [Reconciliation](execution-plan.md#84-reconciliation-and-outstanding-evidence) · [Windows reproduction guide](../phase-9/reproduce-on-windows.md)
