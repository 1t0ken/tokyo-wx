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

    def _lerp_opt(a: float | None, b: float | None) -> float | None:
        if a is None or b is None:
            return None
        return _lerp(a, b)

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
        tokyo_rh925_pct=_lerp_opt(prev_s.tokyo_rh925_pct, next_s.tokyo_rh925_pct),
        tokyo_u10_ms=_lerp_opt(prev_s.tokyo_u10_ms, next_s.tokyo_u10_ms),
        tokyo_v10_ms=_lerp_opt(prev_s.tokyo_v10_ms, next_s.tokyo_v10_ms),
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
      - Within cutoff_hours (48h): MSM 70% + GFS 30% (weighted average of precip, 850T, 925T, 925RH, 10m wind)
      - Beyond cutoff_hours (48h..168h): GFS 100%
    Then run the Tw925/850T + wind-direction snowpack simulation over the continuous 7-day timeline.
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

    pt_series: list[tuple[Any, ...]] = []
    w_series: list[tuple[Any, ...]] = []
    a_series: list[tuple[Any, ...]] = []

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

        def _mix_opt(attr: str) -> float | None:
            mv = getattr(ms, attr, None) if (ms is not None and wm > 0) else None
            gv = getattr(gs, attr, None) if (gs is not None and wg > 0) else None
            if mv is not None and gv is not None:
                return wm * float(mv) + wg * float(gv)
            if mv is not None:
                return float(mv)
            if gv is not None:
                return float(gv)
            return None

        pt_p = _mix("tokyo_precip_mmh")
        pt_t8 = _mix("tokyo_t850_c")
        pt_t9 = _mix("tokyo_t925_c")
        pt_rh9 = _mix_opt("tokyo_rh925_pct")
        pt_u10 = _mix_opt("tokyo_u10_ms")
        pt_v10 = _mix_opt("tokyo_v10_ms")

        w_p = _mix("wards_max_precip_mmh")
        w_t8 = _mix("wards_min_t850_c")
        w_t9 = _mix("wards_min_t925_c")

        a_p = _mix("all_tokyo_max_precip_mmh")
        a_t8 = _mix("all_tokyo_min_t850_c")
        a_t9 = _mix("all_tokyo_min_t925_c")

        pt_lvl = classify_snow_level(pt_p, pt_t8, pt_t9, rules)
        w_lvl = classify_snow_level(w_p, w_t8, w_t9, rules)
        a_lvl = classify_snow_level(a_p, a_t8, a_t9, rules)

        pt_series.append((pt_p, pt_t8, pt_t9, pt_rh9, pt_u10, pt_v10))
        w_series.append((w_p, w_t8, w_t9, pt_rh9, pt_u10, pt_v10))
        a_series.append((a_p, a_t8, a_t9, pt_rh9, None, None))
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


def _interp_scalar(target_utc: datetime, pts: list[tuple[datetime, float]]) -> float | None:
    """Linearly interpolate a scalar value at target_utc from sorted (datetime, value) points."""
    if not pts:
        return None
    if target_utc <= pts[0][0]:
        return pts[0][1]
    if target_utc >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        t0, v0 = pts[i]
        t1, v1 = pts[i + 1]
        if t0 <= target_utc <= t1:
            span = (t1 - t0).total_seconds()
            if span <= 0:
                return v1
            alpha = (target_utc - t0).total_seconds() / span
            return v0 + alpha * (v1 - v0)
    return pts[-1][1]


def _bucket_precip_rate(target_utc: datetime, steps: list[MeshStepEvaluation]) -> float | None:
    """Return hourly precip rate (mm/h) for the accumulation bucket containing target_utc."""
    if not steps:
        return None
    for i in range(1, len(steps)):
        if steps[i - 1].valid_utc < target_utc <= steps[i].valid_utc:
            return float(steps[i].tokyo_precip_mmh)
    if target_utc == steps[0].valid_utc:
        return float(steps[0].tokyo_precip_mmh)
    return None


