#!/usr/bin/env python3
"""Signal detector and domain knowledge resolver for anibon-stream-synthesis.

Shared library module providing:
- Two-stage domain and game identification (Stage 1 franchise/special words vs Stage 2 scoped characters)
- Temporal chaining weights across sequential chunks
- Corpus-level IDF keyword scoring
- Phonetic entity normalization and noise cleaning
- Metadata ingestion from stream info.json
"""
from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Optional

from common.cleaner import compile_mapping_entries
from common.resources import plugin_root, resource_path
from process.signals.constants import (
    AMBIGUOUS_SINGLE_TOKENS,
    ANIME_INSTRUCTION_BLOCK,
    ANIME_TAGS,
    COMMON_CHARACTER_NAMES_BLACKLIST,
    DUPE_TIER_RE,
    EXTENDED_CHAR_REPEAT_RE,
    GAME_SPECIAL_WORDS,
    GAMING_INSTRUCTION_BLOCK,
    GAMING_MATCH_MARKERS,
    GAMING_TAGS,
    GENERIC_GAMING_STANDING_WORDS,
    MULTI_SPACE_RE,
    MUSIC_NOTES_RE,
    NOISE_BRACKET_RE,
    SPEAKER_MARKER_RE,
    SPECIFIC_KINDS,
    SPECIFIC_TOKU_KEYWORDS,
    STAGE1_BLOCKED_EXTRA,
    TALK_INSTRUCTION_BLOCK,
    TALK_TAGS,
    TOKUSATSU_INSTRUCTION_BLOCK,
    TOKUSATSU_TAGS,
    _EXTENDED_CHAR_REPEAT_RE,
    _MULTI_SPACE_RE,
    _MUSIC_NOTES_RE,
    _NOISE_BRACKET_RE,
    _SPEAKER_MARKER_RE,
)

# ── Resource Loaders ───────────────────────────────────────────────────────


def load_knowledge(knowledge_path: Optional[Path] = None) -> dict:
    """Load knowledge.json entries mapping keywords -> domain files."""
    p = knowledge_path if (knowledge_path and Path(knowledge_path).exists()) else resource_path("knowledge.json")
    if not p or not Path(p).exists():
        return {}
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("entries", {})


def load_mappings(mappings_path: Optional[Path] = None) -> list[dict]:
    """Load phonetic entity mappings from default_mappings.json."""
    p = mappings_path if (mappings_path and Path(mappings_path).exists()) else resource_path("default_mappings.json")
    if not p or not Path(p).exists():
        return []
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("mappings", [])


def load_garbled_replacements(path: Optional[Path] = None) -> list[dict]:
    """Load confirmed ground-truth corrections from garbled_replacements.json."""
    p = path if (path and Path(path).exists()) else resource_path("garbled_replacements.json")
    if not p or not Path(p).exists():
        return []

    with open(p, encoding="utf-8") as f:
        data = json.load(f)

    mappings_dict = data.get("mappings", {})
    result = []
    if isinstance(mappings_dict, dict):
        for correct, garbled_variants in mappings_dict.items():
            if isinstance(garbled_variants, list) and garbled_variants:
                result.append({"correct": correct, "patterns": garbled_variants})
            elif isinstance(garbled_variants, str):
                result.append({"correct": garbled_variants, "patterns": [correct]})

    for k, v in data.items():
        if k in ("version", "description", "note", "mappings", "replacements"):
            continue
        if isinstance(v, str):
            result.append({"correct": v, "patterns": [k]})
        elif isinstance(v, list) and v:
            result.append({"correct": k, "patterns": v})

    return result


# ── Text Cleaning & Normalization ──────────────────────────────────────────

MUSIC_ANCHOR_RE = re.compile(
    r"(\[(?:เพลง|ดนตรี|เสียงดนตรี|Music)\]|\((?:เพลง|ดนตรี|เสียงดนตรี|Music)\)|[♪♫♬♩]+)",
    flags=re.IGNORECASE,
)


def extract_and_clean_music_anchors(text: str, offset_ms: int = 0) -> tuple[str, list[dict]]:
    """Extract music marker anchors and strip them from transcript text."""
    if not text:
        return "", []
    anchors: list[dict] = []
    for m in MUSIC_ANCHOR_RE.finditer(text):
        anchors.append({
            "symbol": m.group(0),
            "offset_ms": offset_ms,
            "start_ms": offset_ms,
        })
    cleaned = MUSIC_ANCHOR_RE.sub(" ", text)
    return clean_transcript_noise(cleaned), anchors


