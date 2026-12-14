"""Manual one-day replay against the dedicated Phase 8 database."""

from datetime import datetime, timezone
import subprocess

from airflow.sdk import dag, get_current_context, task


@dag(dag_id="phase8_integrated_demo", schedule=None, start_date=datetime(2026, 1, 15, tzinfo=timezone.utc),
     catchup=False, max_active_runs=1, is_paused_upon_creation=True)
def integrated_demo():
    @task(retries=0)
    def replay_one_day():
        run = get_current_context()["dag_run"]
        if (run.conf or {}).get("operating_date") != "2026-01-15":
            raise ValueError("Trigger the Phase 8 demo for operating_date 2026-01-15")
        subprocess.run([
            "/opt/grid-venv/bin/python", "-B", "-m", "src.phase8_demo", "run",
            "/opt/grid/raw/phase4-pilot", "/opt/grid-phase8/demo-reference.json",
        ], cwd="/opt/grid-phase8", check=True)

    replay_one_day()


integrated_demo()
