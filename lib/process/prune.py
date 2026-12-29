"""Timestamp pruning and gap filling for Pass 2 summarizer."""
from __future__ import annotations

import difflib
import re
from typing import Iterable, List, Optional, Tuple

from common.config import (
    DEFAULT_TEMPERATURE,
    PRUNE_MAX_TOKENS,
    PRUNE_MIN_INPUT,
    PRUNE_TIMEOUT_SEC,
)
from common.lmstudio import call_local
from common.log import log_info, log_ok, log_warn
from common.time import parse_ts


_CANDIDATE_PRIORITY_TAGS = ("[Gameplay]", "[Gacha]", "[WatchParty]", "[Talk]", "[Boss]", "[Victory]")


def _score_gap_candidate(dist: int, stamp: str) -> Tuple[int, int]:
    """Rank gap-fill candidate favoring substantive topic/gameplay openers over chatter."""
    has_priority = any(tag in stamp for tag in _CANDIDATE_PRIORITY_TAGS)
    is_reaction = "[Reaction]" in stamp
    tier = 0 if has_priority else (2 if is_reaction else 1)
    return (tier, dist)


def _find_gap_candidate(
    sorted_ts: List[int], all_tuples: List[Tuple[int, str]], selected: dict, max_gap: int
) -> Optional[Tuple[int, str]]:
    """Find the best intermediate timestamp candidate to bridge a gap exceeding max_gap."""
    for i in range(len(sorted_ts) - 1):
        t1, t2 = sorted_ts[i], sorted_ts[i + 1]
        if t2 - t1 > max_gap:
            mid = (t1 + t2) // 2
            cands = [(_score_gap_candidate(abs(t - mid), s), t, s) for t, s in all_tuples if t1 < t < t2 and t not in selected]
            if cands:
                cands.sort(key=lambda x: x[0])
                return cands[0][1], cands[0][2]
    return None


def fill_pruned_gaps(
    kept_stamps: List[str], all_stamps: List[str], max_gap_sec: int = 600
) -> List[str]:
    """Guarantee no gaps > max_gap_sec between consecutive pruned timestamps."""
    if not kept_stamps or not all_stamps:
        return kept_stamps
    kept_tuples = [(parse_ts(s[:8]), s) for s in kept_stamps if parse_ts(s[:8]) is not None]
    all_tuples = [(parse_ts(s[:8]), s) for s in all_stamps if parse_ts(s[:8]) is not None]
    selected = {t: s for t, s in kept_tuples}
    while True:
        candidate = _find_gap_candidate(sorted(selected.keys()), all_tuples, selected, max_gap_sec)
        if not candidate:
            break
        selected[candidate[0]] = candidate[1]
    return [selected[t] for t in sorted(selected.keys())]


def _build_prune_prompt(stamps: List[str], target: Optional[int] = None) -> str:
    """Build index-based curation prompt wrapping same-situation neighbors by context."""
    numbered = "\n".join(f"[{i + 1:03d}] {s}" for i, s in enumerate(stamps))
    return f"""Below are {len(stamps)} chronological livestream timestamps ([001]..[{len(stamps):03d}]).
Curate essential indices purely by **CONTEXT AND SITUATION** (do NOT force a fixed count or math quota):
- WRAP SAME-SITUATION NEIGHBORS: For any timestamp [x], look at surrounding timestamps ([x-2], [x-1], [x+1], [x+2], ...). If they describe the **same situation, ongoing topic, or continuous event** that can be wrapped into one entry, collapse them into **ONE** representative anchor timestamp (keep the clearest opening/anchor [x] and drop the redundant neighbors).
- KEEP DISTINCT TRANSITIONS: Keep [001] opening, EVERY shift to a new game/WatchParty/talk topic, official news/releases, EVERY [Boss]/[Victory]/[Music] milestone, distinct [Gacha] pulls & key reactions, major analytical conclusions, and ALWAYS keep the final [Ending] line.
- DROP: same-situation follow-ups, repeated talk loops, casual mid-grind banter, minor retries, and repetitive [Reaction] filler.
- Do NOT erase a short game session (keep at least 1-2 anchor stamps per distinct game played or reviewed).

Reply ONLY with the selected indices in chronological order (e.g. [001], [004], [012]), nothing else:

{numbered}"""


_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s*")
_STAMP_PREFIX_RE = re.compile(r"^(\d{2}:\d{2}:\d{2})\s*-\s*(?:\[[^\]]+\]\s*)?(.+)$")
_INDEX_TOKEN_RE = re.compile(r"\[(\d{1,4})\]")
_HHMMSS_ANY_RE = re.compile(r"\d{2}:\d{2}:\d{2}")


