"""Reproduce Phase 7 faults in local archives and fresh loopback PostgreSQL databases."""

import argparse
from contextlib import ExitStack, closing
from datetime import date, timedelta
import json
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from src.collect_sample import SampleArchive, write_json
from src import phase6_forecast as forecast
from src.phase5_validation import load_bundle, previous_noon, read_timestamp


DAY = date(2026, 1, 15)
CONTROL_DAY = date(2026, 1, 16)
SCENARIOS = ("missing", "late", "commit")
INCIDENT_SCHEMA = """
create schema phase7;
create table phase7.forecast_incident (
    incident_id bigint generated always as identity primary key,
    operating_date date not null,
    step text not null,
    detail text not null,
    affected_time_utc timestamptz,
    simulated_available_by timestamptz,
    failed_at timestamptz not null default clock_timestamp(),
    recovered_at timestamptz,
    recovery_run_id text references phase6.forecast_run (run_id),
    check ((recovered_at is null) = (recovery_run_id is null)),
    check (recovered_at >= failed_at)
);
"""


class InjectedFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def milliseconds(start, end):
    return round((end - start) * 1000, 3)


def collection_case(directory, *, recover):
    fetches = 0
    detected = None
    statuses = []
    started = monotonic()

    def fetch():
        nonlocal fetches
        fetches += 1
        if fetches == 1 or not recover:
            raise TimeoutError("Injected timeout")
        return b"phase7-normal-fixture"

    def attempt():
        archive = SampleArchive(directory)
        result = archive.collect("baseline-sample", "https://example.invalid/sample", fetch, bytes.decode)
        archive.finish([])
        statuses.append(archive.events[0]["status"])
        return result

    for _ in range(2):
        if attempt() is not None:
            break
        if detected is None:
            detected = monotonic()

    objects = len(list((directory / "objects").iterdir()))
    receipts = len(list((directory / "receipts").iterdir()))
    require((fetches, objects, receipts) == (2, int(recover), int(recover)), "Unexpected retry or archive counts")
    expected = ["request_failed", "downloaded"] if recover else ["request_failed", "request_failed"]
    require(statuses == expected, "Unexpected collection statuses")
    recovered_in = None
    if recover:
        require(next((directory / "objects").iterdir()).read_bytes() == b"phase7-normal-fixture",
                "Recovered object differs from the normal response")
        recovered_in = milliseconds(detected, monotonic())
        require(attempt() == "phase7-normal-fixture" and fetches == 2, "Replay did not reuse the archive")
    return {"statuses": statuses, "fetches": fetches,
            "objects": objects, "receipts": receipts, "detection_ms": milliseconds(started, detected),
            "recovery_ms": recovered_in}


def predicted_inputs(cursor, day):
    cursor.execute("""
        select p.target_time_utc, p.official_raw_sha256, p.official_available_by,
               p.official_availability_basis, p.official_forecast_mw, p.prediction_mw
        from phase6.hourly_prediction p join phase6.forecast_run r using (run_id)
        where r.operating_date = %s order by p.target_time_utc
    """, (day,))
    return cursor.fetchall()


def control_record(cursor):
    cursor.execute("select * from phase6.forecast_run where operating_date = %s", (CONTROL_DAY,))
    return cursor.fetchall(), predicted_inputs(cursor, CONTROL_DAY)


def require_fresh_database(cursor):
    cursor.execute("select to_regnamespace('phase6'), to_regnamespace('phase7')")
    require(cursor.fetchone() == (None, None), "Use a fresh Phase 7 test database")


