#!/usr/bin/env python3
"""Run one update-check & weather map generation pass for GFS and JMA MSM."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.pipeline import run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tokyo Snow Watch: Fetch latest GFS & MSM (48h), generate weather maps, detect snowfall."
    )
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    parser.add_argument(
        "--models", nargs="+", choices=["gfs", "msm"], default=None,
        help="Models to check/process (default: from config.yaml)",
    )
    parser.add_argument("--force", action="store_true", help="Re-process even if cycle_id is unchanged")
    parser.add_argument("--no-cache", action="store_true", help="Ignore cached .npz mesh data")
    parser.add_argument("--json", action="store_true", help="Print compact JSON summary to stdout")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable DEBUG logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    cfg = load_config(args.config)
    report = run_pipeline(
        cfg,
        models=args.models,
        force=args.force,
        use_cache=not args.no_cache,
    )

    if args.json:
        blended = report.get("blended") or {}
        print(json.dumps({
            "generated_at_utc": report["generated_at_utc"],
            "run_results": report["run_results"],
            "blended_summary": blended.get("summary"),
            "blended_regime": blended.get("regime_label"),
            "consensus": report["consensus"],
            "errors": report["errors"],
            "dashboard_html": report["dashboard_html"],
        }, ensure_ascii=False, indent=2))
    else:
        print("\n=== Tokyo Snow Watch Summary (1-Week Range) ===")
        for m, res in report["run_results"].items():
            if res.get("error"):
                print(f"  [{m.upper()}] ERROR: {res['error']}")
            elif not res.get("updated"):
                print(f"  [{m.upper()}] 変化なし ({res.get('cycle_id')})")
            else:
                print(
                    f"  [{m.upper()}] 更新完了 {res['cycle_id']} ({res['transition']}) | "
                    f"23区最大: {res['peak_wards_ja']} / 全域最大: {res['peak_all_tokyo_ja']}"
                )
        blended = report.get("blended")
        if blended:
            b48 = blended["summary"]["within_48h"]["tokyo_point"]
            b7d = blended["summary"]["week_168h"]["tokyo_point"]
            print(
                f"  [BLENDED] {blended['regime_label']} | "
                f"48hピーク: {b48['peak_depth_cm']:.1f}cm (低温ブレ {b48['cold_potential_cm']:.1f}cm) | "
                f"1週間ピーク: {b7d['peak_depth_cm']:.1f}cm (低温ブレ {b7d['cold_potential_cm']:.1f}cm)"
            )
        cons = report.get("consensus")
        if cons:
            print(
                f"  [CONSENSUS] 総合最大: {cons['max_any_ja']} | "
                f"両モデル一致最大: {cons['max_consensus_ja']}"
            )
        print(f"  Dashboard: {report['dashboard_html']}")

    return 1 if report.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
