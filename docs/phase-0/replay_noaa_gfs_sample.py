"""Extract three regional point temperatures from archived GFS GRIB messages."""

import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from eccodes import codes_get, codes_grib_find_nearest, codes_new_from_message, codes_release

from audit_iso_ne_coverage import audit_day
from audit_noaa_gfs_coverage import BUCKET, FOLDER, audit_hours, forecast_prefix, objects_for_day, save_download

RAW = FOLDER / "raw"
SAMPLE_DAYS = tuple(map(date.fromisoformat, ("2024-12-01", "2026-07-21", "2026-11-01", "2026-11-30")))
POINTS = (("Boston", 42.36, -71.06), ("Hartford", 41.76, -72.67), ("Burlington", 44.48, -73.21))
DECODER_LOCK = Lock()


def temperature_range(body, run_day, lead):
    records = [line.split(":", 6) for line in body.decode("ascii").splitlines() if line]
    offsets = [int(row[1]) for row in records]
    matches = [offset for offset, row in zip(offsets, records, strict=True)
               if row[2:6] == [f"d={run_day:%Y%m%d}06", "TMP", "2 m above ground", f"{lead} hour fcst"]]
    if len(matches) != 1 or offsets != sorted(offsets) or min(offsets) < 0:
        raise ValueError("The index does not identify a unique 2 m temperature message")
    first = matches[0]
    stop = next((offset for offset in offsets if offset > first), None)
    if stop is None:
        raise ValueError("No following offset for the temperature message")
    return first, stop - 1


def download(key, stamp, expected_size, byte_range=None):
    if not 0 < expected_size <= 4_194_304:
        raise ValueError(f"Unexpected download size for {key}: {expected_size}")
    options = ["--range", f"{byte_range[0]}-{byte_range[1]}"] if byte_range else []
    with TemporaryDirectory() as temp:
        header_path = Path(temp) / "headers.txt"
        time.sleep(0.25)
        result = subprocess.run(
            ["curl.exe" if os.name == "nt" else "curl", "--silent", "--show-error", "--fail", "--retry", "1", "--max-time", "24",
             "--max-filesize", str(expected_size), "--dump-header", str(header_path),
             "--header", f"If-Unmodified-Since: {format_datetime(stamp, usegmt=True)}", *options, BUCKET + key],
            capture_output=True, check=True,
        )
        # An intermediary may add a separate HTTP response block.
        response = header_path.read_text(encoding="iso-8859-1").strip().split("\n\n")[-1].splitlines()
        status = int(response[0].split()[1])
        headers = dict((name.casefold(), value.strip()) for name, value in (line.split(":", 1) for line in response[1:] if ":" in line))
        if status != (206 if byte_range else 200) or len(result.stdout) != expected_size:
            raise ValueError(f"Unexpected HTTP status or byte count for {key}")
        if parsedate_to_datetime(headers["last-modified"]) != stamp:
            raise ValueError(f"Object metadata changed since the availability check for {key}")
        if byte_range and not headers.get("content-range", "").startswith(f"bytes {byte_range[0]}-{byte_range[1]}/"):
            raise ValueError(f"Unexpected content range for {key}")
    return result.stdout


def iso_hours(day):
    body = (RAW / f"iso-ne-{day}-system-load-chart.json").read_bytes()
    statuses = audit_day(day, body)
    data = json.loads(body)[0]["data"]
    forecasts = {datetime.fromisoformat(row["BeginDate"]).astimezone(timezone.utc): row["Mw"] for row in data["priorDay"]}
    samples = defaultdict(list)
    for row in data["actual"]:
        stamp = datetime.fromisoformat(row["BeginDate"]).astimezone(timezone.utc)
        if row["Mw"] is not None:
            samples[stamp.replace(minute=0)].append(row["Mw"])
    return {stamp: (forecasts.get(stamp), sum(samples[stamp]) / 12 if state in {"paired", "missing_forecast"} else None)
            for stamp, state in statuses.items()}


