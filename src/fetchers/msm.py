"""JMA MSM (Meso-Scale Model) GRIB2 fetcher via Kyoto University RISH archive."""
from __future__ import annotations

import logging
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import eccodes
import numpy as np
import requests

from ..models import GridSlice

logger = logging.getLogger(__name__)

# Required file tags for 39h (all cycles) and 51h (00Z/12Z extended cycles)
PALL_39H = ("FH00-15", "FH18-33", "FH36-39")
SURF_39H = ("FH00-15", "FH16-33", "FH34-39")
PALL_51H = ("FH00-15", "FH18-33", "FH36-39", "FH42-51")
SURF_51H = ("FH00-15", "FH16-33", "FH34-39", "FH40-51")

_FILE_RE = re.compile(
    r"Z__C_RJTD_(\d{14})_MSM_GPV_Rjp_(L-pall|Lsurf)_(FH\d{2}-\d{2})_grib2\.bin"
)


def _list_rish_day_files(base_url: str, day_utc: datetime, timeout: int) -> dict[str, set[tuple[str, str]]]:
    """List available MSM GRIB2 files for one UTC date on RISH server."""
    url = f"{base_url}/{day_utc.strftime('%Y/%m/%d')}/"
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        return {}
    found: dict[str, set[tuple[str, str]]] = {}
    for m in _FILE_RE.finditer(resp.text):
        ts, level_grp, fh_tag = m.group(1), m.group(2), m.group(3)
        found.setdefault(ts, set()).add((level_grp, fh_tag))
    return found


def _has_tags(tags: set[tuple[str, str]], pall_req: tuple[str, ...], surf_req: tuple[str, ...]) -> bool:
    return all(("L-pall", t) in tags for t in pall_req) and all(("Lsurf", t) in tags for t in surf_req)


def find_latest_msm_cycle(cfg: dict[str, Any]) -> tuple[datetime, datetime | None]:
    """
    Find the latest complete MSM cycle (>=39h) and, if needed for 48h coverage,
    the latest 00Z/12Z extended cycle (>=51h) to splice FH42..FH48.
    Returns (latest_cycle_utc, splice_cycle_utc_or_None).
    """
    msm_cfg = cfg["sources"]["msm"]
    base_url = msm_cfg["rish_base_url"].rstrip("/")
    timeout = int(msm_cfg.get("timeout_sec", 45))
    splice_enabled = bool(msm_cfg.get("splice_to_48h", True))
    horizon = int(cfg["forecast"].get("msm_horizon_hours", 48))

    now = datetime.now(timezone.utc)
    all_cycles: dict[str, set[tuple[str, str]]] = {}
    for delta_days in (0, 1):
        day = now - timedelta(days=delta_days)
        try:
            day_map = _list_rish_day_files(base_url, day, timeout)
            all_cycles.update(day_map)
        except requests.RequestException as exc:
            logger.warning("RISH directory listing failed for %s: %s", day.strftime("%Y-%m-%d"), exc)

    if not all_cycles:
        raise RuntimeError("No MSM GRIB2 files found on Kyoto University RISH server")

    sorted_ts = sorted(all_cycles.keys(), reverse=True)
    latest_cycle: datetime | None = None
    latest_has_51h = False
    latest_extended: datetime | None = None

    for ts in sorted_ts:
        tags = all_cycles[ts]
        dt = datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        has_51 = _has_tags(tags, PALL_51H, SURF_51H)
        has_39 = _has_tags(tags, PALL_39H, SURF_39H)
        if latest_cycle is None and has_39:
            latest_cycle = dt
            latest_has_51h = has_51
        if latest_extended is None and has_51:
            latest_extended = dt
        if latest_cycle is not None and (latest_has_51h or latest_extended is not None):
            break

    if latest_cycle is None:
        raise RuntimeError("Could not find a complete (>=39h) MSM cycle on RISH")

    splice_cycle: datetime | None = None
    if horizon > 39 and not latest_has_51h and splice_enabled and latest_extended is not None:
        splice_cycle = latest_extended
        logger.info(
            "Latest MSM cycle is %s (39h); will splice >39h from %s (78h run)",
            latest_cycle.strftime("%Y-%m-%d %HZ"),
            splice_cycle.strftime("%Y-%m-%d %HZ"),
        )
    else:
        logger.info(
            "Latest MSM cycle is %s (%s)",
            latest_cycle.strftime("%Y-%m-%d %HZ"),
            "78h run" if latest_has_51h else "39h run",
        )
    return latest_cycle, splice_cycle


