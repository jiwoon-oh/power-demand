"""Check GFS 06Z file availability for ISO-NE operating days using S3 listings."""

import argparse
import csv
import hashlib
import os
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as clock, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from xml.etree import ElementTree

from audit_iso_ne_coverage import LOCAL, hour_starts

FOLDER = Path(__file__).resolve().parent
BUCKET = "https://noaa-gfs-bdp-pds.s3.amazonaws.com/"
NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
SOURCE_STATES = ("available", "missing_both", "missing_grib", "missing_index", "after_cutoff", "before_run")
COLLECTION_STATES = ("not_collected", "query_failed", "invalid_response")


def forecast_prefix(day):
    previous = day - timedelta(days=1)
    return f"gfs.{previous:%Y%m%d}/06/atmos/gfs.t06z.pgrb2.0p25.f"


def objects_for_day(day, body):
    root = ElementTree.fromstring(body)
    prefix = forecast_prefix(day) + "0"
    if root.findtext("s3:Prefix", namespaces=NS) != prefix or root.findtext("s3:IsTruncated", namespaces=NS) != "false":
        raise ValueError("Unexpected or truncated S3 listing")
    objects = {}
    for item in root.findall("s3:Contents", NS):
        key = item.findtext("s3:Key", namespaces=NS)
        stamp = datetime.fromisoformat(item.findtext("s3:LastModified", namespaces=NS).replace("Z", "+00:00"))
        size = int(item.findtext("s3:Size", namespaces=NS))
        if key in objects or not key.startswith(prefix) or stamp.utcoffset() != timedelta(0) or size < 0:
            raise ValueError(f"Invalid S3 object metadata for {key}")
        objects[key] = (stamp, size)
    return objects


def audit_hours(day, objects, collection_status=None):
    previous = day - timedelta(days=1)
    run = datetime.combine(previous, clock(6), timezone.utc)
    cutoff = datetime.combine(previous, clock(12), LOCAL).astimezone(timezone.utc)
    prefix = forecast_prefix(day)
    missing_status = {(False, False): "missing_both", (False, True): "missing_grib", (True, False): "missing_index"}
    rows = []
    for target in hour_starts(day):
        lead = (target - run) // timedelta(hours=1)
        key = f"{prefix}{lead:03d}"
        grib_time, grib_bytes = objects.get(key, (None, 0))
        index_time, index_bytes = objects.get(key + ".idx", (None, 0))
        if collection_status:
            status = collection_status
        elif not grib_bytes or not index_bytes:
            status = missing_status[bool(grib_bytes), bool(index_bytes)]
        elif min(grib_time, index_time) < run:
            status = "before_run"
        elif max(grib_time, index_time) > cutoff:
            status = "after_cutoff"
        else:
            status = "available"
        rows.append({
            "operating_date_local": day, "target_time_local": target.astimezone(LOCAL), "target_time_utc": target,
            "run_utc": run, "cutoff_utc": cutoff, "lead_hours": lead, "status": status,
            "grib_modified_at": grib_time, "index_modified_at": index_time, "grib_bytes": grib_bytes, "index_bytes": index_bytes,
        })
    return rows


def fetch_listing(day):
    query = urlencode({"list-type": "2", "prefix": forecast_prefix(day) + "0"})
    time.sleep(0.25)
    result = subprocess.run(
        ["curl.exe" if os.name == "nt" else "curl", "--silent", "--show-error", "--fail", "--max-time", "16", "--retry", "1", BUCKET + "?" + query],
        capture_output=True,
    )
    if result.returncode:
        raise OSError(result.stderr.decode(errors="replace").strip() or f"curl exit {result.returncode}")
    return result.stdout


def save_download(path, body):
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as staging:
        temporary = Path(staging.name)
        try:
            staging.write(body)
            staging.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_day(day, fetch):
    previous = day - timedelta(days=1)
    target = FOLDER / "raw" / f"weather-noaa-{previous}-06z-objects.xml"
    exists = target.exists()
    if not exists and not fetch:
        return audit_hours(day, {}, "not_collected"), 0, "", ""
    error_state = "invalid_response" if exists else "query_failed"
    try:
        body = target.read_bytes() if exists else fetch_listing(day)
        error_state = "invalid_response"
        objects = objects_for_day(day, body)
        if not exists:
            save_download(target, body)
        return audit_hours(day, objects), len(body), hashlib.sha256(body).hexdigest(), ""
    except (OSError, ValueError, AttributeError, TypeError, ElementTree.ParseError) as error:
        return audit_hours(day, {}, error_state), 0, "", str(error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat, help="Last operating day (inclusive)")
    parser.add_argument("--fetch", action="store_true", help="Download only uncached date listings")
    args = parser.parse_args()
    if args.end < args.start:
        parser.error("end must be on or after start")
    days = [args.start + timedelta(days=i) for i in range((args.end - args.start).days + 1)]
    prefix = FOLDER / f"noaa-gfs-{args.start:%Y-%m-%d}-to-{args.end:%Y-%m-%d}"
    states = (*SOURCE_STATES, *COLLECTION_STATES)
    fields = ("operating_date_local", "expected_hours", *states, "listing_bytes", "grib_bytes", "index_bytes", "listing_sha256", "error")
    totals = Counter()
    with ThreadPoolExecutor(max_workers=3 if args.fetch else 1) as executor, \
         prefix.with_suffix(".csv").open("w", encoding="utf-8", newline="") as daily, \
         prefix.with_name(prefix.name + "-gaps.csv").open("w", encoding="utf-8", newline="") as gaps:
        writer = csv.DictWriter(daily, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        gap_writer = csv.DictWriter(gaps, fieldnames=list(audit_hours(args.start, {})[0]), lineterminator="\n")
        gap_writer.writeheader()
        for day, (rows, size, digest, error) in zip(days, executor.map(partial(read_day, fetch=args.fetch), days), strict=True):
            counts = Counter(row["status"] for row in rows)
            totals.update(counts)
            writer.writerow({"operating_date_local": day, "expected_hours": len(rows), **{state: counts[state] for state in states},
                             "listing_bytes": size, "listing_sha256": digest, "error": error,
                             "grib_bytes": sum(row["grib_bytes"] for row in rows), "index_bytes": sum(row["index_bytes"] for row in rows)})
            gap_writer.writerows(row for row in rows if row["status"] != "available")
    print(f"{len(days)} days | {totals['available']}/{sum(totals.values())} hours documented before cutoff")
    print(" | ".join(f"{state}={totals[state]}" for state in states if state != "available"))
    return int(any(totals[state] for state in COLLECTION_STATES))


if __name__ == "__main__":
    raise SystemExit(main())
