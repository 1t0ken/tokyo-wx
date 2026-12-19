"""Physical snow depth estimator using 925hPa wet-bulb (Tw925), 850T stability, and 10m wind direction (no T2m)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from .models import MeshStepEvaluation


@dataclass
class SnowStepEstimate:
    """Per-step snow accumulation and snowpack depth estimate."""
    t_sfc_proxy_c: float      # Virtual surface wet-bulb proxy derived from Tw925/850T + precip + wind
    snow_fraction: float      # 0.0 (rain) .. 1.0 (snow)
    slr_cm_per_mm: float      # Snow-to-Liquid Ratio (cm/mm)
    new_snow_cm: float        # New snowfall over this step (cm)
    snow_depth_cm: float      # Running settled/melted snow depth on ground (cm)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def wet_bulb_c(temp_c: float, rh_pct: float | None) -> float:
    """
    Compute wet-bulb temperature (°C) using Stull (2011) formula.
    Captures evaporative cooling when 925 hPa air is unsaturated; falls back to temp_c if rh_pct is None.
    """
    t = float(temp_c)
    if rh_pct is None or math.isnan(float(rh_pct)):
        return t
    rh = _clamp(float(rh_pct), 5.0, 100.0)

    def _stull(tc: float, r: float) -> float:
        return (
            tc * math.atan(0.151977 * math.sqrt(r + 8.313659))
            + math.atan(tc + r)
            - math.atan(r - 1.676331)
            + 0.00391838 * (r ** 1.5) * math.atan(0.023101 * r)
            - 4.686035
        )

    depression = max(0.0, _stull(t, 100.0) - _stull(t, rh))
    return t - depression


def tokyo_wind_adjustment_c(
    u10_ms: float | None,
    v10_ms: float | None,
    params: dict[str, Any],
) -> float:
    """
    Compute Tokyo surface proxy adjustment (°C) from 10m wind direction (GRIB2 U/V in m/s):
      - E/SE onshore flow from Tokyo Bay (u10 < 0, v10 > 0) advects marine warmth -> positive (+°C, rain-ward)
      - N/NNW drainage flow from inland Kanto (v10 < 0, u10 >= 0) maintains cold-air damming -> negative (-°C, snow-ward)
      - NE wind (u10 < 0, v10 < 0) is roughly neutral.
    """
    if u10_ms is None or v10_ms is None:
        return 0.0
    u = float(u10_ms)
    v = float(v10_ms)
    if math.isnan(u) or math.isnan(v):
        return 0.0

    # Projection onto Tokyo Bay warm-inflow axis (from ESE/SE, blowing toward WNW/NW: (-0.65, +0.76))
    bay_index = -0.65 * u + 0.76 * v

    warm_slope = float(params.get("wind_warm_slope_c_per_ms", 0.18))
    warm_max = float(params.get("wind_warm_max_c", 0.90))
    cold_slope = float(params.get("wind_cold_slope_c_per_ms", 0.12))
    cold_max = float(params.get("wind_cold_max_c", 0.60))

    if bay_index >= 0.0:
        return min(warm_max, bay_index * warm_slope)
    return max(-cold_max, bay_index * cold_slope)


def estimate_step_snowfall(
    precip_mmh: float,
    t850_c: float,
    t925_c: float,
    dt_hours: float,
    params: dict[str, Any],
    lapse_c: float | None = None,
    rh925_pct: float | None = None,
    u10_ms: float | None = None,
    v10_ms: float | None = None,
) -> tuple[float, float, float, float, float, float]:
    """
    Compute (t_sfc_proxy, snow_fraction, slr_cm_per_mm, new_snow_cm, melt_cm, compact_frac)
    purely from upper-air 925hPa wet-bulb (Tw925), 850T stability, precipitation drag,
    and Tokyo 10m wind direction (avoiding noisy NWP surface T2m).
    """
    base_lapse = float(lapse_c if lapse_c is not None else params.get("flatland_lapse_c", 3.15))
    ref_diff = float(params.get("ref_850_925_diff_c", -2.5))
    upper_w = float(params.get("upper_stability_weight", 0.25))
    drag_start = float(params.get("drag_start_mmh", 0.4))
    drag_slope = float(params.get("drag_slope_c_per_mmh", 0.32))
    drag_max = float(params.get("drag_max_c", 1.0))

    rain_t = float(params.get("rain_t_sfc_c", 2.2))
    pure_snow_t = float(params.get("pure_snow_t_sfc_c", 0.0))

    slr_base = float(params.get("slr_base_cm_per_mm", 0.92))
    slr_slope = float(params.get("slr_slope_per_c", 0.16))
    slr_min = float(params.get("slr_min", 0.45))
    slr_max = float(params.get("slr_max", 1.45))

    wet_compact = float(params.get("wet_compaction_per_3h", 0.08))
    dry_compact = float(params.get("dry_compaction_per_3h", 0.04))

    melt_th = float(params.get("melt_t_sfc_threshold_c", 1.5))
    melt_rate = float(params.get("melt_cm_per_h_per_c", 0.35))
    rain_melt_cut = float(params.get("rain_melt_f_snow_cutoff", 0.40))
    rain_melt_coef = float(params.get("rain_melt_cm_per_mm", 0.25))
    g_heat_th = float(params.get("ground_heat_t_sfc_c", 0.5))
    g_heat_rate = float(params.get("ground_heat_melt_cm_per_h", 0.06))

    p = max(0.0, float(precip_mmh))
    # 925 hPa wet-bulb temperature (incorporates evaporative cooling when 925 hPa is unsaturated)
    tw925 = wet_bulb_c(t925_c, rh925_pct)
    # Precipitation cooling / cold-air drag from 925 hPa toward the surface
    drag = _clamp(drag_slope * max(0.0, p - drag_start), 0.0, drag_max)
    # Stability adjustment from 850T - 925T layer
    upper_adj = upper_w * (float(t850_c) - (float(t925_c) + ref_diff))
    # Tokyo Bay onshore warm inflow (E/SE) vs inland cold-air damming (N/NW)
    wind_adj = tokyo_wind_adjustment_c(u10_ms, v10_ms, params)

    t_sfc = (tw925 + base_lapse) + upper_adj - drag + wind_adj

    # Partition precipitation into snow vs rain
    if t_sfc >= rain_t:
        f_snow = 0.0
    elif t_sfc <= pure_snow_t:
        f_snow = 1.0
    else:
        f_snow = (rain_t - t_sfc) / max(0.1, rain_t - pure_snow_t)

    slr = _clamp(slr_base - slr_slope * t_sfc, slr_min, slr_max)
    step_precip_mm = p * dt_hours
    new_snow_cm = step_precip_mm * f_snow * slr if (dt_hours > 0 and p >= 0.05) else 0.0

    compact_3h = wet_compact if t_sfc > 0.0 else dry_compact

    if dt_hours > 0:
        warm_melt_cm = max(0.0, t_sfc - melt_th) * melt_rate * dt_hours
        rain_melt_cm = (step_precip_mm * (1.0 - f_snow) * rain_melt_coef) if f_snow < rain_melt_cut else 0.0
        # Scale ground-heat snow-rate threshold consistently with step dt_hours
        g_heat_snow_cut = 1.0 * (dt_hours / 3.0)
        ground_melt_cm = (g_heat_rate * dt_hours) if (t_sfc > g_heat_th and new_snow_cm < g_heat_snow_cut) else 0.0
        total_melt_cm = warm_melt_cm + rain_melt_cm + ground_melt_cm
    else:
        total_melt_cm = 0.0

    return t_sfc, f_snow, slr, new_snow_cm, total_melt_cm, compact_3h


def simulate_snowpack_series(
    series: Sequence[tuple[Any, ...]],
    dt_hours: float | list[float],
    params: dict[str, Any],
    lapse_c: float | None = None,
) -> tuple[list[SnowStepEstimate], dict[str, Any]]:
    """
    Simulate snowpack depth trajectory for a list of:
      (precip_mmh, t850_c, t925_c)  OR  (precip_mmh, t850_c, t925_c, rh925_pct, u10_ms, v10_ms).
    Accepts either fixed dt_hours or per-step dt_hours list (supporting 1h, 3h, and 6h steps).
    Also computes physical cold-bias upper potential (lapse_c + cold_shift_c).
    """
    base_lapse = float(lapse_c if lapse_c is not None else params.get("flatland_lapse_c", 3.15))
    cold_shift = float(params.get("cold_shift_c", -1.0))

    def _step_dt(idx: int) -> float:
        if isinstance(dt_hours, list):
            return float(dt_hours[idx]) if idx < len(dt_hours) else 3.0
        return 0.0 if idx == 0 else float(dt_hours)

    def _run(run_lapse: float) -> tuple[list[SnowStepEstimate], float, int, float, float]:
        depth = 0.0
        cum_snow = 0.0
        snow_hours = 0.0
        peak_depth = 0.0
        peak_idx = -1
        estimates: list[SnowStepEstimate] = []

        for idx, item in enumerate(series):
            p, t8, t9 = item[0], item[1], item[2]
            rh9 = item[3] if len(item) > 3 else None
            u10 = item[4] if len(item) > 4 else None
            v10 = item[5] if len(item) > 5 else None

            step_dt = _step_dt(idx)
            t_sfc, f_snow, slr, new_snow, melt_cm, compact_3h = estimate_step_snowfall(
                p, t8, t9, step_dt, params,
                lapse_c=run_lapse,
                rh925_pct=rh9,
                u10_ms=u10,
                v10_ms=v10,
            )
            if step_dt > 0:
                compact_factor = max(0.0, (1.0 - compact_3h) ** (step_dt / 3.0))
                depth = max(0.0, depth * compact_factor - melt_cm + new_snow)
                cum_snow += new_snow
                if new_snow >= 0.3 * (step_dt / 3.0):
                    snow_hours += step_dt

            if depth > peak_depth:
                peak_depth = depth
                peak_idx = idx

            estimates.append(
                SnowStepEstimate(
                    t_sfc_proxy_c=round(t_sfc, 2),
                    snow_fraction=round(f_snow, 2),
                    slr_cm_per_mm=round(slr, 2),
                    new_snow_cm=round(new_snow, 2),
                    snow_depth_cm=round(depth, 1),
                )
            )
        return estimates, peak_depth, peak_idx, cum_snow, snow_hours

    estimates, peak_depth, peak_idx, cum_snow, snow_hours = _run(base_lapse)
    _, cold_peak_depth, _, _, _ = _run(base_lapse + cold_shift)

    summary = {
        "peak_depth_cm": round(peak_depth, 1),
        "cold_potential_cm": round(cold_peak_depth, 1),
        "peak_range_low_cm": round(peak_depth * 0.70, 1),
        "peak_range_high_cm": round(max(peak_depth * 1.30, cold_peak_depth), 1),
        "peak_step_index": peak_idx if peak_depth > 0.05 else -1,
        "cumulative_snowfall_cm": round(cum_snow, 1),
        "snow_duration_hours": int(round(snow_hours)),
    }
    return estimates, summary


def apply_snow_depth_estimates(
    steps: list[MeshStepEvaluation],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    Compute snowpack trajectories for Tokyo point (flatland + Tw925 + wind),
    23-wards mesh (flatland), and All-Tokyo mesh (with Tama elevation lapse adjustment).
    """
    params = cfg.get("snow_depth_model", {})
    flat_lapse = float(params.get("flatland_lapse_c", 3.15))
    tama_lapse = float(params.get("tama_lapse_c", 2.35))

    dt_list: list[float] = []
    for idx, s in enumerate(steps):
        if idx == 0:
            dt_list.append(0.0)
        else:
            dt_h = max(0.0, (s.valid_utc - steps[idx - 1].valid_utc).total_seconds() / 3600.0)
            dt_list.append(dt_h)

    pt_series = [
        (s.tokyo_precip_mmh, s.tokyo_t850_c, s.tokyo_t925_c, s.tokyo_rh925_pct, s.tokyo_u10_ms, s.tokyo_v10_ms)
        for s in steps
    ]
    w_series = [
        (s.wards_max_precip_mmh, s.wards_min_t850_c, s.wards_min_t925_c, s.tokyo_rh925_pct, s.tokyo_u10_ms, s.tokyo_v10_ms)
        for s in steps
    ]
    a_series = [
        (s.all_tokyo_max_precip_mmh, s.all_tokyo_min_t850_c, s.all_tokyo_min_t925_c, s.tokyo_rh925_pct, None, None)
        for s in steps
    ]

    pt_est, pt_sum = simulate_snowpack_series(pt_series, dt_list, params, lapse_c=flat_lapse)
    w_est, w_sum = simulate_snowpack_series(w_series, dt_list, params, lapse_c=flat_lapse)
    a_est, a_sum = simulate_snowpack_series(a_series, dt_list, params, lapse_c=tama_lapse)

    for idx, step in enumerate(steps):
        step.tokyo_snow_fraction = pt_est[idx].snow_fraction
        step.tokyo_new_snow_cm = pt_est[idx].new_snow_cm
        step.tokyo_snow_depth_cm = pt_est[idx].snow_depth_cm
        step.wards_new_snow_cm = w_est[idx].new_snow_cm
        step.wards_snow_depth_cm = w_est[idx].snow_depth_cm
        step.all_tokyo_snow_depth_cm = a_est[idx].snow_depth_cm

    def _enrich(summary_dict: dict[str, Any]) -> dict[str, Any]:
        p_idx = summary_dict["peak_step_index"]
        if 0 <= p_idx < len(steps):
            summary_dict["peak_valid_utc"] = steps[p_idx].valid_utc.strftime("%Y-%m-%dT%H:%MZ")
            summary_dict["peak_lead_hours"] = steps[p_idx].lead_hours
        else:
            summary_dict["peak_valid_utc"] = None
            summary_dict["peak_lead_hours"] = None
        return summary_dict

    return {
        "tokyo_point": _enrich(pt_sum),
        "central_23wards": _enrich(w_sum),
        "tokyo_all": _enrich(a_sum),
    }