def build_hourly_48h_series(
    summaries: dict[str, ModelSummary],
    cfg: dict[str, Any],
    lapse_c: float | None = None,
) -> dict[str, Any] | None:
    """
    Build a true 1-hour resolution (48 bars) series combining MSM 70% : GFS 30%.
    Uses MSM's exact 1-hour Lsurf precipitation (r1h) blended with GFS 3h/6h hourly rates,
    and simulates 1-hour snowpack depth & rain/sleet/snow phase using Tw925/850T + wind physics.
    """
    if not summaries:
        return None

    blend_cfg = cfg.get("forecast", {}).get("blend", {})
    horizon_h = int(blend_cfg.get("cutoff_hours", 48))
    w_msm_cfg = float(blend_cfg.get("msm_weight_within_cutoff", 0.70))
    w_gfs_cfg = float(blend_cfg.get("gfs_weight_within_cutoff", 0.30))
    w_sum = w_msm_cfg + w_gfs_cfg
    if w_sum > 0:
        w_msm_cfg /= w_sum
        w_gfs_cfg /= w_sum

    msm = summaries.get("msm")
    gfs = summaries.get("gfs")
    msm_steps = sorted(msm.steps, key=lambda s: s.valid_utc) if msm else []
    gfs_steps = sorted(gfs.steps, key=lambda s: s.valid_utc) if gfs else []

    base_utc = msm.cycle_utc if msm else gfs.cycle_utc  # type: ignore[union-attr]
    msm_hourly = (msm.tokyo_hourly_precip or {}) if msm else {}

    msm_t850_pts = [(s.valid_utc, float(s.tokyo_t850_c)) for s in msm_steps]
    msm_t925_pts = [(s.valid_utc, float(s.tokyo_t925_c)) for s in msm_steps]
    msm_rh9_pts = [(s.valid_utc, float(s.tokyo_rh925_pct)) for s in msm_steps if s.tokyo_rh925_pct is not None]
    msm_u10_pts = [(s.valid_utc, float(s.tokyo_u10_ms)) for s in msm_steps if s.tokyo_u10_ms is not None]
    msm_v10_pts = [(s.valid_utc, float(s.tokyo_v10_ms)) for s in msm_steps if s.tokyo_v10_ms is not None]
    msm_t2m_pts = [(s.valid_utc, float(s.tokyo_t2m_c)) for s in msm_steps if s.tokyo_t2m_c is not None]

    gfs_t850_pts = [(s.valid_utc, float(s.tokyo_t850_c)) for s in gfs_steps]
    gfs_t925_pts = [(s.valid_utc, float(s.tokyo_t925_c)) for s in gfs_steps]
    gfs_rh9_pts = [(s.valid_utc, float(s.tokyo_rh925_pct)) for s in gfs_steps if s.tokyo_rh925_pct is not None]
    gfs_u10_pts = [(s.valid_utc, float(s.tokyo_u10_ms)) for s in gfs_steps if s.tokyo_u10_ms is not None]
    gfs_v10_pts = [(s.valid_utc, float(s.tokyo_v10_ms)) for s in gfs_steps if s.tokyo_v10_ms is not None]
    gfs_t2m_pts = [(s.valid_utc, float(s.tokyo_t2m_c)) for s in gfs_steps if s.tokyo_t2m_c is not None]

    cal_cfg = cfg.get("t2m_calibration", {})
    cal_dry = cal_cfg.get("dry", {"bias_c": 0.13, "p10_c": -1.32, "p90_c": 1.72})
    cal_precip = cal_cfg.get("precip", {"bias_c": -0.16, "p10_c": -1.15, "p90_c": 0.76})
    cal_heavy = cal_cfg.get("heavy", {"bias_c": -0.42, "p10_c": -1.63, "p90_c": 0.58})

    params = cfg.get("snow_depth_model", {})
    flat_lapse = float(lapse_c if lapse_c is not None else params.get("flatland_lapse_c", 3.60))
    cold_shift = float(params.get("cold_shift_c", -1.0))

    def _blend_opt(m_val: float | None, g_val: float | None) -> float | None:
        if m_val is not None and g_val is not None:
            return w_msm_cfg * m_val + w_gfs_cfg * g_val
        if m_val is not None:
            return m_val
        return g_val

    raw_hours: list[tuple[int, datetime, float, float, float, float | None, float | None, float | None, float | None]] = []
    for h in range(1, horizon_h + 1):
        vt = base_utc + timedelta(hours=h)
        vt_iso = _iso_utc(vt)

        # MSM 1h precip (exact Lsurf r1h preferred, fallback to enclosing 3h step)
        m_p: float | None = None
        if msm is not None:
            if vt_iso in msm_hourly:
                m_p = float(msm_hourly[vt_iso])
            else:
                m_p = _bucket_precip_rate(vt, msm_steps)
        g_p = _bucket_precip_rate(vt, gfs_steps) if gfs is not None else None

        m_t8 = _interp_scalar(vt, msm_t850_pts) if msm_steps else None
        m_t9 = _interp_scalar(vt, msm_t925_pts) if msm_steps else None
        g_t8 = _interp_scalar(vt, gfs_t850_pts) if gfs_steps else None
        g_t9 = _interp_scalar(vt, gfs_t925_pts) if gfs_steps else None

        p = _blend_opt(m_p, g_p)
        p = 0.0 if p is None else p

        t8 = _blend_opt(m_t8, g_t8)
        t9 = _blend_opt(m_t9, g_t9)
        if t8 is None or t9 is None:
            continue

        rh9 = _blend_opt(_interp_scalar(vt, msm_rh9_pts), _interp_scalar(vt, gfs_rh9_pts))
        u10 = _blend_opt(_interp_scalar(vt, msm_u10_pts), _interp_scalar(vt, gfs_u10_pts))
        v10 = _blend_opt(_interp_scalar(vt, msm_v10_pts), _interp_scalar(vt, gfs_v10_pts))
        # Prefer raw MSM T2m directly (matches backtest calibration); fall back to GFS T2m
        m_t2m = _interp_scalar(vt, msm_t2m_pts) if msm_t2m_pts else None
        g_t2m = _interp_scalar(vt, gfs_t2m_pts) if gfs_t2m_pts else None
        t2m_raw = m_t2m if m_t2m is not None else g_t2m

        raw_hours.append((h, vt, max(0.0, p), t8, t9, rh9, u10, v10, t2m_raw))

    if not raw_hours:
        return None

    series_in = [(p, t8, t9, rh9, u10, v10) for _, _, p, t8, t9, rh9, u10, v10, _ in raw_hours]
    dt_list = [1.0] * len(series_in)
    base_est, base_sum = simulate_snowpack_series(series_in, dt_list, params, lapse_c=flat_lapse)
    _, cold_sum = simulate_snowpack_series(series_in, dt_list, params, lapse_c=flat_lapse + cold_shift)

    from .snow_depth import tokyo_wind_adjustment_c, wet_bulb_c

    hours_out: list[dict[str, Any]] = []
    total_precip = 0.0
    for idx, (h, vt, p, t8, t9, rh9, u10, v10, t2m_raw) in enumerate(raw_hours):
        est = base_est[idx]
        total_precip += p
        if p < 0.05:
            phase = "none"
        elif est.snow_fraction >= 0.75:
            phase = "snow"
        elif est.snow_fraction >= 0.25:
            phase = "sleet"
        else:
            phase = "rain"
        row_h: dict[str, Any] = {
            "lead_hour": h,
            "valid_utc": _iso_utc(vt),
            "precip_mm": round(p, 2),
            "snow_depth_cm": est.snow_depth_cm,
            "new_snow_cm": est.new_snow_cm,
            "snow_fraction": est.snow_fraction,
            "phase": phase,
            "t_sfc_c": round(est.t_sfc_proxy_c, 1),
            "t850_c": round(t8, 1),
            "t925_c": round(t9, 1),
            "tw925_c": round(wet_bulb_c(t9, rh9), 1),
            "wind_adj_c": round(tokyo_wind_adjustment_c(u10, v10, params), 2),
        }
        if rh9 is not None:
            row_h["rh925_pct"] = round(rh9, 0)
        if t2m_raw is not None:
            regime = cal_heavy if p >= 2.0 else (cal_precip if p >= 0.5 else cal_dry)
            bias_c = float(regime.get("bias_c", 0.0))
            p10_c = float(regime.get("p10_c", -1.2))
            p90_c = float(regime.get("p90_c", 0.8))
            row_h["t2m_raw_c"] = round(t2m_raw, 1)
            row_h["t2m_bias_c"] = round(bias_c, 2)
            row_h["t2m_est_c"] = round(t2m_raw + bias_c, 1)
            row_h["t2m_low_c"] = round(t2m_raw + p10_c, 1)
            row_h["t2m_high_c"] = round(t2m_raw + p90_c, 1)
        hours_out.append(row_h)

    peak_idx = int(base_sum["peak_step_index"])
    peak_cm = float(base_sum["peak_depth_cm"])
    cold_cm = float(cold_sum["peak_depth_cm"])
    peak_utc = _iso_utc(raw_hours[peak_idx][1]) if (0 <= peak_idx < len(raw_hours) and peak_cm > 0.05) else None

    return {
        "base_utc": _iso_utc(base_utc),
        "horizon_hours": horizon_h,
        "peak_depth_cm": round(peak_cm, 1),
        "cold_potential_cm": round(cold_cm, 1),
        "peak_valid_utc": peak_utc,
        "total_precip_mm": round(total_precip, 1),
        "show_snow_card": peak_cm >= 1.0,
        "hours": hours_out,
    }


