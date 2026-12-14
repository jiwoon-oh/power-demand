"""Evaluate the 5.3 fixed models on the frozen one-year holdout."""

import argparse
from collections import defaultdict
import csv
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform

from src.phase5_validation import (
    DOCS, MODELS, NY, check_rows, export_queries, forecast_rows, load_bundle,
    previous_noon, score,
)


START = date(2025, 12, 1)
END = date(2026, 12, 1)
SPLIT = "final_model"
FOLDS = {SPLIT: (START, END, 8675, 8735)}
SECTIONS = ("freeze_metadata", "final_training", "final_test")
FREEZE_TIME = datetime.fromisoformat("2026-12-07T11:15:27.636378+00:00")
SELECTION_COMMIT = "b3ad16bb62c558060d432e21d65a3c257f10c3c6"
ALPHA = {"ridge_no_weather": 100, "ridge_weather": 10}
PRIMARY = "ridge_weather"
BOOTSTRAP = {"block_days": 7, "draws": 5000, "seed": 20261207}
MISSING_FORECAST = {
    datetime(2025, 11, 2, 5, tzinfo=timezone.utc),
    datetime(2026, 11, 1, 5, tzinfo=timezone.utc),
}
SEASONS = ("winter", "spring", "summer", "autumn")


def export_sql():
    sql = (DOCS / "phase-5/final-inputs.sql").read_text(encoding="utf-8")
    training, test = (query.strip() for query in sql.split(";") if query.strip())
    return export_queries(training, test, SECTIONS)


def expected_keys():
    expected_training, expected_test = set(), set()
    exclusions = defaultdict(int)
    cutoff = previous_noon(START)
    initial = date(2024, 12, 1)
    audit = DOCS / "phase-4/iso-ne-availability-audit.csv"
    with audit.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            day = date.fromisoformat(row["operating_date"])
            if not initial <= day < END:
                raise ValueError(f"Unexpected operating date in Phase 4 audit: {day}")
            start = datetime.combine(day, time(), NY).astimezone(timezone.utc)
            for offset in range(int(row["expected_hours"])):
                target = start + timedelta(hours=offset)
                if not row["proposed_available_by"] or target in MISSING_FORECAST:
                    if day >= START:
                        reason = row["decision_basis"] if not row["proposed_available_by"] else "missing_forecast"
                        exclusions[reason] += 1
                    continue
                if day >= START:
                    expected_test.add((SPLIT, "ISO-NE", target))
                elif target + timedelta(hours=49) <= cutoff:
                    expected_training.add((SPLIT, "ISO-NE", target))
    if (len(expected_training), len(expected_test), sum(exclusions.values())) != (8675, 8735, 25):
        raise ValueError("Unexpected size of Phase 4 expected key sets")
    return expected_training, expected_test, dict(exclusions)


def require_keys(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label} keys differ from Phase 4 audit: "
                         f"{len(expected - actual)} missing, {len(actual - expected)} unexpected")


def paired_intervals(records, candidate=PRIMARY, without_weather="ridge_no_weather"):
    import numpy as np

    comparisons = (("candidate_vs_official", "official"), ("weather_vs_no_weather", without_weather))
    day_count = (END - START).days
    daily = np.zeros((day_count, len(comparisons) + 1))
    for row in records:
        day_index = (date.fromisoformat(row["operating_date"]) - START).days
        error = abs(row[candidate] - row["actual_mw"])
        for index, (_, baseline) in enumerate(comparisons):
            daily[day_index, index] += error - abs(row[baseline] - row["actual_mw"])
        daily[day_index, -1] += 1
    block_days = BOOTSTRAP["block_days"]
    draws = BOOTSTRAP["draws"]
    rng = np.random.default_rng(BOOTSTRAP["seed"])
    starts = rng.integers(0, day_count - block_days + 1, size=(draws, math.ceil(day_count / block_days)))
    indices = (starts[:, :, None] + np.arange(block_days)).reshape(draws, -1)[:, :day_count]
    sums = daily[indices].sum(axis=1)
    intervals = np.percentile(sums[:, :-1] / sums[:, -1:], [2.5, 97.5], axis=0).T
    totals = daily.sum(axis=0)
    return {
        name: {"delta_mae_mw": float(totals[i] / totals[-1]),
               "ci95_mw": intervals[i].tolist(), "improvement_confirmed": bool(intervals[i, 1] < 0)}
        for i, (name, _) in enumerate(comparisons)
    }


