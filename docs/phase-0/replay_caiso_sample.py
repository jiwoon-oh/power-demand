"""Reproduce the CAISO 2026-12-01 telemetry sample using saved CSVs."""

import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
PST = timezone(timedelta(hours=-8))
DAY = datetime(2026, 12, 1, tzinfo=PST)
CLOCK = [f"{hour:02d}:{minute:02d}" for hour in range(24) for minute in range(0, 60, 5)]
FIELDS = [
    "operating_date_local", "hour_label_local", "hour_label_utc", "samples",
    "published_net_demand_mw", "recomputed_net_demand_mw", "recomputed_minus_published_mw",
]


def read_series(source, columns):
    body = (FOLDER / "raw" / source["filename"]).read_bytes()
    if hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Unexpected source hash for {source['filename']}")
    reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")))
    if reader.fieldnames != source["header"]:
        raise ValueError(f"Unexpected columns in {source['filename']}")
    rows = list(reader)
    if len(rows) == len(CLOCK) + 1 and rows[-1]["Time"] == "00:00":
        if all(not rows[-1][column].strip() for column in columns):
            rows.pop()
    if [row["Time"] for row in rows] != CLOCK:
        raise ValueError(f"Missing, duplicated or misordered clock labels in {source['filename']}")
    result = [tuple(Decimal(row[column]) for column in columns) for row in rows]
    if not all(value.is_finite() for row in result for value in row):
        raise ValueError(f"Non-finite MW in {source['filename']}")
    return result


def average(values):
    return sum(values) / len(values)


def rebuild(sources):
    demand = read_series(sources["demand"], ["Current demand"])
    net = read_series(sources["netdemand"], ["Current demand", "Net demand"])
    fuel = read_series(sources["fuelsource"], ["Solar", "Wind"])

    paired = []
    for (demand_mw,), (net_file_demand, published), (solar, wind) in zip(demand, net, fuel, strict=True):
        if demand_mw != net_file_demand:
            raise ValueError("The two published demand columns differ")
        paired.append((published, demand_mw - solar - wind))

    deltas = [recomputed - published for published, recomputed in paired]
    print(f"Joined 5-minute labels: {len(paired)}/{len(CLOCK)}")
    print(f"Exact matches: {deltas.count(0)} | within 1 MW: {sum(abs(delta) <= 1 for delta in deltas)}")
    print(f"Mean absolute gap: {average([abs(delta) for delta in deltas]):.3f} MW")
    print(f"Maximum absolute gap: {max(map(abs, deltas))} MW | negative solar: {sum(solar < 0 for solar, _ in fuel)}")
    print(f"09:55 PT (published, recomputed): {paired[CLOCK.index('09:55')]}")

    rows = []
    hourly = []
    for hour in range(24):
        bucket = paired[hour * 12 : (hour + 1) * 12]
        published, recomputed = (average(values) for values in zip(*bucket, strict=True))
        hourly.append((published, recomputed))
        utc_label = (DAY + timedelta(hours=hour)).astimezone(timezone.utc)
        rows.append(dict(zip(FIELDS, [
            DAY.date().isoformat(), f"{hour:02d}:00", utc_label.strftime("%Y-%m-%dT%H:%M:%SZ"),
            str(len(bucket)), f"{published:.3f}", f"{recomputed:.3f}", f"{recomputed - published:.3f}",
        ], strict=True)))
    print(f"16:00 to 19:00 ramp using hourly averages: {hourly[19][0] - hourly[16][0]:.3f} MW")
    print(f"16:00 to 19:00 ramp using the two exact clock labels: {paired[19 * 12][0] - paired[16 * 12][0]} MW")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save the rebuilt CSV to a new file")
    args = parser.parse_args()
    sources = json.loads((FOLDER / "caiso-2026-12-01-sources.json").read_text(encoding="utf-8"))
    rows = rebuild(sources)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return

    with (FOLDER / "caiso-2026-12-01-hourly.csv").open(encoding="utf-8", newline="") as stream:
        if rows != list(csv.DictReader(stream)):
            raise ValueError("Stored hourly rows differ from the rebuilt data")
    print(f"All {len(rows)} hourly rows match the saved CSV")


if __name__ == "__main__":
    main()
