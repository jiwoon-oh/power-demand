"""Replay one archived operating day through dbt, forecast storage, and evaluation."""

import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path

from psycopg2.extras import RealDictCursor, execute_values

from src import phase6_evaluation as evaluation, phase6_forecast as forecast
from src.load_phase3_sample import load_archive, register_days
from src.phase5_final import SECTIONS
from src.phase5_validation import DOCS, check_actual_time, load_bundle, previous_noon
from src.replay_operating_day import refresh_dbt_views, utc_bounds

DAY = date(2026, 1, 15)
REGION = "ISO-NE"
DATABASE = "grid_phase8_demo"
START, END = utc_bounds(DAY)
HOURS = tuple(START + timedelta(hours=i) for i in range(24))
CUTOFF = END + timedelta(hours=48)
WEATHER = ("boston_temperature_c", "hartford_temperature_c", "burlington_temperature_c")
FORECAST_FIELDS = ("operating_date", "region", "target_time_utc", "forecast_origin", "official_forecast_mw",
                   "official_raw_sha256", "official_available_by", "official_availability_basis",
                   "weather_available_by", "gfs_grib_sha256", *WEATHER)
ACTUAL_FIELDS = ("target_time_utc", "actual_raw_sha256", "actual_available_by", "actual_availability_basis", "actual_mw")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def typed(row, fields):
    values = []
    for key in fields:
        value = row[key]
        if value is None:
            raise ValueError(f"Missing {key} for {row['target_time_utc']}")
        if key.endswith(("_by", "_utc")) or key == "forecast_origin":
            value = datetime.fromisoformat(value) if isinstance(value, str) else value
            require(value.utcoffset() == timedelta(0), f"{key} must be UTC")
        elif key.endswith(("_mw", "_c")):
            value = Decimal(value)
            require(value.is_finite(), f"{key} must be finite")
        elif key == "operating_date":
            value = str(value)
        values.append(value)
    return tuple(values)


def forecasts_for_run(rows, reference):
    require(tuple(row["target_time_utc"] for row in rows) == HOURS, "DBT forecast does not have the 24 expected UTC keys")
    snapshot = []
    for actual, expected in zip(rows, reference, strict=True):
        origin = actual["forecast_origin"]
        require(actual["forecast_status"] == actual["weather_status"] == "selected"
                and actual["weather_available_by"] is not None and actual["weather_available_by"] <= origin,
                "Forecast or three-city weather is unavailable at the decision time")
        payload = {key: str(actual[key]) for key in FORECAST_FIELDS}
        snapshot.append(forecast.forecast_input(payload, DAY))
        require(typed(actual, FORECAST_FIELDS) == typed(expected, FORECAST_FIELDS),
                "DBT forecast or weather differs from the baseline at the target UTC hour")
    return snapshot


def actuals_for_run(rows, reference):
    require(tuple(row["target_time_utc"] for row in rows) == HOURS, "DBT actuals do not have the 24 expected UTC keys")
    actuals = []
    for row, expected in zip(rows, reference, strict=True):
        target, source, available, basis, value = typed(row, ACTUAL_FIELDS)
        require(row["actual_status"] == "complete" and basis == "assumed_48h", "Actual is incomplete or unapproved")
        check_actual_time(target, available, CUTOFF)
        require((target, source, available, basis, value) == typed(expected, ACTUAL_FIELDS),
                "DBT actual differs from the approved baseline")
        actuals.append((target, source, available, basis, value, False))
    return actuals


