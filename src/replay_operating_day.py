"""Replay one approved Phase 1 archive day in a dedicated PostgreSQL database."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2.extras import Json

from .collect_sample import collect_monthly_day
from .load_phase3_sample import DDL, DEFAULT_ARCHIVE, SAMPLE_DAYS, load_archive, register_days

NEW_YORK = ZoneInfo("America/New_York")
REPLAY_SCHEMA = DDL.with_name("replay_schema.sql")


def utc_bounds(day):
    return tuple(
        datetime.combine(boundary, time.min, NEW_YORK).astimezone(timezone.utc)
        for boundary in (day, day + timedelta(days=1))
    )


def check_forecast_coverage(day, inputs, *, strict_sample, expected_missing=None):
    if not strict_sample:
        allowed = all(row["forecast_status"] in {
            "selected", "missing_forecast", "unverified_forecast_availability",
        } for row in inputs)
        if expected_missing is None or not allowed:
            return allowed
        observed = {datetime.fromisoformat(row["target_time_utc"]) for row in inputs
                    if row["forecast_status"] == "missing_forecast"}
        return observed == expected_missing
    missing = {datetime(2025, 11, 2, 5, tzinfo=timezone.utc)} if day == SAMPLE_DAYS[1] else set()
    observed = {datetime.fromisoformat(row["target_time_utc"]) for row in inputs if row["forecast_status"] == "missing_forecast"}
    return observed == missing and sum(row["forecast_status"] == "selected" for row in inputs) == len(inputs) - len(missing)


def snapshot(cursor, day, *, strict_sample=True, expected_missing=None, hold_forecast=False):
    from psycopg2 import sql

    documents = {}
    for relation, keys in (
        ("forecast_inputs", "target_time_utc"),
        ("int_iso_ne_actual_hourly", "target_time_utc, raw_sha256"),
        ("training_labels", "split_name, target_time_utc"),
    ):
        cursor.execute(sql.SQL("""
            select coalesce(jsonb_agg(to_jsonb(data_row) order by {}), '[]'::jsonb)::text
            from phase3_sample.{} as data_row where operating_date = %s
        """).format(sql.SQL(keys), sql.Identifier(relation)), (day,))
        documents[relation] = cursor.fetchone()[0]

    start, end = utc_bounds(day)
    hours = (end - start) // timedelta(hours=1)
    expected_hours = {start + timedelta(hours=i) for i in range(hours)}
    inputs = json.loads(documents["forecast_inputs"])
    actuals = json.loads(documents["int_iso_ne_actual_hourly"])
    if (len(inputs) != hours or {datetime.fromisoformat(row["target_time_utc"]) for row in inputs} != expected_hours
            or any(row["weather_status"] != "selected" for row in inputs)
            or not check_forecast_coverage(day, inputs, strict_sample=strict_sample, expected_missing=expected_missing)
            or (hold_forecast and any(row["forecast_status"] == "selected" for row in inputs))
            or len(actuals) != hours or {datetime.fromisoformat(row["target_time_utc"]) for row in actuals} != expected_hours
            or any(row["actual_status"] != "complete" for row in actuals)):
        raise ValueError(f"Unexpected forecast or actual coverage for {day}")
    if strict_sample:
        labels = json.loads(documents["training_labels"])
        counts = Counter(row["split_name"] for row in labels if row["is_common_training_row"])
        expected_counts = {"final_model": 24} if day == SAMPLE_DAYS[1] else {
            "validation_1": 24, "validation_2": 24, "final_model": 24,
        }
        if counts != expected_counts:
            raise ValueError(f"Unexpected training candidate coverage for {day}: {counts}")
    # PostgreSQL JSON text preserves exact numeric values throughout the snapshot.
    document = "{" + ",".join(f"{json.dumps(name)}:{value}" for name, value in documents.items()) + "}"
    return hours, document


def refresh_dbt_views():
    dbt = Path(sys.executable).with_name("dbt.exe" if os.name == "nt" else "dbt")
    with TemporaryDirectory(prefix="grid-dbt-") as work:
        subprocess.run([
            str(dbt), "build", "--project-dir", str(DDL.parent), "--profiles-dir", str(DDL.parent),
            "--target-path", str(Path(work) / "target"), "--log-path", str(Path(work) / "logs"),
            "--exclude", "path:tests",
        ], check=True, cwd=DDL.parent.parent)


def replay(day, archive, run_id, *, approved_days=None, fail_archive=False, fetch_missing_weather=False,
           refresh_views=True, expected_power_sha256=None, expected_missing=None, hold_forecast=False):
    strict_sample = approved_days is None
    if fetch_missing_weather and (strict_sample or fail_archive):
        raise ValueError("Weather collection requires an approved scope and no injected failure")
    if day not in (SAMPLE_DAYS if strict_sample else approved_days):
        raise ValueError(f"Operating day {day} is outside the approved replay scope")
    expected_database = "grid_phase4_december" if fetch_missing_weather else "grid_phase4_airflow_pilot"
    if not strict_sample and os.environ.get("PGDATABASE") != expected_database:
        raise ValueError(f"This replay must use the dedicated {expected_database} database")
    connection = psycopg2.connect(connect_timeout=10)
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute("select pg_try_advisory_lock(hashtext('grid-phase4-replay'))")
            if not cursor.fetchone()[0]:
                raise RuntimeError("Another archive replay is already running in this database")
        register_days(connection, (day,))
        with connection, connection.cursor() as cursor:
            cursor.execute(REPLAY_SCHEMA.read_text(encoding="utf-8"))
            cursor.execute("""insert into phase4.replay_attempt (dag_run_id, operating_date)
                values (%s, %s) returning attempt_id""", (run_id, day))
            attempt = cursor.fetchone()[0]
        step = "archive"
        collection = None
        try:
            if fail_archive:
                raise RuntimeError(f"Injected archive failure for {day}")
            if fetch_missing_weather:
                step = "collect"
                if expected_power_sha256 is not None:
                    receipt = json.loads((archive / "receipts" / f"iso-ne-{day}-chart.json").read_bytes())
                    if receipt["sha256"] != expected_power_sha256:
                        raise ValueError(f"Unexpected ISO-NE raw version for {day}")
                collection = collect_monthly_day(day, archive)
                step = "archive"
            files = load_archive(connection, archive, (day,))
            if refresh_views:
                step = "dbt"
                refresh_dbt_views()
            step = "quality"
            with connection, connection.cursor() as cursor:
                cursor.execute("set local time zone 'UTC'")
                hours, result = snapshot(cursor, day, strict_sample=strict_sample, expected_missing=expected_missing,
                                         hold_forecast=hold_forecast)
                digest = hashlib.sha256(result.encode()).hexdigest()
                cursor.execute("""update phase4.replay_attempt set status = 'success', finished_at = now(),
                    input_files = %s, result_sha256 = %s, result = %s where attempt_id = %s""",
                    (Json(files), digest, result, attempt))
        except Exception:
            with connection, connection.cursor() as cursor:
                cursor.execute("""update phase4.replay_attempt set status = 'failed', finished_at = now(),
                    failed_step = %s where attempt_id = %s""", (step, attempt))
            raise
    finally:
        connection.close()
    print(f"{day}: {hours} hours; result SHA-256 {digest}")
    return hours, collection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operating_date", type=date.fromisoformat)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--run-id", default="local-replay")
    parser.add_argument("--approved-days", type=Path, help="File containing approved pilot dates, one per line")
    parser.add_argument("--fail-archive", action="store_true", help="Inject an archive-stage failure in the pilot database")
    parser.add_argument("--fetch-missing-weather", action="store_true", help="Collect missing weather into the mounted monthly archive")
    args = parser.parse_args()
    if args.fail_archive and args.approved_days is None:
        parser.error("--fail-archive requires --approved-days")
    if args.fetch_missing_weather and (args.approved_days is None or args.fail_archive):
        parser.error("--fetch-missing-weather requires --approved-days and cannot inject a failure")
    approved_days = None
    if args.approved_days is not None:
        approved_days = {date.fromisoformat(line) for line in args.approved_days.read_text(encoding="utf-8").splitlines()}
    replay(args.operating_date, args.archive, args.run_id, approved_days=approved_days, fail_archive=args.fail_archive,
           fetch_missing_weather=args.fetch_missing_weather)


if __name__ == "__main__":
    main()