def save_music_anchors(anchors: list[dict], workspace_path: Path | str) -> Path:
    """Save extracted music anchors to music_anchors.json in workspace."""
    target = Path(workspace_path) / "music_anchors.json"
    existing: list[dict] = []
    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            existing = []
    merged = existing + anchors
    target.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def clean_transcript_noise(text: str) -> str:
    """Clean ASR artifacts, non-speech sound tags, speaker markers, and character loops."""
    if not text:
        return ""

    cleaned = SPEAKER_MARKER_RE.sub(" ", text)
    cleaned = NOISE_BRACKET_RE.sub(" ", cleaned)
    cleaned = MUSIC_NOTES_RE.sub(" ", cleaned)
    cleaned = EXTENDED_CHAR_REPEAT_RE.sub(r"\1\1\1", cleaned)
    return MULTI_SPACE_RE.sub(" ", cleaned).strip()


_get_compiled_mappings = compile_mapping_entries


def normalize_transcript(text: str, mappings: list[dict]) -> str:
    """Normalize phonetically garbled names and clean noise in transcript text."""
    if not text:
        return ""

    normalized = clean_transcript_noise(text)
    if not mappings:
        return normalized

    for pattern, replacement in _get_compiled_mappings(mappings):
        normalized = pattern.sub(replacement, normalized)
    return normalized


_THAI_TRAILING_MARKS = "\u0E30\u0E31\u0E32\u0E33\u0E34\u0E35\u0E36\u0E37\u0E38\u0E39\u0E47\u0E48\u0E49\u0E4A\u0E4B\u0E4C\u0E4D\u0E4E"
_STANDING_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _standing_word_pattern(gw: str) -> re.Pattern[str]:
    """Build boundary-guarded regex for generic gaming standing words."""
    cached = _STANDING_RE_CACHE.get(gw)
    if cached is not None:
        return cached
    if re.search(r"^[a-zA-Z0-9]+$", gw):
        pat = re.compile(rf"\b{re.escape(gw)}\b", re.IGNORECASE)
    elif len(gw) <= 4 and any("\u0E00" <= ch <= "\u0E7F" for ch in gw):
        lead = r"(?<![\u0E31\u0E3A\u0E40-\u0E44])"
        trail = (
            r"(?![\u0E01-\u0E2E\u0E30-\u0E3A\u0E47-\u0E4E])"
            if len(gw) <= 3 and gw[-1] in "\u0E34\u0E36\u0E38"
            else (r"(?![\u0E30-\u0E3A\u0E47-\u0E4E])" if gw[-1] not in _THAI_TRAILING_MARKS else "")
        )
        pat = re.compile(rf"{lead}{re.escape(gw)}{trail}", re.IGNORECASE)
    else:
        pat = re.compile(rf"{re.escape(gw)}", re.IGNORECASE)
    _STANDING_RE_CACHE[gw] = pat
    return pat


def filter_standing_gaming_words(text: str) -> tuple[str, list[str]]:
    """Extract and strip generic gaming standing words and dupe/eidolon tier codes from text.

    Returns (cleaned_text, detected_standing_words).
    """
    found_standing = []
    # 1. Dupe tier codes (C0-C6, E0-E6, 3-6 ดาว, etc.)
    for m in DUPE_TIER_RE.finditer(text):
        found_standing.append(m.group(0).lower().strip())
    cleaned = DUPE_TIER_RE.sub(" ", text)

    # 2. Generic gaming vocabulary
    for gw in sorted(GENERIC_GAMING_STANDING_WORDS, key=len, reverse=True):
        pattern = _standing_word_pattern(gw)
        if pattern.search(cleaned):
            found_standing.append(gw.lower())
            cleaned = pattern.sub(" ", cleaned)

    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, list(dict.fromkeys(found_standing))


def extract_chunk_text(path: Path) -> tuple[int, str]:
    """Extract (start_sec, clean_text) from a chunk file (.txt, .json, or .xml)."""
    text = ""
    start_sec = 0

    if path.suffix == ".txt":
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        m = re.search(r"\((\d{2}):(\d{2}):(\d{2})\)", raw)
        if m:
            start_sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        text = re.sub(r"\(\d{2}:\d{2}:\d{2}\)", "", raw)

    elif path.suffix == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        start_sec = int(data.get("start_sec", 0))
        text = " ".join(it.get("text", "").strip() for it in data.get("items", []) if it.get("text"))

    elif path.suffix == ".xml":
        tree = ET.parse(path)
        root = tree.getroot()
        start_sec = int(root.get("start_sec", 0))
        text = " ".join((it.text or "").strip() for it in root.iter("item") if it.text)

    clean_text = clean_transcript_noise(text)
    return start_sec, clean_text


# ── Domain & Metadata Discovery ───────────────────────────────────────────


