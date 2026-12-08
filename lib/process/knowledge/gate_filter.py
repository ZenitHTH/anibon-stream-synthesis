"""Deterministic pre-filter and fuzzy cache matcher for closed-world knowledge gate."""
from __future__ import annotations

import difflib
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from process.garbled_rules import is_mixed_thai_latin
from process.knowledge.reader import _is_entity_stopword

_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]")
_TONE_MARKS_RE = re.compile(r"[\u0E47-\u0E4E]")
_GLUED_MIXED_RE = re.compile(r"[A-Za-z][\u0E00-\u0E7F]|[\u0E00-\u0E7F][A-Za-z]")
_THAI_STYLE_PREFIX_RE = re.compile(r"^สาย(?:\s+|[\u0E01-\u0E2E\u0E40-\u0E44])")
_PREFIX_RE = re.compile(r"^(?:ไอ้|อี|ตัว|คุณ|พี่|น้อง|to\s+)+", re.I)
_SUFFIX_RE = re.compile(r"(?:เนี่ย|อ่ะ|วะ|เลย|ป่าว|ป่ะ|สิ|นะ|ครับ|ค่ะ|ๆ)+$")
_GENERIC_TITLE_WORDS = frozenset({"index", "general", "stream", "chat", "talk", "misc", "none"})


def normalize_gate_token(word: str) -> str:
    """Strip conversational Thai prefixes, particles, and outer punctuation."""
    cleaned = str(word or "").strip().strip(".,!?\"'()[]{}")
    cleaned = _PREFIX_RE.sub("", cleaned).strip()
    cleaned = _SUFFIX_RE.sub("", cleaned).strip()
    return cleaned


def _strip_thai_tones(text: str) -> str:
    """Remove Thai tone/diacritic marks for fuzzy ASR spelling comparison."""
    return _TONE_MARKS_RE.sub("", text.strip().lower())


def _is_multi_word_thai_clause(raw: str, norm: str) -> bool:
    """Detect full Thai phrases/clauses mistakenly flagged as a single entity."""
    if not _THAI_RE.search(raw):
        return False
    tokens = [t for t in norm.split() if t]
    if len(tokens) >= 3:
        return True
    if " " not in norm and len(_strip_thai_tones(norm)) >= 16:
        return True
    return len(tokens) >= 2 and len(norm) >= 22


def _is_short_fragment(norm: str) -> bool:
    """Detect <=3-char pure Thai or <=2-char mixed/ASCII ASR fragments."""
    stripped_len = len(_strip_thai_tones(norm))
    if stripped_len <= 2:
        return True
    return bool(_THAI_RE.search(norm) and not _ASCII_WORD_RE.search(norm) and stripped_len <= 3)


def is_franken_token(word: str) -> bool:
    """Return True when a token splices Thai and Latin letters mid-word without spaces."""
    raw = str(word or "").strip()
    return bool(raw and is_mixed_thai_latin(raw) and _GLUED_MIXED_RE.search(raw))


def _in_glossary(raw: str, norm: str, glossary: Optional[dict]) -> bool:
    """Return True when raw or normalized token matches an existing glossary key."""
    if not glossary:
        return False
    low_raw, low_norm = raw.lower(), norm.lower()
    return low_raw in glossary or low_norm in glossary or raw in glossary or norm in glossary


def is_non_essential_unknown(word: str, glossary: Optional[dict] = None) -> bool:
    """Return True if unknown token is structural ASR noise, stopword, or already in glossary."""
    raw = str(word or "").strip()
    norm = normalize_gate_token(raw)
    if not norm:
        return True
    if _is_entity_stopword(norm) or _is_multi_word_thai_clause(raw, norm) or _is_short_fragment(norm):
        return True
    if _THAI_STYLE_PREFIX_RE.match(norm) or is_franken_token(raw):
        return True
    return _in_glossary(raw, norm, glossary)


