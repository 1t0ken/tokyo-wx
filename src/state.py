"""Persistent cycle tracking and alert transition state manager."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import ModelSummary, SnowLevel


class StateStore:
    """Tracks processed GFS/MSM cycles and snowfall alert state transitions."""

    def __init__(self, state_file: str | Path) -> None:
        self.path = Path(state_file)
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"models": {}, "updated_at_utc": None}
        try:
            with self.path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"models": {}, "updated_at_utc": None}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        tmp.replace(self.path)

    def get_last_cycle_id(self, model: str) -> str | None:
        return self.data.get("models", {}).get(model, {}).get("last_cycle_id")

    def get_model_state(self, model: str) -> dict[str, Any]:
        return self.data.get("models", {}).get(model, {})

    def record_run(self, summary: ModelSummary) -> dict[str, Any]:
        """Update state for a model run and return transition diff info."""
        models = self.data.setdefault("models", {})
        prev = models.get(summary.model, {})

        prev_cycle = prev.get("last_cycle_id")
        prev_level = int(prev.get("last_peak_all_tokyo_level", 0))
        prev_wards_level = int(prev.get("last_peak_wards_level", 0))

        cur_level = int(summary.peak_all_tokyo_level)
        cur_wards_level = int(summary.peak_wards_level)

        if prev_cycle == summary.cycle_id:
            transition = "REPROCESSED"
        elif prev_level == 0 and cur_level > 0:
            transition = "NEW_SNOW_ALERT"
        elif cur_level > prev_level:
            transition = "ESCALATED"
        elif cur_level > 0 and cur_level == prev_level:
            transition = "CONTINUED_SNOW_ALERT"
        elif prev_level > 0 and cur_level == 0:
            transition = "CLEARED"
        elif prev_level > 0 and cur_level < prev_level:
            transition = "DOWNGRADED"
        else:
            transition = "UPDATED_NO_SNOW"

        history: list[dict[str, Any]] = list(prev.get("history", []))
        entry = {
            "cycle_id": summary.cycle_id,
            "fetched_at_utc": summary.fetched_at_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "peak_wards_level": cur_wards_level,
            "peak_all_tokyo_level": cur_level,
            "transition": transition,
        }
        if not history or history[-1].get("cycle_id") != summary.cycle_id:
            history.append(entry)
            history = history[-24:]
        else:
            history[-1] = entry

        models[summary.model] = {
            "last_cycle_id": summary.cycle_id,
            "last_cycle_utc": summary.cycle_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "last_fetched_at_utc": summary.fetched_at_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "last_peak_wards_level": cur_wards_level,
            "last_peak_wards_ja": SnowLevel(cur_wards_level).label_ja,
            "last_peak_all_tokyo_level": cur_level,
            "last_peak_all_tokyo_ja": SnowLevel(cur_level).label_ja,
            "last_transition": transition,
            "history": history,
        }
        self.save()

        return {
            "model": summary.model,
            "previous_cycle_id": prev_cycle,
            "current_cycle_id": summary.cycle_id,
            "previous_wards_level": prev_wards_level,
            "current_wards_level": cur_wards_level,
            "previous_all_tokyo_level": prev_level,
            "current_all_tokyo_level": cur_level,
            "transition": transition,
        }
