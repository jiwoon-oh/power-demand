"""Measure one ISO-NE month's Prior-Day forecast to native-load coverage."""

import argparse
import csv
import hashlib
import json
import subprocess
import time
from collections import Counter
from datetime import date, datetime, time as midnight, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).resolve().parent
LOCAL = ZoneInfo("America/New_York")
PAGE = "https://www.iso-ne.com/isoexpress/"
ENDPOINT = "https://www.iso-ne.com/ws/wsclient"
SOURCE_STATES = ("paired", "missing_forecast", "missing_actual", "missing_both")
ALL_STATES = (*SOURCE_STATES, "not_collected", "query_failed", "invalid_response")


def month_end(month):
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def hour_starts(day):
    start = datetime.combine(day, midnight(), LOCAL).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), midnight(), LOCAL).astimezone(timezone.utc)
    count = int((end - start) // timedelta(hours=1))
    return [start + timedelta(hours=index) for index in range(count)]


def series_values(records, expected, name):
    values = set()
    seen = set()
    for record in records:
        stamp = datetime.fromisoformat(record["BeginDate"])
        if stamp.utcoffset() is None:
            raise ValueError(f"{name} timestamp has no UTC offset")
        key = stamp.astimezone(timezone.utc)
        if key not in expected:
            raise ValueError(f"{name} timestamp falls outside the requested slots: {stamp.isoformat()}")
        if key in seen:
            raise ValueError(f"Duplicate {name} timestamp: {stamp.isoformat()}")
        seen.add(key)
        value = record["Mw"]
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not float("-inf") < value < float("inf"):
            raise ValueError(f"Invalid {name} MW value: {value!r}")
        values.add(key)
    return values


def audit_day(day, body):
    starts = hour_starts(day)
    sample_slots = {
        start + timedelta(minutes=5 * i) for start in starts for i in range(12)
    }
    payload = json.loads(body)
    if not isinstance(payload, list) or len(payload) != 1 or payload[0]["namespace"] != "_ns0_":
        raise ValueError("Unexpected System Load Graph response")
    data = payload[0]["data"]
    forecast = series_values(data["priorDay"], set(starts), "Prior-Day")
    actual = series_values(data["actual"], sample_slots, "Actual")

    results = {}
    for start in starts:
        has_forecast = start in forecast
        has_actual = all(start + timedelta(minutes=5 * i) in actual for i in range(12))
        states = {
            (True, True): "paired", (False, True): "missing_forecast",
            (True, False): "missing_actual", (False, False): "missing_both",
        }
        results[start] = states[has_forecast, has_actual]
    return results


class ChartDownload:
    def __init__(self, cookie_file):
        self.options = [
            "curl.exe", "--silent", "--show-error", "--fail", "--max-time", "14",
            "--retry", "1", "--retry-max-time", "24", "--cookie", str(cookie_file),
        ]
        self.cookie_file = cookie_file
        self.session_open = False

    def __call__(self, day):
        if not self.session_open:
            self.run("--cookie-jar", str(self.cookie_file), PAGE)
            self.session_open = True
        shown_date = day.strftime("%m/%d/%Y")
        flags = {
            "startDate": shown_date, "endDate": shown_date,
            "checkboxNames": "twodays", "requestType": "systemload",
            "actual": "true", "priorDay": "true", "forecast": "false",
            "cleared": "false", "inclPumpLoad": "false", "inclBtmPv": "false",
            "formDate": str(time.time_ns() // 1_000_000),
        }
        arguments = [entry for key, value in flags.items()
                     for entry in ("--data-urlencode", f"_ns0_{key}={value}")]
        return self.run(
            "--referer", PAGE, "--header", "Accept: application/json",
            "--header", "X-Requested-With: XMLHttpRequest", *arguments, ENDPOINT
        )

    def run(self, *arguments):
        result = subprocess.run([*self.options, *arguments], capture_output=True)
        if result.returncode:
            raise OSError(result.stderr.decode(errors="replace").strip() or f"curl exit {result.returncode}")
        return result.stdout


def audit_month(month, raw_dir, fetch=None):
    results, hashes, errors = {}, {}, {}
    day = month
    while day < month_end(month):
        target = raw_dir / f"iso-ne-{day.isoformat()}-system-load-chart.json"
        disposition = "cached" if target.exists() else "not_collected"
        state = "invalid_response"
        try:
            if not target.exists() and fetch is None:
                results[day] = dict.fromkeys(hour_starts(day), "not_collected")
                day += timedelta(days=1)
                continue
            if target.exists():
                body = target.read_bytes()
            else:
                disposition = "downloaded"
                state = "query_failed"
                body = fetch(day)
                state = "invalid_response"
            results[day] = audit_day(day, body)
            if disposition == "downloaded":
                with target.open("xb") as stream:
                    stream.write(body)
            hashes[day] = hashlib.sha256(body).hexdigest()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
            results[day] = dict.fromkeys(hour_starts(day), state)
            errors[day] = str(error)
        if disposition == "downloaded":
            time.sleep(0.4)
        day += timedelta(days=1)
    return results, hashes, errors


def write_reports(folder, month, results, hashes, errors):
    prefix = folder / f"iso-ne-{month:%Y-%m}-coverage"
    day_fields = ("operating_date_local", "expected_hours", *ALL_STATES, "raw_sha256", "error")
    missing_fields = ("operating_date_local", "interval_start_local", "interval_start_utc", "status")
    with prefix.with_suffix(".csv").open("w", encoding="utf-8", newline="") as daily, \
         (folder / f"{prefix.name}-gaps.csv").open("w", encoding="utf-8", newline="") as missing:
        days = csv.DictWriter(daily, fieldnames=day_fields, lineterminator="\n")
        gaps = csv.DictWriter(missing, fieldnames=missing_fields, lineterminator="\n")
        days.writeheader()
        gaps.writeheader()
        for day, hours in results.items():
            counts = Counter(hours.values())
            days.writerow({
                "operating_date_local": day, "expected_hours": len(hours),
                **{state: counts[state] for state in ALL_STATES},
                "raw_sha256": hashes.get(day, ""), "error": errors.get(day, ""),
            })
            for start, state in hours.items():
                if state != "paired":
                    gaps.writerow({
                        "operating_date_local": day, "interval_start_local": start.astimezone(LOCAL).isoformat(),
                        "interval_start_utc": start.isoformat(), "status": state,
                    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("month", metavar="YYYY-MM")
    parser.add_argument("--fetch", action="store_true", help="Download only uncached dates")
    args = parser.parse_args()
    try:
        month = date.fromisoformat(f"{args.month}-01")
        if month.strftime("%Y-%m") != args.month:
            raise ValueError()
    except ValueError:
        parser.error("month must use YYYY-MM")
    raw_dir = FOLDER / "raw"
    if args.fetch:
        raw_dir.mkdir(exist_ok=True)
        with TemporaryDirectory() as temp:
            results, hashes, errors = audit_month(month, raw_dir, ChartDownload(Path(temp) / "iso-cookies.txt"))
    else:
        results, hashes, errors = audit_month(month, raw_dir)
    write_reports(FOLDER, month, results, hashes, errors)
    totals = Counter(status for hours in results.values() for status in hours.values())
    expected = sum(totals.values())
    print(f"{args.month}: {totals['paired']}/{expected} hours paired ({totals['paired'] / expected:.2%})")
    print(" | ".join(f"{name}={totals[name]}" for name in ALL_STATES if name != "paired"))
    for day, error in errors.items():
        print(f"{day}: {error}")
    return 1 if errors or totals["not_collected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
