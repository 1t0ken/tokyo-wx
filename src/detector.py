"""Snowfall risk detector over Tokyo point and Kanto/Tokyo mesh grids."""
from __future__ import annotations

from datetime import timedelta, timezone
from typing import Any

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from .models import GridSlice, MeshStepEvaluation, ModelSummary, SnowLevel

JST = timezone(timedelta(hours=9))


def classify_snow_level(
    precip_mmh: float,
    t850_c: float,
    t925_c: float,
    rules: dict[str, Any],
) -> SnowLevel:
    """Classify a single point or grid cell into tiered snowfall risk level."""
    p_watch = float(rules.get("precip_watch_mmh", 0.2))
    p_snow = float(rules.get("precip_snow_mmh", 0.3))
    p_heavy = float(rules.get("precip_heavy_mmh", 1.5))

    watch_t850 = float(rules.get("watch_t850_c", -3.0))
    watch_t925 = float(rules.get("watch_t925_c", 0.5))
    snow_t850 = float(rules.get("snow_t850_c", -3.0))
    snow_t925 = float(rules.get("snow_t925_c", 0.0))
    snow_cold_t850 = float(rules.get("snow_cold_t850_c", -4.5))
    heavy_t850 = float(rules.get("heavy_t850_c", -6.0))
    heavy_t925 = float(rules.get("heavy_t925_c", -1.5))

    if np.isnan(precip_mmh) or np.isnan(t850_c) or np.isnan(t925_c):
        return SnowLevel.NONE

    if precip_mmh >= p_heavy and (
        t850_c <= heavy_t850 or (t850_c <= snow_cold_t850 and t925_c <= heavy_t925)
    ):
        return SnowLevel.HEAVY_SNOW

    if precip_mmh >= p_snow and (
        (t850_c <= snow_t850 and t925_c <= snow_t925)
        or (t850_c <= snow_cold_t850 and t925_c <= watch_t925)
    ):
        return SnowLevel.SNOW

    if precip_mmh >= p_watch and (t850_c <= watch_t850 or t925_c <= watch_t925):
        return SnowLevel.WATCH

    return SnowLevel.NONE


def classify_grid(
    precip: np.ndarray,
    t850: np.ndarray,
    t925: np.ndarray,
    rules: dict[str, Any],
) -> np.ndarray:
    """Vectorized snowfall risk classification across a 2D mesh."""
    p_watch = float(rules.get("precip_watch_mmh", 0.2))
    p_snow = float(rules.get("precip_snow_mmh", 0.3))
    p_heavy = float(rules.get("precip_heavy_mmh", 1.5))

    watch_t850 = float(rules.get("watch_t850_c", -3.0))
    watch_t925 = float(rules.get("watch_t925_c", 0.5))
    snow_t850 = float(rules.get("snow_t850_c", -3.0))
    snow_t925 = float(rules.get("snow_t925_c", 0.0))
    snow_cold_t850 = float(rules.get("snow_cold_t850_c", -4.5))
    heavy_t850 = float(rules.get("heavy_t850_c", -6.0))
    heavy_t925 = float(rules.get("heavy_t925_c", -1.5))

    levels = np.zeros_like(precip, dtype=np.int8)

    watch_mask = (precip >= p_watch) & ((t850 <= watch_t850) | (t925 <= watch_t925))
    snow_mask = (precip >= p_snow) & (
        ((t850 <= snow_t850) & (t925 <= snow_t925))
        | ((t850 <= snow_cold_t850) & (t925 <= watch_t925))
    )
    heavy_mask = (precip >= p_heavy) & (
        (t850 <= heavy_t850) | ((t850 <= snow_cold_t850) & (t925 <= heavy_t925))
    )

    levels[watch_mask] = int(SnowLevel.WATCH)
    levels[snow_mask] = int(SnowLevel.SNOW)
    levels[heavy_mask] = int(SnowLevel.HEAVY_SNOW)
    return levels


def interpolate_temp_to_precip_grid(slc: GridSlice) -> tuple[np.ndarray, np.ndarray]:
    """Interpolate 850T and 925T onto the precipitation lat/lon mesh."""
    if (
        slc.precip_lats.shape == slc.temp_lats.shape
        and slc.precip_lons.shape == slc.temp_lons.shape
        and np.allclose(slc.precip_lats, slc.temp_lats)
        and np.allclose(slc.precip_lons, slc.temp_lons)
    ):
        return slc.t850_c, slc.t925_c

    interp_850 = RegularGridInterpolator(
        (slc.temp_lats, slc.temp_lons),
        slc.t850_c,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )
    interp_925 = RegularGridInterpolator(
        (slc.temp_lats, slc.temp_lons),
        slc.t925_c,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )
    lat_grid, lon_grid = np.meshgrid(slc.precip_lats, slc.precip_lons, indexing="ij")
    pts = np.stack([lat_grid.ravel(), lon_grid.ravel()], axis=-1)
    t850_on_p = interp_850(pts).reshape(lat_grid.shape)
    t925_on_p = interp_925(pts).reshape(lat_grid.shape)
    return t850_on_p, t925_on_p


