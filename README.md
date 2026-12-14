# New England power demand · Day-ahead forecast replay

English · [한국어](README.ko.md)

Could I reproduce the forecast New England could have used at noon on the previous day, even after demand figures changed? I built the archive, hourly data models and replay workflow, then evaluated a temperature-based correction to decide which forecast to store.

[Portfolio case study](https://jiwoon-oh.github.io/portfolio/projects/power-demand/) · [Architecture and ERD](docs/phase-9/implemented-system.md)

## Pipeline

[![Implemented architecture from ISO-NE and NOAA through archived files and hourly inputs to model comparison and versioned forecast evaluation.](docs/phase-9/pipeline.en.png)](docs/phase-9/pipeline.en.png)

[Read the system diagram and foreign keys](docs/phase-9/implemented-system.md)

## Which version was available at noon?

Over 24 months I processed 17,520 hours across 730 operating days. A file in the archive proves that I collected it. Replaying a past decision also requires evidence that the forecast was available by the cutoff. I keyed the joins by UTC hour so the two local 1 a.m. hours at the autumn clock change stay distinct.

The availability audit excluded 48 hours across two dates with a late or uncertain market deadline, plus two hours missing from the source forecast. That left **17,470 eligible hours** for the common dataset. Ordinary-day availability follows the market schedule. Historical scoring assumes actuals become available 48 hours after the interval ends. [Backfill and availability audit](docs/phase-4/phase-4-report.md)

## What happened when I retried a day?

| Test | Observed result |
| --- | --- |
| Fail December 4 during a seven-day backfill | Retrying that operating day alone completed the week with 168 hours. |
| Replay January 15, 2026 twice locally | The first run inserted 24 hourly predictions and 24 evaluations. The repeat inserted zero of each. All 18 dbt checks passed on both runs. |
| Repeat the same day on EC2 | Both Airflow runs succeeded. PostgreSQL retained one forecast run and one evaluation run covering 24 hours each. |

I gave forecasts and evaluations separate identities so a corrected actual can generate another score for the same prediction. In a controlled revision test, adding 100 MW to the first actual lowered the absolute error from 166.04 to 66.04 MW. The original 11,610 MW forecast and both evaluations remained available for inspection. [Revision experiment](docs/phase-6/phase-6-report.md) · [Replay results](docs/phase-8/phase-8-report.md)

## Which forecast did I keep?

I trained a Ridge model to correct the ISO-NE forecast using calendar inputs and temperature forecasts for three cities. I selected the candidate on earlier chronological validation periods and compared it with the official forecast on the same **8,735 held-out hours**. The adoption rule required the 95% interval for the change in mean absolute error to fall entirely below zero.

| Forecast | Mean absolute error |
| --- | ---: |
| ISO-NE day-ahead forecast | 309.35 MW |
| Ridge with temperature | 323.42 MW |

The correction increased error by 14.07 MW, with a 95% block-bootstrap interval of +5.98 to +20.41 MW. I kept the official forecast in the replay workflow. The EC2 demonstration covers one archived operating day. The model comparison covers the final year. [Evaluation design and results](docs/phase-5/phase-5-report.md)

[Explore the monthly errors and hourly replay](https://jiwoon-oh.github.io/portfolio/projects/power-demand/#monitoring). To regenerate the charts, use the Phase 5 final predictions CSV and Matplotlib with a Korean font installed.

```sh
python scripts/plot_forecast_monitor.py path/to/predictions.csv charts
```

## Code and evidence

| Question | Implementation | Evidence |
| --- | --- | --- |
| Which data was available by noon? | [dbt SQL](dbt/models/forecast_inputs.sql) | [Data contract](docs/DATA_CONTRACT.md) |
| How is a failed day recovered? | [Airflow DAG](airflow/dags/phase4_archive_replay.py) | [Seven-day recovery](docs/phase-4/linux-replay-lab.md#partial-recovery-results) |
| Does replay duplicate rows? | [Replay code](src/phase8_demo.py) | [Local and EC2 results](docs/phase-8/phase-8-report.md) |
| What changes after a revised actual? | [Evaluation writer](src/phase6_evaluation.py) | [Controlled correction](docs/phase-6/phase-6-report.md) |
| Why keep the official forecast? | [Held-out evaluation](src/phase5_final.py) | [Model comparison](docs/phase-5/phase-5-report.md) |

## Verify the replay in PostgreSQL

The [integration test](tests/integration/test_postgres_replay.py) runs the same forecast and evaluation writers used by the replay against 24 synthetic hours. It checks that the first write adds 24 predictions and 24 scores, an identical replay adds zero, and a revised actual changes the first hour’s error from 20 MW to 5 MW while both scores remain queryable. The test rolls back its transaction on exit.

To run locally, use Python 3.13 with [the test dependencies](requirements-test.txt) installed. Point the standard PostgreSQL connection variables (`PGHOST`, `PGPORT`, `PGUSER` and your usual authentication) at a disposable PostgreSQL 16 instance and set `PGDATABASE` to an empty database named `power_replay_test`. Run from the repository root.

```sh
python -m unittest discover -s tests/integration -v
```

The [GitHub Actions workflow](.github/workflows/verify-replay.yml) provisions this database and runs the unit and integration suites on pull requests, pushes to main, or manual dispatch.

## Quick start on Windows

From the repository root with Python installed, run the three archive-collection tests using local fixtures and simulated responses.

```powershell
python -m venv --without-pip .local/quickstart-venv
& .local/quickstart-venv/Scripts/python.exe -E -s -B -m unittest discover -s tests -p 'test_collect_sample.py' -v
```

Expected output ends with `Ran 3 tests` and `OK`. The tests cover archive corruption, missing collection records and reuse after a timeout. The historical replay requires separate archived files and the frozen model extract. See the [Windows guide](docs/phase-9/reproduce-on-windows.md) for the full 23-test suite and its dependencies.