def discover_reference_games(refs_dir: Optional[Path] = None) -> dict[str, str]:
    """Scan markdown knowledge files and return mapping of lowercase keywords -> relative file path."""
    if refs_dir is None:
        refs_dir = plugin_root() / "skills" / "anibon-world-identity" / "references"
        if not refs_dir or not refs_dir.is_dir():
            script_dir = Path(__file__).resolve().parent
            refs_dir = script_dir.parent.parent / "skills" / "anibon-world-identity" / "references"
    if not refs_dir or not refs_dir.is_dir():
        return {}

    discovered = {}
    for f in refs_dir.glob("*.md"):
        if f.name.upper() in ("INDEX.MD", "README.MD"):
            continue
        stem = f.stem.lower()
        clean_name = stem.replace("_", " ")
        rel_path = f"../anibon-world-identity/references/{f.name}"

        # Full filename phrase (if not ambiguous)
        if clean_name not in AMBIGUOUS_SINGLE_TOKENS:
            discovered[clean_name] = rel_path

        tokens = clean_name.split()
        if len(tokens) > 1:
            first_tok = tokens[0]
            if first_tok not in AMBIGUOUS_SINGLE_TOKENS and len(first_tok) >= 4:
                discovered[first_tok] = rel_path

        # Register GAME_SPECIAL_WORDS
        if f.name in GAME_SPECIAL_WORDS:
            for special in GAME_SPECIAL_WORDS[f.name]:
                discovered[special.lower()] = rel_path

    # Register global stream/db special words that don't live in refs_dir directly
    for target_key, words in GAME_SPECIAL_WORDS.items():
        if target_key.startswith("references/stream/") or target_key.startswith("../"):
            for special in words:
                discovered[special.lower()] = target_key

    # Strip blocked single tokens, common character names, and generic words from Stage 1
    blocked_stage1 = (
        AMBIGUOUS_SINGLE_TOKENS
        | COMMON_CHARACTER_NAMES_BLACKLIST
        | GENERIC_GAMING_STANDING_WORDS
        | STAGE1_BLOCKED_EXTRA
    )
    for blocked in list(discovered.keys()):
        if blocked in blocked_stage1 or any(blocked == b.lower() for b in blocked_stage1):
            discovered.pop(blocked, None)

    return discovered


def is_rule_doc(path: Path) -> bool:
    """Check if file is a rule/style document that shouldn't be treated as a game candidate."""
    s = str(path).replace("\\", "/").lower()
    if "references/stream" in s:
        if not s.endswith("-knowledge.md"):
            return True
    return False


def _normalize_meta_phrase(text: str) -> str:
    """Fold punctuation separators so slash/colon titles match spaced entry keys."""
    return re.sub(r"[\s/:._-]+", " ", (text or "").lower()).strip()


def _match_metadata_phrases(raw_text: str, entries: dict) -> dict[str, float]:
    """Match multi-word game/franchise phrases from entries against raw metadata text."""
    norm_text = _normalize_meta_phrase(raw_text)
    if not norm_text:
        return {}
    hits: dict[str, float] = {}
    for kw in entries:
        kw_l = kw.lower().strip()
        if len(kw_l) < 5 or (" " not in kw_l and "/" not in kw_l and ":" not in kw_l):
            continue
        norm_kw = _normalize_meta_phrase(kw_l)
        if not norm_kw or " " not in norm_kw:
            continue
        pat = rf"(?<![a-z0-9]){re.escape(norm_kw)}(?![a-z0-9])" if norm_kw.isascii() else re.escape(norm_kw)
        if re.search(pat, norm_text):
            hits[kw_l] = 1.0
    return hits


def _tokenize_metadata_text(text: str) -> dict[str, float]:
    """Tokenize metadata text into lowercase keyword frequency counts."""
    signals: dict[str, float] = {}
    for token in re.findall(r"[a-zA-Z0-9\u0E00-\u0E7F]+", text.lower()):
        t_l = token.lower()
        if len(t_l) >= 3 or t_l in ("fgo", "czn", "ygo", "lol"):
            signals[t_l] = signals.get(t_l, 0.0) + 1.0
    return signals


def _read_info_json(workspace: Path) -> dict:
    """Load YouTube metadata JSON from workspace if present."""
    candidates = [
        workspace / "info.json",
        workspace / "video_info.json",
    ]
    p = next((c for c in candidates if c.is_file()), None)
    if not p:
        for f in workspace.glob("*.info.json"):
            p = f
            break
    if not p or not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def extract_metadata_signals(workspace: Path, *, title_only: bool = False) -> dict[str, float]:
    """Extract game and topic keywords from YouTube stream metadata (info.json / video_info.json)."""
    data = _read_info_json(workspace)
    if not data:
        return {}
    if title_only:
        return _tokenize_metadata_text(data.get("title", ""))

    text_parts = [
        data.get("title", ""),
        data.get("description", ""),
        " ".join(data.get("tags", [])) if isinstance(data.get("tags"), list) else "",
    ]
    return _tokenize_metadata_text(" ".join(text_parts))


