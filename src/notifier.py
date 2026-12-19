"""Alert logger and Webhook notifier (Slack / Discord / Generic JSON)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .models import ModelSummary, SnowLevel

logger = logging.getLogger(__name__)
JST = timezone(timedelta(hours=9))


def format_alert_message(
    summary: ModelSummary,
    transition_info: dict[str, Any],
) -> str:
    """Build concise Japanese alert text for snowfall detection events."""
    cycle_jst = summary.cycle_utc.astimezone(JST).strftime("%Y/%m/%d %H:%M JST")
    transition = transition_info["transition"]
    model_upper = summary.model.upper()

    snow_steps = [
        s for s in summary.steps
        if s.all_tokyo_max_level >= SnowLevel.WATCH
    ]

    pt_sd = (summary.snow_depth_summary or {}).get("tokyo_point", {})
    w_sd = (summary.snow_depth_summary or {}).get("central_23wards", {})
    pt_peak = pt_sd.get("peak_depth_cm", 0.0)
    pt_lo = pt_sd.get("peak_range_low_cm", 0.0)
    pt_hi = pt_sd.get("peak_range_high_cm", 0.0)
    pt_dur = pt_sd.get("snow_duration_hours", 0)
    w_peak = w_sd.get("peak_depth_cm", 0.0)

    lines = [
        f"❄️ [Tokyo Snow Watch] {model_upper} 更新検知 ({transition})",
        f"初期時刻: {summary.cycle_id} ({cycle_jst})",
        f"向こう48時間 ピーク時推定総積雪（独自試算）: 都心 {pt_peak:.1f} cm（目安 {pt_lo:.0f}〜{pt_hi:.0f} cm / 降雪約{pt_dur}時間） | 23区最大 {w_peak:.1f} cm",
    ]
    if snow_steps:
        lines.append("降雪シグナル対象時刻 (直近48時間):")
        for s in snow_steps[:10]:
            v_jst = s.valid_utc.astimezone(JST).strftime("%m/%d %H:%M JST")
            lines.append(
                f"  - +{s.lead_hours:02d}h ({v_jst}): "
                f"推定積雪 都心 {s.tokyo_snow_depth_cm:.1f}cm (+{s.tokyo_new_snow_cm:.1f}cm) / 23区最大 {s.wards_snow_depth_cm:.1f}cm "
                f"[降水 {s.tokyo_precip_mmh:.1f}mm/h, 850T {s.tokyo_t850_c:.1f}℃, 925T {s.tokyo_t925_c:.1f}℃]"
            )
    else:
        lines.append("直近48時間において東京メッシュでの降雪シグナルはなし。")
    return "\n".join(lines)


def dispatch_alert(
    summary: ModelSummary,
    transition_info: dict[str, Any],
    cfg: dict[str, Any],
    force_notify: bool = False,
) -> dict[str, Any]:
    """Write alert record to JSONL log and optionally send Webhook notification."""
    notif_cfg = cfg.get("notifications", {})
    min_level = int(cfg.get("snow_detection", {}).get("notify_min_level", 1))
    notify_on_clear = bool(notif_cfg.get("notify_on_clear", True))

    cur_level = int(summary.peak_all_tokyo_level)
    transition = transition_info["transition"]

    should_alert = force_notify or (
        cur_level >= min_level and transition in ("NEW_SNOW_ALERT", "ESCALATED", "CONTINUED_SNOW_ALERT", "DOWNGRADED")
    ) or (
        notify_on_clear and transition == "CLEARED"
    )

    message = format_alert_message(summary, transition_info)
    record = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": summary.model,
        "cycle_id": summary.cycle_id,
        "transition": transition,
        "peak_wards_level": int(summary.peak_wards_level),
        "peak_all_tokyo_level": cur_level,
        "alert_triggered": should_alert,
        "webhook_sent": False,
        "message": message,
    }

    if should_alert:
        alerts_log = Path(cfg["paths"]["alerts_log"])
        alerts_log.parent.mkdir(parents=True, exist_ok=True)
        with alerts_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        webhook_url = (notif_cfg.get("webhook_url") or "").strip()
        if webhook_url:
            fmt = notif_cfg.get("webhook_format", "auto")
            if fmt == "auto":
                if "discord.com/api/webhooks" in webhook_url:
                    fmt = "discord"
                elif "hooks.slack.com" in webhook_url:
                    fmt = "slack"
                else:
                    fmt = "json"

            if fmt == "discord":
                payload: dict[str, Any] = {"content": message}
            elif fmt == "slack":
                payload = {"text": message}
            else:
                payload = record

            try:
                resp = requests.post(webhook_url, json=payload, timeout=15)
                resp.raise_for_status()
                record["webhook_sent"] = True
                logger.info("Webhook alert sent (%s): %s", fmt, summary.model)
            except Exception as exc:
                logger.error("Failed to send webhook alert: %s", exc)
                record["webhook_error"] = str(exc)

    return record
