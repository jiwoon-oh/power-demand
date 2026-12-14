# 데이터 계약 초안

[English](DATA_CONTRACT.md) · 한국어

## 원천 후보

| 원천 | 용도 | 표본 검증 항목 |
| --- | --- | --- |
| ISO New England | 공식 시간별 예보, 실제 시스템 수요 | `BeginDate`, `CreationDate`, 예보 버전, 실제 공개 근거, 정의와 단위 |
| EIA-930 | 실제 수요, 비교용 공식 예보 및 보조 자료 | BA 코드, hour ending, 보고·공개 지연, 정정 여부 |
| CAISO Today’s Outlook | 순부하 및 구성 항목 | 5분 간격, 현지 일자와 DST, 계측 기반 정의, 기간 및 공개 지연 |
| Open-Meteo Single Runs | 실행별 기상 예보 | 모델, 초기화 시각, 공개 지연 근거, 대상 시각과 변수별 단위 |
| NOAA 운영 GFS 공개 아카이브 | 실행별 기상 예보 후보 | 실행·리드타임, GRIB·인덱스 객체의 수정 시각, 추출 지점 및 단위 |

## 시간과 버전

| 필드 | 의미 |
| --- | --- |
| `interval_start_utc`, `interval_end_utc` | 원천의 시간 시작·종료 관례를 변환한 UTC 구간 |
| `issued_at` | 확인된 예보 생성 또는 발행 시각. 기상 모델 초기화 시각은 별도 `run_initialized_at`에 보존 |
| `source_available_at` | 해당 버전이 원천에서 이용 가능해진 시각. 확정할 수 없으면 NULL과 가용성 근거 기록 |
| `ingested_at` | 프로젝트가 해당 응답을 확보한 시각 |
| `forecast_origin`, `target_time` | 예측 결정 시각 및 대상 시각 |

원천 표기, 오프셋, 시간대, 단위를 보존한다. UTC 구간을 키로 사용하고 현지 캘린더로 운영일을 계산한다. DST 전환일은 실제 구간 수를 기대 행 수로 계산한다. `source_available_at` 또는 검증된 보수적 공개 시각이 기준 시각 이내인 버전만 엄격한 과거 재현에 사용한다. 과거 벌크 수집 시각은 가용 시각으로 사용하지 않는다.

ISO-NE 공개 그래프에서 가을 전환일의 첫 01:00 예보가 없는 표본을 확인했다. 같은 현지 표시 시각은 오프셋이 달라 별개 UTC 구간에 해당한다. 실측만 있는 구간은 결측으로 유지하고, 결합률의 예상 분모에 포함한다. ISO-NE 시계 전환일 표본

## 데이터 단위와 키

- 원본 수집 이력은 원천, 요청 범위, 수집 시각, 결과 상태, 원본 객체 또는 파일, 체크섬을 기록한다. 요청에서 비밀 값을 제거한다.
- 관측 데이터는 원천·운영구역·지표·UTC 구간·버전으로 식별한다. 공식 예보에는 대상 구간과 원천 발행 버전을, 기상 예보에는 위치와 모델 실행을 추가한다. 값 변경을 별도 버전으로 남긴다.
- 예측은 운영구역·결정 시각·대상 구간·모델 버전 단위로 기록한다. 평가에는 사용한 실제값 버전과 평가 실행 시각을 포함한다.
- 품질 검사는 필수 필드, 예상 간격·행 수, 키 중복, 결측·지연, 단위 및 지역 정의를 확인한다. CAISO의 5분 MW 평균은 시간 단위로 평균하고 시간별 표본 수를 기록한다. 원천별 MW·MWh 변환은 문서로 확인한다.

1안의 PostgreSQL 시간 키, 원천별 행 단위, dbt 변환 순서와 첫 표본 판정은 Phase 3 변환 설계에 정리한다.

[EIA-930 정의](https://www.eia.gov/electricity/930-content/about.html) · [ISO-NE 예보 스키마](https://webservices.iso-ne.com/docs/v1.1/data_ns0.html) · [CAISO 순부하 정의](https://www.caiso.com/todays-outlook) · [Open-Meteo 개별 실행](https://open-meteo.com/en/docs/single-runs-api)
