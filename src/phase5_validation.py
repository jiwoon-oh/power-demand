"""Export the frozen development sample and compare four forecasting methods."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
import math
from pathlib import Path
import re
from zoneinfo import ZoneInfo


FOLDS = {
    "validation_1": (date(2025, 6, 1), date(2025, 9, 1), 4283, 2208),
    "validation_2": (date(2025, 9, 1), date(2025, 12, 1), 6491, 2124),
}
FEATURES = (
    "official_forecast_mw", "local_hour", "local_iso_weekday", "local_month",
    "boston_temperature_c", "hartford_temperature_c", "burlington_temperature_c",
)
ALPHAS = (0.1, 1, 10, 100)
MODELS = ("official", "hourly_mean", "ridge_no_weather", "ridge_weather")
SECTIONS = ("freeze_metadata", "training", "validation")
HASH_FIELDS = ("audit_sha256", "calendar_sha256", "training_sha256")
DOCS = Path(__file__).resolve().parents[1] / "docs"
NY = ZoneInfo("America/New_York")


def export_sql():
    projections = (DOCS / "phase-5/development-inputs.sql").read_text(encoding="utf-8")
    train, validation = (
        query.strip() for query in projections.split(";") if query.strip()
    )
    return export_queries(train, validation, SECTIONS)


def export_queries(train, evaluation, sections):
    queries = (
        "select " + ", ".join(HASH_FIELDS) + " from phase4_model_input.freeze_metadata",
        train,
        evaluation,
    )
    statements = ["begin isolation level repeatable read read only;", "set local time zone 'UTC';"]
    for section, query in zip(sections, queries):
        statements.extend((f"\\echo PHASE5_{section}", f"copy ({query}\n) to stdout with (format csv, header);"))
    statements.append("commit;")
    return "\n".join(statements) + "\n"


def load_bundle(path, sections=SECTIONS):
    content = path.read_bytes()
    digest = sha256(content).hexdigest()
    checksum = path.with_name(path.name + ".sha256").read_text(encoding="ascii").split()
    if not checksum or checksum[0] != digest:
        raise ValueError("Export checksum does not match")
    markers = "|".join(re.escape(section) for section in sections)
    chunks = re.split(rf"(?m)^PHASE5_({markers})\r?\n", content.decode("utf-8"))
    if chunks[0] or tuple(chunks[1::2]) != sections:
        raise ValueError("Unexpected export sections. Run psql with -q and -X")
    metadata, train, validation = [list(csv.DictReader(StringIO(block))) for block in chunks[2::2]]
    manifest = path.with_name("freeze-metadata.json")
    if not manifest.is_file():
        raise ValueError("Place the verified Phase 4 freeze-metadata.json next to the export")
    expected = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(expected, dict) or set(expected) != set(HASH_FIELDS) or any(
        not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value)
        for value in expected.values()
    ):
        raise ValueError("Invalid Phase 4 freeze metadata")
    if metadata != [expected]:
        raise ValueError("Frozen database hashes do not match the Phase 4 record")
    return digest, expected, train, validation


def check_actual_time(target, available, cutoff):
    if not target + timedelta(hours=49) <= available <= cutoff:
        raise ValueError("Actual availability is outside the allowed window")


def select_alpha(total_errors):
    return min(total_errors, key=lambda alpha: (total_errors[alpha], -alpha))


def previous_noon(day):
    return datetime.combine(day - timedelta(days=1), time(12), NY).astimezone(timezone.utc)


def read_timestamp(row, name):
    value = datetime.fromisoformat(row[name])
    if value.utcoffset() != timedelta(0):
        raise ValueError(f"{name} must use UTC")
    return value


def check_rows(rows, training, folds=FOLDS, evaluation_cutoff=None):
    seen = set()
    grouped = defaultdict(list)
    for row in rows:
        try:
            split = row["split_name"]
            start, end, _, _ = folds[split]
            target = read_timestamp(row, "target_time_utc")
            local = target.astimezone(NY)
            day = date.fromisoformat(row["operating_date"])
            key = (split, row["region"], target)
            if key in seen or row["region"] != "ISO-NE":
                raise ValueError("Duplicate time key or unexpected region")
            if (target.minute or target.second or target.microsecond or local.date() != day
                    or tuple(map(int, (row["local_hour"], row["local_iso_weekday"], row["local_month"])))
                    != (local.hour, local.isoweekday(), local.month)):
                raise ValueError("Calendar fields do not match the hourly UTC key")
            if training and not date(2024, 12, 1) <= day < start:
                raise ValueError("Training date is outside its fold")
            if not training and not start <= day < end:
                raise ValueError("Validation date is outside its fold")
            origin = read_timestamp(row, "forecast_origin")
            if origin != previous_noon(day) or any(
                read_timestamp(row, field) > origin for field in ("official_available_by", "weather_available_by")
            ):
                raise ValueError("Forecast inputs are unavailable at the forecast origin")
            cutoff = previous_noon(start) if training else (
                evaluation_cutoff or previous_noon(date(2025, 12, 1))
            )
            check_actual_time(target, read_timestamp(row, "actual_available_by"), cutoff)
            if not all(re.fullmatch(r"[a-f0-9]{64}", row[field]) for field in
                       ("official_raw_sha256", "gfs_grib_sha256", "actual_raw_sha256")):
                raise ValueError("Invalid source hash")
            if not row["official_availability_basis"] or not row["actual_availability_basis"]:
                raise ValueError("Missing availability evidence type")
            if not all(math.isfinite(float(row[field])) for field in (*FEATURES, "actual_mw")):
                raise ValueError("Nonfinite input or actual")
            if training and (read_timestamp(row, "training_cutoff_utc") != cutoff
                             or Decimal(row["residual_mw"]) != Decimal(row["actual_mw"])
                             - Decimal(row["official_forecast_mw"])):
                raise ValueError("Training cutoff or residual does not match")
        except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid row {row.get('split_name')} {row.get('region')} "
                             f"{row.get('target_time_utc')}: {exc}") from exc
        seen.add(key)
        grouped[split].append(row)
    expected = {split: limits[2 if training else 3] for split, limits in folds.items()}
    if Counter({split: len(records) for split, records in grouped.items()}) != expected:
        raise ValueError(f"Unexpected row counts: expected {expected}")
    return grouped, seen


def forecast_rows(training, evaluation, alpha_grid):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    def matrix(rows):
        return [[float(row[field]) for field in FEATURES] for row in rows]

    def predict(train, test, residuals, weather, alpha):
        numeric = [0, 4, 5, 6] if weather else [0]
        transforms = ColumnTransformer([
            ("numeric", StandardScaler(), numeric),
            ("calendar", OneHotEncoder(categories=[range(24), range(1, 8), range(1, 13)],
                                       sparse_output=False), [1, 2, 3]),
        ])
        pipeline = make_pipeline(transforms, Ridge(alpha=alpha))
        return pipeline.fit(train, residuals).predict(test)

    records = []
    for split, test in evaluation.items():
        train = training[split]
        hourly = defaultdict(list)
        residuals = [float(row["residual_mw"]) for row in train]
        for row, residual in zip(train, residuals):
            hourly[row["local_hour"]].append(residual)
        means = {hour: math.fsum(values) / len(values) for hour, values in hourly.items()}
        official = [float(row["official_forecast_mw"]) for row in test]
        train_matrix, test_matrix = matrix(train), matrix(test)
        candidates = {
            name: {alpha: predict(train_matrix, test_matrix, residuals, weather, alpha) + official
                   for alpha in alpha_grid[name]}
            for name, weather in (("ridge_no_weather", False), ("ridge_weather", True))
        }
        for index, row in enumerate(test):
            records.append({
                "split_name": split, "operating_date": row["operating_date"],
                "region": row["region"], "target_time_utc": row["target_time_utc"],
                "actual_raw_sha256": row["actual_raw_sha256"], "actual_mw": float(row["actual_mw"]),
                "official": official[index], "hourly_mean": official[index] + means[row["local_hour"]],
                **{name: {alpha: float(values[index]) for alpha, values in alphas.items()}
                   for name, alphas in candidates.items()},
            })
    return records


def compare(training, validation):
    ordered_validation = {split: validation[split] for split in FOLDS}
    records = forecast_rows(training, ordered_validation, dict.fromkeys(MODELS[2:], ALPHAS))
    chosen = {}
    for name in MODELS[2:]:
        if not all(math.isfinite(value) for row in records for value in row[name].values()):
            raise ValueError(f"Nonfinite validation predictions from {name}")
        chosen[name] = select_alpha({
            alpha: math.fsum(abs(row[name][alpha] - row["actual_mw"]) for row in records)
            for alpha in ALPHAS
        })
    for row in records:
        for name, alpha in chosen.items():
            row[name] = row[name][alpha]
        if not all(math.isfinite(row[name]) for name in MODELS):
            raise ValueError(f"Nonfinite prediction at {row['target_time_utc']}")
    return records, chosen


def score(records):
    return {name: math.fsum(abs(row[name] - row["actual_mw"]) for row in records) / len(records)
            for name in MODELS}


def run(path, output):
    from importlib.metadata import version
    import platform

    digest, hashes, training, validation = load_bundle(path)
    training, training_keys = check_rows(training, training=True)
    validation, validation_keys = check_rows(validation, training=False)
    if training_keys & validation_keys:
        raise ValueError("The same key appears in training and validation within a fold")
    records, chosen = compare(training, validation)
    scores = score(records)
    summary = {
        "freeze_hashes": hashes, "export_sha256": digest,
        "python": platform.python_version(),
        "packages": {name: version(name) for name in ("scikit-learn", "numpy", "scipy", "tzdata")},
        "training_counts": {split: len(rows) for split, rows in training.items()},
        "validation_counts": {split: len(rows) for split, rows in validation.items()},
        "alpha": chosen, "pooled_mae_mw": scores,
        "validation_candidate": min(MODELS[1:], key=scores.__getitem__),
        "fold_mae_mw": {split: score([row for row in records if row["split_name"] == split]) for split in FOLDS},
    }
    output.mkdir(parents=True, exist_ok=False)
    with (output / "predictions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("prepare-export")
    export.add_argument("sql", type=Path)
    validate = commands.add_parser("validate")
    validate.add_argument("bundle", type=Path)
    validate.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "prepare-export":
        args.sql.write_text(export_sql(), encoding="utf-8", newline="\n")
    else:
        run(args.bundle, args.output)


if __name__ == "__main__":
    main()
