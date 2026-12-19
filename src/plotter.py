"""Dynamic weather map (precip + 850T/925T isotherms), GIF, and meteogram plotter."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cartopy.crs as ccrs
import cartopy.feature as cfeature
import matplotlib
matplotlib.use("Agg")
import matplotlib.colors as mcolors
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from PIL import Image

from .detector import classify_grid, interpolate_temp_to_precip_grid
from .models import GridSlice, MeshStepEvaluation, ModelSummary, SnowLevel

logger = logging.getLogger(__name__)
JST = timezone(timedelta(hours=9))

# Configure Japanese font (IPAGothic installed via fonts-ipafont-gothic)
plt.rcParams["font.sans-serif"] = ["IPAGothic", "Noto Sans CJK JP", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# JMA-inspired precipitation colormap (mm/h)
PRECIP_LEVELS = [0.1, 0.3, 1.0, 2.0, 4.0, 8.0, 15.0, 30.0, 60.0]
PRECIP_COLORS = [
    "#bae6fd",  # 0.1 - 0.3  light sky
    "#38bdf8",  # 0.3 - 1.0  sky
    "#0284c7",  # 1.0 - 2.0  blue
    "#1d4ed8",  # 2.0 - 4.0  royal blue
    "#6366f1",  # 4.0 - 8.0  indigo
    "#a855f7",  # 8.0 - 15   purple
    "#ec4899",  # 15 - 30    pink
    "#dc2626",  # 30 - 60    red
]


def _get_cartopy_features() -> tuple[Any, Any, Any]:
    """Return 10m Natural Earth features for detailed Kanto coastlines & borders."""
    land = cfeature.NaturalEarthFeature("physical", "land", "10m", facecolor="#f8fafc", edgecolor="none")
    ocean = cfeature.NaturalEarthFeature("physical", "ocean", "10m", facecolor="#e2ecf5", edgecolor="none")
    states = cfeature.NaturalEarthFeature(
        "cultural", "admin_1_states_provinces_lines", "10m",
        facecolor="none", edgecolor="#94a3b8", linewidth=0.6, linestyle=":",
    )
    return land, ocean, states


def render_weather_map(
    slc: GridSlice,
    ev: MeshStepEvaluation,
    cfg: dict[str, Any],
    out_path: str | Path,
    temp_layer: str = "both",
) -> Path:
    """Render one weather map PNG with precip shading and 850T, 925T, or both isotherms."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if temp_layer not in ("t850", "t925", "both"):
        raise ValueError(f"Unsupported temp_layer: {temp_layer}")

    show_850 = temp_layer in ("t850", "both")
    show_925 = temp_layer in ("t925", "both")

    region = cfg["map_region"]
    plot_cfg = cfg["plotting"]
    dpi = int(plot_cfg.get("dpi", 130))
    figsize = tuple(plot_cfg.get("figsize", [10.0, 8.2]))
    t850_levels = plot_cfg.get("t850_levels", [-18, -15, -12, -9, -6, -3, 0, 3, 6, 9, 12, 15])
    t925_levels = plot_cfg.get("t925_levels", [-12, -9, -6, -3, -1.5, 0, 3, 6, 9, 12, 15])

    proj = ccrs.PlateCarree()
    fig = plt.figure(figsize=figsize, dpi=dpi, facecolor="#ffffff")
    ax = fig.add_subplot(1, 1, 1, projection=proj)
    ax.set_extent(
        [region["lon_min"], region["lon_max"], region["lat_min"], region["lat_max"]],
        crs=proj,
    )

    land, ocean, states = _get_cartopy_features()
    ax.add_feature(ocean, zorder=0)
    ax.add_feature(land, zorder=1)
    ax.add_feature(states, zorder=3)
    ax.coastlines(resolution="10m", color="#334155", linewidth=0.9, zorder=4)

    # 1. Precipitation filled contour (mm/h)
    cmap = mcolors.ListedColormap(PRECIP_COLORS)
    cmap.set_over("#991b1b")
    norm = mcolors.BoundaryNorm(PRECIP_LEVELS, cmap.N)

    plon2d, plat2d = np.meshgrid(slc.precip_lons, slc.precip_lats)
    masked_p = np.ma.masked_less(slc.precip_mmh, PRECIP_LEVELS[0])
    cf = ax.contourf(
        plon2d, plat2d, masked_p,
        levels=PRECIP_LEVELS,
        cmap=cmap,
        norm=norm,
        extend="max",
        alpha=0.72,
        transform=proj,
        zorder=2,
    )

    # 2. Highlighted Snow Zone outline & subtle stipple where grid meets WATCH/SNOW criteria
    t850_on_p, t925_on_p = interpolate_temp_to_precip_grid(slc)
    snow_grid = classify_grid(slc.precip_mmh, t850_on_p, t925_on_p, cfg["snow_detection"])
    if np.any(snow_grid >= int(SnowLevel.WATCH)):
        cs_hatch = ax.contourf(
            plon2d, plat2d, snow_grid,
            levels=[0.5, 1.5, 2.5, 3.5],
            colors=["#e0f2fe", "#c7d2fe", "#fbcfe8"],
            alpha=0.18,
            hatches=["..", "///", "///"],
            transform=proj,
            zorder=4,
        )
        cs_hatch.set_edgecolor((1.0, 1.0, 1.0, 0.45))
        cs_hatch.set_linewidth(0.4)
        ax.contour(
            plon2d, plat2d, snow_grid,
            levels=[0.5, 1.5, 2.5],
            colors=["#0284c7", "#4f46e5", "#db2777"],
            linewidths=[1.2, 1.8, 2.2],
            transform=proj,
            zorder=5,
        )

    tlon2d, tlat2d = np.meshgrid(slc.temp_lons, slc.temp_lats)

    # 3. 850 hPa Temperature Isotherms (SOLID lines)
    if show_850:
        warm_850 = [v for v in t850_levels if v > 0]
        cold_850 = [v for v in t850_levels if v < 0 and v not in (-3, -6)]
        lbl_prefix = "850:" if temp_layer == "both" else ""

        if warm_850:
            cs_850_w = ax.contour(
                tlon2d, tlat2d, slc.t850_c, levels=warm_850,
                colors="#dc2626", linewidths=1.1, linestyles="solid", transform=proj, zorder=6,
            )
            ax.clabel(cs_850_w, inline=True, fontsize=8.5, fmt="%.0f°", colors="#b91c1c")

        cs_850_0 = ax.contour(
            tlon2d, tlat2d, slc.t850_c, levels=[0.0],
            colors="#991b1b", linewidths=1.7, linestyles="solid", transform=proj, zorder=6,
        )
        ax.clabel(cs_850_0, inline=True, fontsize=9, fmt=f"{lbl_prefix}0°", colors="#991b1b")

        if cold_850:
            cs_850_c = ax.contour(
                tlon2d, tlat2d, slc.t850_c, levels=cold_850,
                colors="#1d4ed8", linewidths=1.2, linestyles="solid", transform=proj, zorder=6,
            )
            ax.clabel(cs_850_c, inline=True, fontsize=8.5, fmt="%.0f°", colors="#1e40af")

        # Key snow threshold 850T = -3°C and -6°C (bold solid!)
        cs_850_m3 = ax.contour(
            tlon2d, tlat2d, slc.t850_c, levels=[-3.0],
            colors="#1e3a8a", linewidths=2.5, linestyles="solid", transform=proj, zorder=7,
        )
        ax.clabel(cs_850_m3, inline=True, fontsize=9.5, fmt=f"{lbl_prefix}-3°", colors="#1e3a8a")

        cs_850_m6 = ax.contour(
            tlon2d, tlat2d, slc.t850_c, levels=[-6.0],
            colors="#581c87", linewidths=2.7, linestyles="solid", transform=proj, zorder=7,
        )
        ax.clabel(cs_850_m6, inline=True, fontsize=9.5, fmt=f"{lbl_prefix}-6°", colors="#581c87")

    # 4. 925 hPa Temperature Isotherms (SOLID when standalone, DASHED when overlaid with 850T)
    if show_925:
        is_only_925 = temp_layer == "t925"
        ls_base = "solid" if is_only_925 else "dashed"
        ls_m15 = "dashed" if is_only_925 else "dotted"
        lbl_prefix = "" if is_only_925 else "925:"

        warm_925 = [v for v in t925_levels if v > 0]
        cold_925 = [v for v in t925_levels if v < 0 and v not in (-1.5, -3.0)]

        if warm_925:
            cs_925_w = ax.contour(
                tlon2d, tlat2d, slc.t925_c, levels=warm_925,
                colors="#ea580c" if is_only_925 else "#0f766e",
                linewidths=1.1 if is_only_925 else 0.95,
                linestyles=ls_base, alpha=0.9, transform=proj, zorder=6,
            )
            ax.clabel(cs_925_w, inline=True, fontsize=8.5 if is_only_925 else 7.5, fmt="%.0f°",
                      colors="#c2410c" if is_only_925 else "#115e59")

        if cold_925:
            cs_925_c = ax.contour(
                tlon2d, tlat2d, slc.t925_c, levels=cold_925,
                colors="#0369a1" if is_only_925 else "#0f766e",
                linewidths=1.15 if is_only_925 else 0.95,
                linestyles=ls_base, alpha=0.9, transform=proj, zorder=6,
            )
            ax.clabel(cs_925_c, inline=True, fontsize=8.5 if is_only_925 else 7.5, fmt="%.0f°",
                      colors="#0369a1" if is_only_925 else "#115e59")

        # Key rain/snow boundary 925T = 0°C, -1.5°C, and -3°C
        cs_925_0 = ax.contour(
            tlon2d, tlat2d, slc.t925_c, levels=[0.0],
            colors="#0d9488", linewidths=2.5 if is_only_925 else 2.2,
            linestyles=ls_base, transform=proj, zorder=7,
        )
        ax.clabel(cs_925_0, inline=True, fontsize=9.2, fmt=f"{lbl_prefix}0°", colors="#0f766e")

        cs_925_m15 = ax.contour(
            tlon2d, tlat2d, slc.t925_c, levels=[-1.5],
            colors="#0284c7", linewidths=2.2 if is_only_925 else 2.0,
            linestyles=ls_m15, transform=proj, zorder=7,
        )
        ax.clabel(cs_925_m15, inline=True, fontsize=9.0, fmt=f"{lbl_prefix}-1.5°", colors="#0369a1")

        cs_925_m3 = ax.contour(
            tlon2d, tlat2d, slc.t925_c, levels=[-3.0],
            colors="#1e3a8a", linewidths=2.4 if is_only_925 else 1.4,
            linestyles=ls_base, transform=proj, zorder=7,
        )
        ax.clabel(cs_925_m3, inline=True, fontsize=9.0 if is_only_925 else 7.8, fmt=f"{lbl_prefix}-3°", colors="#1e3a8a")

    # 5. Tokyo Mesh box & Central Tokyo marker
    t_all = cfg["tokyo_mesh"]["tokyo_all"]
    t_23 = cfg["tokyo_mesh"]["central_23wards"]
    pt = cfg["tokyo_point"]

    rect_all = mpatches.Rectangle(
        (t_all["lon_min"], t_all["lat_min"]),
        t_all["lon_max"] - t_all["lon_min"],
        t_all["lat_max"] - t_all["lat_min"],
        linewidth=1.1, edgecolor="#f59e0b", facecolor="none", linestyle="--",
        transform=proj, zorder=8,
    )
    ax.add_patch(rect_all)

    rect_23 = mpatches.Rectangle(
        (t_23["lon_min"], t_23["lat_min"]),
        t_23["lon_max"] - t_23["lon_min"],
        t_23["lat_max"] - t_23["lat_min"],
        linewidth=1.5, edgecolor="#ef4444", facecolor="none", linestyle="-",
        transform=proj, zorder=8,
    )
    ax.add_patch(rect_23)

    ax.plot(
        pt["lon"], pt["lat"],
        marker="*", markersize=11, color="#ef4444", markeredgecolor="#ffffff", markeredgewidth=0.9,
        transform=proj, zorder=9,
    )
    ax.text(
        pt["lon"] + 0.09, pt["lat"] + 0.04, "東京",
        fontsize=9.5, fontweight="bold", color="#0f172a",
        bbox=dict(boxstyle="round,pad=0.18", facecolor="#ffffff", edgecolor="#ef4444", alpha=0.85, lw=0.8),
        transform=proj, zorder=9,
    )

    # Gridlines
    gl = ax.gridlines(draw_labels=True, linewidth=0.45, color="#94a3b8", alpha=0.6, linestyle=":")
    gl.top_labels = False
    gl.right_labels = False
    gl.xlabel_style = {"size": 8.5, "color": "#334155"}
    gl.ylabel_style = {"size": 8.5, "color": "#334155"}

    # Colorbar for precipitation
    is_6h_step = (slc.model == "gfs" and slc.lead_hours > 48) or ("6h" in (slc.precip_note or ""))
    step_span_ja = "6時間平均" if is_6h_step else "3時間平均"
    step_span_short = "6h" if is_6h_step else "3h"

    cbar = fig.colorbar(
        cf, ax=ax, orientation="vertical", pad=0.02, shrink=0.78, aspect=26,
        ticks=PRECIP_LEVELS,
    )
    cbar.set_label(f"降水量 (mm/h, {step_span_ja})", fontsize=9.5, color="#1e293b")
    cbar.ax.tick_params(labelsize=8.5)

    # Layer-aware legend
    legend_handles = []
    if show_850:
        legend_handles.extend([
            plt.Line2D([0], [0], color="#dc2626", lw=1.3, ls="-", label="850T > 0℃ (実線)"),
            plt.Line2D([0], [0], color="#1e3a8a", lw=2.5, ls="-", label="850T = -3℃ (雪目安)"),
            plt.Line2D([0], [0], color="#581c87", lw=2.7, ls="-", label="850T = -6℃ (強い寒気)"),
        ])
    if show_925:
        ls925 = "-" if temp_layer == "t925" else "--"
        ls925_m15 = "--" if temp_layer == "t925" else ":"
        if temp_layer == "t925":
            legend_handles.append(plt.Line2D([0], [0], color="#ea580c", lw=1.3, ls="-", label="925T > 0℃"))
        legend_handles.extend([
            plt.Line2D([0], [0], color="#0d9488", lw=2.4, ls=ls925, label="925T = 0℃ (雨雪境)"),
            plt.Line2D([0], [0], color="#0284c7", lw=2.1, ls=ls925_m15, label="925T = -1.5℃ (雪濃厚)"),
            plt.Line2D([0], [0], color="#1e3a8a", lw=2.3, ls=ls925, label="925T = -3℃ (強い下層寒気)"),
        ])
    legend_handles.append(
        mpatches.Patch(facecolor="#c7d2fe", edgecolor="#4f46e5", alpha=0.5, hatch="///", label="降雪シグナル域 (青:混じり/紫:雪/桃:強雪)")
    )
    leg = ax.legend(
        handles=legend_handles, loc="lower right", fontsize=8,
        frameon=True, facecolor="#ffffff", framealpha=0.95, edgecolor="#cbd5e1",
    )
    leg.set_zorder(12)

    # Tokyo HUD Info Box (top-left)
    badge_bg = ev.all_tokyo_max_level.badge_color
    hud_lines = [
        f"推定積雪(大手町): {ev.tokyo_snow_depth_cm:.1f} cm (+{ev.tokyo_new_snow_cm:.1f}cm/{step_span_short}) | 23区最大: {ev.wards_snow_depth_cm:.1f} cm",
        f"東京(大手町): 降水 {ev.tokyo_precip_mmh:.1f}mm/h | 850T {ev.tokyo_t850_c:+.1f}℃ | 925T {ev.tokyo_t925_c:+.1f}℃",
        f"23区メッシュ: 最大降水 {ev.wards_max_precip_mmh:.1f}mm/h | 最低850T {ev.wards_min_t850_c:+.1f}℃ | 最低925T {ev.wards_min_t925_c:+.1f}℃",
    ]
    ax.text(
        0.015, 0.985, "\n".join(hud_lines),
        transform=ax.transAxes, va="top", ha="left", fontsize=8.3,
        color="#0f172a",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="#ffffff", edgecolor=badge_bg, linewidth=2.0, alpha=0.93),
        zorder=10,
    )

    # Title
    model_title = "NOAA GFS (0.25°)" if slc.model == "gfs" else "気象庁 MSM (降水5km / 上層10km)"
    layer_title = {
        "t850": "降水・850hPa気温 (850T)",
        "t925": "降水・925hPa気温 (925T)",
        "both": "降水・850T/925T 重ね表示",
    }[temp_layer]
    init_jst = slc.cycle_utc.astimezone(JST).strftime("%Y/%m/%d %H:%M JST")
    valid_jst = slc.valid_utc.astimezone(JST).strftime("%Y/%m/%d %H:%M JST")
    valid_utc_str = slc.valid_utc.astimezone(timezone.utc).strftime("%m/%d %HZ")
    splice_note = f" [>{39}hは {slc.spliced_from_cycle} 補完]" if slc.spliced_from_cycle else ""

    ax.set_title(
        f"{model_title}  {layer_title} 天気図（東京・関東）{splice_note}\n"
        f"対象時刻: {valid_jst} ({valid_utc_str}, +{slc.lead_hours:02d}h)  |  初期値: {init_jst} ({slc.cycle_id})",
        fontsize=10.8, fontweight="bold", color="#0f172a", pad=10,
    )

    fig.tight_layout()
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    return out_path


