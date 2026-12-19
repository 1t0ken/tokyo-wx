"""Weighted multi-model forecast blender: MSM 70% : GFS 30% (<=48h) -> GFS 100% (48h..168h)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .detector import classify_snow_level
from .models import MeshStepEvaluation, ModelSummary, SnowLevel
from .snow_depth import simulate_snowpack_series

JST = timezone(timedelta(hours=9))


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _interp_step(
    target_utc: datetime,
    sorted_steps: list[MeshStepEvaluation],
    max_gap_hours: float = 6.0,
) -> MeshStepEvaluation | None:
    """Linearly interpolate a MeshStepEvaluation at target_utc if bracketed within max_gap_hours."""
    if not sorted_steps:
        return None
    for s in sorted_steps:
        if s.valid_utc == target_utc:
            return s

    prev_s: MeshStepEvaluation | None = None
    next_s: MeshStepEvaluation | None = None
    for s in sorted_steps:
        if s.valid_utc < target_utc:
            prev_s = s
        elif s.valid_utc > target_utc:
            next_s = s
            break

    if prev_s is None or next_s is None:
        return None
    gap_h = (next_s.valid_utc - prev_s.valid_utc).total_seconds() / 3600.0
    if gap_h <= 0 or gap_h > max_gap_hours:
        return None

    alpha = (target_utc - prev_s.valid_utc).total_seconds() / (next_s.valid_utc - prev_s.valid_utc).total_seconds()

    def _lerp(a: float, b: float) -> float:
        return a + alpha * (b - a)

    return MeshStepEvaluation(
        valid_utc=target_utc,
        lead_hours=int(round(_lerp(prev_s.lead_hours, next_s.lead_hours))),
        tokyo_precip_mmh=_lerp(prev_s.tokyo_precip_mmh, next_s.tokyo_precip_mmh),
        tokyo_t850_c=_lerp(prev_s.tokyo_t850_c, next_s.tokyo_t850_c),
        tokyo_t925_c=_lerp(prev_s.tokyo_t925_c, next_s.tokyo_t925_c),
        tokyo_level=SnowLevel.NONE,
        wards_max_precip_mmh=_lerp(prev_s.wards_max_precip_mmh, next_s.wards_max_precip_mmh),
        wards_min_t850_c=_lerp(prev_s.wards_min_t850_c, next_s.wards_min_t850_c),
        wards_min_t925_c=_lerp(prev_s.wards_min_t925_c, next_s.wards_min_t925_c),
        wards_max_level=SnowLevel.NONE,
        wards_snow_grid_ratio=_lerp(prev_s.wards_snow_grid_ratio, next_s.wards_snow_grid_ratio),
        all_tokyo_max_precip_mmh=_lerp(prev_s.all_tokyo_max_precip_mmh, next_s.all_tokyo_max_precip_mmh),
        all_tokyo_min_t850_c=_lerp(prev_s.all_tokyo_min_t850_c, next_s.all_tokyo_min_t850_c),
        all_tokyo_min_t925_c=_lerp(prev_s.all_tokyo_min_t925_c, next_s.all_tokyo_min_t925_c),
        all_tokyo_max_level=SnowLevel.NONE,
        all_tokyo_snow_grid_ratio=_lerp(prev_s.all_tokyo_snow_grid_ratio, next_s.all_tokyo_snow_grid_ratio),
    )


def _window_stats(
    indices: list[int],
    step_times: list[datetime],
    step_leads: list[int],
    dt_list: list[float],
    base_est: list[Any],
    cold_est: list[Any],
    levels: list[SnowLevel],
) -> dict[str, Any]:
    """Compute peak depth, cold potential, cumulative new snow, duration, and max level over a subset of steps."""
    if not indices:
        return {
            "peak_depth_cm": 0.0,
            "cold_potential_cm": 0.0,
            "peak_range_low_cm": 0.0,
            "peak_range_high_cm": 0.0,
            "peak_valid_utc": None,
            "peak_lead_hours": None,
            "cumulative_snowfall_cm": 0.0,
            "snow_duration_hours": 0,
            "max_level": int(SnowLevel.NONE),
            "max_level_ja": SnowLevel.NONE.label_ja,
            "snow_valid_times": [],
            "has_new_snow": False,
        }

    peak_depth = 0.0
    peak_idx = -1
    cold_peak = 0.0
    cum_snow = 0.0
    snow_hours = 0.0
    max_lvl = SnowLevel.NONE
    snow_times: list[str] = []

    for i in indices:
        d = float(base_est[i].snow_depth_cm)
        cd = float(cold_est[i].snow_depth_cm)
        ns = float(base_est[i].new_snow_cm)
        dt_h = dt_list[i]
        lvl = levels[i]

        if d > peak_depth:
            peak_depth = d
            peak_idx = i
        if cd > cold_peak:
            cold_peak = cd
        cum_snow += ns
        if dt_h > 0 and ns >= 0.3 * (dt_h / 3.0):
            snow_hours += dt_h
        if lvl > max_lvl:
            max_lvl = lvl
        if lvl >= SnowLevel.WATCH:
            snow_times.append(_iso_utc(step_times[i]))

    return {
        "peak_depth_cm": round(peak_depth, 1),
        "cold_potential_cm": round(cold_peak, 1),
        "peak_range_low_cm": round(peak_depth * 0.70, 1),
        "peak_range_high_cm": round(max(peak_depth * 1.30, cold_peak), 1),
        "peak_valid_utc": _iso_utc(step_times[peak_idx]) if (peak_idx >= 0 and peak_depth > 0.05) else None,
        "peak_lead_hours": step_leads[peak_idx] if (peak_idx >= 0 and peak_depth > 0.05) else None,
        "cumulative_snowfall_cm": round(cum_snow, 1),
        "snow_duration_hours": int(round(snow_hours)),
        "max_level": int(max_lvl),
        "max_level_ja": max_lvl.label_ja,
        "snow_valid_times": snow_times,
        "has_new_snow": cum_snow >= 0.3 or max_lvl >= SnowLevel.WATCH,
    }


def build_blended_forecast(
    summaries: dict[str, ModelSummary],
    cfg: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Build a unified 1-week (168h) blended trajectory:
      - Within cutoff_hours (48h): MSM 70% + GFS 30% (weighted average of precip, 850T, 925T)
      - Beyond cutoff_hours (48h..168h): GFS 100%
    Then run the 850T/925T altitude-lapse snowpack simulation over the continuous 7-day timeline.
    """
    if not summaries:
        return None

    blend_cfg = cfg.get("forecast", {}).get("blend", {})
    cutoff_hours = int(blend_cfg.get("cutoff_hours", 48))
    w_msm_cfg = float(blend_cfg.get("msm_weight_within_cutoff", 0.70))
    w_gfs_cfg = float(blend_cfg.get("gfs_weight_within_cutoff", 0.30))
    w_sum = w_msm_cfg + w_gfs_cfg
    if w_sum > 0:
        w_msm_cfg /= w_sum
        w_gfs_cfg /= w_sum

    msm_summary = summaries.get("msm")
    gfs_summary = summaries.get("gfs")

    msm_steps = sorted(msm_summary.steps, key=lambda s: s.valid_utc) if msm_summary else []
    gfs_steps = sorted(gfs_summary.steps, key=lambda s: s.valid_utc) if gfs_summary else []

    msm_by_time = {s.valid_utc: s for s in msm_steps}
    gfs_by_time = {s.valid_utc: s for s in gfs_steps}

    # Anchor base time to the newest available cycle init so we don't integrate stale past steps
    available_cycles = [s.cycle_utc for s in summaries.values()]
    base_utc = max(available_cycles)

    # Cutoff time for 70/30 blending: 48h from base_utc, capped by MSM's last valid time if present
    target_cutoff = base_utc + timedelta(hours=cutoff_hours)
    if msm_steps:
        cutoff_utc = min(target_cutoff, msm_steps[-1].valid_utc)
    else:
        cutoff_utc = target_cutoff

    # Build unified sorted valid times >= base_utc
    valid_set: set[datetime] = set()
    for s in msm_steps:
        if s.valid_utc >= base_utc and s.valid_utc <= cutoff_utc:
            valid_set.add(s.valid_utc)
    for s in gfs_steps:
        if s.valid_utc >= base_utc:
            valid_set.add(s.valid_utc)

    valid_times = sorted(valid_set)
    if not valid_times:
        return None

    rules = cfg["snow_detection"]
    params = cfg.get("snow_depth_model", {})
    flat_lapse = float(params.get("flatland_lapse_c", 3.15))
    tama_lapse = float(params.get("tama_lapse_c", 2.35))
    cold_shift = float(params.get("cold_shift_c", -1.0))

    raw_rows: list[dict[str, Any]] = []
    dt_list: list[float] = []
    step_leads: list[int] = []

    pt_series: list[tuple[float, float, float]] = []
    w_series: list[tuple[float, float, float]] = []
    a_series: list[tuple[float, float, float]] = []

    pt_levels: list[SnowLevel] = []
    w_levels: list[SnowLevel] = []
    a_levels: list[SnowLevel] = []

    msm_pct = int(round(w_msm_cfg * 100))
    gfs_pct = int(round(w_gfs_cfg * 100))

    for idx, vt in enumerate(valid_times):
        dt_h = 0.0 if idx == 0 else max(0.0, (vt - valid_times[idx - 1]).total_seconds() / 3600.0)
        dt_list.append(dt_h)
        lead_h = int(round((vt - base_utc).total_seconds() / 3600.0))
        step_leads.append(lead_h)

        is_within = vt <= cutoff_utc
        ms = msm_by_time.get(vt) if is_within else None
        gs = gfs_by_time.get(vt)
        gfs_interp_flag = False
        if is_within and ms is not None and gs is None and gfs_steps:
            # Smoothly interpolate GFS when MSM has a 3h step inside a 6h GFS interval near +48h
            gs = _interp_step(vt, gfs_steps, max_gap_hours=6.0)
            if gs is not None:
                gfs_interp_flag = True

        if is_within and ms is not None and gs is not None:
            wm, wg = w_msm_cfg, w_gfs_cfg
            regime = f"MSM {msm_pct}% : GFS {gfs_pct}%"
        elif gs is not None:
            wm, wg = 0.0, 1.0
            regime = "GFS 100%"
        elif ms is not None:
            wm, wg = 1.0, 0.0
            regime = "MSM 100%"
        else:
            continue

        def _mix(attr: str) -> float:
            val = 0.0
            if ms is not None and wm > 0:
                val += wm * float(getattr(ms, attr))
            if gs is not None and wg > 0:
                val += wg * float(getattr(gs, attr))
            return val

        pt_p = _mix("tokyo_precip_mmh")
        pt_t8 = _mix("tokyo_t850_c")
        pt_t9 = _mix("tokyo_t925_c")

        w_p = _mix("wards_max_precip_mmh")
        w_t8 = _mix("wards_min_t850_c")
        w_t9 = _mix("wards_min_t925_c")

        a_p = _mix("all_tokyo_max_precip_mmh")
        a_t8 = _mix("all_tokyo_min_t850_c")
        a_t9 = _mix("all_tokyo_min_t925_c")

        pt_lvl = classify_snow_level(pt_p, pt_t8, pt_t9, rules)
        w_lvl = classify_snow_level(w_p, w_t8, w_t9, rules)
        a_lvl = classify_snow_level(a_p, a_t8, a_t9, rules)

        pt_series.append((pt_p, pt_t8, pt_t9))
        w_series.append((w_p, w_t8, w_t9))
        a_series.append((a_p, a_t8, a_t9))
        pt_levels.append(pt_lvl)
        w_levels.append(w_lvl)
        a_levels.append(a_lvl)

        raw_rows.append({
            "valid_utc": _iso_utc(vt),
            "valid_dt": vt,
            "lead_hours": lead_h,
            "dt_hours": round(dt_h, 1),
            "is_within_48h": is_within,
            "regime": regime,
            "w_msm": round(wm, 2),
            "w_gfs": round(wg, 2),
            "gfs_interpolated": gfs_interp_flag,
            "pt": (pt_p, pt_t8, pt_t9, pt_lvl),
            "w": (w_p, w_t8, w_t9, w_lvl),
            "a": (a_p, a_t8, a_t9, a_lvl),
        })

    # Simulate continuous 7-day snowpack (base + cold-bias potential)
    pt_est, _ = simulate_snowpack_series(pt_series, dt_list, params, lapse_c=flat_lapse)
    pt_cold_est, _ = simulate_snowpack_series(pt_series, dt_list, params, lapse_c=flat_lapse + cold_shift)

    w_est, _ = simulate_snowpack_series(w_series, dt_list, params, lapse_c=flat_lapse)
    w_cold_est, _ = simulate_snowpack_series(w_series, dt_list, params, lapse_c=flat_lapse + cold_shift)

    a_est, _ = simulate_snowpack_series(a_series, dt_list, params, lapse_c=tama_lapse)
    a_cold_est, _ = simulate_snowpack_series(a_series, dt_list, params, lapse_c=tama_lapse + cold_shift)

    steps_out: list[dict[str, Any]] = []
    idx_within_48h: list[int] = []
    idx_after_48h: list[int] = []
    idx_all: list[int] = list(range(len(raw_rows)))

    for idx, row in enumerate(raw_rows):
        if row["is_within_48h"]:
            idx_within_48h.append(idx)
        else:
            idx_after_48h.append(idx)

        pt_p, pt_t8, pt_t9, pt_lvl = row["pt"]
        w_p, w_t8, w_t9, w_lvl = row["w"]
        a_p, a_t8, a_t9, a_lvl = row["a"]

        steps_out.append({
            "valid_utc": row["valid_utc"],
            "lead_hours": row["lead_hours"],
            "dt_hours": row["dt_hours"],
            "is_within_48h": row["is_within_48h"],
            "regime": row["regime"],
            "w_msm": row["w_msm"],
            "w_gfs": row["w_gfs"],
            "gfs_interpolated": row["gfs_interpolated"],
            "tokyo_point": {
                "precip_mmh": round(pt_p, 2),
                "t850_c": round(pt_t8, 2),
                "t925_c": round(pt_t9, 2),
                "level": int(pt_lvl),
                "level_name": pt_lvl.name,
                "level_ja": pt_lvl.label_ja,
                "snow_fraction": pt_est[idx].snow_fraction,
                "new_snow_cm": pt_est[idx].new_snow_cm,
                "snow_depth_cm": pt_est[idx].snow_depth_cm,
            },
            "central_23wards": {
                "max_precip_mmh": round(w_p, 2),
                "min_t850_c": round(w_t8, 2),
                "min_t925_c": round(w_t9, 2),
                "max_level": int(w_lvl),
                "max_level_name": w_lvl.name,
                "max_level_ja": w_lvl.label_ja,
                "new_snow_cm": w_est[idx].new_snow_cm,
                "snow_depth_cm": w_est[idx].snow_depth_cm,
            },
            "tokyo_all": {
                "max_precip_mmh": round(a_p, 2),
                "min_t850_c": round(a_t8, 2),
                "min_t925_c": round(a_t9, 2),
                "max_level": int(a_lvl),
                "max_level_name": a_lvl.name,
                "max_level_ja": a_lvl.label_ja,
                "snow_depth_cm": a_est[idx].snow_depth_cm,
            },
        })

    row_dts = [r["valid_dt"] for r in raw_rows]
    summary_by_window: dict[str, dict[str, Any]] = {}
    for win_name, indices in (
        ("within_48h", idx_within_48h),
        ("week_168h", idx_all),
        ("after_48h", idx_after_48h),
    ):
        summary_by_window[win_name] = {
            "tokyo_point": _window_stats(indices, row_dts, step_leads, dt_list, pt_est, pt_cold_est, pt_levels),
            "central_23wards": _window_stats(indices, row_dts, step_leads, dt_list, w_est, w_cold_est, w_levels),
            "tokyo_all": _window_stats(indices, row_dts, step_leads, dt_list, a_est, a_cold_est, a_levels),
        }

    total_horizon_h = int(round((valid_times[-1] - base_utc).total_seconds() / 3600.0))

    return {
        "base_utc": _iso_utc(base_utc),
        "cutoff_utc": _iso_utc(cutoff_utc),
        "cutoff_hours": cutoff_hours,
        "horizon_hours": total_horizon_h,
        "weights_within_cutoff": {
            "msm": round(w_msm_cfg, 2),
            "gfs": round(w_gfs_cfg, 2),
        },
        "weights_after_cutoff": {
            "msm": 0.0,
            "gfs": 1.0,
        },
        "regime_label": f"〜{cutoff_hours}h: MSM {msm_pct}% : GFS {gfs_pct}% / {cutoff_hours}h以降: GFS 100%",
        "source_cycles": {
            m: s.cycle_id for m, s in sorted(summaries.items())
        },
        "summary": summary_by_window,
        "steps": steps_out,
    }