# ── Signal Detection Pipeline Helpers ─────────────────────────────────────


def prune_stage1_entries(entries: dict) -> dict:
    """Prune common character names, generic standing words, and ambiguous tokens from Stage 1."""
    stage1_blocked = (
        COMMON_CHARACTER_NAMES_BLACKLIST |
        AMBIGUOUS_SINGLE_TOKENS |
        GENERIC_GAMING_STANDING_WORDS |
        STAGE1_BLOCKED_EXTRA
    )
    return {
        kw: meta for kw, meta in entries.items()
        if kw.lower() not in stage1_blocked and not any(kw.lower() == b.lower() for b in stage1_blocked)
    }


def build_pruned_entries(knowledge_path: Optional[Path] = None) -> dict:
    """Build and prune knowledge entries merged with dynamically discovered game references."""
    entries = load_knowledge(knowledge_path) or {}
    for kw, ref_file in discover_reference_games().items():
        if kw not in entries:
            entries[kw] = {"kind": "game", "file": ref_file}
    return prune_stage1_entries(entries)


def discover_workspace_chunks(chunks_dir: Path) -> list[dict]:
    """Find, sort, extract, and standing-word-filter all chunks in workspace/chunks."""
    def sort_key(p: Path) -> int:
        m = re.search(r"chunk_(\d+)", p.stem)
        return int(m.group(1)) if m else 0

    chunk_files = sorted(
        list(chunks_dir.glob("chunk_*.txt")) or
        list(chunks_dir.glob("chunk_*.json")) or
        list(chunks_dir.glob("chunk_*.xml")),
        key=sort_key,
    )
    loaded = []
    for cf in chunk_files:
        start_sec, raw_text = extract_chunk_text(cf)
        filtered_text, standing_kws = filter_standing_gaming_words(raw_text.lower())
        loaded.append({
            "id": cf.stem,
            "path": cf,
            "start_sec": start_sec,
            "raw_text": raw_text.lower(),
            "filtered_text": filtered_text,
            "standing_kws": standing_kws,
        })
    return loaded


_ASCII_KW_RE_CACHE: dict[str, re.Pattern[str]] = {}
_THAI_KW_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _thai_short_pattern(kw_l: str) -> Optional[re.Pattern[str]]:
    """Return cached boundary-guarded regex for <=5 char Thai tokens, or None."""
    if len(kw_l) > 5 or kw_l.isascii() or not any("\u0E00" <= ch <= "\u0E7F" for ch in kw_l):
        return None
    pat = _THAI_KW_RE_CACHE.get(kw_l)
    if pat is not None:
        return pat
    first, last = kw_l[0], kw_l[-1]
    if "\u0E40" <= first <= "\u0E44" or (len(kw_l) == 5 and "\u0E00" <= first <= "\u0E7F"):
        lead = r"(?<![\u0E31\u0E3A\u0E40-\u0E44])"
    elif "\u0E00" <= first <= "\u0E7F":
        lead = r"(?<![\u0E00-\u0E7F])"
    else:
        lead = r"(?<![a-z0-9])" if first.isalnum() else ""
    trail = r"(?![\u0E30-\u0E3A\u0E47-\u0E4E])" if last not in _THAI_TRAILING_MARKS else ""
    pat = re.compile(rf"{lead}{re.escape(kw_l)}{trail}")
    _THAI_KW_RE_CACHE[kw_l] = pat
    return pat


def _count_keyword_hits(text: str, kw_l: str) -> int:
    """Count keyword matches with boundary guards for short ASCII and short Thai tokens."""
    if not kw_l or not text:
        return 0
    if len(kw_l) <= 4 and kw_l.isascii() and kw_l.isalnum():
        pat = _ASCII_KW_RE_CACHE.get(kw_l)
        if pat is None:
            pat = re.compile(rf"(?<![a-z0-9]){re.escape(kw_l)}(?![a-z0-9])")
            _ASCII_KW_RE_CACHE[kw_l] = pat
        return len(pat.findall(text))
    thai_pat = _thai_short_pattern(kw_l)
    if thai_pat is not None:
        return len(thai_pat.findall(text))
    return text.count(kw_l)