def _msm_url(base_url: str, cycle_utc: datetime, level_grp: str, fh_tag: str) -> str:
    ymd = cycle_utc.strftime("%Y/%m/%d")
    ts = cycle_utc.strftime("%Y%m%d%H%M%S")
    return f"{base_url}/{ymd}/Z__C_RJTD_{ts}_MSM_GPV_Rjp_{level_grp}_{fh_tag}_grib2.bin"


def _download_and_parse_msm_file(
    url: str,
    level_grp: str,
    bounds: tuple[float, float, float, float],
    timeout: int,
) -> dict[str, Any]:
    """Download one MSM GRIB2 file, decode target variables, and crop to Kanto domain."""
    eccodes.codes_grib_multi_support_on()
    lat_min, lat_max, lon_min, lon_max = bounds

    logger.info("Downloading MSM %s", url.split("/")[-1])
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()

    result: dict[str, Any] = {
        "lats": None,
        "lons": None,
        "t850": {},   # step_hr (int) -> 2D °C
        "t925": {},   # step_hr (int) -> 2D °C
        "rh925": {},  # step_hr (int) -> 2D %
        "r1h": {},    # end_hr (int)  -> 2D mm (1h accumulation)
        "u10": {},    # step_hr (int) -> 2D m/s
        "v10": {},    # step_hr (int) -> 2D m/s
        "t2m": {},    # step_hr (int) -> 2D °C
        "rh2m": {},   # step_hr (int) -> 2D %
        "prmsl": {},  # step_hr (int) -> 2D hPa
        "tcdc": {},   # step_hr (int) -> 2D % (total cloud cover)
    }

    with tempfile.NamedTemporaryFile(suffix=".grib2") as tmp:
        tmp.write(resp.content)
        tmp.flush()
        with open(tmp.name, "rb") as f:
            while True:
                gid = eccodes.codes_grib_new_from_file(f)
                if gid is None:
                    break
                try:
                    pcat = int(eccodes.codes_get(gid, "parameterCategory"))
                    pnum = int(eccodes.codes_get(gid, "parameterNumber"))
                    lvl_type = str(eccodes.codes_get(gid, "typeOfLevel"))
                    lvl = int(eccodes.codes_get(gid, "level"))
                    step_str = str(eccodes.codes_get(gid, "stepRange"))

                    want_kind: str | None = None
                    step_key: int | None = None

                    if level_grp == "L-pall" and lvl_type == "isobaricInhPa":
                        if pcat == 0 and pnum == 0 and lvl == 850:
                            want_kind = "t850"
                            step_key = int(step_str.split("-")[-1])
                        elif pcat == 0 and pnum == 0 and lvl == 925:
                            want_kind = "t925"
                            step_key = int(step_str.split("-")[-1])
                        elif pcat == 1 and pnum == 1 and lvl == 925:
                            want_kind = "rh925"
                            step_key = int(step_str.split("-")[-1])
                    elif level_grp == "Lsurf":
                        if lvl_type == "surface" and pcat == 1 and pnum == 8:
                            # 1-hour total precipitation (stepRange like "0-1", "1-2", ...)
                            want_kind = "r1h"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "heightAboveGround" and lvl == 10 and pcat == 2 and pnum == 2:
                            want_kind = "u10"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "heightAboveGround" and lvl == 10 and pcat == 2 and pnum == 3:
                            want_kind = "v10"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "heightAboveGround" and lvl == 2 and pcat == 0 and pnum == 0:
                            want_kind = "t2m"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "heightAboveGround" and lvl == 2 and pcat == 1 and pnum == 1:
                            want_kind = "rh2m"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "meanSea" and pcat == 3 and pnum == 1:
                            want_kind = "prmsl"
                            step_key = int(step_str.split("-")[-1])
                        elif lvl_type == "surface" and pcat == 6 and pnum == 1:
                            # Total cloud cover (shortName is "unknown" in ecCodes for JMA MSM)
                            want_kind = "tcdc"
                            step_key = int(step_str.split("-")[-1])

                    if want_kind is not None and step_key is not None:
                        ni = int(eccodes.codes_get(gid, "Ni"))
                        nj = int(eccodes.codes_get(gid, "Nj"))
                        lat1 = float(eccodes.codes_get(gid, "latitudeOfFirstGridPointInDegrees"))
                        lat2 = float(eccodes.codes_get(gid, "latitudeOfLastGridPointInDegrees"))
                        lon1 = float(eccodes.codes_get(gid, "longitudeOfFirstGridPointInDegrees"))
                        lon2 = float(eccodes.codes_get(gid, "longitudeOfLastGridPointInDegrees"))
                        vals = eccodes.codes_get_values(gid).reshape((nj, ni))

                        lats = np.linspace(lat1, lat2, nj)
                        lons = np.linspace(lon1, lon2, ni)
                        if lats[0] > lats[-1]:
                            lats = lats[::-1]
                            vals = vals[::-1, :]
                        if lons[0] > lons[-1]:
                            lons = lons[::-1]
                            vals = vals[:, ::-1]

                        lat_mask = (lats >= lat_min) & (lats <= lat_max)
                        lon_mask = (lons >= lon_min) & (lons <= lon_max)
                        crop = vals[np.ix_(lat_mask, lon_mask)].copy()

                        if result["lats"] is None:
                            result["lats"] = lats[lat_mask].copy()
                            result["lons"] = lons[lon_mask].copy()

                        if want_kind in ("t850", "t925", "t2m"):
                            result[want_kind][step_key] = (crop - 273.15).astype(np.float32)
                        elif want_kind in ("rh925", "rh2m", "tcdc"):
                            result[want_kind][step_key] = np.clip(crop, 0.0, 100.0).astype(np.float32)
                        elif want_kind == "prmsl":
                            result["prmsl"][step_key] = (crop / 100.0).astype(np.float32)
                        elif want_kind == "r1h":
                            result["r1h"][step_key] = np.maximum(0.0, crop).astype(np.float32)
                        else:
                            result[want_kind][step_key] = crop.astype(np.float32)
                finally:
                    eccodes.codes_release(gid)

    return result


