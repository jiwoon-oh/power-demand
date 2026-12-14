# Windows에서 소형 검증 재현하기

[English](reproduce-on-windows.md) · 한국어

이 가이드는 수집 코드가 **손상된 원본을 감지하고, 기존 원본을 재사용하고, 필요한 원본이 없으면 중단하는지** 확인합니다. 테스트가 작은 입력을 임시 폴더에 만들고 응답을 모의하므로 Windows와 Python만 있으면 실행할 수 있습니다.

## 빠른 시작

저장소 파일을 새 작업 폴더에 준비합니다. 이미 사용 중인 폴더와 독립적으로 검증하려면 새로 체크아웃하거나 저장소 파일을 빈 폴더에 복사합니다. PowerShell에서 `src`와 `tests` 폴더가 보이는 저장소 루트를 열고 실행합니다.

```powershell
python --version
python -m venv --without-pip .local/quickstart-venv
& .local/quickstart-venv/Scripts/python.exe -E -s -B -m unittest discover -s tests -p 'test_collect_sample.py' -v
```

Windows의 Python **3.13.9**에서 검증했습니다. 가상환경의 Python을 직접 호출하므로 가상환경 활성화는 생략해도 됩니다. `-E -s`는 Python 환경 변수와 사용자 패키지 경로의 영향을 줄이고, `-B`는 바이트코드 파일 생성을 건너뜁니다.

성공하면 `Ran 3 tests`와 `OK`가 표시됩니다. 세 테스트는 각각 아래 동작을 확인합니다.

1. 잘못된 응답은 재사용하지 않고, 보관된 원본이 바뀌면 손상으로 감지합니다.
2. 월별 수집에 필요한 ISO-NE 원본의 수집 기록이 빠져 있으면 중단합니다.
3. 시간 초과 뒤 재시도 이력을 남기고, 이후 같은 원본을 재사용합니다. [테스트 코드](../../tests/test_collect_sample.py)

## 더 넓은 로컬 검증

전체 단위 테스트는 수집 외에도 DST 시간 경계, 백필 재개, 모델 평가 시간 분할, 실측 버전과 하루치 시연의 입력 가용성을 검사합니다. 저장소 루트에서 Python 3.13으로 별도 가상환경을 만들고 [테스트 의존성 파일](../../requirements-test.txt)의 고정 버전을 해당 환경에 설치합니다. 설치가 끝난 뒤 같은 Python으로 테스트를 실행합니다.

```powershell
python -m venv .local/test-venv
$testPython = '.local/test-venv/Scripts/python.exe'
& $testPython -m pip install -r requirements-test.txt
& $testPython -E -s -B -m unittest discover -s tests -v
```

성공하면 `Ran 23 tests`와 `OK`가 표시됩니다. `-E`는 `PYTHONPATH`를 무시합니다. 위 명령처럼 패키지를 가상환경에 직접 설치하면 `-E`를 사용해도 해당 패키지를 읽을 수 있습니다. 기존에 `pip install --target`과 `PYTHONPATH`로 준비한 환경에는 패키지 경로를 읽을 수 있도록 `-E`를 빼야 합니다.

## 실제 데이터로 재현할 때

| 목적 | 필요한 환경과 입력 | 비교할 결과 |
| --- | --- | --- |
| 사계절 모델 평가 | Windows Python과 모델 의존성, Phase 4에서 고정한 학습·평가 추출 | 최종 학습 8,675시간, 테스트 8,735시간, 공식 예보 MAE 309.35 MW. [평가 절차](../phase-5/execution-plan.ko.md#54-최종-평가-실행) |
| EC2 하루치 통합 시연 | 기존 Linux EC2, Docker Compose의 Airflow·PostgreSQL·dbt 환경, 2026-01-15의 EBS 보관본과 검증 패키지 | DAG 두 번 성공, 예측·평가 각 24시간 및 저장 실행 각 1건, 하루 MAE 650.65 MW. [실행 절차](../phase-8/execution-plan.ko.md#83-사용자-ec2-시연-절차) · [시연 결과](../phase-8/execution-plan.ko.md#83-ec2-시연-결과) |

빠른 시작의 성공은 작은 입력에서 수집 코드가 기대대로 동작했다는 뜻입니다. 실제 원본 적재와 모델 성능의 근거는 위의 별도 실행 기록에서 확인할 수 있습니다.