def _box_stats(
    lats: np.ndarray,
    lons: np.ndarray,
    precip: np.ndarray,
    t850: np.ndarray,
    t925: np.ndarray,
    levels: np.ndarray,
    box: dict[str, float],
    fallback_lat: float,
    fallback_lon: float,
) -> tuple[float, float, float, SnowLevel, float]:
    """Compute mesh statistics inside a lat/lon bounding box."""
    lat_idx = np.where((lats >= box["lat_min"]) & (lats <= box["lat_max"]))[0]
    lon_idx = np.where((lons >= box["lon_min"]) & (lons <= box["lon_max"]))[0]

    # For coarser grids (like GFS 0.25°), ensure at least the nearest cell is included
    if len(lat_idx) == 0:
        lat_idx = np.array([int(np.argmin(np.abs(lats - fallback_lat)))])
    if len(lon_idx) == 0:
        lon_idx = np.array([int(np.argmin(np.abs(lons - fallback_lon)))])

    sub_p = precip[np.ix_(lat_idx, lon_idx)]
    sub_850 = t850[np.ix_(lat_idx, lon_idx)]
    sub_925 = t925[np.ix_(lat_idx, lon_idx)]
    sub_lvl = levels[np.ix_(lat_idx, lon_idx)]

    max_p = float(np.nanmax(sub_p))
    min_850 = float(np.nanmin(sub_850))
    min_925 = float(np.nanmin(sub_925))
    max_lvl = SnowLevel(int(np.max(sub_lvl)))
    ratio = float(np.mean(sub_lvl >= int(SnowLevel.WATCH)))
    return max_p, min_850, min_925, max_lvl, ratio


