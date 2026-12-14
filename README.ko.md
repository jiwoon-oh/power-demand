# 뉴잉글랜드 전력 수요 · 전일 예보 재현

[English](README.md) · 한국어

실측 수요가 나중에 정정돼도, 뉴잉글랜드에서 전날 정오에 사용할 수 있었던 예보와 당시의 평가를 재현할 수 있을까? 이 질문을 검증하려고 원본 보관부터 시간별 데이터 모델, 하루치 재실행까지 구현했습니다. 저장할 예보를 정하기 위해 기온을 활용한 보정 모델도 직접 비교했습니다.

[포트폴리오 사례](https://jiwoon-oh.github.io/portfolio/projects/power-demand/index.ko.html) · [시스템 구성도와 ERD](docs/phase-9/implemented-system.ko.md)

## 데이터 흐름

[![ISO-NE·NOAA 자료를 보관·적재하고 시간별 입력을 구성한 뒤 모델 비교와 버전별 예측 평가로 나누는 실제 구현 구조.](docs/phase-9/pipeline.ko.png)](docs/phase-9/pipeline.ko.png)

[전체 구성도와 외래 키 보기](docs/phase-9/implemented-system.ko.md)

## 전날 정오에 어떤 버전을 쓸 수 있었나?

24개월 동안 730개 운영일의 17,520시간을 처리했습니다. 보관 파일로 확인할 수 있는 것은 수집 여부입니다. 과거 예측을 재현하려면 그 파일의 예보가 기준 시각까지 공개됐다는 근거도 필요합니다. 시간별 자료는 UTC로 연결해 가을 서머타임 종료 때 두 번 돌아오는 현지 새벽 1시를 구분했습니다.

시장 마감이 늦거나 정오 가용성을 확인할 수 없던 이틀의 48시간과 원천 공식 예보가 빠진 2시간을 제외했습니다. 그 결과 학습·평가 공통 표본은 **17,470시간**이었습니다. 일반일의 공식 예보 가용 시각은 시장 일정을 근거로 판단했고, 과거 실측은 관측 구간 종료 48시간 뒤부터 평가에 사용할 수 있다고 가정했습니다. [백필과 가용성 검증](docs/phase-4/phase-4-report.ko.md)

## 같은 운영일을 다시 처리하면 어떻게 되나?

| 검증 | 확인한 결과 |
| --- | --- |
| 7일 백필 중 12월 4일에 실패 유도 | 해당 운영일만 다시 처리해 7일 전체 168시간을 복구했습니다. |
| 로컬에서 2026년 1월 15일을 두 번 재현 | 최초 실행은 시간별 예측과 평가를 각각 24행씩 추가했고, 두 번째 실행은 각각 0행을 추가했습니다. 두 실행 모두 dbt 검사 18개를 통과했습니다. |
| EC2에서 같은 날을 두 번 재현 | Airflow 실행 두 건이 성공했습니다. PostgreSQL에는 각각 24시간을 담은 예측 실행과 평가 실행이 한 건씩 남았습니다. |

예측과 평가에 별도 식별자를 부여해 실측 정정 뒤에도 같은 예측에 새 점수를 연결할 수 있게 했습니다. 통제된 실험에서 첫 시간의 실측을 100 MW 높이자 절대오차가 166.04 MW에서 66.04 MW로 줄었습니다. 원래 예측 11,610 MW와 두 평가 기록을 모두 조회할 수 있었습니다. [실측 정정 실험](docs/phase-6/phase-6-report.ko.md) · [재실행 결과](docs/phase-8/phase-8-report.ko.md)

## 어떤 예보를 채택했나?

달력 정보와 세 도시의 기온 예보를 사용해 ISO-NE 공식 예보의 오차를 보정하는 Ridge 모델을 학습했습니다. 앞선 기간의 시간순 검증으로 후보를 정하고 **최종 평가용 8,735시간**에서 같은 시간대의 공식 예보와 비교했습니다. 평균 절대오차 차이의 95% 구간 전체가 0보다 낮을 때만 보정을 채택하기로 미리 정했습니다.

| 예보 | 평균 절대오차 |
| --- | ---: |
| ISO-NE 공식 전일 예보 | 309.35 MW |
| 기온을 포함한 Ridge 보정 | 323.42 MW |

보정 모델의 평균 절대오차가 14.07 MW 높았고 블록 부트스트랩 95% 구간은 +5.98~+20.41 MW였습니다. 이에 따라 재현 파이프라인에는 공식 예보를 저장했습니다. EC2 시연은 보관된 운영일 하루를, 모델 비교는 마지막 1년을 대상으로 했습니다. [평가 설계와 결과](docs/phase-5/phase-5-report.ko.md)

[월별 오차와 시간별 재현 그래프 보기](https://jiwoon-oh.github.io/portfolio/projects/power-demand/index.ko.html#monitoring). 차트는 Phase 5 최종 예측 CSV와 Matplotlib로 다시 그릴 수 있습니다. 한글 폰트가 필요합니다.

```sh
python scripts/plot_forecast_monitor.py path/to/predictions.csv charts
```

## 구현과 검증 기록

| 질문 | 구현 | 검증 기록 |
| --- | --- | --- |
| 정오까지 어떤 자료가 가용했나? | [dbt SQL](dbt/models/forecast_inputs.sql) | [데이터 계약](docs/DATA_CONTRACT.ko.md) |
| 실패일만 어떻게 복구했나? | [Airflow DAG](airflow/dags/phase4_archive_replay.py) | [7일 백필 복구](docs/phase-4/linux-replay-lab.ko.md#부분-복구-실제-결과) |
| 재실행하면 행이 중복되는가? | [재실행 코드](src/phase8_demo.py) | [로컬·EC2 결과](docs/phase-8/phase-8-report.ko.md) |
| 실측 정정 후 무엇이 바뀌나? | [평가 저장 코드](src/phase6_evaluation.py) | [합성 정정 실험](docs/phase-6/phase-6-report.ko.md) |
| 공식 예보를 왜 유지했나? | [최종 평가 코드](src/phase5_final.py) | [모델 비교 결과](docs/phase-5/phase-5-report.ko.md) |

## PostgreSQL에서 재실행 검증하기

[통합 테스트](tests/integration/test_postgres_replay.py)는 합성 데이터 24시간을 실제 재현 파이프라인의 예측·평가 저장 코드에 전달합니다. 최초에 예측과 평가가 각각 24행, 반복 실행에서는 각각 0행 추가되는지 확인합니다. 실측을 정정하면 첫 시간의 오차가 20 MW에서 5 MW로 바뀌고, 두 점수를 모두 조회할 수 있는지도 검사합니다. 종료 시 테스트 트랜잭션을 롤백합니다.

로컬에서는 Python 3.13에 [테스트 의존성](requirements-test.txt)을 설치합니다. PostgreSQL 16 테스트 인스턴스의 접속 정보(`PGHOST`, `PGPORT`, `PGUSER` 및 평소 사용하는 인증 방식)를 설정하고, 빈 데이터베이스 `power_replay_test`를 만든 뒤 `PGDATABASE`를 같은 이름으로 설정합니다. 저장소 루트에서 실행합니다.

```sh
python -m unittest discover -s tests/integration -v
```

[GitHub Actions 워크플로](.github/workflows/verify-replay.yml)는 PR, main 브랜치 푸시, 수동 실행 시 테스트 DB를 준비해 단위·통합 테스트를 실행하도록 구성했습니다.

## Windows 빠른 시작

Python이 설치된 Windows에서 저장소 루트를 열고 아래 명령을 실행하세요. 로컬 모의 입력과 응답으로 원본 수집 테스트 3개를 실행합니다.

```powershell
python -m venv --without-pip .local/quickstart-venv
& .local/quickstart-venv/Scripts/python.exe -E -s -B -m unittest discover -s tests -p 'test_collect_sample.py' -v
```

예상 출력은 `Ran 3 tests`와 `OK`로 끝납니다. 원본 손상, 수집 기록 누락, 시간 초과 뒤 원본 재사용을 확인합니다. 실제 기간 재현에는 별도 보관 원본과 고정 추출본이 필요합니다. 전체 23개 테스트의 의존성과 실행 방법은 [Windows 재현 가이드](docs/phase-9/reproduce-on-windows.ko.md)에 있습니다.
