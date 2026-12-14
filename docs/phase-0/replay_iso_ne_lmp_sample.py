"""Rebuild the 2026-12-01 ISO-NE Internal Hub price sample from two reports."""

import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
DATE = "12/01/2026"
DAY = datetime(2026, 12, 1, tzinfo=timezone(timedelta(hours=-5)))
HOURS = range(1, 25)
HUB = ("4000", ".H.INTERNAL_HUB", "HUB")
FIELDS = [
    "operating_date_local", "hour_ending_local", "interval_end_utc",
    "location_id", "location_name", "day_ahead_lmp_usd_per_mwh",
    "final_real_time_lmp_usd_per_mwh", "rt_minus_da_usd_per_mwh",
]


def read_hub_prices(source):
    path = FOLDER / "raw" / source["filename"]
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Unexpected response hash for {path.name}")
    rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
    header = next(row for row in rows if row and row[0] == "H")
    records = [row for row in rows if row and row[0] == "D"]
    if header != source["header"] or len(records) != source["report_data_rows"]:
        raise ValueError(f"Unexpected report shape for {path.name}")

    prices = {}
    component_gaps = []
    for _, day, hour, location, name, kind, lmp, energy, congestion, loss in records:
        if location != HUB[0]:
            continue
        he = int(hour)
        if day != DATE or (location, name, kind) != HUB or he not in HOURS or he in prices:
            raise ValueError(f"Unexpected operating date, location, or hour for {path.name}: {day}, {name}, {hour}")
        price, energy_cost, congestion_cost, loss_cost = map(Decimal, (lmp, energy, congestion, loss))
        prices[he] = price
        component_gaps.append(abs(price - energy_cost - congestion_cost - loss_cost))
    if set(prices) != set(HOURS):
        raise ValueError(f"Missing Internal Hub hourly prices in {path.name}: {sorted(set(HOURS) - prices.keys())}")
    print(f"{path.name}: {len(records)} source rows; {len(prices)} unique Hub hours; "
          f"max LMP component difference {max(component_gaps):.2f} USD/MWh")
    return prices


def rebuild(sources):
    day_ahead = read_hub_prices(sources["day_ahead"])
    real_time_final = read_hub_prices(sources["real_time_final"])
    differences = {he: real_time_final[he] - day_ahead[he] for he in HOURS}
    lowest = min(differences, key=differences.__getitem__)
    highest = max(differences, key=differences.__getitem__)
    print(f"Joined hours: {len(differences)}/24; positive hours: {sum(gap > 0 for gap in differences.values())}")
    print(f"Min spread: HE{lowest:02d} {differences[lowest]:.2f}; max spread: HE{highest:02d} "
          f"{differences[highest]:.2f}; mean spread: {sum(differences.values()) / len(differences):.2f} USD/MWh")
    print(f"Max-spread hour prices: DA {day_ahead[highest]:.2f}; RT final {real_time_final[highest]:.2f} USD/MWh")

    rows = []
    for he in HOURS:
        end_utc = (DAY + timedelta(hours=he)).astimezone(timezone.utc)
        row = [
            DAY.date().isoformat(), f"{he:02d}", end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            HUB[0], HUB[1], f"{day_ahead[he]:.2f}", f"{real_time_final[he]:.2f}", f"{differences[he]:.2f}",
        ]
        rows.append(dict(zip(FIELDS, row, strict=True)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save the rebuilt CSV to a new file")
    args = parser.parse_args()
    sources = json.loads((FOLDER / "iso-ne-lmp-2026-12-01-sources.json").read_text(encoding="utf-8"))
    rows = rebuild(sources)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return

    with (FOLDER / "iso-ne-lmp-2026-12-01-hourly.csv").open(encoding="utf-8", newline="") as stream:
        if rows != list(csv.DictReader(stream)):
            raise ValueError("Stored hourly rows differ from the rebuilt data")
    print(f"All {len(rows)} hourly rows match the saved price CSV")


if __name__ == "__main__":
    main()
