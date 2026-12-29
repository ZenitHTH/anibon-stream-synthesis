"""
anibon.garbled_grounding — Grounding validation against canonical references.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Set

from common.resources import resource_path
from process.garbled_rules import is_mixed_thai_latin


_DB_SOURCES = frozenset({"ygo_cards.db", "atlas_fgo.db", "pokemon.db"})
_DB_FILE_STEMS = {
    "ygo_cards.db": ("yu_gi_oh", "ygo_cards"),
    "atlas_fgo.db": ("fate_grand_order", "fgo-knowledge"),
    "pokemon.db": ("pokemon_names", "pokemon_pvp", "pokemon_radical_red", "pokemon_pokopia"),
}


@dataclass(frozen=True)
class GroundingContext:
    """Canonical terms, stream title, and prompt hint for grounding validation."""
    known_canonical_terms: frozenset[str]
    stream_title: str = ""
    domain_hint: str = ""
    canonical_case_map: Mapping[str, str] = field(default_factory=dict)
    stream_glossary_terms: Optional[frozenset[str]] = None
    db_term_sources: Mapping[str, str] = field(default_factory=dict)
    active_chunk_dbs: Mapping[str, frozenset[str]] = field(default_factory=dict)


def _extract_dictionary_case_map() -> Dict[str, str]:
    dict_path = resource_path("garbled_replacements.json")
    if not dict_path.is_file():
        return {}
    try:
        data = json.loads(dict_path.read_text(encoding="utf-8"))
        mappings = data.get("mappings", data)
        return {
            str(k).lower().strip(): str(k).strip()
            for k in mappings.keys()
            if str(k).strip()
        }
    except Exception:
        return {}


def _extract_glossary_maps(
    workspace: Path,
) -> tuple[Dict[str, str], Set[str], Dict[str, str], Dict[str, str]]:
    """Split curated glossary terms from bulky SQLite DB entries so DBs stay chunk-scoped."""
    glossary_path = workspace / "entity_glossary.json"
    if not glossary_path.is_file():
        return {}, set(), {}, {}
    try:
        gloss = json.loads(glossary_path.read_text(encoding="utf-8"))
    except Exception:
        return {}, set(), {}, {}

    curated_case: Dict[str, str] = {}
    db_sources: Dict[str, str] = {}
    db_case: Dict[str, str] = {}
    for k, meta in gloss.items():
        key_str = str(k).strip()
        if len(key_str) < 3:
            continue
        key_low = key_str.lower()
        src_name = ""
        if isinstance(meta, dict):
            raw_src = meta.get("source") or meta.get("source_file") or meta.get("file") or ""
            src_name = Path(str(raw_src)).name.lower() if raw_src else ""
        if src_name in _DB_SOURCES:
            db_sources[key_low] = src_name
            db_case[key_low] = key_str
        else:
            curated_case[key_low] = key_str
    return curated_case, set(curated_case.keys()), db_sources, db_case


def _extract_glossary_case_map(workspace: Path) -> Dict[str, str]:
    curated_case, _, _, _ = _extract_glossary_maps(workspace)
    return curated_case


def _load_active_chunk_dbs(workspace: Path) -> Dict[str, frozenset[str]]:
    """Map chunk_NN -> active SQLite DB filenames based on workspace signals.json."""
    sig_path = workspace / "signals.json"
    if not sig_path.is_file():
        return {}
    try:
        sigs = json.loads(sig_path.read_text(encoding="utf-8"))
    except Exception:
        return {}

    out: Dict[str, frozenset[str]] = {}
    for chunk_id, sig in sigs.items():
        if not isinstance(sig, dict):
            continue
        files = [sig.get("best_file")] + [
            c.get("file") for c in sig.get("candidates", [])
            if isinstance(c, dict) and float(c.get("prob", 0.0) or 0.0) >= 0.15
        ]
        stems = {Path(str(f)).stem.lower() for f in files if f}
        active = {
            db_name for db_name, db_stems in _DB_FILE_STEMS.items()
            if any(st in stems for st in db_stems)
        }
        if active:
            out[chunk_id] = frozenset(active)
    return out


def _extract_stream_title(workspace: Path) -> str:
    info_path = workspace / "info.json"
    if not info_path.is_file():
        return ""
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
        return str(data.get("title", "")).strip()
    except Exception:
        return ""


def _build_domain_hint(title: str, names: List[str]) -> str:
    parts: List[str] = []
    if title:
        parts.append(f"Stream Title: {title}")
    if names:
        parts.append("Known Entities: " + ", ".join(names[:80]))
    return "\n".join(parts)


def _extract_glossary_terms(workspace: Path) -> Set[str]:
    return set(_extract_glossary_case_map(workspace).keys())


def load_domain_hint(workspace: Path) -> str:
    """Build compact domain proper-noun hint from info.json title and entity_glossary.json."""
    title = _extract_stream_title(workspace)
    names = sorted(list(_extract_glossary_terms(workspace)))
    return _build_domain_hint(title, names)


def load_grounding_context(workspace: Path) -> GroundingContext:
    """Load canonical dictionary keys, workspace glossary terms, and stream title."""
    curated_case, glossary, db_sources, db_case = _extract_glossary_maps(workspace)
    dict_case = _extract_dictionary_case_map()
    all_case = {**db_case, **curated_case, **dict_case}
    known_non_db = frozenset({**curated_case, **dict_case}.keys())
    title = _extract_stream_title(workspace)
    hint = _build_domain_hint(title, sorted(list(glossary)))
    return GroundingContext(
        known_canonical_terms=known_non_db,
        stream_title=title,
        domain_hint=hint,
        canonical_case_map=all_case,
        stream_glossary_terms=frozenset(glossary),
        db_term_sources=db_sources,
        active_chunk_dbs=_load_active_chunk_dbs(workspace),
    )


def canonicalize_target(target: str, context: GroundingContext) -> str:
    """Snap target casing to canonical dictionary/glossary key when matched case-insensitively."""
    stripped = target.strip()
    return context.canonical_case_map.get(stripped.lower(), stripped)


def _trigrams(text: str) -> Set[str]:
    clean = re.sub(r"\s+", "", text.lower())
    if len(clean) < 3:
        return {clean} if clean else set()
    return {clean[i : i + 3] for i in range(len(clean) - 2)}


def select_batch_domain_hint(batch: List[dict], context: GroundingContext, limit: int = 80) -> str:
    """Prioritize known entities sharing trigrams with the current garbled/whisper batch."""
    query_grams: Set[str] = set()
    for item in batch:
        query_grams.update(_trigrams(item.get("garbled", "")))
        query_grams.update(_trigrams(item.get("whisper_segment", "")))
    if not query_grams or not context.known_canonical_terms:
        return context.domain_hint
    scored = sorted(
        context.known_canonical_terms,
        key=lambda t: (-len(query_grams & _trigrams(t)), t),
    )
    return _build_domain_hint(context.stream_title, scored[:limit])


def _is_close_latin_corrupt(garbled: str, target_clean: str) -> bool:
    if not garbled or garbled.isascii():
        return False
    g_ascii = re.sub(r"[^a-z0-9]", "", garbled.lower())
    t_ascii = re.sub(r"[^a-z0-9]", "", target_clean)
    if len(g_ascii) < 6 or len(t_ascii) < 6:
        return False
    return SequenceMatcher(None, g_ascii, t_ascii).ratio() >= 0.80


def _has_plausible_ascii_overlap(garbled: str, target_clean: str, whisper_segment: str) -> bool:
    """Reject canonical bleed when garbled has >=4 ASCII chars unrelated to target and whisper."""
    if not garbled or target_clean in (whisper_segment or "").lower():
        return True
    g_ascii = re.sub(r"[^a-z0-9]", "", garbled.lower())
    t_ascii = re.sub(r"[^a-z0-9]", "", target_clean)
    if len(g_ascii) < 4 or len(t_ascii) < 4:
        return True
    if SequenceMatcher(None, g_ascii, t_ascii).ratio() >= 0.65:
        return True
    return any(len(tok) >= 4 and tok in t_ascii for tok in re.findall(r"[a-z0-9]+", garbled.lower()))


def is_grounded_target(
    target: str,
    whisper_segment: str,
    context: GroundingContext,
    garbled: str = "",
    chunk: str = "",
) -> bool:
    """Verify target exists in active stream glossary, stream title, or canonical Latin dict."""
    target_clean = target.strip().lower()
    if not target_clean:
        return False
    if is_mixed_thai_latin(target) and target_clean not in context.known_canonical_terms:
        return False
    if target_clean in context.db_term_sources and target_clean not in context.known_canonical_terms:
        db_name = context.db_term_sources[target_clean]
        chunk_dbs = context.active_chunk_dbs.get(chunk, frozenset())
        if db_name not in chunk_dbs:
            return False
        return True
    has_ascii = bool(re.search(r"[a-z]", target_clean))
    term_pool = (
        context.known_canonical_terms
        if has_ascii or context.stream_glossary_terms is None
        else context.stream_glossary_terms
    )
    if target_clean in term_pool:
        if has_ascii and not _has_plausible_ascii_overlap(garbled, target_clean, whisper_segment):
            return False
        return True
    if context.stream_title and target_clean in context.stream_title.lower():
        return True
    if not has_ascii:
        return bool(
            whisper_segment
            and target_clean in whisper_segment.lower()
            and target_clean in context.known_canonical_terms
        )
    return _is_close_latin_corrupt(garbled, target_clean)
