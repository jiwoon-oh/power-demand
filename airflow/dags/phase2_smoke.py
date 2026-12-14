"""Read a saved raw response through the LocalExecutor and verify its SHA-256."""

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from airflow.sdk import dag, task


@dag(
    dag_id="phase2_smoke",
    start_date=datetime(2024, 12, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
)
def phase2_smoke():
    @task
    def verify_raw():
        raw = Path("/opt/grid/raw")
        expected = (raw / "phase2-sample.sha256").read_text(encoding="ascii").strip()
        with (raw / "phase2-sample.raw").open("rb") as source:
            actual = hashlib.file_digest(source, "sha256").hexdigest()
        if actual != expected:
            raise ValueError("Archived Phase 1 sample checksum mismatch")
        print(f"Phase 1 sample SHA-256: {actual}")

    verify_raw()


phase2_smoke()
