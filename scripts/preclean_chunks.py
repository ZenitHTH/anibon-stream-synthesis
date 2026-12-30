#!/usr/bin/env python3
"""CLI runner for multi-core UTF-8 script-boundary pre-clean garbled scanning."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

_LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from process.garbled_collector import GarbledCollectorOptions
from process.preclean_loop import LoopConfig, run_preclean_loop
from process.preclean_scanner import ScanConfig, scan_workspace_chunks, write_garbled_notes_raw


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Multi-core UTF-8 script-boundary garbled scanner.")
    ap.add_argument("workspace", help="Path to youtube_<VIDEO_ID>_workspace")
    ap.add_argument("--workers", type=int, default=0, help="CPU worker processes (0 = all cores)")
    ap.add_argument("--cluster-window", type=int, default=5, help="Seconds to merge nearby hits")
    ap.add_argument("--span-radius", type=int, default=2, help="Chars to keep around script boundary")
    ap.add_argument("--include-clipped-thai", action="store_true", help="Also flag pure-Thai leading combining marks")
    ap.add_argument("--write-notes", action="store_true", help="Write garbled_notes_raw/preclean_*.txt")
    ap.add_argument("--loop", action="store_true", help="Run Clean -> Scan -> Whisper/LLM Verify loop")
    ap.add_argument("--max-rounds", type=int, default=2, help="Maximum cleanup loop rounds")
    ap.add_argument("--video-file", default=None, help="Local video MP4 for --loop audio slicing")
    ap.add_argument("--endpoint", default=None, help="LM Studio endpoint for --loop resolution")
    ap.add_argument("--model", default=None, help="LM Studio model for --loop resolution")
    ap.add_argument("--json-out", default="", help="Optional path to save JSON report")
    ap.add_argument("--top", type=int, default=20, help="Number of sample hits to display")
    return ap


def _print_summary(report, top: int) -> None:
    reasons = Counter(h.reason for h in report.hits)
    print(
        f"[preclean] chunks={report.chunk_count} workers={report.workers_used} "
        f"elapsed={report.elapsed_ms:.1f}ms hits={len(report.hits)} clusters={len(report.clusters)}"
    )
    print(f"[preclean] reasons={dict(reasons)}")
    for hit in report.clusters[:top]:
        print(f"  {hit.timestamp} [{hit.reason}] {hit.span} ({hit.chunk_name})")


def _save_json(path_str: str, report) -> None:
    payload = {
        "chunk_count": report.chunk_count,
        "workers_used": report.workers_used,
        "elapsed_ms": round(report.elapsed_ms, 2),
        "hit_count": len(report.hits),
        "cluster_count": len(report.clusters),
        "clusters": [h.__dict__ for h in report.clusters],
    }
    Path(path_str).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    args = build_parser().parse_args()
    ws = Path(args.workspace).expanduser().resolve()
    cfg = ScanConfig(
        workers=args.workers,
        cluster_window_sec=args.cluster_window,
        span_radius=args.span_radius,
        include_clipped_thai=args.include_clipped_thai,
    )
    if args.loop:
        opts = GarbledCollectorOptions(video_file=args.video_file, endpoint=args.endpoint, llm_model=args.model)
        result = run_preclean_loop(ws, LoopConfig(max_rounds=args.max_rounds, scan_config=cfg, collector_options=opts))
        print(
            f"[preclean-loop] stop_reason={result.stop_reason} "
            f"rounds={len(result.rounds)} remaining={result.final_clusters}"
        )
        return 0
    report = scan_workspace_chunks(ws, cfg)
    _print_summary(report, args.top)
    if args.write_notes:
        files = write_garbled_notes_raw(ws, report)
        print(f"[preclean] wrote {len(files)} file(s) under {ws / 'garbled_notes_raw'}")
    if args.json_out:
        _save_json(args.json_out, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
