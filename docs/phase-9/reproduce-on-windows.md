# Reproduce the small checks on Windows

English · [한국어](reproduce-on-windows.ko.md)

The quick start verifies that the collector detects corruption, reuses archived artifacts and stops when required inputs are missing. The tests create small fixtures in temporary folders and mock network responses. Windows and Python are sufficient.

<a name="빠른-시작"></a>

## Quick start

Open PowerShell in the repository root, where `src` and `tests` are visible. Use a fresh checkout or copy the repository files to an empty directory for an isolated check.

```powershell
python --version
python -m venv --without-pip .local/quickstart-venv
& .local/quickstart-venv/Scripts/python.exe -E -s -B -m unittest discover -s tests -p 'test_collect_sample.py' -v
```

Verified on Windows with Python **3.13.9**. Calling that environment's Python directly requires no activation. `-E -s` suppresses Python environment variables and the user package directory, and `-B` skips bytecode files.

Success prints `Ran 3 tests` and `OK`. The checks cover rejecting invalid responses and detecting altered artifacts, stopping when a required monthly ISO-NE receipt is missing, and recording a timeout/retry before reusing the archived response. [Test code](../../tests/test_collect_sample.py)

<a name="더-넓은-로컬-검증"></a>

## Full local unit suite

The full unit suite also covers DST boundaries, backfill resumption, chronological evaluation splits, actual versions and input availability for the integrated replay. Create a Python 3.13 environment and install the [pinned test dependencies](../../requirements-test.txt) into it:

```powershell
python -m venv .local/test-venv
$testPython = '.local/test-venv/Scripts/python.exe'
& $testPython -m pip install -r requirements-test.txt
& $testPython -E -s -B -m unittest discover -s tests -v
```

Success prints `Ran 23 tests` and `OK`. The `-E` flag ignores `PYTHONPATH`. Packages installed into the virtual environment remain available. For an existing `pip install --target` setup that depends on `PYTHONPATH`, omit `-E`. The optional PostgreSQL integration test and its disposable database setup are described in the [project README](../../README.md#verify-the-replay-in-postgresql).

<a name="실제-데이터로-재현할-때"></a>

## Historical reproduction

| Task | Environment and input | Expected result |
| --- | --- | --- |
| Four-season model evaluation | Windows Python, model dependencies and the frozen Phase 4 training/evaluation export | 8,675 training hours, 8,735 test hours, official MAE 309.35 MW. [Evaluation procedure](../phase-5/execution-plan.md#54-final-evaluation-procedure) |
| One-day EC2 replay | Existing Linux EC2, Airflow/PostgreSQL/dbt via Compose, January 15, 2026 EBS archive and verified replay package | Two successful DAG runs, 24 prediction and evaluation hours, one stored run of each kind, and a daily MAE of 650.65 MW. [Procedure](../phase-8/execution-plan.md#83-ec2-demonstration-procedure) · [Evidence](../phase-8/execution-plan.md#83-ec2-demonstration-results) |

The quick start validates collector behavior on small fixtures. The execution records above document the source loading and model results.