def compute_chunk_idf_weights(loaded_chunks: list[dict], entries: dict) -> tuple[dict[str, int], dict[str, float]]:
    """Compute corpus-level Document Frequency (df) and smoothed IDF weights for chunk texts."""
    n_chunks = len(loaded_chunks)
    df_counts = {}
    for kw in entries:
        kw_l = kw.lower()
        count = sum(1 for c in loaded_chunks if _count_keyword_hits(c["filtered_text"], kw_l) > 0)
        if count > 0:
            df_counts[kw_l] = count

    idf_weights = {
        kw_l: math.log((n_chunks + 1.0) / (df + 0.5)) + 1.0
        for kw_l, df in df_counts.items()
    }
    return df_counts, idf_weights


def seed_metadata_chained_weights(meta_signals: dict[str, float], entries: dict) -> dict[str, float]:
    """Seed initial chained game weights from stream metadata signals (* 15.0 multiplier)."""
    chained_game_weights: dict[str, float] = {}
    for mkw, mscore in meta_signals.items():
        mkw_l = mkw.lower()
        for ekw, emeta in entries.items():
            if ekw.lower() == mkw_l and emeta.get("file"):
                if emeta.get("kind") in SPECIFIC_KINDS:
                    f_ref = emeta["file"]
                    if not is_rule_doc(Path(f_ref)):
                        chained_game_weights[f_ref] = chained_game_weights.get(f_ref, 0.0) + mscore * 15.0
    return chained_game_weights


def _score_chunk_keywords(
    text: str,
    entries: dict,
    df_counts: dict[str, int],
    idf_weights: dict[str, float],
) -> tuple[dict[str, float], dict[str, dict], list[str]]:
    """Match keywords in chunk text and calculate raw domain scores and special keywords."""
    raw_scores: dict[str, float] = {}
    matched: dict[str, dict] = {}
    special_kws: list[str] = []

    for kw, meta in entries.items():
        kw_l = kw.lower()
        if kw_l not in df_counts:
            continue
        occurrences = _count_keyword_hits(text, kw_l)
        if occurrences > 0:
            weight = idf_weights.get(kw_l, 1.0)
            score = occurrences * weight
            kind = meta.get("kind", "topic")
            file_ref = meta.get("file")

            matched[kw] = {
                "count": occurrences,
                "kind": kind,
                "file": file_ref,
                "weight": round(weight, 4),
            }

            if file_ref and kind in SPECIFIC_KINDS and not is_rule_doc(Path(file_ref)):
                raw_scores[file_ref] = raw_scores.get(file_ref, 0.0) + score
                special_kws.append(kw)

    return raw_scores, matched, special_kws


def _collect_file_keywords(matched_kws: Optional[dict[str, dict]]) -> dict[str, list[str]]:
    """Group matched domain keywords by their target reference file."""
    if not matched_kws:
        return {}
    by_file: dict[str, list[str]] = {}
    for kw, info in matched_kws.items():
        f_ref = info.get("file")
        if not f_ref or info.get("kind") not in SPECIFIC_KINDS or is_rule_doc(Path(f_ref)):
            continue
        by_file.setdefault(f_ref, []).append(kw)
    return by_file


def _rank_chained_candidates(
    chained_weights: dict[str, float],
    matched_kws: Optional[dict[str, dict]] = None,
) -> tuple[list[dict], Optional[str], float, str]:
    """Rank active candidate files, calculate probabilities, and determine best file and primary topic."""
    active = [(f, w) for f, w in chained_weights.items() if w > 0.01]
    sorted_cand = sorted(active, key=lambda x: x[1], reverse=True)
    total_w = sum(w for _, w in sorted_cand)
    file_kws = _collect_file_keywords(matched_kws)

    ranked = []
    for f_name, w_val in sorted_cand:
        prob = round(w_val / total_w, 4) if total_w > 0 else 0.0
        entry: dict = {"file": f_name, "weight": round(w_val, 4), "prob": prob}
        if matched_kws is not None:
            entry["keywords"] = file_kws.get(f_name, [])
        ranked.append(entry)

    best_cand = ranked[0] if ranked else None
    best_file = best_cand["file"] if best_cand else None
    confidence = best_cand["prob"] if best_cand else 0.0

    primary_topic = ""
    if best_file:
        stem = Path(best_file).stem
        primary_topic = stem.replace("-", " ").replace("_", " ").strip().title()

    return ranked, best_file, confidence, primary_topic


_MAX_CARRYOVER_WEIGHT = 25.0
_STRONG_STANDING_WORDS: set[str] = {
    "กาชา", "gacha", "บอส", "boss", "ดาเมจ", "damage", "คอมโบ",
    "สกิล", "ท่าไม้ตาย", "ดีบัฟ", "debuff", "เนิร์ฟ", "เนิฟ", "nerf",
    "คริ", "crit", "atk", "def", "hp", "sp", "mp", "หลุดเรท",
    "การันตี", "สเตตัส", "parry", "dodge", "ultimate", "ult", "บัฟ", "buff",
}


