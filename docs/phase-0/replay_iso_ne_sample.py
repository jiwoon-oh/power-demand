"""Reproduce the single 2026-12-01 ISO-NE Phase 0 sample from saved responses."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
OPERATING_DAY = "12/01/2026"
HOURS = set(range(1, 25))
# The source omits the offset. EST is the documented interpretation for this sample.
EST = timezone(timedelta(hours=-5))
CUTOFF = datetime(2026, 11, 30, 12, tzinfo=EST)
MIDNIGHT = datetime(2026, 12, 1, tzinfo=EST)
FIELDS = [
    "operating_date_local", "hour_ending_local", "interval_end_utc",
    "eligible_regional_sum_mw", "after_cutoff_regional_sum_mw", "actual_system_load_mwh",
    "forecast_origin_utc", "interval_start_utc", "eligible_published_at_local",
    "eligible_published_at_utc", "after_cutoff_published_at_local", "regions_in_sum",
    "actual_ingested_at_utc", "source_available_at",
]


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def read_report(source, expected_header):
    body = (FOLDER / "raw" / source["filename"]).read_bytes()
    if hashlib.sha256(body).hexdigest() != source["body_sha256"]:
        raise ValueError(f"Response bytes differ from the manifest for {source['filename']}")
    lines = body.decode("utf-8-sig").splitlines()
    data_lines = [line for line in lines if line.startswith('"D",')]
    data_hash = hashlib.sha256("\n".join(data_lines).encode("utf-8")).hexdigest()
    if data_hash != source["data_sha256"]:
        raise ValueError(f"Data rows differ from the manifest for {source['filename']}")
    rows = list(csv.reader(lines))
    if next(row[1:] for row in rows if row and row[0] == "H") != expected_header:
        raise ValueError(f"Unexpected header in {source['filename']}")
    return [row[1:] for row in rows if row and row[0] == "D"]


def rebuild(sources):
    forecast = read_report(
        sources["forecast"], ["Forecast Date", "Hour", "Reliability Region", "MW", "%", "Published Date"]
    )
    observations = read_report(sources["actual"], ["Date", "Hour Ending", "Total Load"])
    runs = defaultdict(dict)
    regions = set()
    for day, he, region, mw, share, published in forecast:
        hour = int(he)
        key = (hour, region)
        if day != OPERATING_DAY or hour not in HOURS or key in runs[published]:
            raise ValueError(f"Invalid forecast key: {day}, {key}, {published}")
        runs[published][key] = (Decimal(mw), Decimal(share))
        regions.add(region)
    if len(regions) != 8:
        raise ValueError(f"Expected 8 regions, got {len(regions)}")

    publication_times = {
        published: datetime.strptime(published, "%m/%d/%Y %H:%M:%S").replace(tzinfo=EST)
        for published in runs
    }
    ordered_runs = sorted(runs, key=publication_times.__getitem__)
    selected = max((stamp for stamp in ordered_runs if publication_times[stamp] <= CUTOFF),
                   key=publication_times.__getitem__)
    later = min((stamp for stamp in ordered_runs if publication_times[stamp] > CUTOFF),
                key=publication_times.__getitem__)

    expected_keys = {(hour, region) for hour in HOURS for region in regions}
    if set(runs[selected]) != expected_keys or set(runs[later]) != expected_keys:
        raise ValueError("The selected and comparison runs must each cover all 192 forecast keys")

    actual = {}
    for day, he, mwh in observations:
        hour = int(he)
        if day != OPERATING_DAY or hour in actual:
            raise ValueError(f"Invalid observation key: {day}, {he}")
        actual[hour] = Decimal(mwh)
    if set(actual) != HOURS:
        raise ValueError("Expected one actual value per hour, HE01 through HE24")

    def total(run, hour, column):
        return sum(runs[run][hour, region][column] for region in sorted(regions))

    for stamp in ordered_runs:
        keys = runs[stamp].keys()
        hours = len({hour for hour, _ in keys})
        print(f"{stamp} EST | {len(keys)} rows | {hours}/24 hours | {len(expected_keys - keys)} missing keys")
    shares = [total(selected, hour, 1) for hour in sorted(HOURS)]
    print(f"Forecast rows: {len(forecast)} | versions: {len(runs)} | duplicate keys: 0")
    print(f"Selected: {selected} EST | excluded comparison: {later} EST")
    print(f"Regional share sums: {min(shares)}% – {max(shares)}%")
    print(f"HE07 source row: {[row for row in observations if int(row[1]) == 7][0]}")

    acquired = datetime.fromisoformat(sources["actual"]["retrieved_at"])
    rows = []
    for hour in sorted(HOURS):
        end = MIDNIGHT + timedelta(hours=hour)
        rows.append(dict(zip(FIELDS, [
            MIDNIGHT.date().isoformat(), f"{hour:02}", utc_text(end),
            str(total(selected, hour, 0)), str(total(later, hour, 0)), str(actual[hour]),
            utc_text(CUTOFF), utc_text(end - timedelta(hours=1)), selected,
            utc_text(publication_times[selected]), later, str(len(regions)), utc_text(acquired), "",
        ], strict=True)))
    print(f"Joined hours: {len(rows)}/24")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save the rebuilt CSV to a new file")
    args = parser.parse_args()
    manifest = FOLDER / "iso-ne-2026-12-01-sources.json"
    sources = json.loads(manifest.read_text(encoding="utf-8"))
    rows = rebuild(sources)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return

    sample = FOLDER / "iso-ne-2026-12-01.csv"
    with sample.open(encoding="utf-8", newline="") as stream:
        saved = list(csv.DictReader(stream))
    if rows != saved:
        raise ValueError(f"Rebuilt rows differ from {sample.name}")
    print(f"All {len(rows)} rows match {sample.name}")


if __name__ == "__main__":
    main()
