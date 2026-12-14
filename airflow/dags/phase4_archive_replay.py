"""Replay an archived operating day through the project verification database."""

import os
import subprocess
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from airflow.exceptions import AirflowSkipException
from airflow.sdk import CronDataIntervalTimetable, dag, get_current_context, task

NEW_YORK = ZoneInfo("America/New_York")


def archive_replay_tasks():
    @task(pool="phase4_replay", retries=0)
    def run_archive():
        context = get_current_context()
        run = context["dag_run"]
        pilot = run.dag_id == "phase4_pilot_replay"
        december = run.dag_id == "phase4_december_backfill"
        if run.run_type == "scheduled":
            raise AirflowSkipException("Archive replay is restricted to manual runs and backfills")

        if run.run_type == "manual":
            day = (run.conf or {}).get("operating_date")
            if not day:
                raise ValueError("Provide operating_date in the manual run configuration")
        else:
            start = context["data_interval_start"].astimezone(NEW_YORK)
            end = context["data_interval_end"].astimezone(NEW_YORK)
            if start.time() != time.min or end.time() != time.min or (end.date() - start.date()).days != 1:
                raise ValueError("Backfill must cover exactly one New England operating day")
            day = start.date().isoformat()

        project = Path(os.environ["GRID_PROJECT_DIR"])
        archive = Path("/opt/grid/raw/phase4-pilot") if pilot else Path(os.environ["GRID_PHASE1_ARCHIVE"])
        if december:
            archive = Path(os.environ["GRID_PHASE4_DECEMBER_ARCHIVE"])
        command = [
            os.environ["GRID_REPLAY_PYTHON"], "-m", "src.replay_operating_day", day,
            "--archive", str(archive), "--run-id", run.run_id,
        ]
        environment = os.environ.copy()
        if pilot:
            environment["PGDATABASE"] = "grid_phase4_airflow_pilot"
            command.extend(["--approved-days", str(project / "airflow/phase4-pilot-days.txt")])
            if day == "2024-12-04" and (archive / ".fail-dec04").is_file():
                command.append("--fail-archive")
        if december:
            environment["PGDATABASE"] = "grid_phase4_december"
            command.extend(["--approved-days", str(project / "airflow/phase4-december-days.txt"), "--fetch-missing-weather"])
        subprocess.run(command, cwd=project, env=environment, check=True)

    run_archive()


def make_replay_dag(dag_id):
    return dag(
        dag_id,
        start_date=datetime(2024, 12, 1, tzinfo=NEW_YORK),
        schedule=CronDataIntervalTimetable("0 0 * * *", timezone="America/New_York"),
        catchup=False,
        max_active_runs=1,
    )(archive_replay_tasks)()


phase4_archive_replay = make_replay_dag("phase4_archive_replay")
phase4_pilot_replay = make_replay_dag("phase4_pilot_replay")
phase4_december_backfill = make_replay_dag("phase4_december_backfill")


@dag(
    dag_id="phase4_monthly_backfill",
    start_date=datetime(2025, 1, 1, tzinfo=NEW_YORK),
    end_date=datetime(2026, 12, 1, tzinfo=NEW_YORK),
    schedule=CronDataIntervalTimetable("0 0 1 * *", timezone="America/New_York"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=True,
)
def monthly_backfill_tasks():
    @task(pool="phase4_replay", retries=0)
    def run_month():
        context = get_current_context()
        run = context["dag_run"]
        if run.run_type != "backfill":
            raise AirflowSkipException("Monthly collection runs only as an explicitly requested backfill")
        start = context["data_interval_start"].astimezone(NEW_YORK)
        end = context["data_interval_end"].astimezone(NEW_YORK)
        if start.day != 1 or end.day != 1 or start.time() != time.min or end.time() != time.min:
            raise ValueError("Expected a New England operating-month interval")
        environment = {**os.environ, "PGDATABASE": "grid_phase4_december"}
        subprocess.run([
            environment["GRID_REPLAY_PYTHON"], "-m", "src.monthly_backfill", start.date().isoformat(),
            "--archive", environment["GRID_PHASE4_DECEMBER_ARCHIVE"], "--run-id", run.run_id,
        ], cwd=environment["GRID_PROJECT_DIR"], env=environment, check=True)

    run_month()


phase4_monthly_backfill = monthly_backfill_tasks()