def _has_gaming_continuity_signal(
    matched_kws: dict[str, dict],
    standing_kws: list[str],
    direct_streak: int = 0,
    lull_streak: int = 0,
) -> bool:
    """Return True for strong combat/gacha cues, or one generic lull after >=2 direct-game chunks."""
    if len(standing_kws) >= 2 or any(kw in _STRONG_STANDING_WORDS for kw in standing_kws):
        return True
    if direct_streak >= 2 and lull_streak == 0:
        return any(info.get("file") == "references/stream/gaming-stream.md" for info in matched_kws.values())
    return False


def _effective_decay(chain_decay: float, has_direct_game: bool, curr: float, has_continuity: bool) -> float:
    """Select temporal decay factor based on direct game matches and continuity cues."""
    if has_direct_game:
        return chain_decay if curr > 0.0 else chain_decay * 0.55
    if has_continuity:
        return chain_decay * 0.78
    return chain_decay * 0.35


def _has_strong_direct_game(
    raw_scores: dict[str, float],
    matched_kws: dict[str, dict],
    chained_weights: dict[str, float],
) -> bool:
    """Return True unless only a single-keyword non-leader challenger matched against a strong active topic."""
    if not raw_scores:
        return False
    leader = max(chained_weights, key=chained_weights.get) if chained_weights else None
    if not leader or chained_weights.get(leader, 0.0) < 10.0 or leader in raw_scores:
        return True
    file_kws = _collect_file_keywords(matched_kws)
    return any(len(file_kws.get(f, ())) >= 2 for f in raw_scores)


def _update_chained_weights(
    chained_weights: dict[str, float], raw_scores: dict[str, float],
    chain_decay: float, has_continuity: bool, meta_anchors: Optional[dict[str, float]],
    matched_kws: Optional[dict[str, dict]] = None,
) -> None:
    """Update temporal chaining weights in place with faster decay on non-game gaps."""
    has_direct_game = _has_strong_direct_game(raw_scores, matched_kws or {}, chained_weights)
    for f in set(chained_weights) | set(raw_scores):
        prev = min(chained_weights.get(f, 0.0), _MAX_CARRYOVER_WEIGHT)
        curr = raw_scores.get(f, 0.0)
        updated = _effective_decay(chain_decay, has_direct_game, curr, has_continuity) * prev + curr
        if meta_anchors and f in meta_anchors:
            updated = max(updated, meta_anchors[f])
        elif not has_direct_game and updated < 3.0:
            updated = 0.0
        if updated > 0.01:
            chained_weights[f] = updated
        else:
            chained_weights.pop(f, None)


def _build_weighted_files(matched_kws: dict[str, dict]) -> list[dict]:
    """Compute ranked weighted files from direct chunk keyword matches."""
    file_weighted: dict[str, float] = {}
    for kw_info in matched_kws.values():
        f_ref = kw_info.get("file")
        if f_ref:
            file_weighted[f_ref] = file_weighted.get(f_ref, 0.0) + kw_info["count"] * kw_info["weight"]
    return sorted(
        [{"file": f, "score": round(s, 4)} for f, s in file_weighted.items()],
        key=lambda x: x["score"],
        reverse=True,
    )


def _update_continuity_streaks(streaks: dict[str, int], raw_scores: dict[str, float], has_cont: bool) -> None:
    """Track consecutive direct-game chunks and generic-only lull depth."""
    if raw_scores:
        streaks["direct"] = streaks.get("direct", 0) + 1
        streaks["lull"] = 0
        return
    streaks["direct"] = 0
    streaks["lull"] = streaks.get("lull", 0) + 1 if has_cont else 0


def _evaluate_single_chunk_signal(
    chunk: dict, entries: dict, df_counts: dict[str, int], idf_weights: dict[str, float],
    chained_weights: dict[str, float], chain_decay: float,
    meta_anchors: Optional[dict[str, float]] = None, streaks: Optional[dict[str, int]] = None,
) -> dict:
    """Evaluate signals for a single chunk, updating chained weights in place."""
    raw_scores, matched_kws, special_kws = _score_chunk_keywords(chunk["filtered_text"], entries, df_counts, idf_weights)
    active = streaks if streaks is not None else {}
    has_cont = bool(raw_scores) or _has_gaming_continuity_signal(
        matched_kws, chunk["standing_kws"], active.get("direct", 0), active.get("lull", 0)
    )
    _update_chained_weights(chained_weights, raw_scores, chain_decay, has_cont, meta_anchors, matched_kws)
    _update_continuity_streaks(active, raw_scores, has_cont)
    rank_weights = chained_weights if (has_cont or meta_anchors) else {}
    cands, best_file, conf, topic = _rank_chained_candidates(rank_weights, matched_kws)
    return {
        "start_sec": chunk["start_sec"], "primary_topic": topic, "best_file": best_file,
        "confidence": conf, "candidates": cands, "special_keywords": special_kws,
        "standing_keywords": chunk["standing_kws"], "matched_keywords": matched_kws,
        "weighted_files": _build_weighted_files(matched_kws),
    }