def breakdown(records):
    by_month, by_hour, by_season = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in records:
        month = int(row["operating_date"][5:7])
        by_month[row["operating_date"][:7]].append(row)
        by_hour[row["local_hour"]].append(row)
        by_season[SEASONS[(month % 12) // 3]].append(row)
    return {
        name: {key: {"hours": len(rows), "mae_mw": score(rows)} for key, rows in sorted(groups.items())}
        for name, groups in (("month", by_month), ("local_hour", by_hour), ("season", by_season))
    }


def run(bundle, output):
    digest, hashes, training, test = load_bundle(bundle, SECTIONS)
    training, train_keys = check_rows(training, training=True, folds=FOLDS)
    test, test_keys = check_rows(test, training=False, folds=FOLDS, evaluation_cutoff=FREEZE_TIME)
    expected_training, expected_test, exclusions = expected_keys()
    require_keys(train_keys, expected_training, "Training")
    require_keys(test_keys, expected_test, "Holdout")
    records = forecast_rows(training, test, {name: (alpha,) for name, alpha in ALPHA.items()})
    for row, source in zip(records, test[SPLIT], strict=True):
        for name, alpha in ALPHA.items():
            row[name] = row[name][alpha]
        row["local_hour"] = int(source["local_hour"])
        row["forecast_origin"] = source["forecast_origin"]
        row["official_raw_sha256"] = source["official_raw_sha256"]
        row["gfs_grib_sha256"] = source["gfs_grib_sha256"]
        if not all(math.isfinite(row[name]) for name in MODELS):
            raise ValueError(f"Missing or nonfinite forecast: {row['target_time_utc']}")
    comparisons = paired_intervals(records)
    summary = {
        "selection_commit": SELECTION_COMMIT, "freeze_hashes": hashes,
        "export_sha256": digest, "python": platform.python_version(),
        "packages": {name: version(name) for name in ("scikit-learn", "numpy", "scipy", "tzdata")},
        "alpha": ALPHA, "candidate": PRIMARY, "bootstrap": BOOTSTRAP,
        "training_hours": len(train_keys), "test_hours": len(test_keys),
        "excluded_hours": exclusions, "mae_mw": score(records), "paired_comparisons": comparisons,
        "adopted_model": PRIMARY if comparisons["candidate_vs_official"]["improvement_confirmed"] else "official",
        "signed_error": {
            name: {
                "underprediction_hours": sum(row[name] < row["actual_mw"] for row in records),
                "overprediction_hours": sum(row[name] > row["actual_mw"] for row in records),
                "mean_underprediction_mw": math.fsum(max(row["actual_mw"] - row[name], 0) for row in records)
                / max(1, sum(row[name] < row["actual_mw"] for row in records)),
                "mean_overprediction_mw": math.fsum(max(row[name] - row["actual_mw"], 0) for row in records)
                / max(1, sum(row[name] > row["actual_mw"] for row in records)),
            }
            for name in MODELS
        },
        "breakdown": breakdown(records),
    }
    output.mkdir(parents=True, exist_ok=False)
    with (output / "predictions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "breakdown"}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("prepare-export")
    export.add_argument("sql", type=Path)
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("bundle", type=Path)
    evaluate.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "prepare-export":
        args.sql.write_text(export_sql(), encoding="utf-8", newline="\n")
    else:
        run(args.bundle, args.output)


if __name__ == "__main__":
    main()
