"""Package the monthly runner and audited public ISO-NE originals for the existing EC2 lab."""

import csv
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

from .collect_sample import PHASE0, utc_now
from .monthly_backfill import APPROVED_DATES

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".local/grid-phase4-monthly.tar.gz"
FILES = (
    "airflow/dags/phase4_archive_replay.py", "airflow/phase4-lab.sh",
    "airflow/compose.phase4-december.yaml", "src/monthly_backfill.py",
    "src/collect_sample.py", "src/replay_operating_day.py",
    "docs/phase-0/audit_noaa_gfs_coverage.py", "docs/phase-0/replay_noaa_gfs_sample.py",
)


def rows_from(paths):
    rows = {}
    for path in paths:
        with path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                key = row["operating_date_local"]
                if key in rows:
                    raise ValueError(f"Duplicate coverage evidence for {key}")
                rows[key] = row
    return rows


def archive_bytes(bundle, name, value, uid=0, mode=0o644):
    member = tarfile.TarInfo(name)
    member.uid = uid
    member.mode = mode
    member.size = len(value)
    bundle.addfile(member, io.BytesIO(value))


def main():
    sys.path.insert(0, str(PHASE0))
    import audit_iso_ne_coverage as iso

    iso_audit = rows_from(sorted(PHASE0.glob("iso-ne-????-??-coverage.csv")))
    gfs_audit = rows_from([PHASE0 / "noaa-gfs-2024-12-01-to-2026-11-30.csv"])
    if set(iso_audit) != set(gfs_audit) or set(iso_audit) != {str(day) for day in APPROVED_DATES}:
        raise ValueError("Source audits do not match the approved days")
    temporary = OUTPUT.with_suffix(".tmp")
    OUTPUT.parent.mkdir(exist_ok=True)
    manifest = {}
    imported_at = utc_now()
    hours = 0
    seeded = 0
    try:
        with tarfile.open(temporary, "w:gz") as bundle:
            for name in FILES:
                payload = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
                archive_bytes(bundle, "project/" + name, payload, mode=0o755 if name.endswith(".sh") else 0o644)
            for day in APPROVED_DATES:
                day_key = str(day)
                key = f"iso-ne-{day}-chart"
                payload = (PHASE0 / "raw" / f"iso-ne-{day}-system-load-chart.json").read_bytes()
                digest = hashlib.sha256(payload).hexdigest()
                signals = iso.audit_day(day, payload)
                missing = [stamp.isoformat() for stamp, state in signals.items() if state == "missing_forecast"]
                if (digest != iso_audit[day_key]["raw_sha256"] or
                        set(signals.values()) - {"paired", "missing_forecast"} or
                        len(missing) != int(iso_audit[day_key]["missing_forecast"]) or
                        len(signals) != int(gfs_audit[day_key]["available"])):
                    raise ValueError(f"Invalid source archive or coverage evidence for {day}")
                hours += len(signals)
                manifest[day_key] = {"raw_sha256": digest, "missing_forecast_utc": missing}
                if day_key == "2025-03-01":
                    manifest[day_key]["hold_forecast"] = True
                if day_key.startswith("2024-12-"):
                    continue
                archive_bytes(bundle, f"seed/objects/{digest}", payload, uid=50000, mode=0o640)
                receipt = {"key": key, "source_url": iso.ENDPOINT, "sha256": digest, "bytes": len(payload),
                           "collected_at_utc": imported_at, "timestamp_basis": "imported_at_original_request_time_unrecorded",
                           "evidence_ref": f"docs/phase-0/iso-ne-{day:%Y-%m}-coverage.csv"}
                archive_bytes(bundle, f"seed/receipts/{key}.json", (json.dumps(receipt) + "\n").encode(), uid=50000, mode=0o640)
                seeded += 1
            archive_bytes(bundle, "project/airflow/phase4-monthly-manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    OUTPUT.with_name(OUTPUT.name + ".sha256").write_text(f"{digest}  {OUTPUT.name}\n", encoding="ascii", newline="\n")
    print(f"Verified {len(manifest)} operating days and {hours} hours; packaged {seeded} new ISO-NE seeds.")


if __name__ == "__main__":
    main()