def _score_chunk_sequence(
    loaded_chunks: list[dict], entries: dict, df_counts: dict[str, int], idf_weights: dict[str, float],
    chained_weights: dict[str, float], chain_decay: float,
    meta_anchors: dict[str, float], late_anchors: dict[str, float],
) -> dict:
    """Score all chunks sequentially while tracking game and lull streaks."""
    signals, streaks = {}, {"direct": 0, "lull": 0}
    for idx, chunk in enumerate(loaded_chunks):
        active_anchors = meta_anchors if idx < 5 else (late_anchors or None)
        signals[chunk["id"]] = _evaluate_single_chunk_signal(
            chunk, entries, df_counts, idf_weights, chained_weights, chain_decay, active_anchors, streaks
        )
    return signals


def detect_signals_for_chunks(
    workspace: Path, knowledge_path: Optional[Path] = None, chain_decay: float = 0.88, lock_topic: bool = False,
) -> dict:
    """Run corpus-level TF-IDF signal detection with forward chaining weights on workspace chunks."""
    entries = build_pruned_entries(knowledge_path)
    chunks_dir = workspace / "chunks"
    loaded_chunks = discover_workspace_chunks(chunks_dir) if entries and chunks_dir.exists() else []
    if not loaded_chunks:
        return {}
    df_counts, idf_weights = compute_chunk_idf_weights(loaded_chunks, entries)
    info_data = _read_info_json(workspace)
    title_text = info_data.get("title", "") if isinstance(info_data, dict) else ""
    meta_raw = " ".join([
        title_text,
        info_data.get("description", "") if isinstance(info_data, dict) else "",
        " ".join(info_data.get("tags", [])) if isinstance(info_data.get("tags"), list) else "",
    ])
    meta_signals = {**extract_metadata_signals(workspace), **_match_metadata_phrases(meta_raw, entries)}
    title_signals = {**extract_metadata_signals(workspace, title_only=True), **_match_metadata_phrases(title_text, entries)}
    chained_weights = seed_metadata_chained_weights(meta_signals, entries)
    title_weights = seed_metadata_chained_weights(title_signals, entries)
    meta_anchors = {f: w * 0.4 for f, w in chained_weights.items()}
    late_anchors = {f: w * (0.4 if lock_topic else 0.25) for f, w in title_weights.items()}
    return _score_chunk_sequence(
        loaded_chunks, entries, df_counts, idf_weights, chained_weights, chain_decay, meta_anchors, late_anchors
    )


# ── Domain Guidance Detectors ──────────────────────────────────────────────


def _is_tokusatsu_domain(best_file: str, primary_topic: str, matched_kws: dict) -> bool:
    """Check if chunk signal matches Tokusatsu franchise."""
    has_specific = any(k in SPECIFIC_TOKU_KEYWORDS for k in matched_kws)
    toku_score = sum(matched_kws[k].get("count", 1) for k in matched_kws if matched_kws[k].get("kind") == "tokusatsu")
    return (
        "tokusatsu" in best_file or
        "tokusatsu" in primary_topic or
        has_specific or
        toku_score >= 3
    )


def _is_gaming_domain(best_file: str, primary_topic: str, matched_kws: dict) -> bool:
    """Check if chunk signal matches Gaming / Gacha domain."""
    return (
        "gaming" in best_file or
        "fgo" in best_file or
        "game" in primary_topic or
        any(k in GAMING_MATCH_MARKERS for k in matched_kws)
    )


def _is_anime_domain(best_file: str, primary_topic: str) -> bool:
    """Check if chunk signal matches Anime / Manga domain."""
    return "anime" in best_file or "anime" in primary_topic


def _is_talk_domain(best_file: str, primary_topic: str) -> bool:
    """Check if chunk signal matches News / Society / Political critique."""
    return "talk" in best_file or "talk" in primary_topic


