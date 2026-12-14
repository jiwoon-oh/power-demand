"""Replay the ISO-NE Phase 0 daylight-saving transition samples."""

import argparse
import csv
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).resolve().parent
LOCAL = ZoneInfo("America/New_York")
FIELDS = [
    "operating_date_local", "interval_start_local", "interval_start_utc",
    "interval_end_utc", "prior_day_creation_at_utc", "prior_day_forecast_mw",
    "actual_native_avg_mw", "actual_sample_count", "forecast_present",
]


def utc(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def checked_body(source):
    body = (FOLDER / "raw" / source["filename"]).read_bytes()
    if hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Unexpected source hash for {source['filename']}")
    return body


def index_series(records):
    indexed = {utc(record["BeginDate"]): record for record in records}
    if len(indexed) != len(records):
        raise ValueError("Duplicate UTC timestamps")
    return indexed


def rebuild(source):
    start = datetime.fromisoformat(source["operating_day"]).replace(tzinfo=LOCAL)
    start_utc = start.astimezone(timezone.utc)
    end_utc = (start + timedelta(days=1)).astimezone(timezone.utc)
    hours = int((end_utc - start_utc).total_seconds() / 3600)
    hour_starts = [start_utc + timedelta(hours=i) for i in range(hours)]
    actual_times = {start_utc + timedelta(minutes=5 * i) for i in range(hours * 12)}
    entries = json.loads(checked_body(source), parse_float=Decimal)[0]["data"]
    actual = index_series(entries["actual"])
    prior_day = index_series(entries["priorDay"])
    if set(actual) != actual_times or not set(prior_day) <= set(hour_starts):
        raise ValueError(f"Unexpected UTC range for {source['operating_day']}")

    rows = []
    for hour_start in hour_starts:
        values = [Decimal(actual[hour_start + timedelta(minutes=i * 5)]["Mw"]) for i in range(12)]
        forecast = prior_day.get(hour_start)
        row = [
            source["operating_day"], hour_start.astimezone(LOCAL).isoformat(),
            hour_start.isoformat(), (hour_start + timedelta(hours=1)).isoformat(),
            utc(forecast["CreationDate"]).isoformat() if forecast else "",
            forecast["Mw"] if forecast else "", f"{sum(values) / len(values):.3f}",
            len(values), "true" if forecast else "false",
        ]
        rows.append(dict(zip(FIELDS, map(str, row), strict=True)))
    missing = [row["interval_start_local"] for row in rows if row["forecast_present"] == "false"]
    print(f"{source['operating_day']}: expected {hours}, actual {len(actual)} five-minute samples, "
          f"joined {len(prior_day)}/{hours}, missing Prior-Day {missing}")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the rebuilt CSV to a new file")
    args = parser.parse_args()
    manifest = json.loads((FOLDER / "iso-ne-dst-2026-sources.json").read_text(encoding="utf-8"))
    rows = [row for source in manifest["charts"] for row in rebuild(source)]
    checked_body(manifest["regional"])
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return
    with (FOLDER / "iso-ne-dst-2026-hourly.csv").open(encoding="utf-8", newline="") as stream:
        if rows != list(csv.DictReader(stream)):
            raise ValueError("Saved hourly rows do not match the replay")
    print(f"Verified all {len(rows)} expected hourly rows")


if __name__ == "__main__":
    main()
