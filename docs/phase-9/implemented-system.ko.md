# 실제 구현 구성도와 ERD

[English](implemented-system.md) · 한국어

이 문서는 EC2 백필, Windows 모델 평가, EC2 하루치 재현에서 사용한 경로를 보여 줍니다. 데이터가 어떤 순서로 이동하는지는 시스템 구성도에, 예측과 평가가 어떤 키로 연결되는지는 ERD에 표시했습니다. [프로젝트 소개](../../README.ko.md)

## 시스템 구성도

```mermaid
flowchart LR
    ISO["ISO-NE · 전일 예보와 실측"] --> COLLECT
    NOAA["NOAA GFS · 세 도시 기온 예보"] --> COLLECT
    subgraph EC2["AWS EC2 · Linux / Docker Compose"]
        AIRFLOW["Airflow · 과거 구간 백필 / 하루 수동 실행"]
        COLLECT["Python · 원본 준비와 수집"]
        EBS["EBS · 원본과 수집 기록 보관"]
        LOAD["Python · 보관 원본 검증과 적재"]
        RAW["PostgreSQL · 원천 데이터와 가용성 근거"]
        DBT["dbt · UTC 시간 정렬과 품질 검사"]
        INPUTS["PostgreSQL · 예측 입력과 버전별 실측"]
        FREEZE["PostgreSQL · 고정 학습·평가 데이터셋"]
        PREDICT["Python · 공식 예보 저장과 실측 평가"]
        RECORDS["PostgreSQL · 예측·평가 실행과 시간별 결과"]
        AIRFLOW -.->|"백필 실행"| COLLECT
        AIRFLOW -.->|"백필 및 보관본 시연"| LOAD
        COLLECT --> EBS --> LOAD --> RAW --> DBT --> INPUTS
        INPUTS --> FREEZE
        INPUTS --> PREDICT --> RECORDS
    end
    subgraph WIN["Windows · PowerShell / Python"]
        TRAIN["시간순 학습과 모델 비교"]
        METRICS["사계절 MAE와 채택 판정"]
        TRAIN --> METRICS
    end
    FREEZE -->|"읽기 전용 추출"| TRAIN
```

1. **백필 경로.** Airflow의 월별 백필은 기존 ISO-NE 보관본을 사용하고 부족한 NOAA 기온을 수집합니다. 날짜별 성공·실패 기록을 남겨 지정한 날짜만 재처리할 수 있습니다. [월별 백필 DAG](../../airflow/dags/phase4_archive_replay.py) · [Phase 4 실행 결과](../phase-4/phase-4-report.ko.md)
2. **모델 실험 경로.** PostgreSQL에서 확정한 학습·평가 데이터를 읽기 전용으로 추출하고 Windows Python에서 보정 모델을 실행했습니다. 마지막 1년의 동일한 시간과 실측으로 모델을 비교했습니다. [데이터 고정 SQL](../../dbt/freeze_phase4_dataset.sql) · [최종 평가](../phase-5/execution-plan.ko.md#54-최종-평가-실행)
3. **하루치 시연 경로.** Airflow의 수동 DAG가 EBS 보관본을 시연 전용 DB에 다시 적재합니다. 이번에 갱신한 dbt 뷰의 예측 입력과 실측을 읽고, 채택한 공식 예보를 저장해 평가합니다. 기온은 시간과 가용성 검사를 거칩니다. [시연 DAG](../../airflow/phase8-dags/phase8_integrated_demo.py) · [통합 실행 코드](../../src/phase8_demo.py)

## 예측과 평가의 물리 ERD

실제 `phase6` 스키마의 네 테이블과 외래 키를 표시했습니다. 예측·평가를 추적하는 데 필요한 컬럼만 표시합니다.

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

| 연결 | 제약과 의미 |
| --- | --- |
| 예측 실행 → 시간별 예측 | `hourly_prediction`의 기본 키는 `(run_id, target_time_utc)`입니다. 같은 실행과 시간에 예측값은 하나입니다. |
| 예측 실행 → 평가 실행 | `evaluation_run.forecast_run_id`는 예측 실행을 참조합니다. 실측 버전이나 평가 기준 시각이 달라지면 같은 예측에 별도 평가를 남길 수 있습니다. |
| 평가 실행 → 시간별 평가 | `(evaluation_id, forecast_run_id)`를 함께 참조해 평가 실행과 시간별 평가가 같은 예측 실행을 가리키도록 합니다. 시간별 평가의 기본 키는 `(evaluation_id, target_time_utc)`입니다. |
| 시간별 예측 → 시간별 평가 | `(forecast_run_id, target_time_utc)`가 `hourly_prediction(run_id, target_time_utc)`를 참조합니다. 각 평가는 지정된 실행의 같은 시간 예측을 채점합니다. |

원천의 버전 추적과 예측·평가의 외래 키는 역할이 다릅니다. `phase3_raw.iso_chart`에는 날짜와 원본 버전이 기본 키로 저장되고, 예보·실측의 가용성 근거가 그 키를 참조합니다. 예측·평가 테이블은 사용한 원본 버전을 컬럼에 보존합니다. 위 그림의 선은 DB가 실제로 검사하는 외래 키만 나타냅니다. [원천 스키마](../../dbt/sample_schema.sql) · [예측 DDL](../../src/phase6_forecast.py) · [평가 DDL](../../src/phase6_evaluation.py)
