"""
anibon.garbled_rules — Validation, filtering, and domain hints for garbled tokens.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

BATCH_SIZE = 10
MIN_PURE_THAI_LEN = 4
MIN_GARBLED_LEN = 2
MIN_MIXED_GARBLED_LEN = 4
MAX_GARBLED_LEN = 40
MIN_CANONICAL_TARGET_LEN = 3
MIN_ASCII_GARBLED_LEN = 5
FILLER_PREFIXES = (
    "ตัวออกมาเป็นเรียกว่าแบบ",
    "ตัวออกมาเป็นเรียกว่า",
    "ตัวออกมาเป็น",
    "ตัวของมาเป็น",
)
BLOCKED_THAI_WORDS = frozenset({
    "ครัว", "บีด", "เวฟ", "สัญญา", "ไอ้เหี้ย", "ไอ้สัตว์", "พศ", "คายเครียด",
    "มยเอ้า", "โคมั้มั้ล่ะ", "มั้ฮะเออเออ", "ชราเออ", "ไอ้หยงๆ", "ฉี่ๆ", "ชอ", "ไวท",
})
RAW_TRANSCRIPT_NAMES = (
    "raw_transcript.th-orig.json3",
    "raw_transcript.json",
    "raw_transcript.th.json3",
)
UNSAFE_TARGET_KEYWORDS = frozenset({"null", "none", "unknown", "n/a", "-"})


def has_garbled_candidates(workspace: Path) -> bool:
    """Check if raw garbled candidate notes exist in workspace."""
    raw_dir = workspace / "garbled_notes_raw"
    notes_json = workspace / "garbled_notes.json"
    has_raw = raw_dir.is_dir() and any(raw_dir.glob("*.txt"))
    return bool(has_raw or notes_json.is_file())


def strip_filler_prefix(garbled: str) -> str:
    """Strip common spoken Thai filler prefixes from spotter tokens."""
    cleaned = garbled.strip()
    for prefix in FILLER_PREFIXES:
        if cleaned.startswith(prefix):
            rest = cleaned[len(prefix):].strip()
            if len(rest) >= MIN_GARBLED_LEN:
                return rest
    return cleaned


def starts_with_thai_combining_mark(text: str) -> bool:
    """Return True when text begins with a Thai dependent vowel or tone mark."""
    if not text:
        return False
    ch = text[0]
    return "\u0e31" == ch or "\u0e34" <= ch <= "\u0e3a" or "\u0e47" <= ch <= "\u0e4e"


_NON_THAI_CHAR_RE = re.compile(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")


_THAI_LETTER_RE = re.compile(r"[\u0E00-\u0E7F]")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")


def has_non_thai_script(text: str) -> bool:
    """Return True if text contains Latin, CJK, or Kana/Hangul characters."""
    return bool(_NON_THAI_CHAR_RE.search(text))


def is_mixed_thai_latin(text: str) -> bool:
    """Return True when text mixes Thai script with ASCII letters."""
    return bool(_THAI_LETTER_RE.search(text) and _ASCII_LETTER_RE.search(text))


def destroys_intact_ascii_word(garbled: str, target: str) -> bool:
    """Return True when a multi-word garbled token collapses to 1 word dropping an intact ASCII word."""
    g_tokens = garbled.strip().split()
    t_tokens = target.strip().split()
    if len(g_tokens) < 2 or len(t_tokens) != 1:
        return False
    t_low = target.lower()
    for tok in g_tokens:
        if tok.isascii() and tok.isalpha() and len(tok) >= 4:
            if tok[:3].lower() not in t_low:
                return True
    return False


def _count_non_thai_chars(text: str) -> int:
    """Count Latin, CJK, Kana, or Hangul characters in text."""
    return len(_NON_THAI_CHAR_RE.findall(text))


def is_valid_candidate_token(garbled: str) -> bool:
    """Check if a garbled token is safe to consider for regex replacement."""
    if not (MIN_GARBLED_LEN <= len(garbled) <= MAX_GARBLED_LEN):
        return False
    if starts_with_thai_combining_mark(garbled) and len(garbled) < MIN_MIXED_GARBLED_LEN:
        return False
    if "[" in garbled or "]" in garbled or garbled in BLOCKED_THAI_WORDS:
        return False
    if garbled.isascii() and len(garbled) < MIN_ASCII_GARBLED_LEN:
        return False
    if not has_non_thai_script(garbled):
        return False
    if not garbled.isascii() and (len(garbled) < MIN_MIXED_GARBLED_LEN or _count_non_thai_chars(garbled) < 2):
        return False
    return True


def _has_embedded_canonical(
    garbled: str, target: str, canonical_keys: Optional[frozenset[str] | set[str]]
) -> bool:
    """Reject pre-corrupted tokens embedding a canonical key glued to adjacent letters."""
    if not canonical_keys:
        return False
    g_low, t_low = garbled.lower(), target.lower()
    for canon in canonical_keys:
        ck = canon.lower().strip()
        if (len(ck) < 6 and " " not in ck) or ck not in g_low or ck in t_low:
            continue
        glued = re.search(rf"[a-z\u0e00-\u0e7f]{re.escape(ck)}|{re.escape(ck)}[a-z\u0e00-\u0e7f]", g_low)
        if glued:
            return True
    return False


def is_safe_replacement(
    garbled: str,
    correct: Optional[str],
    canonical_keys: Optional[frozenset[str] | set[str]] = None,
) -> bool:
    """Validate that a resolved (garbled -> correct) pair will not cause false cascades."""
    if not correct or not isinstance(correct, str):
        return False
    target = correct.strip()
    if len(target) < MIN_CANONICAL_TARGET_LEN or target.lower() in UNSAFE_TARGET_KEYWORDS:
        return False
    if garbled.lower() == target.lower() or not is_valid_candidate_token(garbled):
        return False
    if garbled.lower() in target.lower() or _is_ascii_subset(garbled, target):
        return False
    if _has_embedded_canonical(garbled, target, canonical_keys):
        return False
    if canonical_keys:
        canon_lowers = {c.lower() for c in canonical_keys}
        if is_mixed_thai_latin(target) and target.lower() not in canon_lowers:
            return False
        if garbled.lower() in canon_lowers and target.lower() not in canon_lowers:
            return False
    elif is_mixed_thai_latin(target):
        return False
    if destroys_intact_ascii_word(garbled, target):
        return False
    return True


def _is_ascii_subset(garbled: str, target: str) -> bool:
    return bool(
        garbled.isalpha()
        and garbled.isascii()
        and garbled.lower() in target.lower().split()
    )


def _extract_json3_text(raw: str) -> str:
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and "events" in data:
            return "".join(
                seg.get("utf8", "")
                for ev in data.get("events", [])
                for seg in ev.get("segs", [])
            )
    except Exception:
        pass
    return raw


def _load_chunks_compact(workspace: Path) -> str:
    chunks_dir = workspace / "chunks"
    if not chunks_dir.is_dir():
        return ""
    parts = [p.read_text(encoding="utf-8", errors="ignore") for p in sorted(chunks_dir.glob("chunk_*.txt"))]
    return re.sub(r"\s+", "", "".join(parts)).lower()


def load_raw_transcript_compact(workspace: Path) -> str:
    """Load lowercase space-stripped raw Google ASR text (falling back to chunks only if absent)."""
    for name in RAW_TRANSCRIPT_NAMES:
        path = workspace / name
        if path.is_file():
            content = _read_compact_file(path)
            if content:
                return content
    return _load_chunks_compact(workspace)


def _read_compact_file(path: Path) -> str:
    try:
        raw = path.read_text(encoding="utf-8")
        return re.sub(r"\s+", "", _extract_json3_text(raw)).lower()
    except Exception:
        return ""


def load_domain_hint(workspace: Path) -> str:
    """Lazy backward-compat wrapper avoiding circular import with garbled_grounding."""
    from process.garbled_grounding import load_domain_hint as _load
    return _load(workspace)
