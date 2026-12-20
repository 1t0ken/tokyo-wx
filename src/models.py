"""Core data structures for GFS/MSM gridded slices and snowfall detection."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import IntEnum
from typing import Any

import numpy as np


class SnowLevel(IntEnum):
    NONE = 0
    WATCH = 1       # みぞれ・降雪の可能性
    SNOW = 2        # 降雪予想
    HEAVY_SNOW = 3  # 大雪警戒

    @property
    def label_ja(self) -> str:
        return {
            SnowLevel.NONE: "降雪なし",
            SnowLevel.WATCH: "みぞれ・雪混じり",
            SnowLevel.SNOW: "降雪シグナル",
            SnowLevel.HEAVY_SNOW: "まとまった降雪",
        }[self]

    @property
    def badge_color(self) -> str:
        return {
            SnowLevel.NONE: "#64748b",
            SnowLevel.WATCH: "#38bdf8",
            SnowLevel.SNOW: "#6366f1",
            SnowLevel.HEAVY_SNOW: "#ec4899",
        }[self]


@dataclass
class GridSlice:
    """Single forecast valid-time gridded slice covering the Kanto map domain."""
    model: str                 # "gfs" or "msm"
    cycle_utc: datetime        # Model init time (UTC)
    valid_utc: datetime        # Forecast valid time (UTC)
    lead_hours: int            # Forecast lead time in hours relative to cycle_utc
    # Precipitation grid (mm/h)
    precip_lats: np.ndarray    # 1D ascending latitudes
    precip_lons: np.ndarray    # 1D ascending longitudes
    precip_mmh: np.ndarray     # 2D [lat, lon] in mm/h
    # Upper-air temperature grid (°C)
    temp_lats: np.ndarray      # 1D ascending latitudes
    temp_lons: np.ndarray      # 1D ascending longitudes
    t850_c: np.ndarray         # 2D [lat, lon] 850 hPa temp in °C
    t925_c: np.ndarray         # 2D [lat, lon] 925 hPa temp in °C
    # Optional moisture & wind fields for Tw925 wet-bulb and Tokyo Bay vs N/NW wind adjustment
    rh925_pct: np.ndarray | None = None
    u10_ms: np.ndarray | None = None
    v10_ms: np.ndarray | None = None
    # Optional surface fields (raw Lsurf/surface forecast display only; NOT used in snow depth)
    t2m_c: np.ndarray | None = None
    tmax_c: np.ndarray | None = None
    tmin_c: np.ndarray | None = None
    tcdc_pct: np.ndarray | None = None
    rh2m_pct: np.ndarray | None = None
    prmsl_hpa: np.ndarray | None = None
    # Optional extra fields
    spliced_from_cycle: str | None = None
    precip_note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def cycle_id(self) -> str:
        return self.cycle_utc.strftime("%Y%m%d_%H%MZ")

    @property
    def valid_iso(self) -> str:
        return self.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


@dataclass
class MeshStepEvaluation:
    """Snowfall evaluation for a single valid time & model."""
    valid_utc: datetime
    lead_hours: int
    # Central Tokyo (point)
    tokyo_precip_mmh: float
    tokyo_t850_c: float
    tokyo_t925_c: float
    tokyo_level: SnowLevel
    # 23 Wards mesh stats
    wards_max_precip_mmh: float
    wards_min_t850_c: float
    wards_min_t925_c: float
    wards_max_level: SnowLevel
    wards_snow_grid_ratio: float
    # Full Tokyo mesh (incl. Tama)
    all_tokyo_max_precip_mmh: float
    all_tokyo_min_t850_c: float
    all_tokyo_min_t925_c: float
    all_tokyo_max_level: SnowLevel
    all_tokyo_snow_grid_ratio: float
    # Snowpack depth estimates (cm)
    tokyo_snow_fraction: float = 0.0
    tokyo_new_snow_cm: float = 0.0
    tokyo_snow_depth_cm: float = 0.0
    wards_new_snow_cm: float = 0.0
    wards_snow_depth_cm: float = 0.0
    all_tokyo_snow_depth_cm: float = 0.0
    # Optional 925hPa RH & 10m wind at Tokyo point (for Tw925 + wind-direction snow model)
    tokyo_rh925_pct: float | None = None
    tokyo_u10_ms: float | None = None
    tokyo_v10_ms: float | None = None
    # Optional surface forecast fields at Tokyo point (for display/raw JSON only; NOT used in snow depth)
    tokyo_t2m_c: float | None = None
    tokyo_tmax_c: float | None = None
    tokyo_tmin_c: float | None = None
    tokyo_tcdc_pct: float | None = None
    tokyo_rh2m_pct: float | None = None
    tokyo_prmsl_hpa: float | None = None
    # Metadata
    spliced_from_cycle: str | None = None
    reason: str = ""
    map_image: str | None = None
    map_images: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        pt_dict: dict[str, Any] = {
            "precip_mmh": round(self.tokyo_precip_mmh, 2),
            "t850_c": round(self.tokyo_t850_c, 2),
            "t925_c": round(self.tokyo_t925_c, 2),
            "level": int(self.tokyo_level),
            "level_name": self.tokyo_level.name,
            "level_ja": self.tokyo_level.label_ja,
            "snow_fraction": round(self.tokyo_snow_fraction, 2),
            "new_snow_cm": round(self.tokyo_new_snow_cm, 2),
            "snow_depth_cm": round(self.tokyo_snow_depth_cm, 1),
        }
        if self.tokyo_rh925_pct is not None:
            pt_dict["rh925_pct"] = round(self.tokyo_rh925_pct, 1)
        if self.tokyo_u10_ms is not None:
            pt_dict["u10_ms"] = round(self.tokyo_u10_ms, 2)
        if self.tokyo_v10_ms is not None:
            pt_dict["v10_ms"] = round(self.tokyo_v10_ms, 2)
        if self.tokyo_t2m_c is not None:
            pt_dict["t2m_c"] = round(self.tokyo_t2m_c, 1)
        if self.tokyo_tmax_c is not None:
            pt_dict["tmax_c"] = round(self.tokyo_tmax_c, 1)
        if self.tokyo_tmin_c is not None:
            pt_dict["tmin_c"] = round(self.tokyo_tmin_c, 1)
        if self.tokyo_tcdc_pct is not None:
            pt_dict["tcdc_pct"] = round(self.tokyo_tcdc_pct, 1)
        if self.tokyo_rh2m_pct is not None:
            pt_dict["rh2m_pct"] = round(self.tokyo_rh2m_pct, 1)
        if self.tokyo_prmsl_hpa is not None:
            pt_dict["prmsl_hpa"] = round(self.tokyo_prmsl_hpa, 1)
        return {
            "valid_utc": self.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "lead_hours": self.lead_hours,
            "tokyo_point": pt_dict,
            "central_23wards": {
                "max_precip_mmh": round(self.wards_max_precip_mmh, 2),
                "min_t850_c": round(self.wards_min_t850_c, 2),
                "min_t925_c": round(self.wards_min_t925_c, 2),
                "max_level": int(self.wards_max_level),
                "max_level_name": self.wards_max_level.name,
                "max_level_ja": self.wards_max_level.label_ja,
                "snow_grid_ratio": round(self.wards_snow_grid_ratio, 3),
                "new_snow_cm": round(self.wards_new_snow_cm, 2),
                "snow_depth_cm": round(self.wards_snow_depth_cm, 1),
            },
            "tokyo_all": {
                "max_precip_mmh": round(self.all_tokyo_max_precip_mmh, 2),
                "min_t850_c": round(self.all_tokyo_min_t850_c, 2),
                "min_t925_c": round(self.all_tokyo_min_t925_c, 2),
                "max_level": int(self.all_tokyo_max_level),
                "max_level_name": self.all_tokyo_max_level.name,
                "max_level_ja": self.all_tokyo_max_level.label_ja,
                "snow_grid_ratio": round(self.all_tokyo_snow_grid_ratio, 3),
                "snow_depth_cm": round(self.all_tokyo_snow_depth_cm, 1),
            },
            "spliced_from_cycle": self.spliced_from_cycle,
            "reason": self.reason,
            "map_image": self.map_image,
            "map_images": self.map_images,
        }


@dataclass
class ModelSummary:
    """Summary of one model run over its forecast window."""
    model: str
    cycle_utc: datetime
    fetched_at_utc: datetime
    steps: list[MeshStepEvaluation] = field(default_factory=list)
    gif_path: str | None = None
    meteogram_path: str | None = None
    snow_depth_summary: dict[str, Any] = field(default_factory=dict)
    tokyo_hourly_precip: dict[str, float] = field(default_factory=dict)
    point_hourly_precip: dict[str, dict[str, float]] = field(default_factory=dict)
    point_steps: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    @property
    def cycle_id(self) -> str:
        return self.cycle_utc.strftime("%Y%m%d_%H%MZ")

    @property
    def peak_wards_level(self) -> SnowLevel:
        if not self.steps:
            return SnowLevel.NONE
        return max(s.wards_max_level for s in self.steps)

    @property
    def peak_all_tokyo_level(self) -> SnowLevel:
        if not self.steps:
            return SnowLevel.NONE
        return max(s.all_tokyo_max_level for s in self.steps)

    @property
    def peak_tokyo_point_level(self) -> SnowLevel:
        if not self.steps:
            return SnowLevel.NONE
        return max(s.tokyo_level for s in self.steps)

    def to_dict(self) -> dict[str, Any]:
        snow_steps_wards = [
            s.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
            for s in self.steps
            if s.wards_max_level >= SnowLevel.WATCH
        ]
        snow_steps_all = [
            s.valid_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
            for s in self.steps
            if s.all_tokyo_max_level >= SnowLevel.WATCH
        ]
        return {
            "model": self.model,
            "cycle_id": self.cycle_id,
            "cycle_utc": self.cycle_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "fetched_at_utc": self.fetched_at_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "peak_tokyo_point_level": int(self.peak_tokyo_point_level),
            "peak_tokyo_point_ja": self.peak_tokyo_point_level.label_ja,
            "peak_wards_level": int(self.peak_wards_level),
            "peak_wards_ja": self.peak_wards_level.label_ja,
            "peak_all_tokyo_level": int(self.peak_all_tokyo_level),
            "peak_all_tokyo_ja": self.peak_all_tokyo_level.label_ja,
            "snow_valid_times_wards": snow_steps_wards,
            "snow_valid_times_all": snow_steps_all,
            "snow_depth_summary": self.snow_depth_summary,
            "tokyo_hourly_precip": self.tokyo_hourly_precip,
            "point_hourly_precip": self.point_hourly_precip,
            "point_steps": self.point_steps,
            "gif_path": self.gif_path,
            "meteogram_path": self.meteogram_path,
            "steps": [s.to_dict() for s in self.steps],
        }