def decode_points(message, run, target):
    if message[:4] != b"GRIB" or message[-4:] != b"7777" or int.from_bytes(message[8:16], "big") != len(message):
        raise ValueError("Invalid GRIB2 message framing")
    handle = codes_new_from_message(message)
    try:
        keys = ("discipline", "parameterCategory", "parameterNumber", "typeOfLevel", "level", "units")
        if tuple(codes_get(handle, name) for name in keys) != (0, 0, 0, "heightAboveGround", 2, "K"):
            raise ValueError("The GRIB message is not 2 m temperature in Kelvin")
        for prefix, stamp in (("data", run), ("validity", target)):
            observed = (codes_get(handle, prefix + "Date"), codes_get(handle, prefix + "Time"))
            if observed != (int(stamp.strftime("%Y%m%d")), int(stamp.strftime("%H%M"))):
                raise ValueError(f"Wrong GRIB {prefix} date or time: {observed}")
        for label, lat, lon in POINTS:
            cell = codes_grib_find_nearest(handle, lat, lon, npoints=1)[0]
            kelvin = cell["value"]
            if not math.isfinite(kelvin) or kelvin == codes_get(handle, "missingValue") or not 180 < kelvin < 340:
                raise ValueError(f"Invalid temperature for {label}: {kelvin}")
            yield {"point": label, "point_latitude": lat, "point_longitude": lon,
                   "grid_latitude": cell["lat"], "grid_longitude": (cell["lon"] + 180) % 360 - 180,
                   "grid_distance_km": round(cell["distance"], 3), "temperature_kelvin": round(kelvin, 4),
                   "temperature_celsius": round(kelvin - 273.15, 4)}
    finally:
        codes_release(handle)


def sample_hour(task, fetch):
    evidence, (forecast, actual) = task
    run, target, lead = (evidence[name] for name in ("run_utc", "target_time_utc", "lead_hours"))
    tag = f"weather-noaa-{run.date()}-06z-f{lead:03d}"
    key = f"{forecast_prefix(evidence['operating_date_local'])}{lead:03d}"
    index_path, message_path = (RAW / f"{tag}{suffix}" for suffix in (".idx", "-2m.grib2"))
    index_cached, message_cached = index_path.exists(), message_path.exists()
    if not fetch and not (index_cached and message_cached):
        raise FileNotFoundError(f"Missing sample files for {tag}; use --fetch to acquire them")
    index = index_path.read_bytes() if index_cached else download(key + ".idx", evidence["index_modified_at"], evidence["index_bytes"])
    byte_range = temperature_range(index, run.date(), lead)
    size = byte_range[1] - byte_range[0] + 1
    message = message_path.read_bytes() if message_cached else download(key, evidence["grib_modified_at"], size, byte_range)
    if len(message) != size:
        raise ValueError(f"The cached GRIB2 message length differs from its index for {tag}")
    # The Windows ecCodes wheel can crash when its definition parser is used concurrently.
    with DECODER_LOCK:
        points = list(decode_points(message, run, target))
    if not index_cached:
        save_download(index_path, index)
    if not message_cached:
        save_download(message_path, message)
    return [{**point, "operating_date_local": evidence["operating_date_local"], "target_time_local": evidence["target_time_local"],
             "target_time_utc": target, "run_utc": run, "cutoff_utc": evidence["cutoff_utc"],
             "archive_evidence_at": max(evidence["grib_modified_at"], evidence["index_modified_at"]),
             "iso_prior_day_mw": forecast, "iso_actual_mw": round(actual, 6) if actual is not None else None,
             "grib_message_bytes": len(message), "index_bytes": len(index), "grib_message_sha256": hashlib.sha256(message).hexdigest()}
            for point in points]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Download only missing sample files")
    args = parser.parse_args()
    tasks = []
    for day in SAMPLE_DAYS:
        iso = iso_hours(day)
        previous = day - timedelta(days=1)
        body = (RAW / f"weather-noaa-{previous}-06z-objects.xml").read_bytes()
        for row in audit_hours(day, objects_for_day(day, body)):
            if row["status"] != "available":
                raise ValueError(f"The sample target {row['target_time_utc']} has no evidence by cutoff: {row['status']}")
            tasks.append((row, iso[row["target_time_utc"]]))
    with ThreadPoolExecutor(max_workers=3) as executor:
        groups = list(executor.map(partial(sample_hour, fetch=args.fetch), tasks))
    with (FOLDER / "noaa-gfs-temperature-sample.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(groups[0][0]), lineterminator="\n")
        writer.writeheader()
        for group in groups:
            writer.writerows(group)
    matched = sum(group[0]["iso_prior_day_mw"] is not None and group[0]["iso_actual_mw"] is not None for group in groups)
    print(f"Temperature: {len(groups)}/{len(tasks)} hours at {len(POINTS)} points; matched forecast and actual: {matched}/{len(tasks)} hours")
    print(f"Cached GRIB messages + indices: {sum(g[0]['grib_message_bytes'] + g[0]['index_bytes'] for g in groups)} bytes")


if __name__ == "__main__":
    main()
