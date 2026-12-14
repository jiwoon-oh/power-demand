# Implemented architecture and ERD

English · [한국어](implemented-system.ko.md)

The system diagram shows the EC2 backfill, Windows model evaluation and one-day EC2 replay. The ERD shows the physical keys that link forecasts and evaluations. [Project overview](../../README.md)

<a name="시스템-구성도"></a>

## System diagram

```mermaid
flowchart LR
    ISO["ISO-NE: day-ahead forecasts and actuals"] --> COLLECT
    NOAA["NOAA GFS: three city temperature forecasts"] --> COLLECT
    subgraph EC2["AWS EC2 · Linux / Docker Compose"]
        AIRFLOW["Airflow: historical backfill and manual replay"]
        COLLECT["Python: prepare and collect source files"]
        EBS["EBS: archive sources and receipts"]
        LOAD["Python: verify and load archived files"]
        RAW["PostgreSQL: sources and availability evidence"]
        DBT["dbt: align UTC hours and check quality"]
        INPUTS["PostgreSQL: forecast inputs and versioned actuals"]
        FREEZE["PostgreSQL: frozen training and evaluation data"]
        PREDICT["Python: store official forecasts and score actuals"]
        RECORDS["PostgreSQL: forecast and evaluation runs and hourly rows"]
        AIRFLOW -.->|"Backfill"| COLLECT
        AIRFLOW -.->|"Backfill and archived replay"| LOAD
        COLLECT --> EBS --> LOAD --> RAW --> DBT --> INPUTS
        INPUTS --> FREEZE
        INPUTS --> PREDICT --> RECORDS
    end
    subgraph WIN["Windows · PowerShell / Python"]
        TRAIN["Chronological training and model comparison"]
        METRICS["Four-season MAE and adoption decision"]
        TRAIN --> METRICS
    end
    FREEZE -->|"Read-only export"| TRAIN
```

1. **Backfill.** Monthly Airflow runs use archived ISO-NE files and collect missing NOAA temperatures. Per-date success and failure records support targeted recovery. [DAG](../../airflow/dags/phase4_archive_replay.py) · [Phase 4 evidence](../phase-4/phase-4-report.md)
2. **Model experiments.** A read-only PostgreSQL export supplies the frozen training and evaluation sample to Windows Python. Candidates were compared on the same target hours and actuals in the final year. [Freeze SQL](../../dbt/freeze_phase4_dataset.sql) · [Final evaluation](../phase-5/execution-plan.md#54-final-evaluation-procedure)
3. **One-day replay.** A manual Airflow DAG loads the EBS archive into a dedicated database. It reads forecast inputs and actuals from the refreshed dbt views, stores the adopted official forecast, and scores it. Temperature goes through the time and availability checks. [Replay DAG](../../airflow/phase8-dags/phase8_integrated_demo.py) · [Replay implementation](../../src/phase8_demo.py)

<a name="예측과-평가의-물리-erd"></a>

## Physical ERD for forecasts and evaluations

The diagram shows the four physical `phase6` tables and the columns needed to trace predictions and evaluations.

```mermaid
erDiagram
    forecast_run ||--o{ hourly_prediction : "run_id"
    forecast_run ||--o{ evaluation_run : "forecast_run_id"
    evaluation_run ||--o{ hourly_evaluation : "evaluation_id + forecast_run_id"
    hourly_prediction ||--o{ hourly_evaluation : "forecast_run_id + target_time_utc"

    forecast_run {
        text run_id PK
        text model_name
        text code_version
        text input_version
        text region
        date operating_date
        timestamptz forecast_origin
    }
    hourly_prediction {
        text run_id PK, FK
        timestamptz target_time_utc PK
        text official_raw_sha256
        timestamptz official_available_by
        numeric prediction_mw
    }
    evaluation_run {
        text evaluation_id PK
        text forecast_run_id FK
        timestamptz evaluation_cutoff
        text actual_input_version
        text evaluation_kind
    }
    hourly_evaluation {
        text evaluation_id PK, FK
        text forecast_run_id FK
        timestamptz target_time_utc PK, FK
        text actual_raw_sha256
        numeric actual_mw
        boolean is_synthetic
        numeric absolute_error_mw
    }
```

| Relation | Constraint and meaning |
| --- | --- |
| Forecast run → hourly prediction | `hourly_prediction` uses `(run_id, target_time_utc)` as its primary key. Each run and target hour has one prediction. |
| Forecast run → evaluation run | `evaluation_run.forecast_run_id` references the forecast run. Another actual version or cutoff can create a separate evaluation of the same forecast. |
| Evaluation run → hourly evaluation | The reference uses `(evaluation_id, forecast_run_id)` so the evaluation run and hourly evaluation point to the same forecast run. The hourly primary key is `(evaluation_id, target_time_utc)`. |
| Hourly prediction → hourly evaluation | `(forecast_run_id, target_time_utc)` references `hourly_prediction(run_id, target_time_utc)`. Each evaluation scores the selected run's prediction for the same hour. |

The source-version keys have a separate role. `phase3_raw.iso_chart` keys records by date and source version; availability evidence references that key. Prediction and evaluation tables store the versions they used. Diagram lines represent database-enforced foreign keys. [Source schema](../../dbt/sample_schema.sql) · [Forecast DDL](../../src/phase6_forecast.py) · [Evaluation DDL](../../src/phase6_evaluation.py)