def build_gfs_weekly_forecast(
    gfs_summary: ModelSummary | None,
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """Aggregate GFS 0..168h steps into a clean 7-day JST daily weather forecast."""
    if gfs_summary is None or not gfs_summary.steps:
        return []

    steps = sorted(gfs_summary.steps, key=lambda s: s.valid_utc)
    weekday_names = ("月", "火", "水", "木", "金", "土", "日")

    by_day: dict[str, dict[str, Any]] = {}
    for idx, s in enumerate(steps):
        dt_h = 0.0 if idx == 0 else max(0.0, (s.valid_utc - steps[idx - 1].valid_utc).total_seconds() / 3600.0)
        jst_dt = s.valid_utc.astimezone(JST)
        day_key = jst_dt.strftime("%Y-%m-%d")

        entry = by_day.setdefault(day_key, {
            "date_jst": day_key,
            "jst_date_obj": jst_dt.date(),
            "hours_covered": 0.0,
            "precip_mm": 0.0,
            "snow_cm": 0.0,
            "snow_depth_max_cm": 0.0,
            "snow_liq_mm": 0.0,
            "sleet_liq_mm": 0.0,
            "tmax_vals": [],
            "tmin_vals": [],
            "tcdc_day": [],
            "tcdc_all": [],
        })

        entry["hours_covered"] += dt_h if dt_h > 0 else 3.0
        step_p = float(s.tokyo_precip_mmh) * dt_h if dt_h > 0 else 0.0
        entry["precip_mm"] += step_p
        entry["snow_cm"] += float(s.tokyo_new_snow_cm)
        entry["snow_depth_max_cm"] = max(entry["snow_depth_max_cm"], float(s.tokyo_snow_depth_cm))

        sf = float(s.tokyo_snow_fraction)
        if step_p > 0:
            if sf >= 0.75:
                entry["snow_liq_mm"] += step_p
            elif sf >= 0.25:
                entry["sleet_liq_mm"] += step_p

        if s.tokyo_tmax_c is not None:
            entry["tmax_vals"].append(float(s.tokyo_tmax_c))
        if s.tokyo_tmin_c is not None:
            entry["tmin_vals"].append(float(s.tokyo_tmin_c))
        if s.tokyo_t2m_c is not None:
            entry["tmax_vals"].append(float(s.tokyo_t2m_c))
            entry["tmin_vals"].append(float(s.tokyo_t2m_c))

        if s.tokyo_tcdc_pct is not None:
            c = float(s.tokyo_tcdc_pct)
            entry["tcdc_all"].append(c)
            if 6 <= jst_dt.hour <= 18:
                entry["tcdc_day"].append(c)

    ordered_keys = sorted(by_day.keys())
    # Drop a trailing tiny fragment day (< 9h coverage) when we already have 7 fuller days
    if len(ordered_keys) > 7 and by_day[ordered_keys[-1]]["hours_covered"] < 9.0:
        ordered_keys = ordered_keys[:-1]
    ordered_keys = ordered_keys[:7]

    days_out: list[dict[str, Any]] = []
    for k in ordered_keys:
        e = by_day[k]
        d_obj = e["jst_date_obj"]
        wd = weekday_names[d_obj.weekday()]
        p_mm = float(e["precip_mm"])
        s_cm = float(e["snow_cm"])
        c_list = e["tcdc_day"] or e["tcdc_all"]
        mean_cloud = sum(c_list) / len(c_list) if c_list else 50.0

        if p_mm >= 1.0:
            snow_share = (e["snow_liq_mm"] + 0.5 * e["sleet_liq_mm"]) / max(0.1, p_mm)
            mix_share = (e["snow_liq_mm"] + e["sleet_liq_mm"]) / max(0.1, p_mm)
            if s_cm >= 1.0 and snow_share >= 0.45:
                w_code, w_icon, w_ja = "snow", "❄", "雪"
            elif mix_share >= 0.25 or s_cm >= 0.5:
                w_code, w_icon, w_ja = "sleet", "🌨", "みぞれ"
            else:
                w_code, w_icon, w_ja = "rain", "☔", "雨"
        else:
            if mean_cloud < 35.0:
                w_code, w_icon, w_ja = "sunny", "☀", "晴"
            elif mean_cloud < 70.0:
                w_code, w_icon, w_ja = "partly_cloudy", "⛅", "晴時々曇"
            else:
                w_code, w_icon, w_ja = "cloudy", "☁", "曇"

        tmax = round(max(e["tmax_vals"]), 1) if e["tmax_vals"] else None
        tmin = round(min(e["tmin_vals"]), 1) if e["tmin_vals"] else None

        days_out.append({
            "date_jst": k,
            "date_label": f"{d_obj.month}/{d_obj.day}",
            "weekday_ja": wd,
            "weather_code": w_code,
            "weather_icon": w_icon,
            "weather_ja": w_ja,
            "precip_mm": round(p_mm, 1),
            "snow_cm": round(s_cm, 1),
            "snow_depth_max_cm": round(float(e["snow_depth_max_cm"]), 1),
            "tmax_c": tmax,
            "tmin_c": tmin,
            "cloud_pct": round(mean_cloud, 0),
        })

    return days_out


def _make_point_summary(
    summary: ModelSummary,
    point_id: str,
    wind_scale: float,
    lapse_c: float,
    cfg: dict[str, Any],
) -> ModelSummary:
    """Build a ModelSummary view projected onto a specific watch point with custom lapse & wind scale."""
    raw_pts = (summary.point_steps or {}).get(point_id)
    hourly_map = (summary.point_hourly_precip or {}).get(point_id)
    if not raw_pts:
        # Fallback to default Tokyo steps when point_steps was not populated (e.g. unit tests)
        return summary

    steps: list[MeshStepEvaluation] = []
    for row in raw_pts:
        vt = datetime.strptime(row["valid_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
        u10 = float(row["u10_ms"]) * wind_scale if row.get("u10_ms") is not None else None
        v10 = float(row["v10_ms"]) * wind_scale if row.get("v10_ms") is not None else None
        steps.append(
            MeshStepEvaluation(
                valid_utc=vt,
                lead_hours=int(row["lead_hours"]),
                tokyo_precip_mmh=float(row["precip_mmh"]),
                tokyo_t850_c=float(row["t850_c"]),
                tokyo_t925_c=float(row["t925_c"]),
                tokyo_level=SnowLevel.NONE,
                wards_max_precip_mmh=float(row["precip_mmh"]),
                wards_min_t850_c=float(row["t850_c"]),
                wards_min_t925_c=float(row["t925_c"]),
                wards_max_level=SnowLevel.NONE,
                wards_snow_grid_ratio=0.0,
                all_tokyo_max_precip_mmh=float(row["precip_mmh"]),
                all_tokyo_min_t850_c=float(row["t850_c"]),
                all_tokyo_min_t925_c=float(row["t925_c"]),
                all_tokyo_max_level=SnowLevel.NONE,
                all_tokyo_snow_grid_ratio=0.0,
                tokyo_rh925_pct=float(row["rh925_pct"]) if row.get("rh925_pct") is not None else None,
                tokyo_u10_ms=u10,
                tokyo_v10_ms=v10,
                tokyo_t2m_c=float(row["t2m_c"]) if row.get("t2m_c") is not None else None,
                tokyo_tmax_c=float(row["tmax_c"]) if row.get("tmax_c") is not None else None,
                tokyo_tmin_c=float(row["tmin_c"]) if row.get("tmin_c") is not None else None,
                tokyo_tcdc_pct=float(row["tcdc_pct"]) if row.get("tcdc_pct") is not None else None,
            )
        )

    # Simulate snow depth on this point's steps using its calibrated lapse_c
    params = cfg.get("snow_depth_model", {})
    dt_list = [
        0.0 if i == 0 else max(0.0, (steps[i].valid_utc - steps[i - 1].valid_utc).total_seconds() / 3600.0)
        for i in range(len(steps))
    ]
    pt_in = [
        (s.tokyo_precip_mmh, s.tokyo_t850_c, s.tokyo_t925_c, s.tokyo_rh925_pct, s.tokyo_u10_ms, s.tokyo_v10_ms)
        for s in steps
    ]
    ests, _ = simulate_snowpack_series(pt_in, dt_list, params, lapse_c=lapse_c)
    for s, e in zip(steps, ests):
        s.tokyo_snow_fraction = e.snow_fraction
        s.tokyo_new_snow_cm = e.new_snow_cm
        s.tokyo_snow_depth_cm = e.snow_depth_cm

    return ModelSummary(
        model=summary.model,
        cycle_utc=summary.cycle_utc,
        fetched_at_utc=summary.fetched_at_utc,
        steps=steps,
        tokyo_hourly_precip=dict(hourly_map) if hourly_map else dict(summary.tokyo_hourly_precip),
    )


def build_locations_forecasts(
    summaries: dict[str, ModelSummary],
    cfg: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build per-location 1h 48h series and GFS 7-day weekly forecast for all configured watch_points."""
    if not summaries:
        return {}

    watch_pts = cfg.get("watch_points") or {
        "tokyo": {
            "label": "東京・大手町",
            "lat": float(cfg["tokyo_point"]["lat"]),
            "lon": float(cfg["tokyo_point"]["lon"]),
            "lapse_c": float(cfg.get("snow_depth_model", {}).get("flatland_lapse_c", 3.60)),
            "wind_scale": 1.0,
        }
    }

    locations_out: dict[str, dict[str, Any]] = {}
    for pid, pt_cfg in watch_pts.items():
        lapse_c = float(pt_cfg.get("lapse_c", cfg.get("snow_depth_model", {}).get("flatland_lapse_c", 3.60)))
        wind_scale = float(pt_cfg.get("wind_scale", 1.0))

        pt_summaries = {
            m: _make_point_summary(s, pid, wind_scale, lapse_c, cfg)
            for m, s in summaries.items()
        }
        hourly_48h = build_hourly_48h_series(pt_summaries, cfg, lapse_c=lapse_c)
        weekly_gfs = build_gfs_weekly_forecast(pt_summaries.get("gfs"), cfg)
        locations_out[pid] = {
            "id": pid,
            "label": str(pt_cfg.get("label", pid)),
            "hourly_48h": hourly_48h,
            "weekly_gfs": weekly_gfs,
        }

    return locations_out

