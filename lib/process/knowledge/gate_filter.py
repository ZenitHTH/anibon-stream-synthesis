"""Deterministic pre-filter and fuzzy cache matcher for closed-world knowledge gate."""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

from process.knowledge.reader import _is_entity_stopword

_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]")
_TONE_MARKS_RE = re.compile(r"[\u0E47-\u0E4E]")
_PREFIX_RE = re.compile(r"^(?:ไอ้|อี|ตัว|คุณ|พี่|น้อง|to\s+)+", re.I)
_SUFFIX_RE = re.compile(r"(?:เนี่ย|อ่ะ|วะ|เลย|ป่าว|ป่ะ|สิ|นะ|ครับ|ค่ะ|ๆ)+$")

_NON_ESSENTIAL_WORDS = frozenset({
    "มะเร็ง", "คดลอก", "คัดลอก", "เด็ก", "เดก", "คอร์ด", "เทรดมาร์ค",
    "คอลแลปส์", "แคอลแลปส์", "นัรีเซล", "รีเซล", "พีอเดอร์", "พรีออเดอร์",
    "คบอร์ด", "การ์ด", "แปง", "แปลง", "เยด", "เหยด", "เชี่ย", "เครื่องปลูก",
    "อาคันตุกะ", "อคังตุกะ", "อคาตุกะ", "อาคตุกะ", "ไซิ่ง", "aposis",
    "vto", "project", "transformers", "ทฟอรเมอร์", "bandai", "บันได",
    "doubo", "ab case",
})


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


def _is_short_thai_fragment(norm: str) -> bool:
    """Detect <=3-char Thai ASR fragments without any ASCII letters/digits."""
    if not _THAI_RE.search(norm) or _ASCII_WORD_RE.search(norm):
        return False
    return len(_strip_thai_tones(norm)) <= 3


def is_non_essential_unknown(word: str, glossary: Optional[dict] = None) -> bool:
    """Return True if unknown token is non-essential noise, common word, or already known."""
    raw = str(word or "").strip()
    norm = normalize_gate_token(raw)
    if not norm:
        return True
    low_raw, low_norm = raw.lower(), norm.lower()
    if low_raw in _NON_ESSENTIAL_WORDS or low_norm in _NON_ESSENTIAL_WORDS:
        return True
    if _is_entity_stopword(norm) or _is_multi_word_thai_clause(raw, norm) or _is_short_thai_fragment(norm):
        return True
    if glossary and (low_raw in glossary or low_norm in glossary or raw in glossary or norm in glossary):
        return True
    return False


def filter_gate_unknowns(
    unknowns: List[Dict[str, Any]],
    glossary: Optional[dict] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Partition gate unknown_words into essential unknowns and dropped non-essential tokens."""
    kept, dropped = [], []
    for item in unknowns:
        word = str(item.get("word") or "").strip()
        if is_non_essential_unknown(word, glossary=glossary):
            dropped.append(word)
        else:
            kept.append(item)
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