def get_domain_guidance(signal: Optional[dict]) -> tuple[list[str], str]:
    """Return (extra_tags, domain_instruction_block) based on detected domain signal."""
    if not signal:
        return [], ""

    best_file = (signal.get("best_file") or "").lower()
    primary_topic = (signal.get("primary_topic") or "").lower()
    matched_kws = signal.get("matched_keywords", {})

    if _is_tokusatsu_domain(best_file, primary_topic, matched_kws):
        return TOKUSATSU_TAGS, TOKUSATSU_INSTRUCTION_BLOCK
    if _is_gaming_domain(best_file, primary_topic, matched_kws):
        return GAMING_TAGS, GAMING_INSTRUCTION_BLOCK
    if _is_anime_domain(best_file, primary_topic):
        return ANIME_TAGS, ANIME_INSTRUCTION_BLOCK
    if _is_talk_domain(best_file, primary_topic):
        return TALK_TAGS, TALK_INSTRUCTION_BLOCK

    return [], ""


# ── IDF & Single-Chunk Primitives ──────────────────────────────────────────


def match_chunk(chunk_text: str, entries: dict, threshold: int = 1):
    """Match chunk text against knowledge entries."""
    matched = {}
    matched_kinds = set()
    text_lower = chunk_text.lower()

    for keyword, info in entries.items():
        kw_lower = keyword.lower()
        count = _count_keyword_hits(text_lower, kw_lower)
        if count >= threshold:
            kind = info.get("kind", "topic")
            target_file = info.get("file")
            matched_kinds.add(kind)
            matched[keyword] = {
                "count": count,
                "kind": kind,
                "file": target_file
            }

    return matched, list(matched_kinds)


def compute_idf_stats(chunks_texts: list, entries: dict) -> dict:
    """Corpus-level document frequency + inverse-document-frequency per keyword.

    df  = number of chunks containing the keyword (high = daily-use, ambient).
    idf = log(N / df)  -> rare words score high (the interesting ones).
    """
    n = len(chunks_texts)
    df_counts = {kw: 0 for kw in entries}
    for text in chunks_texts:
        tl = text.lower()
        for kw in entries:
            if _count_keyword_hits(tl, kw.lower()) > 0:
                df_counts[kw] += 1
    stats = {}
    for kw, df in df_counts.items():
        if df <= 0:
            continue
        stats[kw.lower()] = {
            "df": df,
            "idf": round(math.log(n / df), 4),
        }
    return stats


def _process_single_chunk(
    item: tuple,
    entries: dict,
    idf_stats: dict,
    total_chunks: int,
    threshold: int = 1,
) -> tuple[str, dict, bool]:
    """Process a single chunk tuple (chunk_name, start_sec, chunk_text).

    Scores each matched knowledge keyword by corpus rarity: rare (low df) terms
    dominate; daily-use (high df) terms are downweighted. Emits a ranked best-file
    and a primary_topic label for subagent routing.
    """
    chunk_name, start_sec, chunk_text = item
    matched, kinds = match_chunk(chunk_text, entries, threshold)
    matched_files = []
    file_weighted = {}
    kind_weighted = {}
    for kw, data in matched.items():
        file = data.get("file")
        count = data["count"]
        stat = idf_stats.get(kw.lower(), {})
        df = stat.get("df", 1)
        weight = stat.get("idf", 0.0)
        if file:
            matched_files.append({
                "keyword": kw, "file": file, "count": count,
                "df": df, "weight": round(weight, 4),
            })
            file_weighted[file] = file_weighted.get(file, 0.0) + count * weight
        kind = data.get("kind", "topic")
        kind_weighted[kind] = kind_weighted.get(kind, 0.0) + count * weight

    weighted_files = sorted(
        ({"file": f, "score": round(s, 4)} for f, s in file_weighted.items()),
        key=lambda x: x["score"], reverse=True,
    )
    total_weighted = sum(file_weighted.values())
    best = weighted_files[0] if weighted_files else None
    confidence = (best["score"] / total_weighted) if best and total_weighted > 0 else 0.0

    top_kind = max(kind_weighted.items(), key=lambda kv: kv[1])[0] if kind_weighted else ""
    primary_topic = ""
    if best:
        stem = Path(best["file"]).stem
        primary_topic = stem.replace("-", " ").replace("_", " ").strip().title()
        if top_kind and top_kind != "topic":
            primary_topic += f" ({top_kind})"

    res = {
        "start_sec": start_sec,
        "matched_keywords": matched,
        "kinds": kinds,
        "signal_score": dict(Counter([data["kind"] for data in matched.values()])),
        "matched_files": matched_files,
        "weighted_matched_files": weighted_files,
        "weighted_signal_score": {k: round(v, 4) for k, v in kind_weighted.items()},
        "best_file": best["file"] if best and best["score"] > 0 else None,
        "primary_topic": primary_topic,
        "confidence": round(confidence, 4),
        "total_chunks": total_chunks,
    }
    return chunk_name, res, bool(matched)
