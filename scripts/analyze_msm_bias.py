#!/usr/bin/env python3
"""
Backtest / empirical bias analysis: JMA MSM forecast vs Tokyo (Otemachi 47662) hourly obs.

Selects past Tokyo winter cold-precipitation events (both snow accumulation days and
cold-rain/sleet bust days), downloads the event-day 00Z MSM GRIB2 slices politely from
Kyoto University RISH, pairs them with JMA hourly observations, caches the extracted
table under data/backtest/ (gitignored), and computes:
  - Bias / MAE / RMSE of MSM raw T2m vs current physics proxy (Tw925-based) vs observed T2m
  - Conditional bias & percentiles (p10/p25/p50/p75/p90) of (T_obs - Tw925) and (T_obs - T_msm_2m)
  - Leave-One-Event-Out cross-validated linear MOS model for expected T_obs + spread
  - Probability of T_obs <= 2.0C and T_obs <= 0.5C given precipitation/wind/RH925 regimes
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import eccodes
import numpy as np
import requests
from scipy.interpolate import RegularGridInterpolator

# Allow importing src.* when executed directly
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.snow_depth import wet_bulb_c, tokyo_wind_adjustment_c  # noqa: E402

TOKYO_LAT = 35.69
TOKYO_LON = 139.75
RISH_BASE = "https://database.rish.kyoto-u.ac.jp/arch/jmadata/data/gpv/original"

# Balanced set of 14 Tokyo winter cold-precip events (snow + sleet/rain busts)
DEFAULT_EVENTS = [
    "2022-01-06",  # 10cm snow
    "2022-02-10",  # 2cm snow
    "2022-02-13",  # 0cm bust
    "2022-03-22",  # 0cm cold rain
    "2023-02-10",  # 0cm sleet/snow bust
    "2024-02-05",  # 9cm snow
    "2024-03-05",  # 0cm cold rain
    "2024-03-08",  # 1cm snow
    "2025-01-06",  # 0cm cold rain
    "2025-03-03",  # 0cm cold rain
    "2025-03-04",  # 1cm snow
    "2025-03-05",  # 0cm cold rain
    "2025-03-19",  # 1cm snow
    "2026-12-20",  # 0cm recent event
]


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_tr = False
        self.in_td = False
        self.rows: list[list[str]] = []
        self.cur_row: list[str] = []
        self.cur_cell: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = dict(attrs)
        if tag == "tr" and "mtx" in (d.get("class") or ""):
            self.in_tr = True
            self.cur_row = []
        elif self.in_tr and tag == "td":
            self.in_td = True
            self.cur_cell = []

    def handle_data(self, data: str) -> None:
        if self.in_td:
            self.cur_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self.in_td:
            self.in_td = False
            self.cur_row.append("".join(self.cur_cell).strip())
        elif tag == "tr" and self.in_tr:
            self.in_tr = False
            if self.cur_row:
                self.rows.append(self.cur_row)


def _pfloat(s: str | None) -> float | None:
    if not s:
        return None
    s = re.sub(r"[^0-9.\-]", "", s)
    if not s or s == "-":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fetch_jma_hourly(date_str: str) -> dict[str, dict[str, Any]]:
    """Fetch JMA hourly obs for Tokyo (47662) on YYYY-MM-DD (JST hours 1..24)."""
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    url = (
        f"https://www.data.jma.go.jp/stats/etrn/view/hourly_s1.php"
        f"?prec_no=44&block_no=47662&year={dt.year}&month={dt.month}&day={dt.day}&view="
    )
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    p = _TableParser()
    p.feed(resp.text)

    out: dict[str, dict[str, Any]] = {}
    for tds in p.rows:
        if len(tds) < 14 or not tds[0].isdigit():
            continue
        hr = int(tds[0])
        # JMA hour 24 is 00:00 of the next day (JST)
        obs_jst = dt + timedelta(hours=hr)
        key = obs_jst.strftime("%Y-%m-%d %H:00")
        out[key] = {
            "obs_jst": key,
            "obs_p_mm": _pfloat(tds[3]) or 0.0,
            "obs_t_c": _pfloat(tds[4]),
            "obs_td_c": _pfloat(tds[5]),
            "obs_rh_pct": _pfloat(tds[7]),
            "obs_ws_ms": _pfloat(tds[8]),
            "obs_wdir": tds[9],
            "obs_snow_new_cm": _pfloat(tds[12]) or 0.0,
            "obs_snow_depth_cm": _pfloat(tds[13]) or 0.0,
        }
    return out


def _interp_tokyo(gid: int) -> float:
    """Decode one GRIB2 message and linearly interpolate to Tokyo (35.69, 139.75)."""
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

    # Crop tightly around Tokyo for fast interpolation
    lat_m = (lats >= TOKYO_LAT - 0.5) & (lats <= TOKYO_LAT + 0.5)
    lon_m = (lons >= TOKYO_LON - 0.5) & (lons <= TOKYO_LON + 0.5)
    fn = RegularGridInterpolator(
        (lats[lat_m], lons[lon_m]), vals[np.ix_(lat_m, lon_m)],
        method="linear", bounds_error=False, fill_value=None,
    )
    return float(fn(np.array([[TOKYO_LAT, TOKYO_LON]]))[0])


def fetch_msm_tokyo_00z(date_str: str) -> dict[int, dict[str, float]]:
    """Download 00Z MSM FH00-15 and FH18-33/16-33 for date_str and extract Tokyo point."""
    eccodes.codes_grib_multi_support_on()
    cycle_utc = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    ymd = cycle_utc.strftime("%Y/%m/%d")
    ts = cycle_utc.strftime("%Y%m%d%H%M%S")

    files = [
        ("L-pall", f"{RISH_BASE}/{ymd}/Z__C_RJTD_{ts}_MSM_GPV_Rjp_L-pall_FH00-15_grib2.bin"),
        ("L-pall", f"{RISH_BASE}/{ymd}/Z__C_RJTD_{ts}_MSM_GPV_Rjp_L-pall_FH18-33_grib2.bin"),
        ("Lsurf", f"{RISH_BASE}/{ymd}/Z__C_RJTD_{ts}_MSM_GPV_Rjp_Lsurf_FH00-15_grib2.bin"),
        ("Lsurf", f"{RISH_BASE}/{ymd}/Z__C_RJTD_{ts}_MSM_GPV_Rjp_Lsurf_FH16-33_grib2.bin"),
    ]

    by_fhr: dict[int, dict[str, float]] = {}
    r1h: dict[int, float] = {}

    for grp, url in files:
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        with tempfile.NamedTemporaryFile(suffix=".grib2") as tmp:
            tmp.write(resp.content)
            tmp.flush()
            with open(tmp.name, "rb") as fp:
                while True:
                    gid = eccodes.codes_grib_new_from_file(fp)
                    if gid is None:
                        break
                    try:
                        pcat = int(eccodes.codes_get(gid, "parameterCategory"))
                        pnum = int(eccodes.codes_get(gid, "parameterNumber"))
                        ltype = str(eccodes.codes_get(gid, "typeOfLevel"))
                        lvl = int(eccodes.codes_get(gid, "level"))
                        step_hr = int(str(eccodes.codes_get(gid, "stepRange")).split("-")[-1])

                        if grp == "L-pall" and ltype == "isobaricInhPa":
                            if pcat == 0 and pnum == 0 and lvl == 850:
                                by_fhr.setdefault(step_hr, {})["t850_c"] = _interp_tokyo(gid) - 273.15
                            elif pcat == 0 and pnum == 0 and lvl == 925:
                                by_fhr.setdefault(step_hr, {})["t925_c"] = _interp_tokyo(gid) - 273.15
                            elif pcat == 1 and pnum == 1 and lvl == 925:
                                by_fhr.setdefault(step_hr, {})["rh925_pct"] = float(np.clip(_interp_tokyo(gid), 0.0, 100.0))
                        elif grp == "Lsurf":
                            if ltype == "surface" and pcat == 1 and pnum == 8:
                                r1h[step_hr] = max(0.0, _interp_tokyo(gid))
                            elif ltype == "heightAboveGround" and lvl == 10 and pcat == 2 and pnum == 2:
                                by_fhr.setdefault(step_hr, {})["u10_ms"] = _interp_tokyo(gid)
                            elif ltype == "heightAboveGround" and lvl == 10 and pcat == 2 and pnum == 3:
                                by_fhr.setdefault(step_hr, {})["v10_ms"] = _interp_tokyo(gid)
                            elif ltype == "heightAboveGround" and lvl == 2 and pcat == 0 and pnum == 0:
                                by_fhr.setdefault(step_hr, {})["msm_t2m_c"] = _interp_tokyo(gid) - 273.15
                            elif ltype == "heightAboveGround" and lvl == 2 and pcat == 1 and pnum == 1:
                                by_fhr.setdefault(step_hr, {})["msm_rh2m_pct"] = float(np.clip(_interp_tokyo(gid), 0.0, 100.0))
                    finally:
                        eccodes.codes_release(gid)
        time.sleep(0.25)

    for fhr in sorted(by_fhr):
        if fhr == 0:
            by_fhr[fhr]["p_mmh"] = r1h.get(1, 0.0)
        else:
            by_fhr[fhr]["p_mmh"] = r1h.get(fhr, 0.0)
    return by_fhr


def collect_events(events: list[str], cache_path: Path, refresh: bool = False) -> list[dict[str, Any]]:
    cached: dict[str, list[dict[str, Any]]] = {}
    if cache_path.exists() and not refresh:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        for row in data:
            cached.setdefault(row["event_date"], []).append(row)

    all_rows: list[dict[str, Any]] = []
    for d in events:
        if d in cached:
            print(f"[cache] {d}: {len(cached[d])} paired rows")
            all_rows.extend(cached[d])
            continue
        print(f"[fetch] {d} ...", flush=True)
        obs_today = fetch_jma_hourly(d)
        next_d = (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        obs_next = fetch_jma_hourly(next_d)
        obs_all = {**obs_today, **obs_next}

        msm_by_fhr = fetch_msm_tokyo_00z(d)
        cycle_utc = datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        ev_rows: list[dict[str, Any]] = []
        for fhr in range(0, 25, 3):  # 09 JST today .. 09 JST tomorrow
            m = msm_by_fhr.get(fhr)
            if not m or "t850_c" not in m or "t925_c" not in m or "msm_t2m_c" not in m:
                continue
            valid_jst = cycle_utc + timedelta(hours=fhr + 9)
            obs = obs_all.get(valid_jst.strftime("%Y-%m-%d %H:00"))
            if not obs or obs["obs_t_c"] is None:
                continue
            tw925 = wet_bulb_c(m["t925_c"], m.get("rh925_pct"))
            wind_adj = tokyo_wind_adjustment_c(m.get("u10_ms"), m.get("v10_ms"), {})
            # Current physics proxy in config.yaml (flatland_lapse_c=3.60)
            p_mmh = m.get("p_mmh", 0.0)
            drag = min(1.0, max(0.0, 0.32 * max(0.0, p_mmh - 0.4)))
            upper_adj = 0.25 * (m["t850_c"] - (m["t925_c"] - 2.5))
            proxy_t = (tw925 + 3.60) + upper_adj - drag + wind_adj

            row = {
                "event_date": d,
                "fhr": fhr,
                "valid_jst": valid_jst.strftime("%Y-%m-%d %H:00"),
                "hour_jst": valid_jst.hour,
                "t850_c": round(m["t850_c"], 2),
                "t925_c": round(m["t925_c"], 2),
                "rh925_pct": round(m.get("rh925_pct", 85.0), 1),
                "tw925_c": round(tw925, 2),
                "u10_ms": round(m.get("u10_ms", 0.0), 2),
                "v10_ms": round(m.get("v10_ms", 0.0), 2),
                "wind_adj_c": round(wind_adj, 2),
                "msm_p_mmh": round(p_mmh, 2),
                "msm_t2m_c": round(m["msm_t2m_c"], 2),
                "msm_rh2m_pct": round(m.get("msm_rh2m_pct", 0.0), 1),
                "proxy_t_c": round(proxy_t, 2),
                **obs,
            }
            ev_rows.append(row)
        print(f"        -> {len(ev_rows)} paired rows")
        all_rows.extend(ev_rows)

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(all_rows, ensure_ascii=False, indent=2), encoding="utf-8")

    return all_rows


def _stats_line(label: str, errs: np.ndarray) -> str:
    bias = float(np.mean(errs))
    mae = float(np.mean(np.abs(errs)))
    rmse = float(np.sqrt(np.mean(errs ** 2)))
    p10, p25, p50, p75, p90 = np.percentile(errs, [10, 25, 50, 75, 90])
    return (
        f"  {label:<26s} n={len(errs):3d} | bias={bias:+5.2f}  MAE={mae:4.2f}  RMSE={rmse:4.2f} | "
        f"p10={p10:+5.2f} p25={p25:+5.2f} p50={p50:+5.2f} p75={p75:+5.2f} p90={p90:+5.2f}"
    )


def analyze(rows: list[dict[str, Any]]) -> None:
    print(f"\n=== ALL PAIRED HOURS (events={len({r['event_date'] for r in rows})}, rows={len(rows)}) ===")
    obs_t = np.array([r["obs_t_c"] for r in rows])
    msm_t2m = np.array([r["msm_t2m_c"] for r in rows])
    proxy_t = np.array([r["proxy_t_c"] for r in rows])
    tw925 = np.array([r["tw925_c"] for r in rows])
    t925 = np.array([r["t925_c"] for r in rows])
    obs_p = np.array([r["obs_p_mm"] for r in rows])

    # Positive error means forecast > observed (forecast too warm); negative means forecast too cold
    print("Error = (obs - forecast); negative = forecast too WARM, positive = forecast too COLD")
    print(_stats_line("obs - MSM_T2m", obs_t - msm_t2m))
    print(_stats_line("obs - current_proxy", obs_t - proxy_t))
    print(_stats_line("obs - Tw925 (lapse)", obs_t - tw925))
    print(_stats_line("obs - T925  (lapse)", obs_t - t925))

    # Focus on actual precipitation hours (obs_p >= 0.5 mm/h) — the snow/sleet decision window!
    wet = [r for r in rows if r["obs_p_mm"] >= 0.5]
    print(f"\n=== PRECIP HOURS ONLY (obs_p >= 0.5 mm/h, rows={len(wet)}) ===")
    w_obs = np.array([r["obs_t_c"] for r in wet])
    w_msm = np.array([r["msm_t2m_c"] for r in wet])
    w_prx = np.array([r["proxy_t_c"] for r in wet])
    w_tw = np.array([r["tw925_c"] for r in wet])
    w_t9 = np.array([r["t925_c"] for r in wet])
    print(_stats_line("obs - MSM_T2m", w_obs - w_msm))
    print(_stats_line("obs - current_proxy", w_obs - w_prx))
    print(_stats_line("obs - Tw925 (lapse)", w_obs - w_tw))
    print(_stats_line("obs - T925  (lapse)", w_obs - w_t9))

    # Breakdown of (obs - Tw925) and (obs - MSM_T2m) by precip intensity & bay wind index
    print("\n=== (obs - Tw925) BY PRECIP INTENSITY (obs_p mm/h) ===")
    for name, lo, hi in [("dry (<0.5)", -1, 0.5), ("light (0.5-1.5)", 0.5, 1.5), ("mod (1.5-3.0)", 1.5, 3.0), ("heavy (>=3.0)", 3.0, 999)]:
        sub = [r for r in rows if lo <= r["obs_p_mm"] < hi]
        if len(sub) >= 3:
            e = np.array([r["obs_t_c"] - r["tw925_c"] for r in sub])
            print(_stats_line(name, e))

    print("\n=== (obs - Tw925) DURING PRECIP BY 10m WIND (bay index -0.65u+0.76v) ===")
    for name, fn in [
        ("N/NW cold (idx<-0.5)", lambda r: (-0.65 * r["u10_ms"] + 0.76 * r["v10_ms"]) < -0.5),
        ("neutral (-0.5..+0.5)", lambda r: -0.5 <= (-0.65 * r["u10_ms"] + 0.76 * r["v10_ms"]) <= 0.5),
        ("E/SE bay (idx>+0.5)", lambda r: (-0.65 * r["u10_ms"] + 0.76 * r["v10_ms"]) > 0.5),
    ]:
        sub = [r for r in wet if fn(r)]
        if len(sub) >= 3:
            e = np.array([r["obs_t_c"] - r["tw925_c"] for r in sub])
            print(_stats_line(name, e))

    print("\n=== PROBABILITY OF COLD SURFACE DURING PRECIP (by T925 bin) ===")
    for name, lo, hi in [("T925 <= -2.0", -99, -2.0), ("-2.0 < T925 <= 0.0", -2.0, 0.0), ("0.0 < T925 <= +2.0", 0.0, 2.0), ("T925 > +2.0", 2.0, 99)]:
        sub = [r for r in wet if lo < r["t925_c"] <= hi]
        if sub:
            t_arr = np.array([r["obs_t_c"] for r in sub])
            p_le_2 = 100.0 * float(np.mean(t_arr <= 2.0))
            p_le_1 = 100.0 * float(np.mean(t_arr <= 1.0))
            p_le_05 = 100.0 * float(np.mean(t_arr <= 0.5))
            print(f"  {name:<22s} n={len(sub):2d} | mean_obs={t_arr.mean():4.2f}C | P(<=2C)={p_le_2:5.1f}%  P(<=1C)={p_le_1:5.1f}%  P(<=0.5C)={p_le_05:5.1f}%")

    # Leave-One-Event-Out linear MOS using MSM features (no obs features!)
    events = sorted({r["event_date"] for r in wet})
    if len(events) >= 5:
        def _X(items: list[dict[str, Any]]) -> np.ndarray:
            cols = []
            for r in items:
                bay = -0.65 * r["u10_ms"] + 0.76 * r["v10_ms"]
                cols.append([1.0, r["tw925_c"], r["msm_t2m_c"], r["msm_p_mmh"], bay])
            return np.array(cols, dtype=float)

        y_true, y_pred = [], []
        for hold in events:
            tr = [r for r in wet if r["event_date"] != hold]
            te = [r for r in wet if r["event_date"] == hold]
            beta, *_ = np.linalg.lstsq(_X(tr), np.array([r["obs_t_c"] for r in tr]), rcond=None)
            preds = _X(te) @ beta
            y_true.extend([r["obs_t_c"] for r in te])
            y_pred.extend(preds.tolist())
        y_true_a = np.array(y_true)
        y_pred_a = np.array(y_pred)
        print("\n=== LEAVE-ONE-EVENT-OUT CV (precip hours, MOS: Tw925 + MSM_T2m + p + bay_wind) ===")
        print(_stats_line("obs - MOS_LOEO", y_true_a - y_pred_a))

        beta_full, *_ = np.linalg.lstsq(_X(wet), np.array([r["obs_t_c"] for r in wet]), rcond=None)
        print(
            f"  Full-fit coefs: intercept={beta_full[0]:+.2f}, tw925={beta_full[1]:+.2f}, "
            f"msm_t2m={beta_full[2]:+.2f}, msm_p={beta_full[3]:+.2f}, bay_wind={beta_full[4]:+.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Re-download events ignoring cache")
    args = parser.parse_args()
    cache_path = REPO_ROOT / "data" / "backtest" / "msm_obs_pairs.json"
    rows = collect_events(DEFAULT_EVENTS, cache_path, refresh=args.refresh)
    analyze(rows)


if __name__ == "__main__":
    main()
