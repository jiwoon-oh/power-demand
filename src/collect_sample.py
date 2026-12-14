"""Collect the two approved ISO-NE and NOAA operating days into a local archive."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4
from xml.etree.ElementTree import ParseError

PHASE0 = Path(__file__).resolve().parents[1] / "docs" / "phase-0"
SAMPLE_DAYS = (date(2024, 12, 1), date(2025, 11, 2))
REQUEST_ERRORS = (OSError, subprocess.SubprocessError)
DATA_ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RuntimeError, ParseError)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_write(path, body):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            stream.write(body)
            stream.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, (json.dumps(data, indent=2, default=str) + "\n").encode("utf-8"))


class SampleArchive:
    def __init__(self, directory):
        self.directory = directory
        self.events = []
        self.started_at = utc_now()
        for name in ("objects", "receipts", "runs"):
            (directory / name).mkdir(parents=True, exist_ok=True)

    def collect(self, key, source_url, fetch, validate):
        receipt_path = self.directory / "receipts" / f"{key}.json"
        event = {"key": key, "source_url": source_url, "attempted_at_utc": utc_now()}
        if receipt_path.exists():
            try:
                receipt = json.loads(receipt_path.read_bytes())
                digest = receipt["sha256"]
                if receipt["key"] != key or receipt["source_url"] != source_url or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError("Invalid archived receipt")
                body = (self.directory / "objects" / digest).read_bytes()
                if len(body) != receipt["bytes"] or hashlib.sha256(body).hexdigest() != digest:
                    raise ValueError("Archived bytes do not match their receipt")
                result = validate(body)
            except (*REQUEST_ERRORS, *DATA_ERRORS) as error:
                self.events.append({**event, "status": "invalid_cache", "detail": str(error)})
                return None
            self.events.append({**event, **receipt, "status": "reused"})
            return result

        if fetch is None:
            self.events.append({**event, "status": "not_collected"})
            return None
        try:
            body = fetch()
        except REQUEST_ERRORS as error:
            self.events.append({**event, "status": "request_failed", "detail": str(error)})
            return None
        except DATA_ERRORS as error:
            self.events.append({**event, "status": "invalid_response", "detail": str(error)})
            return None
        try:
            result = validate(body)
        except DATA_ERRORS as error:
            self.events.append({**event, "status": "invalid_response", "detail": str(error)})
            return None

        digest = hashlib.sha256(body).hexdigest()
        blob = self.directory / "objects" / digest
        receipt = {"key": key, "source_url": source_url, "collected_at_utc": utc_now(), "sha256": digest, "bytes": len(body)}
        try:
            if not blob.exists():
                atomic_write(blob, body)
            if hashlib.sha256(blob.read_bytes()).hexdigest() != digest:
                raise ValueError("Content-addressed file has an invalid checksum")
            write_json(receipt_path, receipt)
        except (OSError, ValueError) as error:
            self.events.append({**event, "status": "archive_failed", "detail": str(error)})
            return None
        self.events.append({**event, **receipt, "status": "downloaded"})
        return result

    def finish(self, hours):
        counts = Counter(item["status"] for item in self.events)
        path = self.directory / "runs" / f"{uuid4().hex}.json"
        write_json(path, {"started_at_utc": self.started_at, "finished_at_utc": utc_now(), "request_counts": counts,
                          "requests": sorted(self.events, key=lambda event: event["key"]), "hours": hours})
        return path, counts


def collect_day(day, archive, live, chart, iso, gfs, weather):
    power = archive.collect(f"iso-ne-{day}-chart", iso.ENDPOINT, (lambda: chart(day)) if live and chart is not None else None,
                            lambda body: iso.audit_day(day, body))
    previous = day - timedelta(days=1)
    prefix = gfs.forecast_prefix(day)
    query = urlencode({"list-type": "2", "prefix": prefix + "0"})
    listing = archive.collect(f"noaa-{previous}-06z-list", gfs.BUCKET + "?" + query,
                              (lambda: gfs.fetch_listing(day)) if live else None, lambda body: gfs.objects_for_day(day, body))

    def collect_hour(row):
        target = row["target_time_utc"]
        weather_status = row["status"]
        point_count = 0
        if weather_status == "available":
            lead = row["lead_hours"]
            key = f"{prefix}{lead:03d}"
            name = f"noaa-{previous}-06z-f{lead:03d}"
            span = archive.collect(name + "-index", gfs.BUCKET + key + ".idx",
                                   (lambda: weather.download(key + ".idx", row["index_modified_at"], row["index_bytes"])) if live else None,
                                   lambda body: weather.temperature_range(body, previous, lead))
            if span is not None:
                def points(body):
                    if len(body) != span[1] - span[0] + 1:
                        raise ValueError("Temperature message size differs from its index")
                    with weather.DECODER_LOCK:
                        return list(weather.decode_points(body, row["run_utc"], target))

                result = archive.collect(name + "-2m", gfs.BUCKET + key,
                                         (lambda: weather.download(key, row["grib_modified_at"], span[1] - span[0] + 1, span)) if live else None,
                                         points)
                point_count = len(result or [])
            weather_status = "collected" if point_count == len(weather.POINTS) else "collection_incomplete"
        return {"operating_date_local": day.isoformat(), "target_time_utc": target.isoformat(),
                "target_time_local": row["target_time_local"].isoformat(), "iso_status": power[target] if power else "collection_incomplete",
                "noaa_status": weather_status, "temperature_points": point_count}

    evidence = gfs.audit_hours(day, listing or {}, None if listing is not None else "collection_incomplete")
    with ThreadPoolExecutor(max_workers=3 if live else 1) as executor:
        return list(executor.map(collect_hour, evidence))


def collect_monthly_day(day, directory):
    if not (directory / "receipts" / f"iso-ne-{day}-chart.json").is_file():
        raise ValueError(f"Missing preseeded ISO-NE receipt for {day}")
    # Keep space for PostgreSQL and logs plus one day's estimated raw weather with headroom.
    if shutil.disk_usage(directory).free < 2 * 1024**3 + 29_000_000:
        raise ValueError("Insufficient archive-volume space before collecting this operating day")

    sys.path.insert(0, str(PHASE0))
    import audit_iso_ne_coverage as iso
    import audit_noaa_gfs_coverage as gfs
    import replay_noaa_gfs_sample as weather

    archive = SampleArchive(directory)
    hours = collect_day(day, archive, True, None, iso, gfs, weather)
    report, counts = archive.finish(hours)
    downloaded_bytes = sum(row["bytes"] for row in archive.events if row["status"] == "downloaded")
    print(f"{day}: requests={dict(counts)}, downloaded_bytes={downloaded_bytes}, report={report}", flush=True)
    if any(row["iso_status"] == "collection_incomplete" or row["noaa_status"] != "collected" for row in hours):
        raise ValueError(f"Incomplete collection for {day}; see {report}")
    return {"requests": dict(counts), "downloaded_body_bytes": downloaded_bytes, "report": report.name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve objects that have no archive receipt")
    parser.add_argument("--output", type=Path, default=PHASE0 / "raw" / "phase-1-sample", help="Local archive directory")
    args = parser.parse_args()

    # Reuse the audited Phase 0 source clients and validators without moving their evidence scripts.
    sys.path.insert(0, str(PHASE0))
    import audit_iso_ne_coverage as iso
    import audit_noaa_gfs_coverage as gfs
    import replay_noaa_gfs_sample as weather

    archive = SampleArchive(args.output)
    with TemporaryDirectory() as temporary:
        chart = iso.ChartDownload(Path(temporary) / "iso-cookies.txt")
        hours = [row for day in SAMPLE_DAYS for row in collect_day(day, archive, args.fetch, chart, iso, gfs, weather)]
    path, counts = archive.finish(hours)
    paired = sum(row["iso_status"] == "paired" and row["noaa_status"] == "collected" for row in hours)
    weather_ready = sum(row["noaa_status"] == "collected" for row in hours)
    print(f"Requests: {dict(counts)}")
    print(f"Operating hours: {len(hours)} | temperatures: {weather_ready} | paired with ISO forecast and actual: {paired}")
    print(f"Run report: {path}")
    incomplete = any(row["iso_status"] == "collection_incomplete" for row in hours) or weather_ready != len(hours)
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
