"""Dual-GPU Producer-Consumer streaming pipeline (RX7600 prechunk -> P100 LM)."""
from __future__ import annotations

import json
import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from common.time import fmt_ts
from process.stem_transcribe import save_shazam_anchors


@dataclass(frozen=True)
class StreamPipelineConfig:
    """Configuration for overlapped Producer-Consumer prechunk and timestamping."""

    workspace: Path
    audio_path: Path
    whisper_endpoint: str
    audiocpp_url: str
    slice_sec: float = 30.0
    block_sec: float = 150.0
    overlap_sec: float = 15.0
    shazam_delay_sec: float = 0.5
    slice_delay_sec: float = 0.25
    run_shazam: bool = True
    queue_maxsize: int = 0


def compute_chunk_windows(
    total_dur: float, block_sec: float = 150.0, overlap_sec: float = 15.0
) -> list[tuple[int, float, float]]:
    """Compute (chunk_idx, start_sec, end_sec) windows matching prepare_video stride."""
    if total_dur <= 0:
        return []
    stride = max(1.0, float(block_sec) - float(overlap_sec))
    windows: list[tuple[int, float, float]] = []
    idx, start = 0, 0.0
    while start < total_dur:
        windows.append((idx, start, min(float(total_dur), start + float(block_sec))))
        start += stride
        idx += 1
    return windows


def write_stream_chunk_txt(
    chunk_path: Path, segments: list[dict], start_sec: float, end_sec: float
) -> Path:
    """Format chunk header + (HH:MM:SS) transcript lines compatible with load_chunk_file."""
    chunk_path.parent.mkdir(parents=True, exist_ok=True)
    header = f"# {chunk_path.stem} | {fmt_ts(int(start_sec))}-{fmt_ts(int(end_sec))}"
    lines = [
        f"({fmt_ts(int(s['start']))}) {s['text'].strip()}"
        for s in segments
        if s.get("text") and start_sec <= float(s.get("start", -1.0)) < end_sec
    ]
    chunk_path.write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
    return chunk_path


def _emit_ready_chunks(
    cfg: StreamPipelineConfig,
    windows: list[tuple[int, float, float]],
    next_win: int,
    covered_sec: float,
    is_final_slice: bool,
    segments: list[dict],
    anchors: list[dict],
    chunk_queue: queue.Queue,
    on_chunk_ready: Optional[Callable[[Path], None]],
    stop_event: Optional[threading.Event],
) -> int:
    """Write and enqueue all chunk windows newly covered up to covered_sec."""
    chunks_dir = cfg.workspace / "chunks"
    while next_win < len(windows):
        if stop_event and stop_event.is_set():
            break
        cid, w_start, w_end = windows[next_win]
        if not is_final_slice and w_end > covered_sec:
            break
        if anchors:
            save_shazam_anchors(sorted(anchors, key=lambda a: a.get("offset_ms", 0)), cfg.workspace)
        c_path = write_stream_chunk_txt(chunks_dir / f"chunk_{cid:02d}.txt", segments, w_start, w_end)
        if on_chunk_ready is not None:
            on_chunk_ready(c_path)
        _put_with_stop(chunk_queue, c_path, stop_event)
        next_win += 1
    return next_win


def _put_with_stop(q: queue.Queue, item: object, stop_event: Optional[threading.Event]) -> None:
    """Put item into bounded queue without hanging if consumer aborted."""
    while not (stop_event and stop_event.is_set()):
        try:
            q.put(item, timeout=0.2)
            return
        except queue.Full:
            continue


def _signal_end_of_stream(q: queue.Queue, stop_event: Optional[threading.Event]) -> None:
    """Deliver None sentinel, draining stale entries first if queue is full."""
    while True:
        if stop_event and stop_event.is_set():
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        try:
            q.put(None, timeout=0.2)
            return
        except queue.Full:
            if stop_event and stop_event.is_set():
                return


