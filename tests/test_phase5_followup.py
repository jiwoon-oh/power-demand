import unittest

from src.phase5_followup import ALL_MODELS, diagnostic_groups, predict


def weather_row(month, hour, temperature, official=100):
    return {
        "local_month": str(month), "local_hour": str(hour), "official_forecast_mw": str(official),
        "boston_temperature_c": str(temperature), "hartford_temperature_c": str(temperature),
        "burlington_temperature_c": str(temperature),
    }


class Phase5FollowupTests(unittest.TestCase):
    def test_boosting_scores_the_same_evaluation_hours_as_the_baselines(self):
        samples = [
            weather_row(7, 12, 20 + i, 100 + i) | {
                "split_name": "sample", "local_iso_weekday": "1", "residual_mw": "2",
                "region": "ISO-NE", "operating_date": "2025-07-07",
                "target_time_utc": f"time-{i}", "actual_raw_sha256": "hash", "actual_mw": str(102 + i),
            }
            for i in range(3)
        ]
        predictions = predict({"sample": samples[:2]}, {"sample": samples[2:]})
        self.assertEqual([row["target_time_utc"] for row in predictions], ["time-2"])
        self.assertTrue(set(ALL_MODELS).issubset(predictions[0]))
        self.assertEqual(predictions[0]["boost_weather"], 104)
        self.assertEqual(predictions[0]["boost_no_weather"], 104)

    def test_weather_and_high_load_groups_fit_thresholds_on_training_features(self):
        training = [
            weather_row(7, 12, 20, 90), weather_row(7, 18, 30, 110),
            weather_row(7, 19, 100, 100), weather_row(1, 4, -10), weather_row(1, 17, 0),
        ]
        evaluation = [
            weather_row(7, 12, 29, 109), weather_row(7, 18, 90), weather_row(7, 19, 90),
            weather_row(1, 4, -9), weather_row(1, 17, -7),
        ]
        thresholds, groups = diagnostic_groups(training, evaluation)
        self.assertAlmostEqual(thresholds["hot_summer_afternoon"], 28)
        self.assertAlmostEqual(thresholds["cold_winter"], -8)
        self.assertAlmostEqual(thresholds["high_load_summer"], 108)
        self.assertEqual(groups["hot_summer_afternoon"], [0, 1])
        self.assertEqual(groups["cold_winter"], [3])
        self.assertEqual(groups["high_load_summer"], [0])
