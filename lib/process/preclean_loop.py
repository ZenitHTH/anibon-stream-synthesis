"""
anibon.preclean_loop — Bounded pre-timestamp garbled cleanup loop (Clean -> Scan -> Verify -> Repeat).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from common.log import log_info, log_ok, log_stage
from process.garbled_collector import GarbledCollectorOptions, run_garbled_collector
from process.preclean_scanner import (
    ScanConfig,
    ScanReport,
    scan_workspace_chunks,
    write_garbled_notes_raw,
)

CleanFn = Callable[[Path], None]
ScanFn = Callable[[Path, ScanConfig], ScanReport]
WriteNotesFn = Callable[[Path, ScanReport], List[Path]]
CollectFn = Callable[[Path, Optional[GarbledCollectorOptions]], None]


@dataclass(frozen=True)
class LoopConfig:
    max_rounds: int = 2
    scan_config: ScanConfig = field(default_factory=ScanConfig)
    collector_options: Optional[GarbledCollectorOptions] = None


@dataclass(frozen=True)
class LoopHooks:
    clean_fn: Optional[CleanFn] = None
    scan_fn: ScanFn = scan_workspace_chunks
    write_notes_fn: WriteNotesFn = write_garbled_notes_raw
    collect_fn: CollectFn = run_garbled_collector


@dataclass(frozen=True)
class RoundResult:
    round_num: int
    hits_before: int
    clusters_before: int
    clusters_after: int


@dataclass(frozen=True)
class LoopResult:
    stop_reason: str
    rounds: Tuple[RoundResult, ...]
    final_clusters: int


def _clear_old_preclean_notes(workspace: Path) -> None:
    raw_dir = workspace / "garbled_notes_raw"
    if not raw_dir.is_dir():
        return
    for old_file in raw_dir.glob("preclean_*.txt"):
        old_file.unlink(missing_ok=True)


def _default_clean_chunks(workspace: Path) -> None:
    from common.cleaner import clear_replacements_cache
    from process.audit import clean_workspace_chunks
    clear_replacements_cache()
    clean_workspace_chunks(workspace)


def _run_round_clean(workspace: Path, clean_fn: Optional[CleanFn]) -> None:
    if clean_fn is not None:
        clean_fn(workspace)
        return
    _default_clean_chunks(workspace)


def _execute_single_round(
    workspace: Path,
    round_num: int,
    cfg: LoopConfig,
    hooks: LoopHooks,
) -> Tuple[Optional[RoundResult], int]:
    _run_round_clean(workspace, hooks.clean_fn)
    before = hooks.scan_fn(workspace, cfg.scan_config)
    clusters_before = len(before.clusters)
    log_info(
        "preclean",
        f"round {round_num}/{cfg.max_rounds}: hits={len(before.hits)} clusters={clusters_before} "
        f"workers={before.workers_used} ({before.elapsed_ms:.1f}ms)",
    )
    if clusters_before == 0:
        return None, 0
    _clear_old_preclean_notes(workspace)
    hooks.write_notes_fn(workspace, before)
    hooks.collect_fn(workspace, cfg.collector_options)
    _run_round_clean(workspace, hooks.clean_fn)
    after = hooks.scan_fn(workspace, cfg.scan_config)
    res = RoundResult(round_num, len(before.hits), clusters_before, len(after.clusters))
    return res, len(after.clusters)


def run_preclean_loop(
    workspace: Path,
    config: Optional[LoopConfig] = None,
    hooks: Optional[LoopHooks] = None,
) -> LoopResult:
    """Run bounded Clean -> Multi-core Scan -> Whisper/LLM Verify loop until clean or stalled."""
    cfg = config or LoopConfig()
    active_hooks = hooks or LoopHooks()
    log_stage("STAGE :: PRE-TIMESTAMP GARBLED CLEANUP LOOP")
    history: List[RoundResult] = []
    final_clusters = 0
    stop_reason = "max_rounds"

    for round_num in range(1, max(1, cfg.max_rounds) + 1):
        round_res, final_clusters = _execute_single_round(workspace, round_num, cfg, active_hooks)
        if round_res is None:
            stop_reason = "clean"
            break
        history.append(round_res)
        if round_res.clusters_after == 0:
            stop_reason = "clean"
            break
        if round_res.clusters_after >= round_res.clusters_before:
            stop_reason = "stalled"
            break

    log_ok("preclean", f"loop finished: reason={stop_reason} rounds={len(history)} remaining={final_clusters}")
    return LoopResult(stop_reason, tuple(history), final_clusters)
