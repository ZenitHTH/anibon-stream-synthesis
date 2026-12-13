#!/usr/bin/env python3
"""Dual-GPU streaming CLI: RX7600 prechunk (audio.cpp+whisper+shazam) -> P100 LM Studio."""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / "lib"), str(_ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import batch_transcribe_slices as bts
from common.lmstudio import resolve_endpoint, resolve_model
from common.log import log_info, log_stage, log_warn
from common.time import fmt_ts
from process.assembly import finalize_and_assemble_timestamps
from process.audio_separator_engine import DEFAULT_AUDIOCPP_URL
from process.chunk_enrichment import ChunkEnrichConfig, enrich_single_chunk
from process.multimodal import prepare_storyboard_slides
from process.parity_gates import ensure_mood_555
from process.runners.recursive import _process_single_recursive_chunk, _should_skip_cached_chunk
from process.stem_transcribe import DEFAULT_WHISPER_ENDPOINT, StemSliceConfig
from process.stream_pipeline import StreamPipelineConfig, compute_chunk_windows, run_dual_gpu_stream


@dataclass
class _StreamTracker:
    """Thread-safe counters for scannable Dual-GPU status & anomaly reporting."""

    total_slices: int
    total_chunks: int
    lock: threading.Lock = field(default_factory=threading.Lock)
    rx_done: int = 0
    rx_cached: int = 0
    rx_failed: int = 0
    rx_shazam: int = 0
    rx_live_started: bool = False
    p100_done: int = 0
    p100_stamps: int = 0

    def snapshot(self) -> str:
        with self.lock:
            return (
                f"RX7600={self.rx_done}/{self.total_slices} "
                f"(cached={self.rx_cached}, fail={self.rx_failed}, shazam={self.rx_shazam}) | "
                f"P100={self.p100_done}/{self.total_chunks} (stamps={self.p100_stamps})"
            )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct CLI parser for dual-GPU streaming pipeline."""
    ap = argparse.ArgumentParser(description="Overlapped RX7600 prechunk + P100 LM Studio timestamper.")
    ap.add_argument("audio", type=Path, help="Input audio/video file")
    ap.add_argument("--workspace", "-w", type=Path, required=True, help="Workspace directory")
    ap.add_argument("--whisper-endpoint", default=DEFAULT_WHISPER_ENDPOINT, help="whisper.cpp endpoint")
    ap.add_argument("--audiocpp-url", default=DEFAULT_AUDIOCPP_URL, help="audio.cpp server URL")
    ap.add_argument("--slice-sec", type=float, default=30.0, help="Prechunk slice size (sec)")
    ap.add_argument("--block", type=float, default=150.0, help="Chunk window duration (sec)")
    ap.add_argument("--overlap", type=float, default=15.0, help="Chunk overlap duration (sec)")
    ap.add_argument("--shazam-delay", type=float, default=0.5, help="Delay before each Shazam call (sec)")
    ap.add_argument("--slice-delay", type=float, default=0.25, help="Cooldown after each slice (sec)")
    ap.add_argument("--no-shazam", action="store_true", help="Disable Shazam instrumental scan")
    ap.add_argument("--no-resume", action="store_true", help="Re-run all P100 chunks instead of resuming")
    ap.add_argument("--lm-endpoint", default="http://100.115.25.30:1234", help="LM Studio API base URL")
    ap.add_argument("--model", default="", help="Optional LM Studio model override")
    ap.add_argument("--dry-run", action="store_true", help="Print planned slice/chunk schedule and exit")
    return ap


def _load_slice_segments(slice_json: Path, offset: float) -> list[dict]:
    if not slice_json.is_file():
        return []
    data = json.loads(slice_json.read_text(encoding="utf-8"))
    return [s for raw in data.get("segments", []) if (s := bts.parse_and_shift_segment(raw, offset))]


def _log_live_slice(
    tracker: _StreamTracker, idx: int, offset: float, dur: float,
    ok: bool, segs: list[dict], anchor: Optional[dict], elapsed: float,
) -> None:
    pct = 100.0 * tracker.rx_done / max(1, tracker.total_slices)
    span = f"{fmt_ts(int(offset))}-{fmt_ts(int(offset + dur))}"
    song = f"{anchor['title']} - {anchor['artist']}" if anchor else "-"
    if not ok:
        log_warn("rx7600", f"slice {idx:04d}/{tracker.total_slices:04d} ({pct:5.1f}%) | {span} | FAILED ({elapsed:.1f}s)")
    else:
        log_info("rx7600", f"slice {idx:04d}/{tracker.total_slices:04d} ({pct:5.1f}%) | {span} | segs={len(segs)} | shazam={song} | {elapsed:.1f}s")


def _make_slice_fn(cfg: StreamPipelineConfig, tracker: _StreamTracker):
    """Build single-slice RX7600 worker callback with grouped cache log & per-slice metrics."""
    cache_dir = cfg.workspace / "whisper_slices_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    stem_cfg = StemSliceConfig(
        slice_sec=cfg.slice_sec, audiocpp_url=cfg.audiocpp_url,
        whisper_endpoint=cfg.whisper_endpoint, run_shazam=cfg.run_shazam,
        shazam_delay_sec=cfg.shazam_delay_sec,
    )

    def _run_slice(idx: int, offset: float, dur: float) -> tuple[list[dict], Optional[dict]]:
        slice_json = cache_dir / f"slice_{idx:04d}.json"
        was_cached = slice_json.is_file() and slice_json.stat().st_size > 50
        t0 = time.monotonic()
        ok, anchor = bts._process_slice_with_anchor(
            cfg.audio_path, idx, offset, dur, cache_dir,
            cfg.whisper_endpoint, stem_cfg=stem_cfg, slice_delay=cfg.slice_delay_sec,
        )
        segs = _load_slice_segments(slice_json, offset) if ok else []
        with tracker.lock:
            tracker.rx_done += 1
            if was_cached:
                tracker.rx_cached += 1
                return segs, anchor
            if not tracker.rx_live_started:
                tracker.rx_live_started = True
                log_info("rx7600", f"fast-forward: skipped {tracker.rx_cached} cached slices -> live from slice {idx:04d}/{tracker.total_slices:04d}")
            tracker.rx_failed += 0 if ok else 1
            tracker.rx_shazam += 1 if anchor else 0
        _log_live_slice(tracker, idx, offset, dur, ok, segs, anchor, time.monotonic() - t0)
        return segs, anchor

    return _run_slice


def _make_consumer_fn(
    cfg: StreamPipelineConfig, tracker: _StreamTracker,
    endpoint: str, model: str, state: dict, no_resume: bool,
):
    """Build P100 sequential chunk enrichment + recursive timestamping callback with resume."""
    slides_dir = prepare_storyboard_slides(cfg.workspace)
    enrich_cfg = ChunkEnrichConfig(
        workspace=cfg.workspace, audio_source=cfg.audio_path,
        video_source=cfg.audio_path, slides_dir=slides_dir,
    )
    out_dir, tiles_dir = cfg.workspace / "recursive_outputs", cfg.workspace / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    def _consume_chunk(chunk_path: Path) -> None:
        ch_num = int(chunk_path.stem.split("_")[1])
        chunk_idx = f"chunk_{ch_num:02d}"
        skip, c_topic, c_summary = _should_skip_cached_chunk(
            out_dir / f"{chunk_idx}.json", no_resume, state["timestamps"], chunk_idx
        )
        if skip:
            state["topic"] = c_topic or state["topic"]
            state["summary"] = c_summary or state["summary"]
        else:
            ensure_mood_555(cfg.workspace)
            enrich_single_chunk(chunk_path, enrich_cfg)
            state["topic"], state["summary"] = _process_single_recursive_chunk(
                chunk_path=chunk_path, ch_num=ch_num, workspace=cfg.workspace, output_dir=out_dir,
                endpoint=endpoint, model=model, lang="th", max_tokens=1800, temperature=0.2,
                signals_map={}, mappings=None, slides_dir=slides_dir, tiles_dir=tiles_dir,
                is_multimodal=True, world_identity_dir=None, glossary=None, args=None,
                all_timestamps=state["timestamps"], current_topic_title=state["topic"],
                rolling_summary=state["summary"], total_chunks=tracker.total_chunks, webcam_source=cfg.audio_path,
            )
        with tracker.lock:
            tracker.p100_done += 1
            tracker.p100_stamps = len(state["timestamps"])
        log_info("status", tracker.snapshot())

    return _consume_chunk


def main() -> int:
    args = build_arg_parser().parse_args()
    cfg = StreamPipelineConfig(
        workspace=args.workspace.expanduser().resolve(), audio_path=args.audio.expanduser().resolve(),
        whisper_endpoint=args.whisper_endpoint, audiocpp_url=args.audiocpp_url,
        slice_sec=args.slice_sec, block_sec=args.block, overlap_sec=args.overlap,
        shazam_delay_sec=args.shazam_delay, slice_delay_sec=args.slice_delay, run_shazam=not args.no_shazam,
    )
    total_dur = bts.get_audio_duration(cfg.audio_path)
    num_slices = max(1, int((total_dur + cfg.slice_sec - 1) // cfg.slice_sec))
    windows = compute_chunk_windows(total_dur, cfg.block_sec, cfg.overlap_sec)
    if args.dry_run:
        log_info("stream", f"dry-run: dur={total_dur:.1f}s slices={num_slices} chunks={len(windows)}")
        return 0
    endpoint = resolve_endpoint(args.lm_endpoint)
    model = resolve_model(args.model, endpoint)
    tracker = _StreamTracker(total_slices=num_slices, total_chunks=len(windows))
    state = {"topic": "เปิดสตรีม", "summary": "", "timestamps": []}
    log_stage(f"DUAL-GPU STREAM :: {num_slices} slices ({cfg.slice_sec}s) -> {len(windows)} chunks ({cfg.block_sec}s)")
    run_dual_gpu_stream(cfg, total_dur, _make_slice_fn(cfg, tracker), _make_consumer_fn(cfg, tracker, endpoint, model, state, args.no_resume))
    if state["timestamps"]:
        finalize_and_assemble_timestamps(cfg.workspace, state["timestamps"], endpoint, model, 0.2, 2400, False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