def run_streaming_producer(
    cfg: StreamPipelineConfig,
    total_dur: float,
    chunk_queue: queue.Queue,
    slice_fn: Callable[[int, float, float], tuple[list[dict], Optional[dict]]],
    on_chunk_ready: Optional[Callable[[Path], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> dict:
    """Run slices sequentially, emitting ready chunks immediately to chunk_queue."""
    cfg.workspace.mkdir(parents=True, exist_ok=True)
    num_slices = max(1, int((total_dur + cfg.slice_sec - 1) // cfg.slice_sec)) if total_dur > 0 else 0
    windows = compute_chunk_windows(total_dur, cfg.block_sec, cfg.overlap_sec)
    segments: list[dict] = []
    anchors: list[dict] = []
    next_win = 0
    try:
        for idx in range(num_slices):
            if stop_event and stop_event.is_set():
                break
            offset = idx * cfg.slice_sec
            dur = min(cfg.slice_sec, total_dur - offset)
            slice_segs, anchor = slice_fn(idx, offset, dur)
            if slice_segs:
                segments.extend(slice_segs)
            if anchor:
                anchors.append(anchor)
            covered = min(total_dur, (idx + 1) * cfg.slice_sec)
            next_win = _emit_ready_chunks(
                cfg, windows, next_win, covered, idx == num_slices - 1,
                segments, anchors, chunk_queue, on_chunk_ready, stop_event,
            )
        segments.sort(key=lambda s: float(s.get("start", 0.0)))
        (cfg.workspace / "raw_transcript.json").write_text(
            json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if anchors:
            save_shazam_anchors(sorted(anchors, key=lambda a: a.get("offset_ms", 0)), cfg.workspace)
    finally:
        _signal_end_of_stream(chunk_queue, stop_event)
    return {"slices": num_slices, "chunks": next_win, "segments": len(segments), "anchors": len(anchors)}


def run_streaming_consumer(
    chunk_queue: queue.Queue,
    process_chunk_fn: Callable[[Path], None],
    stop_event: Optional[threading.Event] = None,
) -> list[Path]:
    """Consume ready chunk paths in order until None sentinel."""
    processed: list[Path] = []
    try:
        while True:
            item = chunk_queue.get()
            if item is None:
                break
            process_chunk_fn(item)
            processed.append(item)
    except Exception:
        if stop_event:
            stop_event.set()
        raise
    return processed


def run_dual_gpu_stream(
    cfg: StreamPipelineConfig,
    total_dur: float,
    slice_fn: Callable[[int, float, float], tuple[list[dict], Optional[dict]]],
    process_chunk_fn: Callable[[Path], None],
    on_chunk_ready: Optional[Callable[[Path], None]] = None,
) -> dict:
    """Run RX7600 producer and P100 consumer concurrently; surface any thread failure."""
    q: queue.Queue = queue.Queue(maxsize=max(0, cfg.queue_maxsize))
    stop_event = threading.Event()
    state: dict = {"prod": None, "cons": [], "errors": []}

    def _run_prod() -> None:
        try:
            state["prod"] = run_streaming_producer(cfg, total_dur, q, slice_fn, on_chunk_ready, stop_event)
        except Exception as exc:
            stop_event.set()
            state["errors"].append(exc)

    def _run_cons() -> None:
        try:
            state["cons"] = run_streaming_consumer(q, process_chunk_fn, stop_event)
        except Exception as exc:
            stop_event.set()
            state["errors"].append(exc)

    t_prod = threading.Thread(target=_run_prod, name="rx7600-producer", daemon=True)
    t_cons = threading.Thread(target=_run_cons, name="p100-consumer", daemon=True)
    t_prod.start()
    t_cons.start()
    t_prod.join()
    t_cons.join()
    if state["errors"]:
        raise state["errors"][0]
    return {"producer": state["prod"], "processed_chunks": len(state["cons"])}


__all__ = [
    "StreamPipelineConfig",
    "compute_chunk_windows",
    "run_dual_gpu_stream",
    "run_streaming_consumer",
    "run_streaming_producer",
    "write_stream_chunk_txt",
]
