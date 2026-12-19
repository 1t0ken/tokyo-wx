#!/usr/bin/env python3
"""Lightweight FastAPI dashboard server for Tokyo Snow Watch."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.pipeline import run_pipeline


def create_app(config_path: str | None = None) -> FastAPI:
    cfg = load_config(config_path)
    output_dir = Path(cfg["paths"]["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Tokyo Snow Watch", version="1.0.0")

    @app.get("/api/report")
    def get_report() -> JSONResponse:
        report_path = output_dir / "report.json"
        if not report_path.exists():
            raise HTTPException(status_code=404, detail="No report generated yet. Run POST /api/refresh.")
        return JSONResponse(json.loads(report_path.read_text(encoding="utf-8")))

    @app.post("/api/refresh")
    def refresh(force: bool = False) -> dict[str, Any]:
        report = run_pipeline(cfg, force=force, use_cache=not force)
        return {
            "generated_at_utc": report["generated_at_utc"],
            "run_results": report["run_results"],
            "consensus": report["consensus"],
            "errors": report["errors"],
        }

    @app.get("/")
    def index() -> FileResponse:
        idx = output_dir / "index.html"
        if not idx.exists():
            raise HTTPException(status_code=404, detail="Dashboard not generated yet.")
        return FileResponse(idx)

    app.mount("/", StaticFiles(directory=str(output_dir), html=True), name="output")
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Tokyo Snow Watch interactive dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    app = create_app(args.config)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