def evaluate_slice(slc: GridSlice, cfg: dict[str, Any]) -> MeshStepEvaluation:
    """Evaluate snowfall risk at Tokyo point and Tokyo meshes for one GridSlice."""
    rules = cfg["snow_detection"]
    pt = cfg["tokyo_point"]
    pt_lat, pt_lon = float(pt["lat"]), float(pt["lon"])

    t850_on_p, t925_on_p = interpolate_temp_to_precip_grid(slc)
    levels_grid = classify_grid(slc.precip_mmh, t850_on_p, t925_on_p, rules)

    # Bilinear interpolation at central Tokyo point
    p_interp = RegularGridInterpolator(
        (slc.precip_lats, slc.precip_lons),
        slc.precip_mmh,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )
    t850_interp = RegularGridInterpolator(
        (slc.temp_lats, slc.temp_lons),
        slc.t850_c,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )
    t925_interp = RegularGridInterpolator(
        (slc.temp_lats, slc.temp_lons),
        slc.t925_c,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )

    query = np.array([[pt_lat, pt_lon]])
    pt_p = float(p_interp(query)[0])
    pt_t850 = float(t850_interp(query)[0])
    pt_t925 = float(t925_interp(query)[0])
    pt_level = classify_snow_level(pt_p, pt_t850, pt_t925, rules)

    def _interp_opt(arr: np.ndarray | None, prefer_precip_grid: bool = False) -> float | None:
        if arr is None:
            return None
        if prefer_precip_grid and arr.shape == (len(slc.precip_lats), len(slc.precip_lons)):
            g_lats, g_lons = slc.precip_lats, slc.precip_lons
        else:
            g_lats, g_lons = slc.temp_lats, slc.temp_lons
        fn = RegularGridInterpolator(
            (g_lats, g_lons), arr, method="linear", bounds_error=False, fill_value=None
        )
        v = float(fn(query)[0])
        return None if np.isnan(v) else v

    pt_rh925 = _interp_opt(slc.rh925_pct, prefer_precip_grid=False)
    pt_u10 = _interp_opt(slc.u10_ms, prefer_precip_grid=True)
    pt_v10 = _interp_opt(slc.v10_ms, prefer_precip_grid=True)
    pt_t2m = _interp_opt(slc.t2m_c, prefer_precip_grid=True)
    pt_tmax = _interp_opt(slc.tmax_c, prefer_precip_grid=True)
    pt_tmin = _interp_opt(slc.tmin_c, prefer_precip_grid=True)
    pt_tcdc = _interp_opt(slc.tcdc_pct, prefer_precip_grid=True)
    pt_rh2m = _interp_opt(slc.rh2m_pct, prefer_precip_grid=True)
    pt_prmsl = _interp_opt(slc.prmsl_hpa, prefer_precip_grid=True)

    wards_box = cfg["tokyo_mesh"]["central_23wards"]
    all_box = cfg["tokyo_mesh"]["tokyo_all"]

    w_p, w_850, w_925, w_lvl, w_ratio = _box_stats(
        slc.precip_lats, slc.precip_lons, slc.precip_mmh, t850_on_p, t925_on_p,
        levels_grid, wards_box, pt_lat, pt_lon,
    )
    a_p, a_850, a_925, a_lvl, a_ratio = _box_stats(
        slc.precip_lats, slc.precip_lons, slc.precip_mmh, t850_on_p, t925_on_p,
        levels_grid, all_box, pt_lat, pt_lon,
    )

    # Build human-readable diagnostic reason
    reasons: list[str] = []
    if w_lvl >= SnowLevel.WATCH:
        reasons.append(
            f"23区メッシュ {w_lvl.label_ja} (最大降水 {w_p:.1f}mm/h, 最低850T {w_850:.1f}℃, 最低925T {w_925:.1f}℃)"
        )
    elif a_lvl >= SnowLevel.WATCH:
        reasons.append(
            f"多摩等東京都メッシュ {a_lvl.label_ja} (最大降水 {a_p:.1f}mm/h, 最低850T {a_850:.1f}℃, 最低925T {a_925:.1f}℃)"
        )
    else:
        if pt_p >= float(rules.get("precip_watch_mmh", 0.2)):
            reasons.append(
                f"降水あり ({pt_p:.1f}mm/h) だが高温 (850T {pt_t850:.1f}℃, 925T {pt_t925:.1f}℃) → 雨予想"
            )
        elif pt_t850 <= float(rules.get("watch_t850_c", -3.0)) or pt_t925 <= float(rules.get("watch_t925_c", 0.5)):
            reasons.append(
                f"寒気あり (850T {pt_t850:.1f}℃, 925T {pt_t925:.1f}℃) だが降水なし ({pt_p:.2f}mm/h)"
            )
        else:
            reasons.append(
                f"降水なし・気温高め (降水 {pt_p:.2f}mm/h, 850T {pt_t850:.1f}℃, 925T {pt_t925:.1f}℃)"
            )

    return MeshStepEvaluation(
        valid_utc=slc.valid_utc,
        lead_hours=slc.lead_hours,
        tokyo_precip_mmh=pt_p,
        tokyo_t850_c=pt_t850,
        tokyo_t925_c=pt_t925,
        tokyo_level=pt_level,
        wards_max_precip_mmh=w_p,
        wards_min_t850_c=w_850,
        wards_min_t925_c=w_925,
        wards_max_level=w_lvl,
        wards_snow_grid_ratio=w_ratio,
        all_tokyo_max_precip_mmh=a_p,
        all_tokyo_min_t850_c=a_850,
        all_tokyo_min_t925_c=a_925,
        all_tokyo_max_level=a_lvl,
        all_tokyo_snow_grid_ratio=a_ratio,
        tokyo_rh925_pct=pt_rh925,
        tokyo_u10_ms=pt_u10,
        tokyo_v10_ms=pt_v10,
        tokyo_t2m_c=pt_t2m,
        tokyo_tmax_c=pt_tmax,
        tokyo_tmin_c=pt_tmin,
        tokyo_tcdc_pct=pt_tcdc,
        tokyo_rh2m_pct=pt_rh2m,
        tokyo_prmsl_hpa=pt_prmsl,
        spliced_from_cycle=slc.spliced_from_cycle,
        reason="; ".join(reasons),
    )


