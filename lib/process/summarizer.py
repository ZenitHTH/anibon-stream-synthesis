"""Pass 2 local summarizer and YouTube comment block assembly.

Partitions linear timestamp output into cohesive macro-thematic parts
(typically 4–6 parts) based on overarching topic categories.
Viewer navigation and topic cohesion take precedence over artificial byte-cap splitting.
Supports local LLM summarizer pass with heuristic fallback and double-border formatting.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

from common.config import (
    DEFAULT_BLOCK_SIZE,
    DEFAULT_TEMPERATURE,
    PRUNE_MIN_INPUT,
    SUMMARIZER_MAX_TOKENS,
    SUMMARIZER_TIMEOUT_SEC,
)
from common.lmstudio import call_local
from common.log import log_info, log_warn
from common.time import parse_ts
from common.timestamps import deduplicate_consecutive_timestamps
from process.byte_cap import (
    TRANSITION_PATTERNS,
    enforce_byte_cap,
    find_best_boundary,
    generate_part_summary,
)
from process.caveman import clean_caveman_text
from process.entity_canonicalizer import canonicalize_cross_part_entities
from process.prune import fill_pruned_gaps, prune_essential as _prune_essential
from process.summarizer_prompt import build_summarizer_prompt, parse_summarizer_matches


def prune_essential(
    endpoint: str,
    model: str,
    stamps: List[str],
    temperature: float = DEFAULT_TEMPERATURE,
    min_input: int = PRUNE_MIN_INPUT,
) -> List[str]:
    """Filter timestamps to essential ones via local LLM, respecting summarizer.call_local."""
    return _prune_essential(endpoint, model, stamps, temperature=temperature, min_input=min_input, call_fn=call_local)


def _compute_target_parts(n: int) -> int:
    """Determine target number of macro parts based on total timestamps."""
    if n <= 10:
        return 1
    if n <= 24:
        return 2
    if n <= 54:
        return 3
    if n <= 72:
        return 4
    if n <= 90:
        return 5
    return 6


def _partition_blocks(stamps: List[str], target_parts: int) -> List[List[str]]:
    """Partition timestamps into blocks snapping to topic transitions."""
    n = len(stamps)
    target_size = max(1, n // target_parts)
    window = max(4, min(15, target_size // 3))
    blocks: List[List[str]] = []
    curr = 0
    while curr < n:
        raw_next = curr + target_size
        if raw_next >= n or (n - raw_next) < (target_size // 2):
            blocks.append(stamps[curr:])
            break
        next_boundary = find_best_boundary(stamps, raw_next, window=window)
        curr_boundary = raw_next if next_boundary <= curr else next_boundary
        blocks.append(stamps[curr:curr_boundary])
        curr = curr_boundary
    return blocks


def _format_part_section(part_num: int, block: List[str], border: str) -> str:
    """Format single part with double borders and clean summary header."""
    cleaned_block = [clean_caveman_text(s) for s in block]
    summary = clean_caveman_text(generate_part_summary(cleaned_block))
    header = f" ส่วนที่ {part_num}: {summary} (⏱ เริ่ม: {cleaned_block[0][:8]})"
    return f"{border}\n{header}\n{border}\n" + "\n".join(cleaned_block)


def assemble_parts(
    all_stamps: List[str],
    workspace: Optional[Path] = None,
    block_size: int = DEFAULT_BLOCK_SIZE,
    deduplicate: bool = True,
    enforce_byte_limit: bool = True,
) -> str:
    """Group timestamps into sequential integer parts with double borders and topic boundary snapping."""
    if not all_stamps:
        return ""
    stamps = (
        deduplicate_consecutive_timestamps(all_stamps, ensure_no_gaps=True)
        if deduplicate
        else sorted(list(dict.fromkeys(all_stamps)), key=lambda l: parse_ts(l[:8]))
    )
    if not stamps:
        return ""
    stamps = canonicalize_cross_part_entities(stamps, stream_title=_load_stream_title(workspace))

    target_parts = _compute_target_parts(len(stamps))
    blocks = _partition_blocks(stamps, target_parts)
    border = "═" * 57
    parts = [_format_part_section(i, b, border) for i, b in enumerate(blocks, 1)]
    assembled = "\n\n".join(parts)
    return enforce_byte_cap(assembled) if enforce_byte_limit else assembled


_PART_GAME_PREP_RE = re.compile(
    r"\s*(?:ใน|ของ)\s+([A-Z][A-Za-z0-9:'\-]*(?:\s+[A-Z0-9][A-Za-z0-9:'\-]*)+)"
)


def _load_stream_title(workspace: Optional[Path]) -> str:
    """Read stream title from workspace info.json when available."""
    if not workspace:
        return ""
    info_path = Path(workspace) / "info.json"
    if not info_path.is_file():
        return ""
    try:
        return str(json.loads(info_path.read_text(encoding="utf-8")).get("title", "")).strip()
    except Exception:
        return ""


def _title_grounded_in_stamps(title: str, part_text_lower: str) -> bool:
    """Return True when title or its standard initialism appears inside part_text_lower."""
    t_low = title.lower()
    if t_low in part_text_lower:
        return True
    words = re.findall(r"[A-Za-z0-9]+", t_low)
    if len(words) >= 2:
        initials = "".join(w[0] for w in words)
        if len(initials) >= 3 and re.search(rf"\b{re.escape(initials)}\b", part_text_lower):
            return True
    if t_low == "wuthering waves" and "wuwa" in part_text_lower:
        return True
    return False


def _strip_ungrounded_part_game_suffix(summary: str, part_stamps: List[str]) -> str:
    """Strip 'ใน/ของ <MultiWordTitle>' phrases absent from part_stamps."""
    if not summary or not part_stamps:
        return summary
    part_lower = "\n".join(part_stamps).lower()

    def _replace(match: re.Match[str]) -> str:
        title = match.group(1).strip()
        return match.group(0) if _title_grounded_in_stamps(title, part_lower) else ""

    cleaned = _PART_GAME_PREP_RE.sub(_replace, summary)
    return " ".join(cleaned.split()).strip(" ,") or summary


def _render_summarized_parts(matches: list, stamps: List[str]) -> Optional[str]:
    """Assemble formatted markdown parts with cleaned Caveman headers and timestamps."""
    if len(matches) < 2:
        return None
    border, rendered, curr_num = "═" * 57, [], 1
    for idx, (p_num, p_start, p_summary) in enumerate(matches):
        first_ts = stamps[0][:8] if stamps else p_start
        effective_start = first_ts if idx == 0 else p_start
        start_sec = 0 if idx == 0 else parse_ts(effective_start)
        next_sec = parse_ts(matches[idx + 1][1]) if idx + 1 < len(matches) else 999999
        part_stamps = [s for s in stamps if start_sec <= parse_ts(s[:8]) < next_sec]
        if not part_stamps:
            continue
        safe_summary = _strip_ungrounded_part_game_suffix(clean_caveman_text(p_summary), part_stamps)
        header = f" ส่วนที่ {curr_num}: {safe_summary} (⏱ เริ่ม: {effective_start})"
        cleaned_stamps = [clean_caveman_text(s) for s in part_stamps]
        rendered.append(f"{border}\n{header}\n{border}\n" + "\n".join(cleaned_stamps))
        curr_num += 1
    return "\n\n".join(rendered) if rendered else None


def run_local_summarizer_pass(
    endpoint: str,
    model: str,
    all_stamps: List[str],
    workspace: Optional[Path] = None,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = SUMMARIZER_MAX_TOKENS,
    enforce_byte_limit: bool = True,
) -> Optional[str]:
    """Call local LLM to partition timestamps into macro-thematic Parts with Caveman summaries."""
    if not all_stamps:
        return None
    stamps = deduplicate_consecutive_timestamps(all_stamps, ensure_no_gaps=True)
    if not stamps:
        return None
    stream_title = _load_stream_title(workspace)
    stamps = canonicalize_cross_part_entities(stamps, stream_title=stream_title)

    prompt = build_summarizer_prompt(stamps, stream_title=stream_title)
    log_info("summarize", f"grouping {len(stamps)} timestamps into thematic parts")
    try:
        content = call_local(endpoint, model, prompt, max_tokens, temperature, timeout=SUMMARIZER_TIMEOUT_SEC)
        matches = parse_summarizer_matches(content, stamps=stamps)
        rendered = _render_summarized_parts(matches, stamps)
        return enforce_byte_cap(rendered) if (rendered and enforce_byte_limit) else rendered
    except Exception as e:
        log_warn("summarize", f"failed ({e}); falling back to heuristic assembly")
        return None


__all__ = [
    "clean_caveman_text",
    "generate_part_summary",
    "find_best_boundary",
    "assemble_parts",
    "run_local_summarizer_pass",
    "enforce_byte_cap",
    "prune_essential",
    "fill_pruned_gaps",
    "TRANSITION_PATTERNS",
]
