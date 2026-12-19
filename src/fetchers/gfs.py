"""NOAA GFS 0.25° GRIB2 fetcher using AWS Open Data S3 .idx byte-range requests."""
from __future__ import annotations

import logging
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


def _gfs_urls(base_url: str, cycle_utc: datetime, fhr: int) -> tuple[str, str]:
    ymd = cycle_utc.strftime("%Y%m%d")
    hh = cycle_utc.strftime("%H")
    grib_url = f"{base_url}/gfs.{ymd}/{hh}/atmos/gfs.t{hh}z.pgrb2.0p25.f{fhr:03d}"
    return grib_url, f"{grib_url}.idx"


def find_latest_gfs_cycle(cfg: dict[str, Any]) -> datetime:
    """Find the most recent GFS 0.25° cycle that has complete 0..horizon_hours data."""
    gfs_cfg = cfg["sources"]["gfs"]
    base_url = gfs_cfg["aws_base_url"].rstrip("/")
    horizon = int(cfg["forecast"]["horizon_hours"])
    lookback = int(gfs_cfg.get("lookback_cycles", 4))
    timeout = int(gfs_cfg.get("timeout_sec", 30))

    now = datetime.now(timezone.utc)
    base_hour = (now.hour // 6) * 6
    candidate = now.replace(hour=base_hour, minute=0, second=0, microsecond=0)

    for _ in range(lookback + 2):
        _, idx_url = _gfs_urls(base_url, candidate, horizon)
        try:
            resp = requests.head(idx_url, timeout=timeout)
            if resp.status_code == 200:
                logger.info("Found latest complete GFS cycle: %s", candidate.strftime("%Y-%m-%d %HZ"))
                return candidate
        except requests.RequestException as exc:
            logger.debug("GFS HEAD failed for %s: %s", candidate, exc)
        candidate -= timedelta(hours=6)

    raise RuntimeError("Could not find an available GFS cycle on AWS Open Data S3")


def _parse_idx_ranges(idx_text: str, fhr: int) -> dict[str, tuple[int, int | None]]:
    """Parse .idx lines and return byte ranges for TMP 850, TMP 925, and precip."""
    entries: list[tuple[int, str]] = []
    for line in idx_text.splitlines():
        parts = line.split(":")
        if len(parts) >= 6:
            try:
                offset = int(parts[1])
                entries.append((offset, line))
            except ValueError:
                continue

    if fhr == 0:
        precip_pattern = ":PRATE:surface:anl:"
    elif fhr % 6 == 3:
        precip_pattern = f":APCP:surface:{fhr - 3}-{fhr} hour acc fcst:"
    else:
        precip_pattern = f":APCP:surface:{fhr - 6}-{fhr} hour acc fcst:"

    targets = {
        "t850": ":TMP:850 mb:",
        "t925": ":TMP:925 mb:",
        "rh925": ":RH:925 mb:",
        "u10": ":UGRD:10 m above ground:",
        "v10": ":VGRD:10 m above ground:",
        "precip": precip_pattern,
        "t2m": ":TMP:2 m above ground:",
    }
    if fhr > 0:
        targets["tmax"] = ":TMAX:2 m above ground:"
        targets["tmin"] = ":TMIN:2 m above ground:"

    ranges: dict[str, tuple[int, int | None]] = {}

    for i, (start, line) in enumerate(entries):
        end = entries[i + 1][0] - 1 if i + 1 < len(entries) else None
        for key, pat in targets.items():
            if key not in ranges and pat in line:
                ranges[key] = (start, end)
        # Prefer interval-averaged TCDC when fhr > 0, fallback to instantaneous
        if ":TCDC:entire atmosphere:" in line:
            if fhr > 0 and "ave fcst" in line:
                ranges["tcdc"] = (start, end)
            elif "tcdc" not in ranges:
                ranges["tcdc"] = (start, end)

    # Fallback if exact APCP interval missing (e.g. instantaneous PRATE)
    if "precip" not in ranges:
        for i, (start, line) in enumerate(entries):
            if ":PRATE:surface:" in line and "ave" not in line:
                end = entries[i + 1][0] - 1 if i + 1 < len(entries) else None
                ranges["precip_prate"] = (start, end)
                break

    return ranges


def _decode_single_grib_crop(
    raw_bytes: bytes,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode one single-field GRIB2 byte buffer and crop to ascending lat/lon domain."""
    with tempfile.NamedTemporaryFile(suffix=".grib2") as tmp:
        tmp.write(raw_bytes)
        tmp.flush()
        with open(tmp.name, "rb") as f:
            gid = eccodes.codes_grib_new_from_file(f)
            if gid is None:
                raise ValueError("Failed to decode GRIB2 byte slice")
            try:
                ni = int(eccodes.codes_get(gid, "Ni"))
                nj = int(eccodes.codes_get(gid, "Nj"))
                lat1 = float(eccodes.codes_get(gid, "latitudeOfFirstGridPointInDegrees"))
                lat2 = float(eccodes.codes_get(gid, "latitudeOfLastGridPointInDegrees"))
                lon1 = float(eccodes.codes_get(gid, "longitudeOfFirstGridPointInDegrees"))
                lon2 = float(eccodes.codes_get(gid, "longitudeOfLastGridPointInDegrees"))
                values = eccodes.codes_get_values(gid).reshape((nj, ni))
            finally:
                eccodes.codes_release(gid)

    lats = np.linspace(lat1, lat2, nj)
    lons = np.linspace(lon1, lon2, ni)

    # Ensure ascending order
    if lats[0] > lats[-1]:
        lats = lats[::-1]
        values = values[::-1, :]
    if lons[0] > lons[-1]:
        lons = lons[::-1]
        values = values[:, ::-1]

    lat_mask = (lats >= lat_min) & (lats <= lat_max)
    lon_mask = (lons >= lon_min) & (lons <= lon_max)

    return lats[lat_mask].copy(), lons[lon_mask].copy(), values[np.ix_(lat_mask, lon_mask)].copy()


def _fetch_gfs_step(
    base_url: str,
    cycle_utc: datetime,
    fhr: int,
    bounds: tuple[float, float, float, float],
    timeout: int,
) -> dict[str, Any]:
    """Fetch TMP 850/925, RH 925, 10m U/V wind, precip, and surface T2m/Tmax/Tmin/TCDC."""
    grib_url, idx_url = _gfs_urls(base_url, cycle_utc, fhr)
    session = requests.Session()
    idx_resp = session.get(idx_url, timeout=timeout)
    idx_resp.raise_for_status()
    ranges = _parse_idx_ranges(idx_resp.text, fhr)

    lat_min, lat_max, lon_min, lon_max = bounds
    out: dict[str, Any] = {"fhr": fhr, "precip_kind": "apcp"}

    for key in ("t850", "t925", "rh925", "u10", "v10", "precip", "precip_prate", "t2m", "tmax", "tmin", "tcdc"):
        if key not in ranges:
            continue
        start, end = ranges[key]
        byte_range = f"bytes={start}-{end}" if end is not None else f"bytes={start}-"
        resp = session.get(grib_url, headers={"Range": byte_range}, timeout=timeout)
        resp.raise_for_status()
        lats, lons, arr = _decode_single_grib_crop(resp.content, lat_min, lat_max, lon_min, lon_max)
        out["lats"] = lats
        out["lons"] = lons
        if key in ("t850", "t925", "t2m", "tmax", "tmin"):
            out[key] = arr - 273.15
        elif key in ("rh925", "tcdc"):
            out[key] = np.clip(arr, 0.0, 100.0)
        elif key in ("u10", "v10"):
            out[key] = arr
        elif key == "precip":
            out["precip_raw"] = arr
            out["precip_kind"] = "prate" if fhr == 0 else "apcp"
        elif key == "precip_prate":
            out["precip_raw"] = arr
            out["precip_kind"] = "prate"

    return out


def fetch_gfs_slices(cycle_utc: datetime, cfg: dict[str, Any], use_cache: bool = True) -> list[GridSlice]:
    """Fetch 0..horizon_hours GFS slices (3-hourly to 48h, 6-hourly beyond 48h)."""
    gfs_cfg = cfg["sources"]["gfs"]
    base_url = gfs_cfg["aws_base_url"].rstrip("/")
    timeout = int(gfs_cfg.get("timeout_sec", 30))
    horizon = int(cfg["forecast"]["horizon_hours"])
    short_cutoff = min(horizon, int(cfg["forecast"].get("msm_horizon_hours", 48)))
    step_short = int(cfg["forecast"].get("step_hours", 3))
    step_ext = int(cfg["forecast"].get("extended_step_hours", 6))
    region = cfg["map_region"]
    # Add 1° margin so isotherms render smoothly right up to the map frame
    bounds = (
        float(region["lat_min"]) - 1.0,
        float(region["lat_max"]) + 1.0,
        float(region["lon_min"]) - 1.0,
        float(region["lon_max"]) + 1.0,
    )

    cycle_id = cycle_utc.strftime("%Y%m%d_%H%MZ")
    cache_dir = Path(cfg["paths"]["data_dir"]) / "cache" / "gfs"
    cache_file = cache_dir / f"{cycle_id}_h{horizon}_s{step_short}_{step_ext}_v3.npz"

    if use_cache and cache_file.exists():
        logger.info("Loading cached GFS slices from %s", cache_file)
        return _load_cached_slices(cache_file, cycle_utc)

    fhrs = list(range(0, short_cutoff + 1, step_short))
    if horizon > short_cutoff:
        first_ext = ((short_cutoff // step_ext) + 1) * step_ext
        fhrs.extend(range(first_ext, horizon + 1, step_ext))

    raw_steps: dict[int, dict[str, Any]] = {}

    logger.info("Fetching GFS %s (%d steps up to +%dh via S3 byte-range)...", cycle_id, len(fhrs), horizon)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(_fetch_gfs_step, base_url, cycle_utc, fhr, bounds, timeout): fhr
            for fhr in fhrs
        }
        for fut in as_completed(futures):
            fhr = futures[fut]
            raw_steps[fhr] = fut.result()

    # Convert GFS APCP/PRATE into exact mm/h (3h mean within 48h, 6h mean beyond 48h)
    slices: list[GridSlice] = []
    prev_3h_acc: np.ndarray | None = None

    for fhr in fhrs:
        d = raw_steps[fhr]
        lats = d["lats"]
        lons = d["lons"]
        t850 = d["t850"]
        t925 = d["t925"]
        rh925 = d.get("rh925")
        u10 = d.get("u10")
        v10 = d.get("v10")
        raw_p = d["precip_raw"]
        kind = d["precip_kind"]
        t2m = d.get("t2m")
        tmax = d.get("tmax", t2m)
        tmin = d.get("tmin", t2m)
        tcdc = d.get("tcdc")

        if kind == "prate":
            precip_mmh = np.maximum(0.0, raw_p * 3600.0)
            prev_3h_acc = None
            note = "PRATE instantaneous (mm/h)"
        elif fhr > short_cutoff:
            # 6-hourly extended steps directly have exact 6-hour accumulation buckets
            precip_mmh = np.maximum(0.0, raw_p) / 6.0
            prev_3h_acc = None
            note = f"APCP {fhr-6}-{fhr}h mean (mm/h)"
        elif fhr % 6 == 3:
            prev_3h_acc = np.maximum(0.0, raw_p)
            precip_mmh = prev_3h_acc / 3.0
            note = f"APCP {fhr-3}-{fhr}h mean (mm/h)"
        else:
            if prev_3h_acc is not None:
                diff_3h = np.maximum(0.0, raw_p - prev_3h_acc)
                precip_mmh = diff_3h / 3.0
                note = f"APCP {fhr-3}-{fhr}h diff mean (mm/h)"
            else:
                precip_mmh = np.maximum(0.0, raw_p) / 6.0
                note = f"APCP {fhr-6}-{fhr}h mean (mm/h)"
            prev_3h_acc = None

        slices.append(
            GridSlice(
                model="gfs",
                cycle_utc=cycle_utc,
                valid_utc=cycle_utc + timedelta(hours=fhr),
                lead_hours=fhr,
                precip_lats=lats,
                precip_lons=lons,
                precip_mmh=precip_mmh.astype(np.float32),
                temp_lats=lats,
                temp_lons=lons,
                t850_c=t850.astype(np.float32),
                t925_c=t925.astype(np.float32),
                rh925_pct=rh925.astype(np.float32) if rh925 is not None else None,
                u10_ms=u10.astype(np.float32) if u10 is not None else None,
                v10_ms=v10.astype(np.float32) if v10 is not None else None,
                t2m_c=t2m.astype(np.float32) if t2m is not None else None,
                tmax_c=tmax.astype(np.float32) if tmax is not None else None,
                tmin_c=tmin.astype(np.float32) if tmin is not None else None,
                tcdc_pct=tcdc.astype(np.float32) if tcdc is not None else None,
                precip_note=note,
            )
        )

    _save_cached_slices(cache_file, slices)
    return slices


def _save_cached_slices(cache_file: Path, slices: list[GridSlice]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    nan_like = np.full_like(slices[0].t850_c, np.nan, dtype=np.float32)
    np.savez_compressed(
        cache_file,
        lead_hours=np.array([s.lead_hours for s in slices], dtype=np.int32),
        lats=slices[0].precip_lats,
        lons=slices[0].precip_lons,
        precip=np.stack([s.precip_mmh for s in slices], axis=0),
        t850=np.stack([s.t850_c for s in slices], axis=0),
        t925=np.stack([s.t925_c for s in slices], axis=0),
        rh925=np.stack([s.rh925_pct if s.rh925_pct is not None else nan_like for s in slices], axis=0),
        u10=np.stack([s.u10_ms if s.u10_ms is not None else nan_like for s in slices], axis=0),
        v10=np.stack([s.v10_ms if s.v10_ms is not None else nan_like for s in slices], axis=0),
        t2m=np.stack([s.t2m_c if s.t2m_c is not None else nan_like for s in slices], axis=0),
        tmax=np.stack([s.tmax_c if s.tmax_c is not None else nan_like for s in slices], axis=0),
        tmin=np.stack([s.tmin_c if s.tmin_c is not None else nan_like for s in slices], axis=0),
        tcdc=np.stack([s.tcdc_pct if s.tcdc_pct is not None else nan_like for s in slices], axis=0),
    )


def _load_cached_slices(cache_file: Path, cycle_utc: datetime) -> list[GridSlice]:
    z = np.load(cache_file)
    lats = z["lats"]
    lons = z["lons"]
    has_sfc = "t2m" in z
    has_mw = "rh925" in z
    slices: list[GridSlice] = []
    for idx, fhr in enumerate(z["lead_hours"]):
        fhr_int = int(fhr)
        rh925 = z["rh925"][idx] if has_mw and not np.all(np.isnan(z["rh925"][idx])) else None
        u10 = z["u10"][idx] if has_mw and not np.all(np.isnan(z["u10"][idx])) else None
        v10 = z["v10"][idx] if has_mw and not np.all(np.isnan(z["v10"][idx])) else None
        t2m = z["t2m"][idx] if has_sfc and not np.all(np.isnan(z["t2m"][idx])) else None
        tmax = z["tmax"][idx] if has_sfc and not np.all(np.isnan(z["tmax"][idx])) else None
        tmin = z["tmin"][idx] if has_sfc and not np.all(np.isnan(z["tmin"][idx])) else None
        tcdc = z["tcdc"][idx] if has_sfc and not np.all(np.isnan(z["tcdc"][idx])) else None
        slices.append(
            GridSlice(
                model="gfs",
                cycle_utc=cycle_utc,
                valid_utc=cycle_utc + timedelta(hours=fhr_int),
                lead_hours=fhr_int,
                precip_lats=lats,
                precip_lons=lons,
                precip_mmh=z["precip"][idx],
                temp_lats=lats,
                temp_lons=lons,
                t850_c=z["t850"][idx],
                t925_c=z["t925"][idx],
                rh925_pct=rh925,
                u10_ms=u10,
                v10_ms=v10,
                t2m_c=t2m,
                tmax_c=tmax,
                tmin_c=tmin,
                tcdc_pct=tcdc,
                precip_note=f"cached GFS {'6h' if fhr_int > 48 else '3h'} mean (mm/h)",
            )
        )
    return slices