def database_case(connection, scenario, bundle, control, reference, output):
    with connection, connection.cursor() as cursor:
        require_fresh_database(cursor)
        cursor.execute("set time zone 'UTC'")
        cursor.execute(forecast.SCHEMA)
        cursor.execute(INCIDENT_SCHEMA)
        require(forecast.store(cursor, CONTROL_DAY, control)["inserted_hours"] == 24,
                "Unable to seed the control date")
        before = control_record(cursor)

    digest, metadata, training, evaluation = load_bundle(bundle, forecast.SECTIONS)
    target = min(read_timestamp(row, "target_time_utc") for row in evaluation if row["operating_date"] == str(DAY))
    original_available = previous_noon(DAY)
    late_time = original_available + timedelta(seconds=1)
    changed = []
    for row in evaluation:
        if row["operating_date"] == str(DAY) and read_timestamp(row, "target_time_utc") == target:
            if scenario == "missing":
                continue
            if scenario == "late":
                row = {**row, "official_available_by": late_time.isoformat()}
        changed.append(row)
    expected_error = {"missing": "complete operating day", "late": "demonstrably available",
                      "commit": "Injected failure before commit"}[scenario]

    started = monotonic()
    try:
        with connection, connection.cursor() as cursor:
            with patch.object(forecast, "load_bundle", return_value=(digest, metadata, training, changed)):
                snapshot = forecast.daily_snapshot(bundle, DAY)
            require(scenario == "commit", "Invalid forecast input passed validation")
            require(forecast.store(cursor, DAY, snapshot)["inserted_hours"] == 24, "No rows staged before fault")
            raise InjectedFailure(expected_error)
    except (InjectedFailure, ValueError) as error:
        require(expected_error in str(error), "Unexpected error during fault simulation")
        affected = None if scenario == "commit" else target
        simulated = late_time if scenario == "late" else None
        with connection, connection.cursor() as cursor:
            cursor.execute("""
                insert into phase7.forecast_incident
                    (operating_date, step, detail, affected_time_utc, simulated_available_by)
                values (%s, %s, %s, %s, %s) returning incident_id, failed_at
            """, (DAY, scenario, str(error), affected, simulated))
            incident_id, failed_at = cursor.fetchone()
        event = {"status": "failed", "failed_at_utc": failed_at.isoformat(), "step": scenario, "detail": str(error),
                 "operating_date": str(DAY), "affected_time_utc": affected.isoformat() if affected else None,
                 "simulated_available_by": simulated.isoformat() if simulated else None}
        write_json(output / f"{scenario}-failure.json", event)
        detected = monotonic()

    with connection, connection.cursor() as cursor:
        cursor.execute("""
            select step, failed_at, recovery_run_id
            from phase7.forecast_incident where incident_id = %s
        """, (incident_id,))
        require(cursor.fetchone() == (scenario, failed_at, None), "Failure record was not preserved")
        cursor.execute("select count(*) from phase6.forecast_run where operating_date = %s", (DAY,))
        require(cursor.fetchone() == (0,) and not predicted_inputs(cursor, DAY), "Failure left published rows")
        require(control_record(cursor) == before, "Failure changed the control date")
        snapshot = forecast.daily_snapshot(bundle, DAY)
        restored = forecast.store(cursor, DAY, snapshot)["inserted_hours"]
        require(predicted_inputs(cursor, DAY) == [(*row, row[-1]) for row in reference],
                "Recovered prediction differs from the Phase 7.1 baseline")
        require(control_record(cursor) == before, "Recovery changed the control date")
        # Commit the recovered forecast and its incident link in the same transaction.
        cursor.execute("""
            update phase7.forecast_incident as i
            set recovery_run_id = r.run_id, recovered_at = clock_timestamp()
            from phase6.forecast_run as r
            where i.incident_id = %s and i.recovery_run_id is null
              and r.operating_date = i.operating_date
              and r.region = 'ISO-NE' and r.model_name = 'official' and r.run_kind = 'historical_replay'
            returning i.recovered_at
        """, (incident_id,))
        updated = cursor.fetchall()
        require(len(updated) == 1, "Unable to link the recovered forecast to the failure")
        recovered_at = updated[0][0]
    recovery_time = milliseconds(detected, monotonic())
    with connection, connection.cursor() as cursor:
        repeated = forecast.store(cursor, DAY, snapshot)["inserted_hours"]
        require((restored, repeated) == (24, 0), "Unexpected recovery or replay counts")
        require(control_record(cursor) == before, "Replay changed the control date")
        cursor.execute("""
            select i.failed_at, i.recovered_at, count(p.target_time_utc)
            from phase7.forecast_incident i
            join phase6.forecast_run r on r.run_id = i.recovery_run_id and r.operating_date = i.operating_date
            join phase6.hourly_prediction p using (run_id)
            group by i.incident_id
        """)
        require(cursor.fetchall() == [(failed_at, recovered_at, 24)], "Recovery history changed on repeat")
    return {**event, "rows_after_failure": 0, "recovered_rows": restored, "replay_new_rows": repeated,
            "control_unchanged": True, "incident_linked": True, "recovered_at_utc": recovered_at.isoformat(),
            "detection_ms": milliseconds(started, detected), "recovery_ms": recovery_time}


def main():
    import psycopg2

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    snapshots = {day: forecast.daily_snapshot(args.bundle, day) for day in (DAY, CONTROL_DAY)}
    for day, snapshot in snapshots.items():
        require(forecast.fingerprint(snapshot) == forecast.fingerprint(baseline[str(day)]["snapshot"]),
                "Frozen export differs from the Phase 7.1 baseline")
    with ExitStack() as stack:
        connections = {}
        for scenario in SCENARIOS:
            connection = stack.enter_context(closing(psycopg2.connect(
                host="127.0.0.1", port=args.port, user="postgres",
                dbname=f"grid_phase7_lab_{scenario}", connect_timeout=5,
            )))
            with connection, connection.cursor() as cursor:
                require_fresh_database(cursor)
            connections[scenario] = connection
        args.output.mkdir(parents=True, exist_ok=False)
        report = {
            "timeout_recovered": collection_case(args.output / "timeout-recovered", recover=True),
            "timeout_exhausted": collection_case(args.output / "timeout-exhausted", recover=False),
        }
        for scenario, connection in connections.items():
            report[scenario] = database_case(connection, scenario, args.bundle, snapshots[CONTROL_DAY],
                                             snapshots[DAY], args.output)
    write_json(args.output / "report.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
