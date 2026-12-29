#!/usr/bin/env python3
"""Compatibility wrapper delegating behavior scans to lib.process.behavior_scanner."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_LIB_DIR = str(Path(__file__).resolve().parents[2] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from common.config import DEFAULT_CHAT_PATH, DEFAULT_PORT, PRIMARY_HOST
from process.behavior_hook import BehaviorJob, run_behavior_job
from process.behavior_scanner import (
    DEFAULT_WIKI_ROOT,
    BehaviorScanConfig,
    BehaviorTarget,
    classify_webcam_crop,
    collect_webcam_chunk_samples,
    extract_video_id,
    is_complete_behavior_json,
    scan_workspace_behaviors,
    summarize_behavior_records,
    update_wiki_source_behaviors,
)

RAW_BEHAVIORS_DIR = DEFAULT_WIKI_ROOT / "raw" / "behaviors"
SOURCES_DIR = DEFAULT_WIKI_ROOT / "wiki" / "sources"
DEFAULT_ENDPOINT = f"http://{PRIMARY_HOST}:{DEFAULT_PORT}{DEFAULT_CHAT_PATH}"
DEFAULT_MODEL = "google/gemma-4-26b-a4b-qat"
_is_complete_behavior_json = is_complete_behavior_json


def run_workspace(ws: Path, args: argparse.Namespace) -> str:
    """Delegate workspace behavior scan to lib.process.behavior_hook (chunk_webcam only)."""
    vid = getattr(args, "video_id", "") or extract_video_id(ws)
    pause_raw = getattr(args, "pause_file", "") or ""
    wiki_root = Path(RAW_BEHAVIORS_DIR).parents[1] if RAW_BEHAVIORS_DIR.name == "behaviors" else DEFAULT_WIKI_ROOT
    job = BehaviorJob(
        workspace=ws,
        video_id=vid,
        endpoint=args.endpoint,
        model=args.model,
        step_sec=int(args.step_sec),
        workers=int(args.workers),
        duration_sec=float(getattr(args, "duration", 0.0) or 0.0),
        pause_file=Path(pause_raw) if pause_raw else None,
        resume=bool(getattr(args, "resume", False)),
        dry_run=bool(getattr(args, "dry_run", False)),
        write_wiki=bool(getattr(args, "write_wiki", False)),
        wiki_root=wiki_root,
    )
    return run_behavior_job(job)


def main() -> None:
    ap = argparse.ArgumentParser(description="Scan cropped webcam frames via local Gemma 4 VLM")
    ap.add_argument("workspaces", nargs="+")
    ap.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--step-sec", type=int, default=300)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--video-id", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--pause-file", default="")
    ap.add_argument("--write-wiki", action="store_true")
    args = ap.parse_args()
    for ws_str in args.workspaces:
        if run_workspace(Path(ws_str), args) == "paused":
            break


if __name__ == "__main__":
    main()
