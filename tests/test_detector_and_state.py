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

    def test_blended_7day_weighting_and_variable_dt(self) -> None:
        from src.blender import build_blended_forecast
        from src.models import MeshStepEvaluation

        cycle = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)

        def make_eval(lead_h: int, p: float, t8: float, t9: float) -> MeshStepEvaluation:
            return MeshStepEvaluation(
                valid_utc=cycle + timedelta(hours=lead_h),
                lead_hours=lead_h,
                tokyo_precip_mmh=p,
                tokyo_t850_c=t8,
                tokyo_t925_c=t9,
                tokyo_level=SnowLevel.NONE,
                wards_max_precip_mmh=p,
                wards_min_t850_c=t8,
                wards_min_t925_c=t9,
                wards_max_level=SnowLevel.NONE,
                wards_snow_grid_ratio=0.0,
                all_tokyo_max_precip_mmh=p,
                all_tokyo_min_t850_c=t8,
                all_tokyo_min_t925_c=t9,
                all_tokyo_max_level=SnowLevel.NONE,
                all_tokyo_snow_grid_ratio=0.0,
            )

        # MSM covers 0..48h (3-hourly): snow peak at +24h..+30h
        msm_steps = []
        for h in range(0, 49, 3):
            if 24 <= h <= 30:
                msm_steps.append(make_eval(h, 2.0, -5.0, -3.0))
            else:
                msm_steps.append(make_eval(h, 0.0, 0.0, 2.0))

        # GFS covers 0..48h (3-hourly) + 54..168h (6-hourly): weaker at +24..+30h, second snow event at +120..+126h
        gfs_steps = []
        for h in list(range(0, 49, 3)) + list(range(54, 169, 6)):
            if 24 <= h <= 30:
                gfs_steps.append(make_eval(h, 1.0, -4.0, -2.0))
            elif 120 <= h <= 126:
                gfs_steps.append(make_eval(h, 2.5, -6.0, -3.5))
            else:
                gfs_steps.append(make_eval(h, 0.0, 1.0, 3.0))

        summaries = {
            "msm": ModelSummary("msm", cycle, cycle, msm_steps),
            "gfs": ModelSummary("gfs", cycle, cycle, gfs_steps),
        }
        blended = build_blended_forecast(summaries, self.cfg)
        self.assertIsNotNone(blended)
        assert blended is not None

        self.assertEqual(blended["cutoff_hours"], 48)
        self.assertEqual(blended["horizon_hours"], 168)
        self.assertEqual(len(blended["steps"]), 37)  # 17 (0..48h @3h) + 20 (54..168h @6h)

        # Check exact 70/30 weighting at +24h
        step_24 = next(s for s in blended["steps"] if s["lead_hours"] == 24)
        self.assertTrue(step_24["is_within_48h"])
        self.assertEqual(step_24["w_msm"], 0.7)
        self.assertEqual(step_24["w_gfs"], 0.3)
        self.assertAlmostEqual(step_24["tokyo_point"]["precip_mmh"], 0.7 * 2.0 + 0.3 * 1.0, places=2)
        self.assertAlmostEqual(step_24["tokyo_point"]["t850_c"], 0.7 * (-5.0) + 0.3 * (-4.0), places=2)
        self.assertAlmostEqual(step_24["tokyo_point"]["t925_c"], 0.7 * (-3.0) + 0.3 * (-2.0), places=2)

        # Check exact 100% GFS & 6h dt at +120h
        step_120 = next(s for s in blended["steps"] if s["lead_hours"] == 120)
        self.assertFalse(step_120["is_within_48h"])
        self.assertEqual(step_120["w_msm"], 0.0)
        self.assertEqual(step_120["w_gfs"], 1.0)
        self.assertEqual(step_120["dt_hours"], 6.0)
        self.assertAlmostEqual(step_120["tokyo_point"]["precip_mmh"], 2.5, places=2)
        self.assertGreater(step_120["tokyo_point"]["new_snow_cm"], 10.0)

        # Both 48h and after-48h windows detect snow accurately
        self.assertGreater(blended["summary"]["within_48h"]["tokyo_point"]["peak_depth_cm"], 5.0)
        self.assertTrue(blended["summary"]["after_48h"]["tokyo_point"]["has_new_snow"])
        self.assertGreater(
            blended["summary"]["week_168h"]["tokyo_point"]["peak_depth_cm"],
            blended["summary"]["within_48h"]["tokyo_point"]["peak_depth_cm"],
        )

    def test_hourly_48h_phases_and_gfs_weekly_forecast(self) -> None:
        from src.blender import build_gfs_weekly_forecast, build_hourly_48h_series
        from src.models import MeshStepEvaluation
        from src.snow_depth import apply_snow_depth_estimates

        cycle = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)

        def make_eval(lead_h: int, p: float, t8: float, t9: float, t2m: float, tcdc: float) -> MeshStepEvaluation:
            return MeshStepEvaluation(
                valid_utc=cycle + timedelta(hours=lead_h),
                lead_hours=lead_h,
                tokyo_precip_mmh=p,
                tokyo_t850_c=t8,
                tokyo_t925_c=t9,
                tokyo_level=SnowLevel.NONE,
                wards_max_precip_mmh=p,
                wards_min_t850_c=t8,
                wards_min_t925_c=t9,
                wards_max_level=SnowLevel.NONE,
                wards_snow_grid_ratio=0.0,
                all_tokyo_max_precip_mmh=p,
                all_tokyo_min_t850_c=t8,
                all_tokyo_min_t925_c=t9,
                all_tokyo_max_level=SnowLevel.NONE,
                all_tokyo_snow_grid_ratio=0.0,
                tokyo_rh925_pct=90.0,
                tokyo_u10_ms=0.0,
                tokyo_v10_ms=-2.5,
                tokyo_t2m_c=t2m,
                tokyo_tmax_c=t2m + 2.0,
                tokyo_tmin_c=t2m - 2.0,
                tokyo_tcdc_pct=tcdc,
            )

        # Build 48h MSM with rain (h=3), sleet (h=12), snow (h=24..30)
        msm_steps = []
        msm_hourly = {}
        for h in range(0, 49, 3):
            if h == 3:
                msm_steps.append(make_eval(h, 2.0, 2.0, 4.0, 9.0, 95.0))
            elif h == 12:
                msm_steps.append(make_eval(h, 2.0, -2.5, -1.8, 2.0, 95.0))
            elif 24 <= h <= 30:
                msm_steps.append(make_eval(h, 2.5, -5.5, -3.5, 0.5, 100.0))
            else:
                msm_steps.append(make_eval(h, 0.0, 0.0, 2.0, 7.0, 20.0))
        for h in range(1, 49):
            vt_iso = (cycle + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%MZ")
            if h == 3:
                msm_hourly[vt_iso] = 2.0
            elif h == 12:
                msm_hourly[vt_iso] = 2.0
            elif 24 <= h <= 30:
                msm_hourly[vt_iso] = 2.5
            else:
                msm_hourly[vt_iso] = 0.0

        # GFS 0..168h
        gfs_steps = []
        for h in list(range(0, 49, 3)) + list(range(54, 169, 6)):
            if h == 12:
                gfs_steps.append(make_eval(h, 2.0, -3.5, -1.8, 2.0, 95.0))
            elif 24 <= h <= 30:
                gfs_steps.append(make_eval(h, 2.0, -5.0, -3.0, 1.0, 95.0))
            elif 96 <= h <= 102:
                gfs_steps.append(make_eval(h, 1.5, 3.0, 6.0, 11.0, 90.0))
            else:
                gfs_steps.append(make_eval(h, 0.0, 1.0, 4.0, 8.0, 15.0))
        apply_snow_depth_estimates(gfs_steps, self.cfg)

        summaries = {
            "msm": ModelSummary("msm", cycle, cycle, msm_steps, tokyo_hourly_precip=msm_hourly),
            "gfs": ModelSummary("gfs", cycle, cycle, gfs_steps),
        }

        hourly = build_hourly_48h_series(summaries, self.cfg)
        self.assertIsNotNone(hourly)
        assert hourly is not None
        self.assertEqual(len(hourly["hours"]), 48)
        self.assertTrue(hourly["show_snow_card"])
        phases = {h["lead_hour"]: h["phase"] for h in hourly["hours"]}
        self.assertEqual(phases[3], "rain")
        self.assertEqual(phases[12], "sleet")
        self.assertEqual(phases[27], "snow")
        self.assertGreater(hourly["peak_depth_cm"], 5.0)

        weekly = build_gfs_weekly_forecast(summaries["gfs"], self.cfg)
        self.assertEqual(len(weekly), 7)
        snow_days = [d for d in weekly if d["weather_code"] == "snow"]
        rain_days = [d for d in weekly if d["weather_code"] == "rain"]
        sunny_days = [d for d in weekly if d["weather_code"] == "sunny"]
        self.assertGreaterEqual(len(snow_days), 1)
        self.assertGreaterEqual(len(rain_days), 1)
        self.assertGreaterEqual(len(sunny_days), 1)
        for d in weekly:
            self.assertIsNotNone(d["tmax_c"])
            self.assertIsNotNone(d["tmin_c"])

    def test_tw925_wet_bulb_and_tokyo_wind_direction(self) -> None:
        from src.snow_depth import estimate_step_snowfall, tokyo_wind_adjustment_c, wet_bulb_c

        params = self.cfg["snow_depth_model"]

        # 1. Saturated 925hPa -> Tw925 == T925; dry 925hPa -> Tw925 noticeably colder
        self.assertAlmostEqual(wet_bulb_c(-1.5, 100.0), -1.5, places=1)
        tw_dry = wet_bulb_c(-1.5, 65.0)
        self.assertLess(tw_dry, -3.0)

        # Dry 925hPa increases snow fraction vs saturated 925hPa at same dry T925
        _, f_sat, _, ns_sat, _, _ = estimate_step_snowfall(2.0, -3.5, -1.5, 1.0, params, rh925_pct=100.0)
        _, f_dry, _, ns_dry, _, _ = estimate_step_snowfall(2.0, -3.5, -1.5, 1.0, params, rh925_pct=65.0)
        self.assertGreater(f_dry, f_sat)
        self.assertGreater(ns_dry, ns_sat)

        # 2. Tokyo wind direction: SE bay wind warms (+°C), NNW cold-air damming cools (-°C)
        adj_se = tokyo_wind_adjustment_c(-4.0, 3.0, params)   # SE wind (toward NW)
        adj_nnw = tokyo_wind_adjustment_c(2.0, -5.0, params)  # NNW wind (toward SSE)
        adj_ne = tokyo_wind_adjustment_c(-3.0, -3.0, params)  # NE wind (near neutral)
        self.assertGreater(adj_se, 0.5)
        self.assertLess(adj_nnw, -0.4)
        self.assertLess(abs(adj_ne), 0.2)

        # Same upper air + precip: NNW wind produces more snow than SE bay wind
        _, _, _, ns_se, _, _ = estimate_step_snowfall(2.0, -3.5, -1.8, 1.0, params, rh925_pct=95.0, u10_ms=-4.0, v10_ms=3.0)
        _, _, _, ns_nnw, _, _ = estimate_step_snowfall(2.0, -3.5, -1.8, 1.0, params, rh925_pct=95.0, u10_ms=2.0, v10_ms=-5.0)
        self.assertGreater(ns_nnw, ns_se)

    def test_locations_forecasts_tokyo_vs_totsuka_hill(self) -> None:
        from src.blender import build_locations_forecasts
        from src.models import MeshStepEvaluation

        cycle = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)
        pts_rows = []
        for h in range(0, 49, 3):
            vt_iso = (cycle + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%MZ")
            p = 2.0 if 18 <= h <= 30 else 0.0
            t8 = -3.8 if 18 <= h <= 30 else 0.0
            t9 = -1.7 if 18 <= h <= 30 else 2.0
            pts_rows.append({
                "valid_utc": vt_iso,
                "lead_hours": h,
                "precip_mmh": p,
                "t850_c": t8,
                "t925_c": t9,
                "rh925_pct": 95.0,
                "u10_ms": -0.5,
                "v10_ms": -2.5,
                "t2m_c": 3.0,
                "tmax_c": 5.0,
                "tmin_c": 1.0,
                "tcdc_pct": 90.0,
            })

        dummy_eval = MeshStepEvaluation(
            valid_utc=cycle, lead_hours=0, tokyo_precip_mmh=0.0, tokyo_t850_c=0.0, tokyo_t925_c=2.0,
            tokyo_level=SnowLevel.NONE, wards_max_precip_mmh=0.0, wards_min_t850_c=0.0, wards_min_t925_c=2.0,
            wards_max_level=SnowLevel.NONE, wards_snow_grid_ratio=0.0, all_tokyo_max_precip_mmh=0.0,
            all_tokyo_min_t850_c=0.0, all_tokyo_min_t925_c=2.0, all_tokyo_max_level=SnowLevel.NONE,
            all_tokyo_snow_grid_ratio=0.0,
        )
        point_steps = {"tokyo": pts_rows, "totsuka_hodogaya": pts_rows}
        summaries = {
            "msm": ModelSummary("msm", cycle, cycle, [dummy_eval], point_steps=point_steps),
            "gfs": ModelSummary("gfs", cycle, cycle, [dummy_eval], point_steps=point_steps),
        }

        cfg = dict(self.cfg)
        cfg["watch_points"] = {
            **(self.cfg.get("watch_points") or {}),
            "totsuka_hodogaya": {
                "label": "戸塚・保土ケ谷(70m)", "lat": 35.435, "lon": 139.565,
                "lapse_c": 2.70, "wind_scale": 0.5,
            },
        }
        locs = build_locations_forecasts(summaries, cfg)
        self.assertIn("tokyo", locs)
        self.assertIn("totsuka_hodogaya", locs)
        tok_peak = locs["tokyo"]["hourly_48h"]["peak_depth_cm"]
        tot_peak = locs["totsuka_hodogaya"]["hourly_48h"]["peak_depth_cm"]
        self.assertGreater(tot_peak, tok_peak)


if __name__ == "__main__":
    unittest.main()