def create_animation_gif(frame_paths: list[Path], gif_path: str | Path, fps: int = 2) -> Path | None:
    """Combine ordered PNG frames into an animated GIF."""
    if not frame_paths:
        return None
    gif_path = Path(gif_path)
    gif_path.parent.mkdir(parents=True, exist_ok=True)
    imgs = [Image.open(p).convert("P", palette=Image.ADAPTIVE) for p in frame_paths]
    duration_ms = max(150, int(1000 / max(1, fps)))
    imgs[0].save(
        gif_path,
        save_all=True,
        append_images=imgs[1:],
        duration=duration_ms,
        loop=0,
        optimize=True,
    )
    for im in imgs:
        im.close()
    return gif_path


def render_model_meteogram(summary: ModelSummary, cfg: dict[str, Any], out_path: str | Path) -> Path:
    """Render Tokyo meteogram (48h for MSM, 1-week/168h for GFS) with precip, snow depth, and 850T/925T."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    times_jst = [s.valid_utc.astimezone(JST) for s in summary.steps]
    p_pt = [s.tokyo_precip_mmh for s in summary.steps]
    p_wards = [s.wards_max_precip_mmh for s in summary.steps]
    d_pt = [s.tokyo_snow_depth_cm for s in summary.steps]
    d_wards = [s.wards_snow_depth_cm for s in summary.steps]
    t850_pt = [s.tokyo_t850_c for s in summary.steps]
    t925_pt = [s.tokyo_t925_c for s in summary.steps]
    levels_all = [s.all_tokyo_max_level for s in summary.steps]

    max_lead = max((s.lead_hours for s in summary.steps), default=48)
    is_extended = max_lead > 60
    horizon_label = f"1週間({max_lead}時間)" if is_extended else f"{max_lead}時間"

    # Compute per-step display bar widths based on actual dt
    step_dts: list[float] = []
    for i in range(len(times_jst)):
        if i == 0:
            dt_h = (times_jst[1] - times_jst[0]).total_seconds() / 3600.0 if len(times_jst) > 1 else 3.0
        else:
            dt_h = (times_jst[i] - times_jst[i - 1]).total_seconds() / 3600.0
        step_dts.append(max(1.5, dt_h))

    rules = cfg["snow_detection"]
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.8 if is_extended else 10.5, 6.5), dpi=130, sharex=True,
        gridspec_kw={"height_ratios": [1.1, 1.3]},
    )

    for idx, lvl in enumerate(levels_all):
        if lvl >= SnowLevel.WATCH:
            half_h = step_dts[idx] * 0.5
            t0 = times_jst[idx] - timedelta(hours=half_h)
            t1 = times_jst[idx] + timedelta(hours=half_h)
            for ax in (ax1, ax2):
                ax.axvspan(t0, t1, color=lvl.badge_color, alpha=0.14, zorder=0)

    # Panel 1: Precipitation bars (left axis) + Estimated Snow Depth (right axis)
    w_outer = [timedelta(hours=dt * 0.62) for dt in step_dts]
    w_inner = [timedelta(hours=dt * 0.36) for dt in step_dts]
    ax1.bar(times_jst, p_wards, width=w_outer, color="#93c5fd", alpha=0.55, label="23区最大降水 (mm/h)", zorder=2)
    ax1.bar(times_jst, p_pt, width=w_inner, color="#2563eb", alpha=0.85, label="東京・大手町 降水 (mm/h)", zorder=3)
    ax1.set_ylabel("降水量 (mm/h)", fontsize=9.5, color="#1d4ed8")
    ax1.set_ylim(bottom=0, top=max(2.0, max(p_wards + [1.0]) * 1.28))
    ax1.grid(True, linestyle=":", alpha=0.5)

    ax1r = ax1.twinx()
    ms_sz = 3.2 if is_extended else 4.0
    ax1r.plot(times_jst, d_pt, marker="o", ms=ms_sz, lw=2.3, color="#be185d", label="都心 推定積雪深 (cm)", zorder=5)
    ax1r.plot(times_jst, d_wards, lw=1.5, ls="--", color="#f472b6", label="23区最大 推定積雪深 (cm)", zorder=4)
    max_d = max(d_wards + d_pt + [1.0])
    ax1r.set_ylabel("推定積雪深 (cm)", fontsize=9.5, color="#be185d")
    ax1r.set_ylim(bottom=0, top=max(5.0, max_d * 1.3))

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax1r.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=8.0, ncol=2)

    pt_sd = (summary.snow_depth_summary or {}).get("tokyo_point", {})
    peak_cm = pt_sd.get("peak_depth_cm", 0.0)
    cold_cm = pt_sd.get("cold_potential_cm", pt_sd.get("peak_range_high_cm", 0.0))
    dur_h = pt_sd.get("snow_duration_hours", 0)
    model_label = "NOAA GFS (0.25°)" if summary.model == "gfs" else "気象庁 MSM"
    init_jst = summary.cycle_utc.astimezone(JST).strftime("%Y/%m/%d %H:%M JST")
    ax1.set_title(
        f"{model_label} 東京{horizon_label}メテオグラム（初期値: {init_jst} | ピーク積雪: 都心 {peak_cm:.1f}cm / 低温ブレ上限 {cold_cm:.1f}cm / 約{dur_h}h）",
        fontsize=9.8, fontweight="bold",
    )

    # Panel 2: 850T & 925T
    ax2.plot(times_jst, t850_pt, marker="o", ms=ms_sz, lw=2.1, color="#1d4ed8", label="850hPa 気温 (850T)")
    ax2.plot(times_jst, t925_pt, marker="s", ms=ms_sz, lw=1.9, ls="--", color="#0d9488", label="925hPa 気温 (925T)")
    ax2.axhline(float(rules["snow_t850_c"]), color="#1e3a8a", ls="-.", lw=1.1, alpha=0.85, label=f"850T 雪目安 ({rules['snow_t850_c']}℃)")
    ax2.axhline(float(rules["heavy_t850_c"]), color="#581c87", ls=":", lw=1.1, alpha=0.8, label=f"850T 強い寒気 ({rules['heavy_t850_c']}℃)")
    ax2.axhline(float(rules["snow_t925_c"]), color="#0f766e", ls="-.", lw=1.1, alpha=0.85, label=f"925T 雨雪境 ({rules['snow_t925_c']}℃)")
    ax2.set_ylabel("気温 (℃)", fontsize=9.5)
    ax2.set_xlabel("予報時刻 (JST)", fontsize=9.5)
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.legend(loc="best", fontsize=8.0, ncol=2)

    if is_extended:
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d\n%H時", tz=JST))
        ax2.xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 12], tz=JST))
    else:
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d\n%H時", tz=JST))
        ax2.xaxis.set_major_locator(mdates.HourLocator(interval=6, tz=JST))

    fig.tight_layout()
    fig.savefig(out_path, dpi=130)
    plt.close(fig)
    return out_path


def render_comparison_meteogram(
    summaries: dict[str, ModelSummary],
    cfg: dict[str, Any],
    out_path: str | Path,
    blended: dict[str, Any] | None = None,
) -> Path | None:
    """
    Render the 1-week (168h) Tokyo meteogram emphasizing the weighted blended trajectory
    (<=48h: MSM 70% : GFS 30%, >48h: GFS 100%) alongside thin MSM/GFS spread reference curves.
    """
    if not summaries:
        return None
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rules = cfg["snow_detection"]

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(12.2, 7.0), dpi=130, sharex=True,
        gridspec_kw={"height_ratios": [1.18, 1.32]},
    )

    ax1r = ax1.twinx()
    max_p = 1.5
    max_d = 3.0

    # 1. Draw regime shading & +48h cutoff divider if blended data is present
    cutoff_jst: datetime | None = None
    b_times: list[datetime] = []
    if blended and blended.get("steps"):
        b_steps = blended["steps"]
        b_times = [
            datetime.strptime(s["valid_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc).astimezone(JST)
            for s in b_steps
        ]
        cutoff_jst = (
            datetime.strptime(blended["cutoff_utc"], "%Y-%m-%dT%H:%MZ")
            .replace(tzinfo=timezone.utc)
            .astimezone(JST)
        )
        t_start = b_times[0] - timedelta(hours=2)
        t_end = b_times[-1] + timedelta(hours=4)

        for ax in (ax1, ax2):
            ax.axvspan(t_start, cutoff_jst, color="#fdf2f8", alpha=0.45, zorder=0)
            ax.axvspan(cutoff_jst, t_end, color="#f0f9ff", alpha=0.45, zorder=0)
            ax.axvline(cutoff_jst, color="#475569", ls="--", lw=1.6, alpha=0.85, zorder=4)

        b_p = [float(s["tokyo_point"]["precip_mmh"]) for s in b_steps]
        b_d = [float(s["tokyo_point"]["snow_depth_cm"]) for s in b_steps]
        b_850 = [float(s["tokyo_point"]["t850_c"]) for s in b_steps]
        b_925 = [float(s["tokyo_point"]["t925_c"]) for s in b_steps]
        b_widths = [
            timedelta(hours=max(1.8, (float(s.get("dt_hours") or 3.0)) * 0.58))
            for s in b_steps
        ]
        b_colors = [
            "#6366f1" if s.get("is_within_48h") else "#38bdf8"
            for s in b_steps
        ]
        max_p = max(max_p, max(b_p + [0.0]))
        max_d = max(max_d, max(b_d + [0.0]))

        # Blended precipitation bars (violet <=48h, sky >48h)
        ax1.bar(
            b_times, b_p, width=b_widths, color=b_colors, alpha=0.55,
            label="統合 都心降水 (mm/h: 紫〜48h / 水48h〜)", zorder=2,
        )
        # Bold blended snow depth trajectory
        ax1r.plot(
            b_times, b_d, marker="o", ms=3.5, lw=2.8, color="#be185d",
            label="統合 推定積雪深 (cm: MSM70:GFS30→GFS100)", zorder=6,
        )
        # Bold blended 850T & 925T
        ax2.plot(
            b_times, b_850, marker="o", ms=3.2, lw=2.3, color="#1e3a8a",
            label="統合 850T (実線)", zorder=5,
        )
        ax2.plot(
            b_times, b_925, marker="^", ms=3.0, lw=2.0, ls="--", color="#0d9488",
            label="統合 925T (破線)", zorder=5,
        )

    # 2. Overlay thin MSM / GFS individual reference lines for spread visibility
    ref_styles = {
        "msm": {"color_d": "#f472b6", "color_850": "#db2777", "name": "MSM単独 (0-48h)"},
        "gfs": {"color_d": "#3b82f6", "color_850": "#60a5fa", "name": "GFS単独 (0-168h)"},
    }
    for model_name, summary in sorted(summaries.items()):
        st = ref_styles.get(model_name, ref_styles["gfs"])
        times = [s.valid_utc.astimezone(JST) for s in summary.steps]
        d_vals = [s.tokyo_snow_depth_cm for s in summary.steps]
        t850 = [s.tokyo_t850_c for s in summary.steps]
        p_vals = [s.tokyo_precip_mmh for s in summary.steps]
        max_p = max(max_p, max(p_vals + [0.0]))
        max_d = max(max_d, max(d_vals + [0.0]))

        if not (blended and blended.get("steps")):
            ax1.bar(times, p_vals, width=timedelta(hours=1.5), alpha=0.4, label=f"{st['name']} 降水")
        ax1r.plot(
            times, d_vals, lw=1.35, ls=":", color=st["color_d"], alpha=0.85,
            label=f"{st['name']} 積雪深", zorder=4,
        )
        ax2.plot(
            times, t850, lw=1.15, ls=":", color=st["color_850"], alpha=0.7,
            label=f"{st['name']} 850T", zorder=3,
        )

    ax1.set_ylabel("降水量 (mm/h)", fontsize=9.5, color="#1e40af")
    ax1.set_ylim(bottom=0, top=max_p * 1.32)
    ax1.grid(True, linestyle=":", alpha=0.5)
    ax1r.set_ylabel("推定積雪深 (cm)", fontsize=9.5, color="#be185d")
    ax1r.set_ylim(bottom=0, top=max(5.0, max_d * 1.32))

    # Annotate the +48h regime boundary cleanly at the top of Panel 1
    if cutoff_jst is not None:
        y_top = ax1.get_ylim()[1]
        ax1.text(
            cutoff_jst - timedelta(hours=2.5), y_top * 0.94,
            "← 〜48h: MSM 70% : GFS 30%",
            ha="right", va="top", fontsize=8.4, fontweight="bold", color="#9d174d",
            bbox=dict(boxstyle="round,pad=0.22", facecolor="#ffffff", edgecolor="#f472b6", alpha=0.9),
            zorder=8,
        )
        ax1.text(
            cutoff_jst + timedelta(hours=2.5), y_top * 0.94,
            "48h以降: GFS 100% →",
            ha="left", va="top", fontsize=8.4, fontweight="bold", color="#0369a1",
            bbox=dict(boxstyle="round,pad=0.22", facecolor="#ffffff", edgecolor="#38bdf8", alpha=0.9),
            zorder=8,
        )

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax1r.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=7.9, ncol=2, framealpha=0.92)

    if blended and blended.get("summary"):
        b48 = blended["summary"]["within_48h"]["tokyo_point"]
        b7d = blended["summary"]["week_168h"]["tokyo_point"]
        title_str = (
            f"東京(大手町) 1週間（168h）統合メテオグラム  "
            f"[48hピーク: {b48['peak_depth_cm']:.1f}cm (低温ブレ {b48['cold_potential_cm']:.1f}cm) / "
            f"1週間ピーク: {b7d['peak_depth_cm']:.1f}cm]"
        )
    else:
        title_str = "GFS / MSM 東京(大手町) 1週間 降水・推定積雪深・上層気温"
    ax1.set_title(title_str, fontsize=10.5, fontweight="bold")

    ax2.axhline(float(rules["snow_t850_c"]), color="#1e3a8a", ls="-.", lw=1.1, alpha=0.7, label=f"850T={rules['snow_t850_c']}℃ (雪目安)")
    ax2.axhline(float(rules["snow_t925_c"]), color="#0f766e", ls="-.", lw=1.1, alpha=0.7, label=f"925T={rules['snow_t925_c']}℃ (雨雪境)")
    ax2.set_ylabel("気温 (℃)", fontsize=9.5)
    ax2.set_xlabel("予報時刻 (JST)", fontsize=9.5)
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.legend(loc="lower right", fontsize=7.9, ncol=3, framealpha=0.92)

    # Use crisp 12-hour ticks across 7 days
    total_hours = 168
    if b_times and len(b_times) >= 2:
        total_hours = (b_times[-1] - b_times[0]).total_seconds() / 3600.0
    if total_hours > 60:
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d\n%H時", tz=JST))
        ax2.xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 12], tz=JST))
    else:
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d\n%H時", tz=JST))
        ax2.xaxis.set_major_locator(mdates.HourLocator(interval=6, tz=JST))

    fig.tight_layout()
    fig.savefig(out_path, dpi=130)
    plt.close(fig)
    return out_path