def partition_gate_unknowns(
    unknowns: List[Dict[str, Any]],
    glossary: Optional[dict] = None,
) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
    """Partition unknowns into (essential, dropped_words, franken_items)."""
    kept, dropped, franken = [], [], []
    for item in unknowns:
        word = str(item.get("word") or "").strip()
        if is_non_essential_unknown(word, glossary=glossary):
            dropped.append(word)
            norm = normalize_gate_token(word)
            if is_franken_token(word) and len(_strip_thai_tones(norm)) > 2 and not _in_glossary(word, norm, glossary):
                franken.append(item)
        else:
            kept.append(item)
    return kept, dropped, franken


def filter_gate_unknowns(
    unknowns: List[Dict[str, Any]],
    glossary: Optional[dict] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Partition gate unknown_words into essential unknowns and dropped non-essential tokens."""
    kept, dropped, _ = partition_gate_unknowns(unknowns, glossary=glossary)
    return kept, dropped


def find_fuzzy_cached_entry(word: str, exa_cache: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Find exact or ASR-spelling-drift match in exa_cache."""
    raw_low = word.strip().lower()
    norm = normalize_gate_token(word)
    norm_low = norm.lower()
    if raw_low in exa_cache:
        return exa_cache[raw_low]
    if norm_low in exa_cache:
        return exa_cache[norm_low]
    probe = _strip_thai_tones(norm_low)
    if len(probe) < 5:
        return None
    for key, entry in exa_cache.items():
        cand = _strip_thai_tones(key)
        if len(cand) >= 5 and difflib.SequenceMatcher(None, probe, cand).ratio() >= 0.78:
            return entry
    return None


def _title_tokens_from_best_file(best_file: str) -> List[str]:
    """Extract normalized full title and >=4-char title words from a reference path."""
    stem = Path(best_file).stem.replace("_", " ").replace("-", " ").strip()
    if not stem or stem.lower() in _GENERIC_TITLE_WORDS:
        return []
    tokens = [stem]
    tokens.extend(w for w in stem.split() if len(w) >= 4 and w.lower() not in _GENERIC_TITLE_WORDS)
    return tokens


def seed_active_title_cache(exa_cache: Dict[str, Any], signals_map: dict, glossary: dict) -> None:
    """Seed exa_cache with active signal best_file title stems so ASR title drift is bypassed."""
    if exa_cache is None or not isinstance(signals_map, dict):
        return
    for sig in signals_map.values():
        best_file = str(sig.get("best_file") or "").strip() if isinstance(sig, dict) else ""
        tokens = _title_tokens_from_best_file(best_file) if best_file else []
        if not tokens:
            continue
        title = tokens[0]
        raw_val = glossary.get(title) if isinstance(glossary, dict) else None
        meaning = str(raw_val) if isinstance(raw_val, str) and raw_val else f"Active stream topic/title: {title}"
        entry = {"item": {"word": title, "meaning": meaning}, "snippet": f"- {title}: {meaning}"}
        for tok in tokens:
            exa_cache.setdefault(tok.lower(), entry)


def _iter_glossary_terms(glossary: dict) -> Iterable[str]:
    """Yield normalized entity strings (>=3 chars) and >=5-char sub-tokens from glossary."""
    for key, val in glossary.items():
        raw_strs = [str(key)]
        if isinstance(val, dict):
            raw_strs.extend(str(val.get(f) or "") for f in ("en", "th", "alias_th"))
        for raw in raw_strs:
            cleaned = re.sub(r"[:_\-/]+", " ", raw).strip().lower()
            if len(cleaned) >= 3:
                yield cleaned
            for part in cleaned.split():
                tok = part.strip("()[]")
                if len(tok) >= 5:
                    yield tok


def has_grounded_headline_bypass(t1_res: dict, unknowns: List[Dict[str, Any]], glossary: Optional[dict]) -> bool:
    """Return True when Turn 1 already produced a glossary-grounded headline and <=1 passing unknown."""
    timestamps = [str(ts).strip() for ts in (t1_res.get("timestamps") or []) if str(ts).strip()]
    if not timestamps or len(unknowns) > 1 or not glossary:
        return False
    joined_ts = "\n".join(timestamps).lower()
    for item in unknowns:
        word = str(item.get("word") or "").strip().lower()
        if word and word in joined_ts:
            return False
    return any(term in joined_ts for term in _iter_glossary_terms(glossary))