def compute_cross_model_consensus(summaries: dict[str, ModelSummary]) -> dict[str, Any]:
    """Compare GFS and MSM forecasts at overlapping valid times for consensus snowfall risk."""
    by_valid: dict[str, dict[str, MeshStepEvaluation]] = {}
    for model_name, summary in summaries.items():
        for step in summary.steps:
            key = step.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
            by_valid.setdefault(key, {})[model_name] = step

    agreed_snow_times: list[dict[str, Any]] = []
    single_model_snow_times: list[dict[str, Any]] = []
    max_consensus_level = SnowLevel.NONE
    max_any_level = SnowLevel.NONE

    for valid_iso in sorted(by_valid.keys()):
        entries = by_valid[valid_iso]
        levels_wards = {m: int(s.wards_max_level) for m, s in entries.items()}
        levels_all = {m: int(s.all_tokyo_max_level) for m, s in entries.items()}
        any_lvl = SnowLevel(max(levels_all.values()))
        if any_lvl > max_any_level:
            max_any_level = any_lvl

        if len(entries) >= 2:
            min_lvl = SnowLevel(min(levels_all.values()))
            if min_lvl >= SnowLevel.WATCH:
                if min_lvl > max_consensus_level:
                    max_consensus_level = min_lvl
                agreed_snow_times.append({
                    "valid_utc": valid_iso,
                    "consensus_level": int(min_lvl),
                    "consensus_level_ja": min_lvl.label_ja,
                    "models_wards": levels_wards,
                    "models_all": levels_all,
                })
            elif any_lvl >= SnowLevel.WATCH:
                single_model_snow_times.append({
                    "valid_utc": valid_iso,
                    "max_level": int(any_lvl),
                    "max_level_ja": any_lvl.label_ja,
                    "models_wards": levels_wards,
                    "models_all": levels_all,
                })
        elif any_lvl >= SnowLevel.WATCH:
            single_model_snow_times.append({
                "valid_utc": valid_iso,
                "max_level": int(any_lvl),
                "max_level_ja": any_lvl.label_ja,
                "models_wards": levels_wards,
                "models_all": levels_all,
            })

    return {
        "models_present": sorted(summaries.keys()),
        "max_consensus_level": int(max_consensus_level),
        "max_consensus_ja": max_consensus_level.label_ja,
        "max_any_level": int(max_any_level),
        "max_any_ja": max_any_level.label_ja,
        "agreed_snow_times": agreed_snow_times,
        "single_model_snow_times": single_model_snow_times,
    }


def extract_point_steps(slices: list[GridSlice], lat: float, lon: float) -> list[dict[str, Any]]:
    """Bilinearly extract precip, upper-air temp/RH, 10m wind, and surface forecast fields at (lat, lon)."""
    query = np.array([[float(lat), float(lon)]])
    out: list[dict[str, Any]] = []

    for slc in slices:
        def _interp(arr: np.ndarray | None, prefer_precip: bool = False) -> float | None:
            if arr is None:
                return None
            if prefer_precip and arr.shape == (len(slc.precip_lats), len(slc.precip_lons)):
                glats, glons = slc.precip_lats, slc.precip_lons
            else:
                glats, glons = slc.temp_lats, slc.temp_lons
            fn = RegularGridInterpolator(
                (glats, glons), arr, method="linear", bounds_error=False, fill_value=None
            )
            v = float(fn(query)[0])
            return None if np.isnan(v) else v

        row: dict[str, Any] = {
            "valid_utc": slc.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "lead_hours": int(slc.lead_hours),
            "precip_mmh": round(max(0.0, _interp(slc.precip_mmh, prefer_precip=True) or 0.0), 3),
            "t850_c": round(_interp(slc.t850_c) or 0.0, 2),
            "t925_c": round(_interp(slc.t925_c) or 0.0, 2),
        }
        rh9 = _interp(slc.rh925_pct)
        u10 = _interp(slc.u10_ms, prefer_precip=True)
        v10 = _interp(slc.v10_ms, prefer_precip=True)
        t2m = _interp(slc.t2m_c, prefer_precip=True)
        tmax = _interp(slc.tmax_c, prefer_precip=True)
        tmin = _interp(slc.tmin_c, prefer_precip=True)
        tcdc = _interp(slc.tcdc_pct, prefer_precip=True)
        rh2m = _interp(slc.rh2m_pct, prefer_precip=True)
        prmsl = _interp(slc.prmsl_hpa, prefer_precip=True)
        if rh9 is not None:
            row["rh925_pct"] = round(rh9, 1)
        if u10 is not None:
            row["u10_ms"] = round(u10, 2)
        if v10 is not None:
            row["v10_ms"] = round(v10, 2)
        if t2m is not None:
            row["t2m_c"] = round(t2m, 1)
        if tmax is not None:
            row["tmax_c"] = round(tmax, 1)
        if tmin is not None:
            row["tmin_c"] = round(tmin, 1)
        if tcdc is not None:
            row["tcdc_pct"] = round(tcdc, 1)
        if rh2m is not None:
            row["rh2m_pct"] = round(rh2m, 1)
        if prmsl is not None:
            row["prmsl_hpa"] = round(prmsl, 1)
        out.append(row)

    return out
