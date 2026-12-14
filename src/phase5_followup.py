"""Explore nonlinear residual correction on the existing Phase 5 samples."""

import argparse
from collections import defaultdict
import csv
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from src import phase5_final as final
from src.phase5_validation import FEATURES, MODELS, check_rows, forecast_rows, load_bundle


BOOST_MODELS = ("boost_no_weather", "boost_weather")
ALL_MODELS = MODELS + BOOST_MODELS
BOOST_PARAMS = {
    "loss": "squared_error",
    "max_depth": 2,
    "min_samples_leaf": 96,
    "max_iter": 80,
    "learning_rate": 0.05,
    "l2_regularization": 10,
    "random_state": 20261208,
    "early_stopping": False,
}


def season_of(row):
    return final.SEASONS[(int(row["local_month"]) % 12) // 3]


def mean_temperature(row):
    temperatures = FEATURES[4:]
    return math.fsum(float(row[field]) for field in temperatures) / len(temperatures)


def diagnostic_groups(training, evaluation):
    def is_summer_afternoon(row):
        return season_of(row) == "summer" and 12 <= int(row["local_hour"]) <= 18

    conditions = {
        "hot_summer_afternoon": (is_summer_afternoon, mean_temperature, 0.80),
        "cold_winter": (lambda row: season_of(row) == "winter", mean_temperature, 0.20),
    }
    for season in final.SEASONS:
        conditions[f"high_load_{season}"] = (
            lambda row, season=season: season_of(row) == season,
            lambda row: float(row["official_forecast_mw"]),
            0.90,
        )

    thresholds, groups = {}, {}
    for name, (eligible, value, quantile) in conditions.items():
        sample = [value(row) for row in training if eligible(row)]
        if not sample:
            continue
        threshold = thresholds[name] = float(np.quantile(sample, quantile))
        groups[name] = [
            index for index, row in enumerate(evaluation)
            if eligible(row) and (value(row) >= threshold if quantile > 0.5 else value(row) <= threshold)
        ]
    return thresholds, groups


def predict(training, evaluation):
    records = forecast_rows(training, evaluation, {name: (alpha,) for name, alpha in final.ALPHA.items()})
    by_split = defaultdict(list)
    for row in records:
        for name, alpha in final.ALPHA.items():
            row[name] = row[name][alpha]
        by_split[row["split_name"]].append(row)

    for split, rows in evaluation.items():
        train = training[split]
        residuals = [float(row["residual_mw"]) for row in train]
        for name, fields in zip(BOOST_MODELS, (FEATURES[:4], FEATURES), strict=True):
            model = HistGradientBoostingRegressor(categorical_features=[1, 2, 3], **BOOST_PARAMS)
            train_matrix = np.asarray([[float(row[field]) for field in fields] for row in train])
            eval_matrix = np.asarray([[float(row[field]) for field in fields] for row in rows])
            correction = model.fit(train_matrix, residuals).predict(eval_matrix)
            for row, delta in zip(by_split[split], correction, strict=True):
                row[name] = row["official"] + float(delta)
    if any(not math.isfinite(row[name]) for row in records for name in ALL_MODELS):
        raise ValueError("Model predictions must cover every evaluation hour")
    return records


def metrics(records):
    if not records:
        return {"hours": 0, "days": 0}
    residuals = [row["actual_mw"] - row["official"] for row in records]
    return {
        "hours": len(records),
        "days": len({row["operating_date"] for row in records}),
        "official_mean_residual_mw": math.fsum(residuals) / len(records),
        "official_underprediction_hours": sum(value > 0 for value in residuals),
        "official_abs_error_p90_mw": float(np.quantile(np.abs(residuals), 0.90)),
        "mae_mw": {
            name: math.fsum(abs(row[name] - row["actual_mw"]) for row in records) / len(records)
            for name in ALL_MODELS
        },
    }


def run(development_bundle, final_bundle, output):
    _, _, dev_train, dev_eval = load_bundle(development_bundle)
    dev_train, dev_train_keys = check_rows(dev_train, training=True)
    dev_eval, dev_eval_keys = check_rows(dev_eval, training=False)
    _, _, train, evaluation = load_bundle(final_bundle, final.SECTIONS)
    train, train_keys = check_rows(train, training=True, folds=final.FOLDS)
    evaluation, eval_keys = check_rows(
        evaluation, training=False, folds=final.FOLDS, evaluation_cutoff=final.FREEZE_TIME
    )
    expected_train, expected_eval, exclusions = final.expected_keys()
    final.require_keys(train_keys, expected_train, "Training")
    final.require_keys(eval_keys, expected_eval, "Last-year evaluation")
    if dev_train_keys & dev_eval_keys:
        raise ValueError("Development training and evaluation share a time key in the same fold")

    dev_records = predict(dev_train, dev_eval)
    records = predict(train, evaluation)
    features = evaluation[final.SPLIT]
    thresholds, groups = diagnostic_groups(train[final.SPLIT], features)
    for prediction, row in zip(records, features, strict=True):
        if prediction["target_time_utc"] != row["target_time_utc"]:
            raise ValueError("Prediction and diagnostic time keys are out of order")
        prediction["local_hour"] = int(row["local_hour"])
        prediction["season"] = season_of(row)

    intervals = final.paired_intervals(records, candidate="boost_weather", without_weather="boost_no_weather")
    for result in intervals.values():
        del result["improvement_confirmed"]
    summary = {
        "evaluation_status": "exploratory",
        "python": platform.python_version(),
        "scikit_learn": version("scikit-learn"),
        "boost_params": BOOST_PARAMS,
        "ridge_alpha": final.ALPHA,
        "training_counts": {split: len(rows) for split, rows in (dev_train | train).items()},
        "development": metrics(dev_records),
        "development_folds": {
            split: metrics([row for row in dev_records if row["split_name"] == split]) for split in dev_eval
        },
        "last_year": metrics(records),
        "last_year_excluded_hours": exclusions,
        "last_year_exploratory_intervals": intervals,
        "bootstrap": final.BOOTSTRAP,
        "last_year_seasons": {
            season: metrics([row for row in records if row["season"] == season]) for season in final.SEASONS
        },
        "diagnostic_thresholds": thresholds,
        "last_year_diagnostics": {
            name: metrics([records[index] for index in indices]) for name, indices in groups.items()
        },
    }
    output.mkdir(parents=True, exist_ok=False)
    for name, scored_rows in (("development-predictions", dev_records), ("last-year-predictions", records)):
        with (output / f"{name}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(scored_rows[0]))
            writer.writeheader()
            writer.writerows(scored_rows)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("development_bundle", type=Path)
    parser.add_argument("final_bundle", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.development_bundle, args.final_bundle, args.output)


if __name__ == "__main__":
    main()
