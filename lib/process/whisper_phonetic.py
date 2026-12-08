"""Phoneme-normalized Thai matching for Whisper audio/transcript offset alignment."""
from __future__ import annotations

import difflib
import re

_TONE_DIACRITIC_RE = re.compile(r"[\u0E47-\u0E4E]")
_KEEP_PHONETIC_RE = re.compile(r"[a-z0-9\u0E01-\u0E2E\u0E30-\u0E3A\u0E40-\u0E45]")
_HOMOPHONE_TABLE = str.maketrans({
    "ข": "ค", "ฅ": "ค", "ฆ": "ค",
    "ซ": "ส", "ศ": "ส", "ษ": "ส",
    "ภ": "พ",
    "ฑ": "ท", "ฒ": "ท", "ธ": "ท",
    "ญ": "ย",
    "ณ": "น",
    "ร": "ล", "ฬ": "ล",
})


def normalize_phonetic_thai(text: str) -> str:
    """Normalize Thai/ASCII text by stripping tones/punctuation and collapsing homophones."""
    if not text:
        return ""
    stripped = _TONE_DIACRITIC_RE.sub("", text.lower())
    filtered = "".join(_KEEP_PHONETIC_RE.findall(stripped))
    return filtered.translate(_HOMOPHONE_TABLE)


def sliding_phonetic_match(probe: str, reference: str) -> tuple[int, int]:
    """Return (match_len, ref_start_idx) for the longest phonetic alignment block."""
    norm_probe = normalize_phonetic_thai(probe)
    norm_ref = normalize_phonetic_thai(reference)
    if not norm_probe or not norm_ref:
        return 0, -1
    matcher = difflib.SequenceMatcher(None, norm_probe, norm_ref, autojunk=False)
    match = matcher.find_longest_match(0, len(norm_probe), 0, len(norm_ref))
    if match.size == 0:
        return 0, -1
    return match.size, match.b