def _fetch_single_msm_run(
    cycle_utc: datetime,
    pall_tags: tuple[str, ...],
    surf_tags: tuple[str, ...],
    base_url: str,
    bounds: tuple[float, float, float, float],
    timeout: int,
) -> dict[str, Any]:
    """Download and merge L-pall and Lsurf files for one MSM cycle."""
    jobs: list[tuple[str, str]] = []
    for t in pall_tags:
        jobs.append(("L-pall", _msm_url(base_url, cycle_utc, "L-pall", t)))
    for t in surf_tags:
        jobs.append(("Lsurf", _msm_url(base_url, cycle_utc, "Lsurf", t)))

    merged: dict[str, Any] = {
        "temp_lats": None,
        "temp_lons": None,
        "precip_lats": None,
        "precip_lons": None,
        "t850": {},
        "t925": {},
        "rh925": {},
        "r1h": {},
        "u10": {},
        "v10": {},
        "t2m": {},
        "rh2m": {},
        "prmsl": {},
        "tcdc": {},
    }

    # Keep concurrency polite (3 workers) for Kyoto University academic archive
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {
            pool.submit(_download_and_parse_msm_file, url, grp, bounds, timeout): grp
            for grp, url in jobs
        }
        for fut in as_completed(futs):
            grp = futs[fut]
            res = fut.result()
            if grp == "L-pall":
                if res["lats"] is not None:
                    merged["temp_lats"] = res["lats"]
                    merged["temp_lons"] = res["lons"]
                merged["t850"].update(res["t850"])
                merged["t925"].update(res["t925"])
                merged["rh925"].update(res["rh925"])
            else:
                if res["lats"] is not None:
                    merged["precip_lats"] = res["lats"]
                    merged["precip_lons"] = res["lons"]
                merged["r1h"].update(res["r1h"])
                merged["u10"].update(res["u10"])
                merged["v10"].update(res["v10"])
                merged["t2m"].update(res["t2m"])
                merged["rh2m"].update(res["rh2m"])
                merged["prmsl"].update(res["prmsl"])
                merged["tcdc"].update(res["tcdc"])

    return merged