def _normalize_stamp_line(line: str) -> str:
    """Strip markdown bullets and collapse internal whitespace."""
    return re.sub(r"\s+", " ", _BULLET_PREFIX_RE.sub("", line)).strip()


def _match_canonical_stamp(
    cleaned: str, source_set: set, norm_map: dict, ts_map: dict
) -> Optional[str]:
    """Resolve exact, bullet-normalized, or timestamp+similarity anchored source stamp."""
    if cleaned in source_set:
        return cleaned
    if cleaned in norm_map:
        return norm_map[cleaned]
    m = _STAMP_PREFIX_RE.match(cleaned)
    if not m:
        return None
    cand = ts_map.get(m.group(1))
    if not cand:
        return None
    cm = _STAMP_PREFIX_RE.match(cand)
    if not cm:
        return None
    ratio = difflib.SequenceMatcher(None, m.group(2), cm.group(2)).ratio()
    return cand if ratio >= 0.5 else None


def _extract_index_selections(content: str, source_list: List[str]) -> List[str]:
    """Resolve [NNN] or bare integer index selections into canonical source timestamps."""
    kept, seen = [], set()
    for m in _INDEX_TOKEN_RE.finditer(content):
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(source_list) and source_list[idx] not in seen:
            seen.add(source_list[idx])
            kept.append(source_list[idx])
    if kept:
        return kept
    for line in content.splitlines():
        if _HHMMSS_ANY_RE.search(line):
            continue
        for tok in re.findall(r"\b\d{1,4}\b", line):
            idx = int(tok) - 1
            if 0 <= idx < len(source_list) and source_list[idx] not in seen:
                seen.add(source_list[idx])
                kept.append(source_list[idx])
    return kept


def _extract_kept_stamps(content: str, source_stamps: Iterable[str]) -> List[str]:
    """Parse timestamps or [NNN] index selections returned by LLM against canonical sources."""
    source_list = list(source_stamps)
    idx_hits = _extract_index_selections(content, source_list)
    if idx_hits and not _HHMMSS_ANY_RE.search(content):
        return idx_hits
    source_set = set(source_list)
    norm_map = {_normalize_stamp_line(s): s for s in source_list}
    ts_map = {s[:8]: s for s in source_list if len(s) >= 8}
    kept_lines, seen = [], set()
    for line in content.splitlines():
        cleaned = _normalize_stamp_line(line)
        canonical = _match_canonical_stamp(cleaned, source_set, norm_map, ts_map)
        if canonical and canonical not in seen:
            seen.add(canonical)
            kept_lines.append(canonical)
    return kept_lines or idx_hits


_MILESTONE_TAGS = ("[Intro]", "[Greeting]", "[Ending]", "[Boss]", "[Victory]", "[Music]")


def _ensure_bookend_stamps(kept_lines: List[str], stamps: List[str]) -> List[str]:
    """Ensure first, last, [Ending], [Boss], and [Victory] milestones are preserved."""
    seen = set(kept_lines)
    for edge in (stamps[0], stamps[-1]):
        if edge not in seen:
            seen.add(edge)
            kept_lines.append(edge)
    for s in stamps:
        if s not in seen and any(tag in s for tag in _MILESTONE_TAGS):
            seen.add(s)
            kept_lines.append(s)
    return kept_lines


def prune_essential(
    endpoint: str,
    model: str,
    stamps: List[str],
    temperature: float = DEFAULT_TEMPERATURE,
    min_input: int = PRUNE_MIN_INPUT,
    call_fn=None,
) -> List[str]:
    """Filter timestamps by context and situation via local LLM before part grouping."""
    if not stamps or len(stamps) <= min_input:
        return stamps
    prompt = _build_prune_prompt(stamps)
    caller = call_fn or call_local
    log_info("prune", f"pruning {len(stamps)} timestamps by context & situation")
    try:
        content = caller(endpoint, model, prompt, PRUNE_MAX_TOKENS, temperature, timeout=PRUNE_TIMEOUT_SEC)
        kept_lines = _extract_kept_stamps(content, stamps)
        min_anchors = max(6, min(12, len(stamps) // 10))
        if len(kept_lines) < min_anchors:
            log_warn("prune", f"returned {len(kept_lines)} valid (< min {min_anchors}); keeping full list")
            return stamps
        kept_lines = _ensure_bookend_stamps(kept_lines, stamps)
        result = sorted(fill_pruned_gaps(kept_lines, stamps, max_gap_sec=600), key=lambda l: parse_ts(l[:8]))
        log_ok("prune", f"kept {len(result)}/{len(stamps)} timestamps")
        return result
    except Exception as e:
        log_warn("prune", f"failed ({e}); keeping full list")
        return stamps