def make_reference(bundle, output):
    _, _, _, final_rows = load_bundle(bundle, SECTIONS)
    fields = tuple(dict.fromkeys(FORECAST_FIELDS + ACTUAL_FIELDS))
    rows = [{field: row[field] for field in fields} for row in final_rows
            if row["operating_date"] == str(DAY) and row["region"] == REGION]
    require(tuple(datetime.fromisoformat(row["target_time_utc"]) for row in rows) == HOURS,
            "Frozen extraction does not match the demo hours")
    with (DOCS / "phase-4/iso-ne-availability-audit.csv").open(encoding="utf-8", newline="") as stream:
        audit, = [row for row in csv.DictReader(stream) if row["operating_date"] == str(DAY)]
    available = datetime.fromisoformat(audit["proposed_available_by"])
    require(audit["decision_basis"] == "standard_offer_deadline" and
            audit["forecast_hours"] == audit["expected_hours"] == "24" and available <= previous_noon(DAY),
            "The demo requires the audited normal operating day")
    for row in rows:
        require(row["official_raw_sha256"] == row["actual_raw_sha256"] == audit["raw_sha256"]
                and datetime.fromisoformat(row["official_available_by"]) == available
                and row["official_availability_basis"] == "schedule_bound"
                and row["actual_availability_basis"] == "assumed_48h",
                "Frozen rows do not match the one-day audited release policy")
    output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def register_evidence(connection, reference):
    with connection, connection.cursor() as cursor:
        cursor.execute("select raw_sha256 from phase3_raw.iso_chart where operating_date = %s", (DAY,))
        require(cursor.fetchall() == [(reference[0]["official_raw_sha256"],)], "The ISO chart version differs from the audit")
        evidence = "Phase 4 fixed audit for 2026-01-15"
        execute_values(cursor, """
            insert into phase3_raw.iso_forecast_availability
                (operating_date, target_time_utc, raw_sha256, available_by, basis, evidence_ref)
            values %s on conflict do nothing
        """, [(DAY, row["target_time_utc"], row["official_raw_sha256"], row["official_available_by"],
               "schedule_bound", evidence) for row in reference])
        execute_values(cursor, """
            insert into phase3_raw.iso_actual_availability
                (operating_date, target_time_utc, raw_sha256, basis, evidence_ref)
            values %s on conflict do nothing
        """, [(DAY, row["target_time_utc"], row["actual_raw_sha256"], "assumed_48h", evidence) for row in reference])


def record_results(connection, reference):
    with connection, connection.cursor() as cursor:
        cursor.execute("set transaction isolation level repeatable read")
        cursor.execute("set local time zone 'UTC'")
        with connection.cursor(cursor_factory=RealDictCursor) as rows:
            rows.execute("""
                select * from phase3_sample.forecast_inputs
                where operating_date = %s and region = %s order by target_time_utc
            """, (DAY, REGION))
            snapshot = forecasts_for_run(rows.fetchall(), reference)
            rows.execute("""
                select a.target_time_utc, a.actual_mw, a.actual_status, a.raw_sha256 as actual_raw_sha256,
                       e.basis as actual_availability_basis,
                       greatest(a.target_time_utc + interval '49 hours', e.published_at) as actual_available_by
                from phase3_sample.int_iso_ne_actual_hourly a
                join phase3_raw.iso_actual_availability e using (operating_date, target_time_utc, raw_sha256)
                where a.operating_date = %s and a.region = %s order by a.target_time_utc
            """, (DAY, REGION))
            actuals = actuals_for_run(rows.fetchall(), reference)
        cursor.execute(forecast.SCHEMA)
        cursor.execute(evaluation.SCHEMA)
        saved = forecast.store(cursor, DAY, snapshot)
        score = evaluation.store_evaluation(cursor, DAY, actuals, CUTOFF, saved["run_id"])
    return {"operating_date": str(DAY), "forecast_hours": saved["hours"], "evaluation_hours": score["hours"],
            "forecast_inserted": saved["inserted_hours"], "evaluation_inserted": score["inserted_hours"],
            "mae_mw": str(round(Decimal(score["mae_mw"]), 2)), "reference_matches": True}


def run(archive, reference_path):
    import psycopg2

    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    require(all((archive / name).is_dir() for name in ("objects", "receipts", "runs")),
            "The Phase 4 archive directories are missing")
    with closing(psycopg2.connect(connect_timeout=10)) as connection:
        with connection, connection.cursor() as cursor:
            cursor.execute("select current_database(), pg_try_advisory_lock(hashtext('phase8-demo'))")
            database, locked = cursor.fetchone()
            require(database == DATABASE and locked, "Use the isolated Phase 8 database with one active replay")
        register_days(connection, (DAY,))
        inputs = load_archive(connection, archive, (DAY,))
        register_evidence(connection, reference)
        refresh_dbt_views()
        result = record_results(connection, reference)
    return {"verified_archive_requests": len(inputs), **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    reference = commands.add_parser("reference")
    reference.add_argument("bundle", type=Path)
    reference.add_argument("output", type=Path)
    replay = commands.add_parser("run")
    replay.add_argument("archive", type=Path)
    replay.add_argument("reference", type=Path)
    args = parser.parse_args()
    if args.command == "reference":
        make_reference(args.bundle, args.output)
    else:
        print("PHASE8_RESULT " + json.dumps(run(args.archive, args.reference)), flush=True)


if __name__ == "__main__":
    main()
