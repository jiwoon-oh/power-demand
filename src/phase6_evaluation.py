"""Append versioned evaluations to a historical ISO-NE forecast run."""

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re

from src.phase5_final import SECTIONS, SPLIT
from src.phase5_validation import check_actual_time, load_bundle, read_timestamp
from src.phase6_forecast import fingerprint


SCHEMA = """
create table if not exists phase6.evaluation_run (
    evaluation_id text primary key,
    forecast_run_id text not null references phase6.forecast_run,
    evaluation_cutoff timestamptz not null,
    actual_input_version text not null,
    code_version text not null,
    evaluation_kind text not null,
    recorded_at timestamptz not null default clock_timestamp(),
    unique (evaluation_id, forecast_run_id)
);
create table if not exists phase6.hourly_evaluation (
    evaluation_id text not null,
    forecast_run_id text not null,
    target_time_utc timestamptz not null,
    actual_raw_sha256 text not null,
    actual_available_by timestamptz not null,
    actual_availability_basis text not null,
    actual_mw numeric not null,
    is_synthetic boolean not null,
    absolute_error_mw numeric not null check (absolute_error_mw >= 0),
    primary key (evaluation_id, target_time_utc),
    foreign key (evaluation_id, forecast_run_id)
        references phase6.evaluation_run (evaluation_id, forecast_run_id),
    foreign key (forecast_run_id, target_time_utc)
        references phase6.hourly_prediction (run_id, target_time_utc)
);
"""


def actual_candidates(bundle, day, simulate):
    _, _, _, evaluation = load_bundle(bundle, SECTIONS)
    candidates = []
    for row in evaluation:
        if row["split_name"] != SPLIT or row["region"] != "ISO-NE" or row["operating_date"] != str(day):
            continue
        target = read_timestamp(row, "target_time_utc")
        available = read_timestamp(row, "actual_available_by")
        source = row["actual_raw_sha256"]
        basis = row["actual_availability_basis"]
        value = Decimal(row["actual_mw"])
        if basis not in {"published", "assumed_48h"} or not re.fullmatch(r"[a-f0-9]{64}", source) or not value.is_finite():
            raise ValueError("Invalid actual value or source evidence")
        candidates.append((target, source, available, basis, value, False))
    if simulate and candidates:
        target, source, _, _, value, _ = min(candidates)
        available = max(row[2] for row in candidates) + timedelta(days=1)
        corrected = value + Decimal("100")
        version = fingerprint(("synthetic", target, source, available, corrected))
        candidates.append((target, version, available, "synthetic", corrected, True))
    return candidates


def select_actuals(candidates, cutoff):
    eligible = defaultdict(set)
    for row in candidates:
        target, _, available, *_ = row
        if available <= cutoff:
            check_actual_time(target, available, cutoff)
            eligible[target].add(row)
    selected = []
    for target, versions in sorted(eligible.items()):
        latest = max(row[2] for row in versions)
        matching = [row for row in versions if row[2] == latest]
        if len(matching) != 1:
            raise ValueError(f"Ambiguous actual versions at {target}")
        selected.append(matching[0])
    return selected


def resolve_forecast_run(cursor, day, requested_run_id=None):
    query = """
        select run_id from phase6.forecast_run
        where operating_date = %s and region = 'ISO-NE' and model_name = 'official'
          and run_kind = 'historical_replay'
    """
    if requested_run_id is None:
        cursor.execute(query, (day,))
    else:
        cursor.execute(query + " and run_id = %s", (day, requested_run_id))
    runs = cursor.fetchall()
    if not runs:
        raise ValueError("Requested forecast run does not match a recorded official replay for the operating day")
    if len(runs) > 1:
        raise ValueError("Multiple official replays exist for the operating day. Specify --run-id")
    return runs[0][0]


def store_evaluation(cursor, day, actuals, cutoff, requested_run_id=None):
    run_id = resolve_forecast_run(cursor, day, requested_run_id)
    cursor.execute("""
        select target_time_utc, prediction_mw from phase6.hourly_prediction
        where run_id = %s order by target_time_utc for share
    """, (run_id,))
    predictions = dict(cursor.fetchall())
    if not predictions or set(predictions) != {row[0] for row in actuals}:
        raise ValueError("Available actuals do not cover precisely the recorded prediction hours")
    records = [(*row, abs(predictions[row[0]] - row[4])) for row in actuals]
    kind = "synthetic_correction" if any(row[5] for row in actuals) else "historical"
    code = sha256(Path(__file__).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    metadata = (run_id, cutoff, fingerprint(actuals), code, kind)
    evaluation_id = fingerprint(metadata)
    cursor.execute("""
        insert into phase6.evaluation_run
            (evaluation_id, forecast_run_id, evaluation_cutoff, actual_input_version, code_version, evaluation_kind)
        values (%s, %s, %s, %s, %s, %s) on conflict (evaluation_id) do nothing
    """, (evaluation_id, *metadata))
    cursor.execute("""
        select forecast_run_id, evaluation_cutoff, actual_input_version, code_version, evaluation_kind
        from phase6.evaluation_run where evaluation_id = %s
    """, (evaluation_id,))
    if cursor.fetchone() != metadata:
        raise ValueError("Existing evaluation metadata differs")
    cursor.executemany("""
        insert into phase6.hourly_evaluation
            (evaluation_id, forecast_run_id, target_time_utc, actual_raw_sha256, actual_available_by,
             actual_availability_basis, actual_mw, is_synthetic, absolute_error_mw)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict (evaluation_id, target_time_utc) do nothing
    """, [(evaluation_id, run_id, *row) for row in records])
    inserted = cursor.rowcount
    cursor.execute("""
        select target_time_utc, actual_raw_sha256, actual_available_by, actual_availability_basis,
               actual_mw, is_synthetic, absolute_error_mw
        from phase6.hourly_evaluation where evaluation_id = %s order by target_time_utc
    """, (evaluation_id,))
    if cursor.fetchall() != records:
        raise ValueError("Existing hourly evaluation differs")
    mae = sum(row[-1] for row in records) / len(records)
    return {"kind": kind, "hours": len(records), "inserted_hours": inserted, "mae_mw": str(mae)}


def main():
    import psycopg2

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("bundle", type=Path)
    evaluate.add_argument("operating_date", type=date.fromisoformat)
    evaluate.add_argument("cutoff_utc", type=datetime.fromisoformat)
    evaluate.add_argument("--simulate-correction", action="store_true")
    evaluate.add_argument("--run-id", help="Select a recorded official forecast run for this date")
    args = parser.parse_args()
    with closing(psycopg2.connect(connect_timeout=10)) as connection, connection, connection.cursor() as cursor:
        cursor.execute("set local time zone 'UTC'")
        if args.command == "init":
            cursor.execute(SCHEMA)
        else:
            if args.cutoff_utc.utcoffset() != timedelta(0):
                parser.error("The evaluation cutoff must use UTC")
            actuals = actual_candidates(args.bundle, args.operating_date, args.simulate_correction)
            result = store_evaluation(
                cursor, args.operating_date, select_actuals(actuals, args.cutoff_utc), args.cutoff_utc, args.run_id
            )
    if args.command == "evaluate":
        print(json.dumps(result))


if __name__ == "__main__":
    main()
