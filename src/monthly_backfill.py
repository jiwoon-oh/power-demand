"""Run one approved operating month and resume from successful database checkpoints."""

import argparse
import json
import os
import shutil
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg2

from .collect_sample import write_json
from .replay_operating_day import refresh_dbt_views, replay


FIRST_DAY = date(2024, 12, 1)
END_DAY = date(2026, 12, 1)
DAY = timedelta(days=1)
DATABASE = "grid_phase4_december"  # Retain the completed first month and its evidence.
APPROVED_DATES = tuple(FIRST_DAY + i * DAY for i in range((END_DAY - FIRST_DAY).days))
MANIFEST = Path(__file__).resolve().parents[1] / "airflow/phase4-monthly-manifest.json"


def month_days(month):
    if month.day != 1 or not FIRST_DAY <= month < END_DAY:
        raise ValueError(f"Outside the approved monthly range: {month}")
    return tuple(day for day in APPROVED_DATES if (day.year, day.month) == (month.year, month.month))


def pending_days(days, successes):
    return tuple(day for day in days if day not in successes)


def completed_days(manifest):
    with closing(psycopg2.connect(connect_timeout=10)) as connection, connection.cursor() as cursor:
        cursor.execute("""
            select operating_date, input_files ->> ('iso-ne-' || to_char(operating_date, 'YYYY-MM-DD') || '-chart')
            from phase4.latest_success where operating_date >= %s and operating_date < %s
        """, (FIRST_DAY, END_DAY))
        successes = dict(cursor.fetchall())
    for day, digest in successes.items():
        if digest != manifest[day.isoformat()]["raw_sha256"]:
            raise ValueError(f"Checkpoint {day} has a different audited ISO-NE version")
    return successes


def run_month(month, archive, run_id):
    days = month_days(month)
    if os.environ.get("PGDATABASE") != DATABASE:
        raise ValueError(f"Run this backfill in {DATABASE}")
    manifest = json.loads(MANIFEST.read_bytes())
    if set(manifest) != {day.isoformat() for day in APPROVED_DATES}:
        raise ValueError("Manifest does not match the approved operating dates")
    successes = completed_days(manifest)
    outstanding = pending_days(days, successes)
    remaining = len(APPROVED_DATES) - len(successes)
    # The first-month measured mean was 21.8 MB/day. Reserve 29 MB/day plus 2 GiB for DB and logs.
    if outstanding and shutil.disk_usage(archive).free < remaining * 29_000_000 + 2 * 1024**3:
        raise ValueError("Not enough data-volume space for the remaining backfill")

    report_dir = archive / "monthly"
    report_dir.mkdir(exist_ok=True)
    report_path = report_dir / f"{month:%Y-%m}.json"
    outcomes = json.loads(report_path.read_bytes())["days"] if report_path.exists() else {}
    report = {"month": month.strftime("%Y-%m"), "airflow_run_id": run_id, "days": outcomes}
    # Keep successful day metrics from earlier attempts, since they are skipped on resume.
    for day in days:
        key = day.isoformat()
        if day in successes and outcomes.get(key, {}).get("status") != "success":
            outcomes[key] = {"status": "reused_checkpoint"}
    write_json(report_path, report)

    if outstanding:
        # All Phase 3 models are views, so new rows are visible without rebuilding each day.
        refresh_dbt_views()
    for day in outstanding:
        key = day.isoformat()
        record = manifest[key]
        expected_missing = {datetime.fromisoformat(value) for value in record["missing_forecast_utc"]}
        try:
            hours, collection = replay(
                day, archive, run_id, approved_days=days, fetch_missing_weather=True, refresh_views=False,
                expected_power_sha256=record["raw_sha256"], expected_missing=expected_missing,
                hold_forecast=record.get("hold_forecast", False),
            )
        except Exception as error:
            outcomes[key] = {"status": "failed", "error": str(error)}
            write_json(report_path, report)
            raise
        outcomes[key] = {"status": "success", "hours": hours, **collection}
        write_json(report_path, report)

    counts = Counter(record["status"] for record in outcomes.values())
    print(f"{month:%Y-%m}: {dict(counts)}; report={report_path}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("month", type=date.fromisoformat)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run_month(args.month, args.archive, args.run_id)
