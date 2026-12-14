"""Exercise the forecast and evaluation writers against PostgreSQL with synthetic inputs."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import os
import unittest

import psycopg2

from src import phase6_evaluation as evaluation
from src import phase6_forecast as forecast


class PostgresReplayTests(unittest.TestCase):
    def test_repeat_and_revision_preserve_the_original_forecast(self):
        day = date(2026, 1, 15)
        start = datetime(2026, 1, 15, 5, tzinfo=timezone.utc)
        origin = forecast.previous_noon(day)
        forecast_version = sha256(b"fixture forecast").hexdigest()
        actual_version = sha256(b"fixture actual").hexdigest()
        predictions = []
        actuals = []
        for hour in range(24):
            target = start + timedelta(hours=hour)
            demand = Decimal(1000 + hour)
            predictions.append((target, forecast_version, origin, "published", demand))
            actuals.append((target, actual_version, target + timedelta(hours=49),
                            "assumed_48h", demand - 20, False))

        cutoff = actuals[-1][2]
        revised_at = cutoff + timedelta(hours=1)
        revised_version = sha256(b"fixture corrected actual").hexdigest()
        actuals.append((start, revised_version, revised_at, "synthetic", Decimal(995), True))

        self.assertEqual(os.environ.get("PGDATABASE"), "power_replay_test",
                         "Set PGDATABASE to a disposable power_replay_test database.")
        # Closing without committing rolls back the schema and all fixture rows.
        with closing(psycopg2.connect(connect_timeout=5)) as conn, conn.cursor() as cur:
            cur.execute("select to_regnamespace('phase6')")
            self.assertIsNone(cur.fetchone()[0], "Use an empty test database.")
            cur.execute(forecast.SCHEMA)
            cur.execute(evaluation.SCHEMA)
            first_run = forecast.store(cur, day, predictions)
            run_id = first_run["run_id"]
            self.assertEqual(first_run["inserted_hours"], 24)
            original = evaluation.select_actuals(actuals, cutoff)
            first_score = evaluation.store_evaluation(cur, day, original, cutoff, run_id)
            self.assertEqual(first_score["inserted_hours"], 24)

            repeat = forecast.store(cur, day, predictions)
            self.assertEqual(repeat["run_id"], run_id)
            self.assertEqual(repeat["inserted_hours"], 0)
            repeat_score = evaluation.store_evaluation(cur, day, original, cutoff, run_id)
            self.assertEqual(repeat_score["inserted_hours"], 0)

            revised = evaluation.select_actuals(actuals, revised_at)
            revised_score = evaluation.store_evaluation(cur, day, revised, revised_at, run_id)
            self.assertEqual(revised_score["inserted_hours"], 24)
            cur.execute("""
                select p.prediction_mw, e.actual_mw, e.absolute_error_mw, e.actual_raw_sha256
                from phase6.hourly_prediction p
                join phase6.hourly_evaluation e
                  on e.forecast_run_id = p.run_id and e.target_time_utc = p.target_time_utc
                join phase6.evaluation_run r using (evaluation_id)
                where p.run_id = %s and p.target_time_utc = %s
                order by r.evaluation_cutoff
            """, (run_id, start))
            self.assertEqual(cur.fetchall(), [(1000, 980, 20, actual_version),
                                              (1000, 995, 5, revised_version)])
