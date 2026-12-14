"""Load the archived Phase 1 operating days into the Phase 3 sample schema."""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from .collect_sample import PHASE0, SAMPLE_DAYS, SampleArchive

DEFAULT_ARCHIVE = PHASE0 / "raw" / "phase-1-sample"
DDL = Path(__file__).resolve().parents[1] / "dbt" / "sample_schema.sql"
SAMPLE_AVAILABILITY = DDL.with_name("sample_availability.sql")


def read_archived(archive, key, url, validate):
    result = archive.collect(key, url, None, validate)
    evidence = archive.events[-1]
    if evidence["status"] != "reused":
        raise ValueError(f"{key}: {evidence['status']} ({evidence.get('detail', 'archive required')})")
    return result, evidence


def sample_rows(archive, iso, gfs, weather, days=SAMPLE_DAYS):
    charts = []
    temperatures = []
    for day in days:
        def validate_chart(body):
            iso.audit_day(day, body)
            return json.loads(body)

        payload, receipt = read_archived(archive, f"iso-ne-{day}-chart", iso.ENDPOINT, validate_chart)
        collected_at = datetime.fromisoformat(receipt["collected_at_utc"])
        if collected_at.utcoffset() is None:
            raise ValueError("ISO-NE collection time has no UTC offset")
        charts.append((day, receipt["sha256"], collected_at, payload))

        prefix = gfs.forecast_prefix(day)
        query = urlencode({"list-type": "2", "prefix": prefix + "0"})
        listing_key = f"noaa-{day - timedelta(days=1)}-06z-list"
        objects, listing = read_archived(archive, listing_key, gfs.BUCKET + "?" + query,
                                         lambda body: gfs.objects_for_day(day, body))

        for row in gfs.audit_hours(day, objects):
            target = row["target_time_utc"]
            run = row["run_utc"]
            lead = row["lead_hours"]
            if row["status"] != "available":
                raise ValueError(f"GFS sample {target.isoformat()}: {row['status']}")

            object_url = f"{gfs.BUCKET}{prefix}{lead:03d}"
            request_key = f"noaa-{run.date()}-06z-f{lead:03d}"
            span, index = read_archived(archive, request_key + "-index", object_url + ".idx",
                                        lambda body: weather.temperature_range(body, run.date(), lead))

            def decode(body):
                if len(body) != span[1] - span[0] + 1:
                    raise ValueError("Temperature message size differs from its index")
                return list(weather.decode_points(body, run, target))

            points, grib = read_archived(archive, request_key + "-2m", object_url, decode)
            for point in points:
                temperatures.append((
                    day, target, run, point["point"], point["temperature_celsius"],
                    row["grib_modified_at"], row["index_modified_at"], listing["sha256"],
                    index["sha256"], grib["sha256"],
                ))
    return charts, temperatures


def register_days(connection, days):
    with connection, connection.cursor() as cursor:
        cursor.execute(DDL.read_text(encoding="utf-8"))
        cursor.executemany("insert into phase3_raw.operating_day values (%s) on conflict do nothing", [(day,) for day in days])


def load_archive(connection, directory, days):
    from psycopg2.extras import Json, execute_values

    # Share the validated source readers and GRIB decoder with Phase 1.
    sys.path.insert(0, str(PHASE0))
    import audit_iso_ne_coverage as iso
    import audit_noaa_gfs_coverage as gfs
    import replay_noaa_gfs_sample as weather

    if not (directory / "receipts").is_dir():
        raise ValueError("The Phase 1 archive must contain its receipt directory")
    archive = SampleArchive(directory)
    charts, temperatures = sample_rows(archive, iso, gfs, weather, days)
    with connection, connection.cursor() as cursor:
        execute_values(cursor, """
            insert into phase3_raw.iso_chart (operating_date, raw_sha256, ingested_at, payload)
            values %s on conflict do nothing
        """, [(day, sha, timestamp, Json(body)) for day, sha, timestamp, body in charts])
        execute_values(cursor, """
            insert into phase3_raw.gfs_temperature (
                operating_date, target_time_utc, run_initialized_at, location, temperature_c,
                grib_modified_at, index_modified_at, listing_sha256, index_sha256, grib_sha256
            ) values %s on conflict do nothing
        """, temperatures)
        cursor.execute(SAMPLE_AVAILABILITY.read_text(encoding="utf-8"), (list(days),))
    print(f"Processed {len(charts)} archived ISO-NE charts and {len(temperatures)} GFS point rows.")
    return {event["key"]: event["sha256"] for event in archive.events}


def main():
    import psycopg2

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    args = parser.parse_args()
    connection = psycopg2.connect(connect_timeout=10)
    try:
        register_days(connection, SAMPLE_DAYS)
        load_archive(connection, args.archive, SAMPLE_DAYS)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
