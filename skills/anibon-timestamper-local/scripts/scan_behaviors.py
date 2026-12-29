#!/usr/bin/env python3
"""CLI runner to scan cropped webcam behaviors for anibon-timestamper-local."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

_LIB_DIR = str(Path(__file__).resolve().parents[3] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from common.config import DEFAULT_CHAT_PATH, DEFAULT_PORT, PRIMARY_HOST
from common.lmstudio import resolve_endpoint, resolve_model
from process.behavior_hook import BehaviorJob, run_behavior_job
from process.behavior_scanner import DEFAULT_WIKI_ROOT, extract_video_id


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Scan cropped 320x320 webcam behaviors via local Gemma 4.")
    ap.add_argument("workspace", nargs="?", default="", help="youtube_<ID>_workspace path (or omit with --video-id)")
    ap.add_argument("--video-id", default="", help="YouTube video ID (uses HLS 480p + chunk_webcam)")
    ap.add_argument("--video-file", default=None, help="Optional local MP4 override")
    ap.add_argument("--cache-dir", default="/tmp/anibon_hls_cache", help="Workspace cache dir when using --video-id")
    ap.add_argument("--endpoint", default=f"http://{PRIMARY_HOST}:{DEFAULT_PORT}{DEFAULT_CHAT_PATH}")
    ap.add_argument("--model", default="auto")
    ap.add_argument("--step-sec", type=int, default=300)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--webcam-corner", default="auto")
    ap.add_argument("--pause-file", default="")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write-wiki", action="store_true")
    ap.add_argument("--rebuild-index", action="store_true")
    ap.add_argument("--wiki-root", default=str(DEFAULT_WIKI_ROOT))
    return ap


def _resolve_workspace(args: argparse.Namespace) -> tuple[Path, str]:
    if args.workspace:
        ws = Path(args.workspace).expanduser().resolve()
        return ws, args.video_id or extract_video_id(ws)
    if args.video_id:
        return Path(args.cache_dir).expanduser() / args.video_id, args.video_id
    raise SystemExit("Error: provide a workspace path or --video-id.")


def main() -> int:
    args = build_parser().parse_args()
    ws, vid = _resolve_workspace(args)
    endpoint = args.endpoint if args.dry_run else resolve_endpoint(args.endpoint)
    model = args.model if (args.dry_run and args.model != "auto") else (
        "auto" if args.dry_run else resolve_model(args.model, endpoint)
    )
    job = BehaviorJob(
        workspace=ws,
        video_id=vid,
        endpoint=endpoint,
        model=model,
        step_sec=args.step_sec,
        workers=args.workers,
        preferred_corner=args.webcam_corner,
        video_source=args.video_file,
        pause_file=Path(args.pause_file) if args.pause_file else None,
        resume=not args.no_resume,
        dry_run=args.dry_run,
        write_wiki=args.write_wiki,
        rebuild_index=args.rebuild_index,
        wiki_root=Path(args.wiki_root),
    )
    status = run_behavior_job(job)
    return 0 if status in ("done", "skipped", "dry_run", "paused") else 1


if __name__ == "__main__":
    raise SystemExit(main())
