#!/usr/bin/env python3
"""Continuous polling daemon that tracks GFS (6h) and MSM (3h) updates automatically."""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.pipeline import run_pipeline

_STOP = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _STOP
    logging.info("Received signal %s; shutting down after current cycle.", signum)
    _STOP = True


def main() -> int:
    parser = argparse.ArgumentParser(description="Continuous polling daemon for Tokyo Snow Watch.")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    parser.add_argument("--interval", type=int, default=None, help="Poll interval in minutes")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    cfg = load_config(args.config)
    interval_min = args.interval or int(cfg.get("daemon", {}).get("poll_interval_minutes", 15))
    logging.info("Starting Tokyo Snow Watch daemon (poll every %d min)...", interval_min)

    while not _STOP:
        try:
            report = run_pipeline(cfg, force=False, use_cache=True)
            for m, res in report["run_results"].items():
                logging.info("Poll result [%s]: %s", m.upper(), res.get("transition") or res.get("error"))
        except Exception:
            logging.exception("Unhandled error during polling pass")

        for _ in range(interval_min * 60):
            if _STOP:
                break
            time.sleep(1)

    logging.info("Daemon stopped cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
