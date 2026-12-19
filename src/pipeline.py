"""End-to-end pipeline orchestrating GFS/MSM cycle tracking, detection, plotting, and alerting."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .detector import compute_cross_model_consensus, evaluate_slice
from .fetchers import (
    fetch_gfs_slices,
    fetch_msm_slices,
    find_latest_gfs_cycle,
    find_latest_msm_cycle,
)
from .models import GridSlice, ModelSummary
from .notifier import dispatch_alert
from .plotter import (
    create_animation_gif,
    render_comparison_meteogram,
    render_model_meteogram,
    render_weather_map,
)
from .state import StateStore

logger = logging.getLogger(__name__)


def _rel_output_path(path: Path | None, output_dir: Path) -> str | None:
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(output_dir.resolve()))
    except ValueError:
        return str(path)


def _process_model(
    model_name: str,
    cfg: dict[str, Any],
    state: StateStore,
    force: bool = False,
    use_cache: bool = True,
) -> tuple[ModelSummary | None, dict[str, Any]]:
    """Check latest cycle for a single model; fetch, detect, and plot if updated."""
    output_dir = Path(cfg["paths"]["output_dir"])
    last_cycle_id = state.get_last_cycle_id(model_name)

    splice_cycle: datetime | None = None
    if model_name == "gfs":
        latest_cycle = find_latest_gfs_cycle(cfg)
    elif model_name == "msm":
        latest_cycle, splice_cycle = find_latest_msm_cycle(cfg)
    else:
        raise ValueError(f"Unknown model: {model_name}")

    cycle_id = latest_cycle.strftime("%Y%m%d_%H%MZ")
    summary_exists = (output_dir / model_name / "latest" / "summary.json").exists()
    if not force and last_cycle_id == cycle_id and summary_exists:
        logger.info("[%s] No new cycle (still %s). Skipping.", model_name.upper(), cycle_id)
        return None, {
            "model": model_name,
            "updated": False,
            "cycle_id": cycle_id,
            "transition": "UNCHANGED",
        }

    logger.info("[%s] Processing cycle %s (previous: %s)", model_name.upper(), cycle_id, last_cycle_id)
    if model_name == "gfs":
        slices: list[GridSlice] = fetch_gfs_slices(latest_cycle, cfg, use_cache=use_cache)
    else:
        slices = fetch_msm_slices(latest_cycle, cfg, splice_cycle_utc=splice_cycle, use_cache=use_cache)

    fetched_at = datetime.now(timezone.utc)
    model_root = output_dir / model_name
    model_out_dir = model_root / cycle_id
    model_out_dir.mkdir(parents=True, exist_ok=True)
    latest_dir = model_root / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)

    # Remove older cycle directories so Pages artifacts and CI cache stay bounded
    import shutil
    for old_dir in model_root.iterdir():
        if old_dir.is_dir() and old_dir.name not in ("latest", cycle_id):
            shutil.rmtree(old_dir, ignore_errors=True)

    from .detector import extract_point_steps
    from .snow_depth import apply_snow_depth_estimates

    evaluations = [evaluate_slice(slc, cfg) for slc in slices]
    snow_depth_summary = apply_snow_depth_estimates(evaluations, cfg)
    tokyo_hourly_precip = dict(slices[0].extra.get("tokyo_hourly_precip", {})) if slices else {}
    point_hourly_precip = dict(slices[0].extra.get("point_hourly_precip", {})) if slices else {}

    watch_pts = cfg.get("watch_points") or {}
    point_steps = {
        pid: extract_point_steps(slices, float(pt["lat"]), float(pt["lon"]))
        for pid, pt in watch_pts.items()
    }

    # Render weather maps ONLY for MSM (48h, 850T and 925T layers)
    if model_name == "msm":
        render_tasks: list[tuple[GridSlice, Any, Path, str]] = []
        layers = ("t850", "t925")

        for slc, ev in zip(slices, evaluations):
            for layer in layers:
                fname = f"{model_name}_{cycle_id}_f{slc.lead_hours:03d}_{layer}.png"
                img_path = model_out_dir / fname
                ev.map_images[layer] = _rel_output_path(img_path, output_dir) or ""
                render_tasks.append((slc, ev, img_path, layer))
            ev.map_image = ev.map_images["t850"]

        from concurrent.futures import ProcessPoolExecutor
        import os
        max_workers = min(4, max(1, os.cpu_count() or 2))
        if render_tasks:
            first_slc, first_ev, first_path, first_layer = render_tasks[0]
            render_weather_map(first_slc, first_ev, cfg, first_path, temp_layer=first_layer)
        if len(render_tasks) > 1:
            with ProcessPoolExecutor(max_workers=max_workers) as pool:
                futs = [
                    pool.submit(render_weather_map, slc, ev, cfg, img_path, layer)
                    for slc, ev, img_path, layer in render_tasks[1:]
                ]
                for fut in futs:
                    fut.result()
    else:
        # Remove unused GFS map directory so Pages artifacts stay slim
        shutil.rmtree(model_out_dir, ignore_errors=True)

    summary = ModelSummary(
        model=model_name,
        cycle_utc=latest_cycle,
        fetched_at_utc=fetched_at,
        steps=evaluations,
        gif_path=None,
        meteogram_path=None,
        snow_depth_summary=snow_depth_summary,
        tokyo_hourly_precip=tokyo_hourly_precip,
        point_hourly_precip=point_hourly_precip,
        point_steps=point_steps,
    )

    # Save per-model summary JSON
    summary_json_path = latest_dir / "summary.json"
    with summary_json_path.open("w", encoding="utf-8") as f:
        json.dump(summary.to_dict(), f, ensure_ascii=False, indent=2)

    transition_info = state.record_run(summary)
    alert_record = dispatch_alert(summary, transition_info, cfg)

    return summary, {
        "model": model_name,
        "updated": True,
        "cycle_id": cycle_id,
        "transition": transition_info["transition"],
        "peak_wards_level": int(summary.peak_wards_level),
        "peak_wards_ja": summary.peak_wards_level.label_ja,
        "peak_all_tokyo_level": int(summary.peak_all_tokyo_level),
        "peak_all_tokyo_ja": summary.peak_all_tokyo_level.label_ja,
        "snow_depth_summary": snow_depth_summary,
        "alert": alert_record,
    }


def _load_existing_summaries(output_dir: Path, models: list[str]) -> dict[str, dict[str, Any]]:
    loaded: dict[str, dict[str, Any]] = {}
    for m in models:
        p = output_dir / m / "latest" / "summary.json"
        if p.exists():
            try:
                with p.open("r", encoding="utf-8") as f:
                    loaded[m] = json.load(f)
            except Exception as exc:
                logger.warning("Failed to load existing summary for %s: %s", m, exc)
    return loaded


def _summary_from_dict(d: dict[str, Any]) -> ModelSummary:
    from .models import MeshStepEvaluation, SnowLevel

    steps: list[MeshStepEvaluation] = []
    for s in d.get("steps", []):
        valid_dt = datetime.strptime(s["valid_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
        tp = s["tokyo_point"]
        w = s["central_23wards"]
        a = s["tokyo_all"]
        steps.append(
            MeshStepEvaluation(
                valid_utc=valid_dt,
                lead_hours=int(s["lead_hours"]),
                tokyo_precip_mmh=float(tp["precip_mmh"]),
                tokyo_t850_c=float(tp["t850_c"]),
                tokyo_t925_c=float(tp["t925_c"]),
                tokyo_level=SnowLevel(int(tp["level"])),
                wards_max_precip_mmh=float(w["max_precip_mmh"]),
                wards_min_t850_c=float(w["min_t850_c"]),
                wards_min_t925_c=float(w["min_t925_c"]),
                wards_max_level=SnowLevel(int(w["max_level"])),
                wards_snow_grid_ratio=float(w["snow_grid_ratio"]),
                all_tokyo_max_precip_mmh=float(a["max_precip_mmh"]),
                all_tokyo_min_t850_c=float(a["min_t850_c"]),
                all_tokyo_min_t925_c=float(a["min_t925_c"]),
                all_tokyo_max_level=SnowLevel(int(a["max_level"])),
                all_tokyo_snow_grid_ratio=float(a["snow_grid_ratio"]),
                tokyo_snow_fraction=float(tp.get("snow_fraction", 0.0)),
                tokyo_new_snow_cm=float(tp.get("new_snow_cm", 0.0)),
                tokyo_snow_depth_cm=float(tp.get("snow_depth_cm", 0.0)),
                wards_new_snow_cm=float(w.get("new_snow_cm", 0.0)),
                wards_snow_depth_cm=float(w.get("snow_depth_cm", 0.0)),
                all_tokyo_snow_depth_cm=float(a.get("snow_depth_cm", 0.0)),
                tokyo_rh925_pct=float(tp["rh925_pct"]) if tp.get("rh925_pct") is not None else None,
                tokyo_u10_ms=float(tp["u10_ms"]) if tp.get("u10_ms") is not None else None,
                tokyo_v10_ms=float(tp["v10_ms"]) if tp.get("v10_ms") is not None else None,
                tokyo_t2m_c=float(tp["t2m_c"]) if tp.get("t2m_c") is not None else None,
                tokyo_tmax_c=float(tp["tmax_c"]) if tp.get("tmax_c") is not None else None,
                tokyo_tmin_c=float(tp["tmin_c"]) if tp.get("tmin_c") is not None else None,
                tokyo_tcdc_pct=float(tp["tcdc_pct"]) if tp.get("tcdc_pct") is not None else None,
                spliced_from_cycle=s.get("spliced_from_cycle"),
                reason=s.get("reason", ""),
                map_image=s.get("map_image"),
                map_images=s.get("map_images", {}),
            )
        )
    return ModelSummary(
        model=d["model"],
        cycle_utc=datetime.strptime(d["cycle_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc),
        fetched_at_utc=datetime.strptime(d["fetched_at_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc),
        steps=steps,
        gif_path=d.get("gif_path"),
        meteogram_path=d.get("meteogram_path"),
        snow_depth_summary=d.get("snow_depth_summary", {}),
        tokyo_hourly_precip={str(k): float(v) for k, v in (d.get("tokyo_hourly_precip") or {}).items()},
        point_hourly_precip={
            str(pid): {str(k): float(v) for k, v in (pmap or {}).items()}
            for pid, pmap in (d.get("point_hourly_precip") or {}).items()
        },
        point_steps=d.get("point_steps") or {},
    )


def _compute_snow_depth_overview(summaries: dict[str, ModelSummary]) -> dict[str, Any]:
    """Summarize peak snow depth estimates and cold-bias potentials across models."""
    by_region: dict[str, Any] = {}
    for region_key in ("tokyo_point", "central_23wards", "tokyo_all"):
        vals = []
        cold_vals = []
        per_model = {}
        for m, s in sorted(summaries.items()):
            sd = (s.snow_depth_summary or {}).get(region_key)
            if sd:
                vals.append(float(sd["peak_depth_cm"]))
                cold_vals.append(float(sd.get("cold_potential_cm", sd["peak_depth_cm"])))
                per_model[m] = sd
        if vals:
            by_region[region_key] = {
                "mean_peak_cm": round(sum(vals) / len(vals), 1),
                "min_peak_cm": round(min(vals), 1),
                "max_peak_cm": round(max(vals), 1),
                "mean_cold_potential_cm": round(sum(cold_vals) / len(cold_vals), 1),
                "max_cold_potential_cm": round(max(cold_vals), 1),
                "per_model": per_model,
            }
    return by_region


def run_pipeline(
    cfg: dict[str, Any],
    models: list[str] | None = None,
    force: bool = False,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Run one cycle-check & dynamic generation pass for all configured models."""
    from .blender import (
        build_blended_forecast,
        build_gfs_weekly_forecast,
        build_hourly_48h_series,
        build_locations_forecasts,
    )
    from .viewer import build_dashboard_html

    target_models = models or list(cfg["forecast"]["models"])
    output_dir = Path(cfg["paths"]["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    state = StateStore(cfg["paths"]["state_file"])

    updated_summaries: dict[str, ModelSummary] = {}
    run_results: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for m in target_models:
        try:
            summary, info = _process_model(m, cfg, state, force=force, use_cache=use_cache)
            run_results[m] = info
            if summary is not None:
                updated_summaries[m] = summary
        except Exception as exc:
            logger.exception("Error processing model %s", m)
            errors[m] = str(exc)
            run_results[m] = {"model": m, "updated": False, "error": str(exc)}

    # Load all latest model summaries (including models skipped because unchanged)
    all_summaries_dict = _load_existing_summaries(output_dir, list(cfg["forecast"]["models"]))
    all_summaries_objs: dict[str, ModelSummary] = {}
    for m, d in all_summaries_dict.items():
        all_summaries_objs[m] = updated_summaries[m] if m in updated_summaries else _summary_from_dict(d)

    blended = build_blended_forecast(all_summaries_objs, cfg) if all_summaries_objs else None
    locations = build_locations_forecasts(all_summaries_objs, cfg) if all_summaries_objs else {}
    tokyo_loc = locations.get("tokyo") or next(iter(locations.values()), {})
    hourly_48h = tokyo_loc.get("hourly_48h") or (build_hourly_48h_series(all_summaries_objs, cfg) if all_summaries_objs else None)
    weekly_gfs = tokyo_loc.get("weekly_gfs") or build_gfs_weekly_forecast(all_summaries_objs.get("gfs"), cfg)

    consensus = compute_cross_model_consensus(all_summaries_objs) if all_summaries_objs else None
    snow_depth_overview = _compute_snow_depth_overview(all_summaries_objs) if all_summaries_objs else {}

    report_path = output_dir / "report.json"
    existing_report: dict[str, Any] = {}
    if report_path.exists():
        try:
            with report_path.open("r", encoding="utf-8") as f:
                existing_report = json.load(f)
        except Exception:
            existing_report = {}

    report = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "project_name": cfg.get("project_name", "Tokyo Snow Watch"),
        "forecast_config": cfg.get("forecast", {}),
        "thresholds": cfg["snow_detection"],
        "snow_depth_model": cfg.get("snow_depth_model", {}),
        "run_results": run_results,
        "errors": errors,
        "consensus": consensus or existing_report.get("consensus"),
        "blended": blended or existing_report.get("blended"),
        "locations": locations or existing_report.get("locations", {}),
        "hourly_48h": hourly_48h or existing_report.get("hourly_48h"),
        "weekly_gfs": weekly_gfs or existing_report.get("weekly_gfs", []),
        "snow_depth_overview": snow_depth_overview,
        "models": all_summaries_dict,
        "state": state.data,
    }

    with report_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    dashboard_path = output_dir / "index.html"
    build_dashboard_html(report, dashboard_path)
    report["dashboard_html"] = str(dashboard_path)

    return report
