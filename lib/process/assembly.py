"""
anibon.assembly — Markdown timestamp aggregation, Pass 2 summarization, and parity gates.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Optional, Tuple

from common.config import LINE_WARN_LIMIT
from common.log import log_info, log_ok
from common.time import parse_ts as ts_to_sec
from process.audit import audit_timestamps_against_glossary
from process.byte_cap import enforce_byte_cap, enforce_line_cap
from process.caveman import clean_caveman_text
from process.parity_gates import run_parity_gates
from process.summarizer import (
    assemble_parts,
    prune_essential,
    run_local_summarizer_pass,
)
from process.reaction_verify import ReactionRunConfig, apply_reaction_verify
from process.vision_verify import apply_vision_verify
from process.world_sanitizer import ensure_workspace_outro


def _write_raw_timestamps(workspace: Path, deduped: List[str]) -> Path:
    """Save raw deduplicated timestamp lines to all_timestamps.txt."""
    cleaned = [clean_caveman_text(line) for line in deduped]
    raw_ts = workspace / "all_timestamps.txt"
    raw_ts.write_text("\n".join(cleaned), encoding="utf-8")
    log_ok("assemble", f"wrote raw timestamps ({len(cleaned)}) -> {raw_ts}")
    return raw_ts


def _prune_and_verify_timestamps(
    deduped: List[str],
    workspace: Path,
    endpoint: str,
    model: str,
    temperature: float,
    args: Optional[argparse.Namespace],
    no_summarizer_pass: bool,
) -> List[str]:
    """Optionally run visual verification and LLM pruning passes."""
    if args:
        deduped = apply_vision_verify(deduped, workspace, args, model)
    if not no_summarizer_pass:
        deduped = prune_essential(endpoint, model, deduped, temperature)
    if args and getattr(args, "post_reaction_verify", False):
        deduped = apply_reaction_verify(deduped, workspace, ReactionRunConfig(args, model))
    return deduped


def _assemble_parts_content(
    deduped: List[str],
    workspace: Path,
    endpoint: str,
    model: str,
    temperature: float,
    block_size: int,
    no_summarizer_pass: bool,
    byte_cap: bool,
) -> str:
    """Generate part summaries via local LLM or fallback double-border heuristic."""
    assembled = None
    if not no_summarizer_pass:
        assembled = run_local_summarizer_pass(
            endpoint, model, deduped, workspace, temperature, enforce_byte_limit=byte_cap
        )
    if not assembled:
        log_info("assemble", "using heuristic double-border part assembly")
        assembled = assemble_parts(deduped, workspace, block_size, enforce_byte_limit=byte_cap)
    if not no_summarizer_pass and assembled:
        assembled = enforce_line_cap(assembled, limit=LINE_WARN_LIMIT)
    if byte_cap:
        assembled = enforce_byte_cap(assembled)
    return assembled


def _sync_raw_outro(workspace: Path, deduped: List[str]) -> List[str]:
    """Ensure closing [Ending] is present when the last chunk ends with farewells."""
    updated = ensure_workspace_outro(deduped, workspace)
    if updated != deduped:
        raw_ts = workspace / "all_timestamps.txt"
        raw_ts.write_text("\n".join(updated), encoding="utf-8")
    return updated


def finalize_and_assemble_timestamps(
    workspace: Path,
    all_timestamps: List[str],
    endpoint: str,
    model: str,
    temperature: float,
    block_size: int,
    no_summarizer_pass: bool,
    args: Optional[argparse.Namespace] = None,
    glossary: Optional[dict] = None,
    byte_cap: bool = True,
) -> Tuple[Path, List[str]]:
    """Summarize, enforce limits, and run parity gates."""
    if args and getattr(args, "byte_cap", False):
        byte_cap = True

    deduped = sorted(list(dict.fromkeys(all_timestamps)), key=ts_to_sec)
    _write_raw_timestamps(workspace, deduped)
    deduped = _sync_raw_outro(workspace, deduped)

    deduped = _prune_and_verify_timestamps(
        deduped, workspace, endpoint, model, temperature, args, no_summarizer_pass
    )
    assembled = _assemble_parts_content(
        deduped, workspace, endpoint, model, temperature, block_size, no_summarizer_pass, byte_cap
    )

    out_md = workspace / "anibon_timestamps.md"
    out_md.write_text(assembled, encoding="utf-8")
    audit_timestamps_against_glossary(out_md, glossary or {})

    log_ok("done", f"wrote final timestamps -> {out_md}")
    run_parity_gates(workspace, out_md)
    return out_md, deduped
