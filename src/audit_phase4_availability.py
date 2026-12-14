"""Tie each approved ISO-NE snapshot to reviewed public market notices."""

import argparse
import csv
import hashlib
import html
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .collect_sample import PHASE0
from .monthly_backfill import APPROVED_DATES
from .package_phase4_monthly import rows_from

ET = ZoneInfo("America/New_York")
# Decisions from reading the linked notices, keyed by the target operating day.
EXCEPTIONS = {
    date(2025, 3, 1): (None, "157833", "offer_deadline_after_noon"),
    date(2026, 9, 5): (time(11), "165091", "documented_1100_offer_deadline"),
    date(2026, 10, 18): (None, "165733", "emarket_recovery_before_bidding_unverified"),
}


def load_notices(directory):
    results = defaultdict(set)
    ids = set()
    feeds = {}
    for path in sorted(directory.glob("????-??.json")):
        payload = path.read_bytes()
        events = json.loads(payload)["events"]
        if not 0 < len(events) < 1000 or any(str(e["event_type"]["id"]) != "2" for e in events):
            raise ValueError(f"Invalid or possibly truncated notice feed: {path.name}")
        feeds[path.stem] = (hashlib.sha256(payload).hexdigest(), len(events))
        for event in events:
            identifier = str(event["event_id"])
            ids.add(identifier)
            title = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", event["event_title"])).split())
            match = re.search(r"day[ -]ahead market results for (\d{8})", title, re.IGNORECASE)
            if match:
                results[match[1]].add(identifier)
    return results, ids, feeds


def evidence_rows(directory):
    sys.path.insert(0, str(PHASE0))
    import audit_iso_ne_coverage as iso

    results, ids, feeds = load_notices(directory)
    coverage = rows_from(sorted(PHASE0.glob("iso-ne-????-??-coverage.csv")))
    for day in APPROVED_DATES:
        previous = day - timedelta(days=1)
        market_results = results[day.strftime("%Y%m%d")]
        if not market_results or f"{previous:%Y-%m}" not in feeds:
            raise ValueError(f"Missing market results notice or prior-day feed for {day}")
        deadline, exception, reason = EXCEPTIONS.get(day, (time(10, 30), "", "standard_offer_deadline"))
        if exception and exception not in ids:
            raise ValueError(f"Missing reviewed event {exception} for {day}")
        bound = datetime.combine(previous, deadline, ET) if deadline else None
        raw = (PHASE0 / "raw" / f"iso-ne-{day}-system-load-chart.json").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != coverage[str(day)]["raw_sha256"]:
            raise ValueError(f"Unexpected ISO-NE version on {day}")
        statuses = iso.audit_day(day, raw)
        payload = json.loads(raw)[0]["data"]
        rows = [row for row in payload["priorDay"] if row["Mw"] is not None]
        stamps = [datetime.fromisoformat(row["CreationDate"]).astimezone(ET) for row in rows]
        if any(t.date() != previous or t.time() > (deadline or time(12)) for t in stamps):
            reason, bound = "forecast_version_creation_outside_verified_window", None
        if set(statuses.values()) - {"paired", "missing_forecast"} or sum(s == "paired" for s in statuses.values()) != len(rows):
            raise ValueError(f"Unexpected ISO-NE coverage on {day}")
        revision = 63 if previous >= date(2026, 11, 1) else 62 if previous >= date(2025, 2, 28) else 61
        yield {
            "operating_date": day.isoformat(), "raw_sha256": digest, "expected_hours": len(statuses),
            "forecast_hours": len(rows), "proposed_available_by": bound.isoformat() if bound else "",
            "notice_ids": ":".join(sorted(market_results)), "exception_notice_id": exception,
            "decision_basis": reason, "manual_revision": revision,
            "notice_feed_sha256": feeds[f"{previous:%Y-%m}"][0],
        }


def build_sql_bundle(audit_path, destination):
    template_path = PHASE0.parents[1] / "dbt/freeze_phase4_dataset.sql"
    template = template_path.read_text(encoding="utf-8")
    marker = "-- EMBED 24 MONTH AUDIT CSV"
    if template.count(marker) != 1:
        raise ValueError("The freeze SQL must contain one audit marker")
    audited_csv = audit_path.read_text(encoding="utf-8").rstrip("\n")
    copy_sql = "COPY availability_audit FROM STDIN WITH (FORMAT csv, HEADER true);\n" + audited_csv + "\n\\."
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(template.replace(marker, copy_sql), encoding="utf-8", newline="\n")
    checksum = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_name(destination.name + ".sha256").write_text(f"{checksum}  {destination.name}\n",
                                                                    encoding="ascii", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notices", type=Path, default=Path(".local/phase4-market-notices"))
    parser.add_argument("--output", type=Path, default=Path("docs/phase-4/iso-ne-availability-audit.csv"))
    parser.add_argument("--bundle", type=Path, default=Path(".local/grid-phase4-freeze.sql"))
    args = parser.parse_args()
    rows = list(evidence_rows(args.notices))
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    build_sql_bundle(args.output, args.bundle)
    print(f"Audited {len(rows)} days, {sum(row['forecast_hours'] for row in rows if row['proposed_available_by'])} forecast candidates.")
