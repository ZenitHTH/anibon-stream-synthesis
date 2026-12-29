"""Cross-part entity canonicalization for Pass 2 timestamp assembly."""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Dict, List

_LATIN_TITLE_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9':\-]*(?:\s+(?:[A-Z0-9][A-Za-z0-9':\-]*|of|and|the|for|in|on|to|at|by))+\b"
)
_SEQUEL_RE = re.compile(r"^(.+?)\s+([2-9]|II|III|IV|V)$")
_SIMILARITY_THRESHOLD = 0.82
_MIN_TITLE_CHARS = 10


def _count_latin_titles(stamps: List[str], stream_title: str) -> Counter:
    """Count multi-word capitalized Latin titles across timestamps and stream title."""
    counts: Counter = Counter()
    for line in stamps:
        for match in _LATIN_TITLE_RE.findall(line):
            counts[match.strip()] += 1
    if stream_title:
        for match in _LATIN_TITLE_RE.findall(stream_title):
            counts[match.strip()] += 3
    return counts


def _build_sequel_map(counts: Counter) -> Dict[str, str]:
    """Map bare base titles to dominant sequel titles (e.g. 'Mortal Shell' -> 'Mortal Shell 2')."""
    mapping: Dict[str, str] = {}
    for title, cnt in counts.items():
        m = _SEQUEL_RE.match(title)
        if not m or cnt < 2:
            continue
        base = m.group(1).strip()
        if len(base.split()) >= 2 and base in counts and cnt >= counts[base]:
            mapping[base] = title
    return mapping


def _ends_with_sequel(text: str) -> bool:
    """Return True if text ends with a sequel digit or Roman numeral."""
    return bool(_SEQUEL_RE.match(text))


def _build_fuzzy_map(counts: Counter) -> Dict[str, str]:
    """Map rare near-duplicate multi-word ASCII titles to their canonical form."""
    ordered = sorted(counts.keys(), key=lambda t: (-counts[t], -len(t), t))
    mapping: Dict[str, str] = {}
    for idx, canon in enumerate(ordered):
        if len(canon) < _MIN_TITLE_CHARS:
            continue
        for variant in ordered[idx + 1:]:
            if len(variant) < _MIN_TITLE_CHARS or variant in mapping:
                continue
            if _ends_with_sequel(canon) != _ends_with_sequel(variant):
                continue
            if counts[variant] > counts[canon]:
                continue
            ratio = SequenceMatcher(None, canon.lower(), variant.lower()).ratio()
            c_first, v_first = canon.split()[0].lower(), variant.split()[0].lower()
            if ratio >= _SIMILARITY_THRESHOLD and c_first[:3] == v_first[:3]:
                mapping[variant] = canon
    return mapping


def _apply_entity_map(line: str, mapping: Dict[str, str]) -> str:
    """Apply boundary-safe canonical replacements to a single timestamp line."""
    result = line
    for variant in sorted(mapping.keys(), key=len, reverse=True):
        canon = mapping[variant]
        if _SEQUEL_RE.match(canon) and canon.startswith(variant + " "):
            pattern = rf"\b{re.escape(variant)}\b(?!\s*(?:[2-9]|II|III|IV|V|:))"
        else:
            pattern = rf"\b{re.escape(variant)}\b"
        result = re.sub(pattern, canon, result)
    return result


def canonicalize_cross_part_entities(stamps: List[str], stream_title: str = "") -> List[str]:
    """Unify dropped sequel numbers and near-duplicate ASCII titles across timestamps."""
    if not stamps:
        return []
    counts = _count_latin_titles(stamps, stream_title)
    mapping = _build_fuzzy_map(counts)
    mapping.update(_build_sequel_map(counts))
    if not mapping:
        return list(stamps)
    return [_apply_entity_map(line, mapping) for line in stamps]
