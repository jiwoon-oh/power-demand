"""Record historical ISO-NE official predictions in PostgreSQL."""

import argparse
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re

from src.phase5_final import SECTIONS, SPLIT
from src.phase5_validation import NY, load_bundle, previous_noon, read_timestamp


SCHEMA = """
create schema if not exists phase6;
create table if not exists phase6.forecast_run (
    run_id text primary key,
    model_name text not null,
    code_version text not null,
    input_version text not null,
    run_kind text not null,
    region text not null,
    operating_date date not null,
    forecast_origin timestamptz not null,
    recorded_at timestamptz not null default clock_timestamp()
);
create table if not exists phase6.hourly_prediction (
    run_id text references phase6.forecast_run,
    target_time_utc timestamptz,
    official_raw_sha256 text not null,
    official_available_by timestamptz not null,
    official_availability_basis text not null,
    official_forecast_mw numeric not null,
    prediction_mw numeric not null,
    primary key (run_id, target_time_utc)
);
"""


def forecast_input(row, day):
    target = read_timestamp(row, "target_time_utc")
    origin = read_timestamp(row, "forecast_origin")
    available = read_timestamp(row, "official_available_by")
    basis = row["official_availability_basis"]
    source = row["official_raw_sha256"]
    value = Decimal(row["official_forecast_mw"])
    if (row["region"] != "ISO-NE" or date.fromisoformat(row["operating_date"]) != day
            or target.astimezone(NY).date() != day or origin != previous_noon(day)):
        raise ValueError("Forecast region, operating day, or origin does not match")
    if available > origin or basis not in {"published", "schedule_bound"}:
        raise ValueError("Official forecast is not demonstrably available at the forecast origin")
    if not re.fullmatch(r"[a-f0-9]{64}", source) or not value.is_finite():
        raise ValueError("Invalid official forecast value or source version")
    return target, source, available, basis, value


def daily_snapshot(bundle, day):
    # The frozen export contains evaluation fields. Only the official forecast projection
    # is passed to the prediction writer and included in the input identity.
    _, _, _, evaluation = load_bundle(bundle, SECTIONS)
    rows = sorted(forecast_input(row, day) for row in evaluation
                  if row["split_name"] == SPLIT and row["operating_date"] == str(day))
    start = datetime.combine(day, time(), NY).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time(), NY).astimezone(timezone.utc)
    expected = [start + timedelta(hours=offset) for offset in range((end - start) // timedelta(hours=1))]
    if [row[0] for row in rows] != expected:
        raise ValueError("Frozen sample does not contain the complete operating day")
    return rows


def fingerprint(values):
    return sha256(json.dumps(values, default=str, separators=(",", ":")).encode("utf-8")).hexdigest()


def store(cursor, day, snapshot):
    input_version = fingerprint(snapshot)
    code_version = sha256(Path(__file__).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    metadata = ("official", code_version, input_version, "historical_replay", "ISO-NE", day, previous_noon(day))
    run_id = fingerprint(metadata)
    cursor.execute("""
        insert into phase6.forecast_run
            (run_id, model_name, code_version, input_version, run_kind, region, operating_date, forecast_origin)
        values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (run_id) do nothing
    """, (run_id, *metadata))
    cursor.execute("""
        select model_name, code_version, input_version, run_kind, region, operating_date, forecast_origin
        from phase6.forecast_run where run_id = %s
    """, (run_id,))
    if cursor.fetchone() != metadata:
        raise ValueError("Existing forecast run metadata differs")

    predictions = [(*row, row[-1]) for row in snapshot]
    cursor.executemany("""
        insert into phase6.hourly_prediction (
            run_id, target_time_utc, official_raw_sha256, official_available_by,
            official_availability_basis, official_forecast_mw, prediction_mw
        ) values (%s, %s, %s, %s, %s, %s, %s) on conflict (run_id, target_time_utc) do nothing
    """, [(run_id, *row) for row in predictions])
    inserted = cursor.rowcount
    cursor.execute("""
        select target_time_utc, official_raw_sha256, official_available_by,
               official_availability_basis, official_forecast_mw, prediction_mw
        from phase6.hourly_prediction where run_id = %s order by target_time_utc
    """, (run_id,))
    if cursor.fetchall() != predictions:
        raise ValueError("Existing hourly predictions differ from the replay")
    return {"operating_date": str(day), "hours": len(predictions), "inserted_hours": inserted, "run_id": run_id}


def main():
    import psycopg2

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    record = commands.add_parser("record")
    record.add_argument("bundle", type=Path)
    record.add_argument("operating_date", type=date.fromisoformat)
    args = parser.parse_args()

    with closing(psycopg2.connect(connect_timeout=10)) as connection, connection, connection.cursor() as cursor:
        cursor.execute("set local time zone 'UTC'")
        if args.command == "init":
            cursor.execute(SCHEMA)
        else:
            result = store(cursor, args.operating_date, daily_snapshot(args.bundle, args.operating_date))
    if args.command == "record":
        result.pop("run_id")
        print(json.dumps(result))


if __name__ == "__main__":
    main()
