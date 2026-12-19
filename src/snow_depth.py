"""Physical 48-hour snow depth estimator from precipitation rate, duration, 850T, and 925T."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import MeshStepEvaluation


@dataclass
class SnowStepEstimate:
    """Per-step snow accumulation and snowpack depth estimate."""
    snow_fraction: float      # 0.0 (rain) .. 1.0 (snow)
    slr_cm_per_mm: float      # Snow-to-Liquid Ratio (cm/mm)
    new_snow_cm: float        # New snowfall over this step (cm)
    snow_depth_cm: float      # Running settled/melted snow depth on ground (cm)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def estimate_step_snowfall(
    precip_mmh: float,
    t850_c: float,
    t925_c: float,
    dt_hours: float,
    params: dict[str, Any],
) -> tuple[float, float, float, float]:
    """
    Compute (snow_fraction, slr_cm_per_mm, new_snow_cm, melt_cm) for a single step.
    Uses low-level cold index combining 925T and 850T, intensity cooling, SLR, and melt.
    """
    w925 = float(params.get("w925", 0.65))
    w850 = float(params.get("w850", 0.35))
    rain_t = float(params.get("rain_t_eff_c", 1.0))
    pure_snow_t = float(params.get("pure_snow_t_eff_c", -1.2))
    heavy_cool_mmh = float(params.get("heavy_cool_mmh", 2.0))
    heavy_cool_shift = float(params.get("heavy_cool_shift_c", -0.3))
    slr_base = float(params.get("slr_base_cm_per_mm", 0.75))
    slr_slope = float(params.get("slr_slope_per_c", 0.16))
    slr_min = float(params.get("slr_min", 0.50))
    slr_max = float(params.get("slr_max", 1.50))
    melt_th = float(params.get("melt_t925_threshold_c", -0.5))
    melt_rate = float(params.get("melt_cm_per_h_per_c", 0.45))
    rain_melt = float(params.get("rain_melt_cm_per_mm", 0.35))
    ground_heat = float(params.get("ground_heat_melt_cm_per_h", 0.08))

    p = max(0.0, float(precip_mmh))
    t_eff = w925 * float(t925_c) + w850 * (float(t850_c) + 3.0)
    if p >= heavy_cool_mmh:
        t_eff += heavy_cool_shift

    # Partition precipitation into snow vs rain
    if t_eff >= rain_t:
        f_snow = 0.0
    elif t_eff <= pure_snow_t:
        f_snow = 1.0
    else:
        f_snow = (rain_t - t_eff) / max(0.1, rain_t - pure_snow_t)

    slr = _clamp(slr_base + slr_slope * (-t_eff), slr_min, slr_max)
    step_precip_mm = p * dt_hours
    new_snow_cm = step_precip_mm * f_snow * slr if p >= 0.05 else 0.0

    # Melt from warm air, rain-on-snow, and urban ground heat
    warm_melt_cm = max(0.0, float(t925_c) - melt_th) * melt_rate * dt_hours
    rain_mm = step_precip_mm * (1.0 - f_snow)
    rain_melt_cm = rain_mm * rain_melt
    ground_melt_cm = ground_heat * dt_hours if float(t925_c) > -2.0 else 0.0
    total_melt_cm = warm_melt_cm + rain_melt_cm + ground_melt_cm

    return f_snow, slr, new_snow_cm, total_melt_cm


def simulate_snowpack_series(
    series: list[tuple[float, float, float]],
    dt_hours: float,
    params: dict[str, Any],
) -> tuple[list[SnowStepEstimate], dict[str, Any]]:
    """
    Simulate 48-hour snowpack depth trajectory for a list of (precip_mmh, t850_c, t925_c).
    Note: step 0 (lead=0h) is initial analysis time (dt=0 for accumulation).
    """
    compact_3h = float(params.get("compaction_per_3h", 0.04))
    low_f = float(params.get("range_low_factor", 0.70))
    high_f = float(params.get("range_high_factor", 1.30))

    depth = 0.0
    cum_snow = 0.0
    snow_hours = 0.0
    peak_depth = 0.0
    peak_idx = -1
    estimates: list[SnowStepEstimate] = []

    for idx, (p, t8, t9) in enumerate(series):
        step_dt = 0.0 if idx == 0 else dt_hours
        f_snow, slr, new_snow, melt_cm = estimate_step_snowfall(p, t8, t9, step_dt, params)

        if step_dt > 0:
            compact_factor = max(0.0, 1.0 - compact_3h * (step_dt / 3.0))
            depth = max(0.0, depth * compact_factor - melt_cm + new_snow)
            cum_snow += new_snow
            if new_snow >= 0.2:
                snow_hours += step_dt

        if depth > peak_depth:
            peak_depth = depth
            peak_idx = idx

        estimates.append(
            SnowStepEstimate(
                snow_fraction=round(f_snow, 2),
                slr_cm_per_mm=round(slr, 2),
                new_snow_cm=round(new_snow, 2),
                snow_depth_cm=round(depth, 1),
            )
        )

    summary = {
        "peak_depth_cm": round(peak_depth, 1),
        "peak_range_low_cm": round(peak_depth * low_f, 1),
        "peak_range_high_cm": round(peak_depth * high_f, 1),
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
    Compute 48-hour snowpack trajectories for Tokyo point, 23-wards mesh, and All-Tokyo mesh,
    attaching per-step snowfall/depth onto each MeshStepEvaluation in place and returning summary dict.
    """
    params = cfg.get("snow_depth_model", {})
    dt_hours = float(cfg.get("forecast", {}).get("step_hours", 3))

    pt_series = [(s.tokyo_precip_mmh, s.tokyo_t850_c, s.tokyo_t925_c) for s in steps]
    w_series = [(s.wards_max_precip_mmh, s.wards_min_t850_c, s.wards_min_t925_c) for s in steps]
    a_series = [(s.all_tokyo_max_precip_mmh, s.all_tokyo_min_t850_c, s.all_tokyo_min_t925_c) for s in steps]

    pt_est, pt_sum = simulate_snowpack_series(pt_series, dt_hours, params)
    w_est, w_sum = simulate_snowpack_series(w_series, dt_hours, params)
    a_est, a_sum = simulate_snowpack_series(a_series, dt_hours, params)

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
