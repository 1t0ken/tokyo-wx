"""Unit tests for tiered Tokyo snowfall detection, consensus, and state transitions."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.detector import classify_snow_level, compute_cross_model_consensus, evaluate_slice
from src.models import GridSlice, ModelSummary, SnowLevel
from src.state import StateStore


class TestSnowDetector(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()
        self.rules = self.cfg["snow_detection"]

    def test_tiered_classification(self) -> None:
        # Warm rain -> NONE
        self.assertEqual(classify_snow_level(3.0, 2.0, 6.0, self.rules), SnowLevel.NONE)
        # Cold but dry -> NONE
        self.assertEqual(classify_snow_level(0.05, -8.0, -3.0, self.rules), SnowLevel.NONE)
        # Marginal sleet / snow watch (precip >= 0.2 and 850T <= -3 or 925T <= 0.5)
        self.assertEqual(classify_snow_level(0.25, -3.2, 1.2, self.rules), SnowLevel.WATCH)
        self.assertEqual(classify_snow_level(0.25, -1.5, 0.3, self.rules), SnowLevel.WATCH)
        # Standard Tokyo snow (precip >= 0.3 and 850T <= -3 and 925T <= 0)
        self.assertEqual(classify_snow_level(0.8, -3.5, -0.5, self.rules), SnowLevel.SNOW)
        # Cold upper-air snow (850T <= -4.5 and 925T <= 0.5)
        self.assertEqual(classify_snow_level(0.6, -5.0, 0.4, self.rules), SnowLevel.SNOW)
        # Heavy snow warning (precip >= 1.5 and 850T <= -6)
        self.assertEqual(classify_snow_level(2.5, -6.5, -1.0, self.rules), SnowLevel.HEAVY_SNOW)
        # Heavy snow via cold 850 + very cold 925
        self.assertEqual(classify_snow_level(1.8, -4.8, -2.0, self.rules), SnowLevel.HEAVY_SNOW)

    def test_mesh_evaluation_and_consensus(self) -> None:
        lats = np.linspace(35.0, 36.5, 16)
        lons = np.linspace(138.5, 140.5, 21)
        precip = np.full((len(lats), len(lons)), 1.0, dtype=np.float32)
        t850 = np.full((len(lats), len(lons)), -4.0, dtype=np.float32)
        t925 = np.full((len(lats), len(lons)), -0.5, dtype=np.float32)
        cycle = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)
        valid = cycle + timedelta(hours=12)

        slc_gfs = GridSlice("gfs", cycle, valid, 12, lats, lons, precip, lats, lons, t850, t925)
        slc_msm = GridSlice("msm", cycle, valid, 12, lats, lons, precip * 2.0, lats, lons, t850 - 2.5, t925 - 1.5)

        ev_gfs = evaluate_slice(slc_gfs, self.cfg)
        ev_msm = evaluate_slice(slc_msm, self.cfg)
        self.assertEqual(ev_gfs.wards_max_level, SnowLevel.SNOW)
        self.assertEqual(ev_msm.wards_max_level, SnowLevel.HEAVY_SNOW)

        summaries = {
            "gfs": ModelSummary("gfs", cycle, cycle, [ev_gfs]),
            "msm": ModelSummary("msm", cycle, cycle, [ev_msm]),
        }
        cons = compute_cross_model_consensus(summaries)
        self.assertEqual(cons["max_consensus_level"], int(SnowLevel.SNOW))
        self.assertEqual(cons["max_any_level"], int(SnowLevel.HEAVY_SNOW))
        self.assertEqual(len(cons["agreed_snow_times"]), 1)

    def test_state_transitions(self) -> None:
        lats = np.linspace(35.0, 36.5, 16)
        lons = np.linspace(138.5, 140.5, 21)
        t0 = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)

        def make_summary(cycle_h: int, p_val: float, t850_val: float, t925_val: float) -> ModelSummary:
            c = t0 + timedelta(hours=cycle_h)
            slc = GridSlice(
                "msm", c, c + timedelta(hours=6), 6,
                lats, lons, np.full((len(lats), len(lons)), p_val, dtype=np.float32),
                lats, lons, np.full((len(lats), len(lons)), t850_val, dtype=np.float32),
                np.full((len(lats), len(lons)), t925_val, dtype=np.float32),
            )
            return ModelSummary("msm", c, c, [evaluate_slice(slc, self.cfg)])

        with tempfile.TemporaryDirectory() as tmpdir:
            store = StateStore(Path(tmpdir) / "state.json")
            # 1. No snow initially
            tr1 = store.record_run(make_summary(0, 0.0, 2.0, 6.0))
            self.assertEqual(tr1["transition"], "UPDATED_NO_SNOW")
            # 2. New watch alert
            tr2 = store.record_run(make_summary(3, 0.3, -3.2, 0.8))
            self.assertEqual(tr2["transition"], "NEW_SNOW_ALERT")
            # 3. Escalated to snow
            tr3 = store.record_run(make_summary(6, 1.0, -4.0, -0.5))
            self.assertEqual(tr3["transition"], "ESCALATED")
            # 4. Cleared
            tr4 = store.record_run(make_summary(9, 0.0, 1.0, 5.0))
            self.assertEqual(tr4["transition"], "CLEARED")

    def test_snow_depth_simulation(self) -> None:
        from src.snow_depth import simulate_snowpack_series

        params = self.cfg["snow_depth_model"]
        # Pure warm rain -> 0 cm
        _, sum_rain = simulate_snowpack_series([(0.0, 2.0, 5.0), (4.0, 1.0, 4.0), (4.0, 1.0, 4.0)], 3.0, params)
        self.assertEqual(sum_rain["peak_depth_cm"], 0.0)
        self.assertEqual(sum_rain["snow_duration_hours"], 0)

        # Snow buildup followed by warm melt -> peak occurs at end of snow, then decreases
        series = [
            (0.0, 0.0, 2.0),     # t=0h (init)
            (2.0, -4.0, -2.0),   # t=3h wet snow
            (3.0, -5.0, -2.8),   # t=6h heavy snow
            (2.0, -5.5, -3.0),   # t=9h snow
            (0.0, 1.0, 2.0),     # t=12h warm melt
        ]
        ests, summary = simulate_snowpack_series(series, 3.0, params)
        self.assertGreater(summary["peak_depth_cm"], 10.0)
        self.assertGreaterEqual(summary["cold_potential_cm"], summary["peak_depth_cm"])
        self.assertEqual(summary["peak_step_index"], 3)
        self.assertEqual(summary["snow_duration_hours"], 9)
        self.assertLess(ests[4].snow_depth_cm, ests[3].snow_depth_cm)


if __name__ == "__main__":
    unittest.main()