def _build_3h_precip_rate(r1h: dict[int, np.ndarray], fhr: int) -> tuple[np.ndarray, str]:
    """Compute 3-hour mean precipitation rate (mm/h) ending at fhr (or 0-1h at fhr=0)."""
    if fhr == 0:
        if 1 in r1h:
            return r1h[1], "R1H 0-1h rate (mm/h)"
        sample = next(iter(r1h.values()))
        return np.zeros_like(sample), "no precip at FH00"

    buckets = [r1h[h] for h in (fhr - 2, fhr - 1, fhr) if h in r1h]
    if buckets:
        return (np.mean(buckets, axis=0)).astype(np.float32), f"R1H {fhr-3}-{fhr}h mean (mm/h)"
    sample = next(iter(r1h.values()))
    return np.zeros_like(sample), f"missing R1H at FH{fhr:02d}"


def fetch_msm_slices(
    cycle_utc: datetime,
    cfg: dict[str, Any],
    splice_cycle_utc: datetime | None = None,
    use_cache: bool = True,
) -> list[GridSlice]:
    """Fetch 0..horizon_hours (3-hourly) JMA MSM slices for Kanto, splicing if needed."""
    msm_cfg = cfg["sources"]["msm"]
    base_url = msm_cfg["rish_base_url"].rstrip("/")
    timeout = int(msm_cfg.get("timeout_sec", 45))
    horizon = int(cfg["forecast"].get("msm_horizon_hours", 48))
    step = int(cfg["forecast"].get("step_hours", 3))
    region = cfg["map_region"]
    bounds = (
        float(region["lat_min"]) - 0.5,
        float(region["lat_max"]) + 0.5,
        float(region["lon_min"]) - 0.5,
        float(region["lon_max"]) + 0.5,
    )

    cycle_id = cycle_utc.strftime("%Y%m%d_%H%MZ")
    splice_tag = f"_sp_{splice_cycle_utc.strftime('%H%MZ')}" if splice_cycle_utc else ""
    cache_dir = Path(cfg["paths"]["data_dir"]) / "cache" / "msm"
    cache_file = cache_dir / f"{cycle_id}{splice_tag}_h{horizon}_v5.npz"

    if use_cache and cache_file.exists():
        logger.info("Loading cached MSM slices from %s", cache_file)
        return _load_cached_msm(cache_file, cycle_utc)

    is_extended = cycle_utc.hour in (0, 12) and splice_cycle_utc is None
    if is_extended and horizon > 39:
        pall_tags = PALL_51H
        surf_tags = SURF_51H
    else:
        pall_tags = PALL_39H
        surf_tags = SURF_39H

    primary = _fetch_single_msm_run(cycle_utc, pall_tags, surf_tags, base_url, bounds, timeout)

    spliced_data: dict[str, Any] | None = None
    if splice_cycle_utc is not None and horizon > 39:
        # We only need FH42-51 (and FH36-39 for boundary R1H if offset) from the extended cycle
        spliced_data = _fetch_single_msm_run(
            splice_cycle_utc,
            ("FH36-39", "FH42-51"),
            ("FH34-39", "FH40-51"),
            base_url,
            bounds,
            timeout,
        )

    slices: list[GridSlice] = []
    fhrs = list(range(0, horizon + 1, step))

    for fhr in fhrs:
        valid_utc = cycle_utc + timedelta(hours=fhr)
        if fhr in primary["t850"] and fhr in primary["t925"]:
            precip_mmh, note = _build_3h_precip_rate(primary["r1h"], fhr)
            slices.append(
                GridSlice(
                    model="msm",
                    cycle_utc=cycle_utc,
                    valid_utc=valid_utc,
                    lead_hours=fhr,
                    precip_lats=primary["precip_lats"],
                    precip_lons=primary["precip_lons"],
                    precip_mmh=precip_mmh,
                    temp_lats=primary["temp_lats"],
                    temp_lons=primary["temp_lons"],
                    t850_c=primary["t850"][fhr],
                    t925_c=primary["t925"][fhr],
                    rh925_pct=primary["rh925"].get(fhr),
                    u10_ms=primary["u10"].get(fhr),
                    v10_ms=primary["v10"].get(fhr),
                    t2m_c=primary["t2m"].get(fhr),
                    tcdc_pct=primary["tcdc"].get(fhr),
                    rh2m_pct=primary["rh2m"].get(fhr),
                    prmsl_hpa=primary["prmsl"].get(fhr),
                    spliced_from_cycle=None,
                    precip_note=note,
                )
            )
        elif spliced_data is not None and splice_cycle_utc is not None:
            sp_fhr = int((valid_utc - splice_cycle_utc).total_seconds() // 3600)
            if sp_fhr in spliced_data["t850"] and sp_fhr in spliced_data["t925"]:
                precip_mmh, note = _build_3h_precip_rate(spliced_data["r1h"], sp_fhr)
                sp_cycle_id = splice_cycle_utc.strftime("%Y%m%d_%H%MZ")
                slices.append(
                    GridSlice(
                        model="msm",
                        cycle_utc=cycle_utc,
                        valid_utc=valid_utc,
                        lead_hours=fhr,
                        precip_lats=spliced_data["precip_lats"],
                        precip_lons=spliced_data["precip_lons"],
                        precip_mmh=precip_mmh,
                        temp_lats=spliced_data["temp_lats"],
                        temp_lons=spliced_data["temp_lons"],
                        t850_c=spliced_data["t850"][sp_fhr],
                        t925_c=spliced_data["t925"][sp_fhr],
                        rh925_pct=spliced_data["rh925"].get(sp_fhr),
                        u10_ms=spliced_data["u10"].get(sp_fhr),
                        v10_ms=spliced_data["v10"].get(sp_fhr),
                        t2m_c=spliced_data["t2m"].get(sp_fhr),
                        tcdc_pct=spliced_data["tcdc"].get(sp_fhr),
                        rh2m_pct=spliced_data["rh2m"].get(sp_fhr),
                        prmsl_hpa=spliced_data["prmsl"].get(sp_fhr),
                        spliced_from_cycle=sp_cycle_id,
                        precip_note=f"spliced {sp_cycle_id} +{sp_fhr}h ({note})",
                    )
                )

    if not slices:
        raise RuntimeError(f"No MSM slices decoded for {cycle_id}")

    # Extract exact 1-hour precipitation series (h = 1..horizon) for all watch_points from Lsurf r1h
    from scipy.interpolate import RegularGridInterpolator

    watch_pts = cfg.get("watch_points") or {
        "tokyo": {
            "lat": float(cfg["tokyo_point"]["lat"]),
            "lon": float(cfg["tokyo_point"]["lon"]),
        }
    }
    point_hourly: dict[str, dict[str, float]] = {pid: {} for pid in watch_pts}
    pt_ids = list(watch_pts.keys())
    pt_queries = np.array([[float(watch_pts[pid]["lat"]), float(watch_pts[pid]["lon"])] for pid in pt_ids])

    for h in range(1, horizon + 1):
        vt = cycle_utc + timedelta(hours=h)
        vt_iso = vt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        grid_arr = None
        g_lats = None
        g_lons = None
        if h in primary["r1h"]:
            grid_arr = primary["r1h"][h]
            g_lats, g_lons = primary["precip_lats"], primary["precip_lons"]
        elif spliced_data is not None and splice_cycle_utc is not None:
            sp_h = int((vt - splice_cycle_utc).total_seconds() // 3600)
            if sp_h in spliced_data["r1h"]:
                grid_arr = spliced_data["r1h"][sp_h]
                g_lats, g_lons = spliced_data["precip_lats"], spliced_data["precip_lons"]
        if grid_arr is not None and g_lats is not None and g_lons is not None:
            interp = RegularGridInterpolator(
                (g_lats, g_lons), grid_arr, method="linear", bounds_error=False, fill_value=None
            )
            vals = interp(pt_queries)
            for pid, v in zip(pt_ids, vals):
                point_hourly[pid][vt_iso] = round(max(0.0, float(v)), 2)

    tokyo_hourly = point_hourly.get("tokyo") or next(iter(point_hourly.values()), {})
    slices[0].extra["tokyo_hourly_precip"] = tokyo_hourly
    slices[0].extra["point_hourly_precip"] = point_hourly
    _save_cached_msm(cache_file, slices, tokyo_hourly, point_hourly)
    return slices


def _save_cached_msm(
    cache_file: Path,
    slices: list[GridSlice],
    tokyo_hourly: dict[str, float],
    point_hourly: dict[str, dict[str, float]],
) -> None:
    import json
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    h_keys = sorted(tokyo_hourly.keys())
    h_vals = np.array([tokyo_hourly[k] for k in h_keys], dtype=np.float32)
    nan_temp = np.full_like(slices[0].t925_c, np.nan, dtype=np.float32)
    nan_surf = np.full_like(slices[0].precip_mmh, np.nan, dtype=np.float32)
    np.savez_compressed(
        cache_file,
        lead_hours=np.array([s.lead_hours for s in slices], dtype=np.int32),
        spliced=np.array([s.spliced_from_cycle or "" for s in slices], dtype=object),
        precip_lats=slices[0].precip_lats,
        precip_lons=slices[0].precip_lons,
        temp_lats=slices[0].temp_lats,
        temp_lons=slices[0].temp_lons,
        precip=np.stack([s.precip_mmh for s in slices], axis=0),
        t850=np.stack([s.t850_c for s in slices], axis=0),
        t925=np.stack([s.t925_c for s in slices], axis=0),
        rh925=np.stack([s.rh925_pct if s.rh925_pct is not None else nan_temp for s in slices], axis=0),
        u10=np.stack([s.u10_ms if s.u10_ms is not None else nan_surf for s in slices], axis=0),
        v10=np.stack([s.v10_ms if s.v10_ms is not None else nan_surf for s in slices], axis=0),
        t2m=np.stack([s.t2m_c if s.t2m_c is not None else nan_surf for s in slices], axis=0),
        tcdc=np.stack([s.tcdc_pct if s.tcdc_pct is not None else nan_surf for s in slices], axis=0),
        rh2m=np.stack([s.rh2m_pct if s.rh2m_pct is not None else nan_surf for s in slices], axis=0),
        prmsl=np.stack([s.prmsl_hpa if s.prmsl_hpa is not None else nan_surf for s in slices], axis=0),
        hourly_keys=np.array(h_keys, dtype=object),
        hourly_vals=h_vals,
        point_hourly_json=np.array([json.dumps(point_hourly)], dtype=object),
    )


def _load_cached_msm(cache_file: Path, cycle_utc: datetime) -> list[GridSlice]:
    import json
    z = np.load(cache_file, allow_pickle=True)
    p_lats, p_lons = z["precip_lats"], z["precip_lons"]
    t_lats, t_lons = z["temp_lats"], z["temp_lons"]
    spliced_arr = z["spliced"]
    has_mw = "rh925" in z
    has_surf = "t2m" in z and "tcdc" in z and "rh2m" in z and "prmsl" in z
    slices: list[GridSlice] = []
    for idx, fhr in enumerate(z["lead_hours"]):
        fhr_int = int(fhr)
        sp = str(spliced_arr[idx]) or None
        rh925 = z["rh925"][idx] if has_mw and not np.all(np.isnan(z["rh925"][idx])) else None
        u10 = z["u10"][idx] if has_mw and not np.all(np.isnan(z["u10"][idx])) else None
        v10 = z["v10"][idx] if has_mw and not np.all(np.isnan(z["v10"][idx])) else None
        t2m = z["t2m"][idx] if has_surf and not np.all(np.isnan(z["t2m"][idx])) else None
        tcdc = z["tcdc"][idx] if has_surf and not np.all(np.isnan(z["tcdc"][idx])) else None
        rh2m = z["rh2m"][idx] if has_surf and not np.all(np.isnan(z["rh2m"][idx])) else None
        prmsl = z["prmsl"][idx] if has_surf and not np.all(np.isnan(z["prmsl"][idx])) else None
        slices.append(
            GridSlice(
                model="msm",
                cycle_utc=cycle_utc,
                valid_utc=cycle_utc + timedelta(hours=fhr_int),
                lead_hours=fhr_int,
                precip_lats=p_lats,
                precip_lons=p_lons,
                precip_mmh=z["precip"][idx],
                temp_lats=t_lats,
                temp_lons=t_lons,
                t850_c=z["t850"][idx],
                t925_c=z["t925"][idx],
                rh925_pct=rh925,
                u10_ms=u10,
                v10_ms=v10,
                t2m_c=t2m,
                tcdc_pct=tcdc,
                rh2m_pct=rh2m,
                prmsl_hpa=prmsl,
                spliced_from_cycle=sp,
                precip_note="cached MSM 3h mean (mm/h)",
            )
        )
    if slices and "hourly_keys" in z and "hourly_vals" in z:
        slices[0].extra["tokyo_hourly_precip"] = {
            str(k): round(float(v), 2)
            for k, v in zip(z["hourly_keys"], z["hourly_vals"])
        }
    if slices and "point_hourly_json" in z:
        slices[0].extra["point_hourly_precip"] = json.loads(str(z["point_hourly_json"][0]))
    return slices
