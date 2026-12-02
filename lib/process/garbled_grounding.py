"""
anibon.garbled_grounding — Grounding validation against canonical references.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Mapping, Set

from common.resources import resource_path


@dataclass(frozen=True)
class GroundingContext:
    """Canonical terms, stream title, and prompt hint for grounding validation."""
    known_canonical_terms: frozenset[str]
    stream_title: str = ""
    domain_hint: str = ""
    canonical_case_map: Mapping[str, str] = field(default_factory=dict)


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


def _extract_glossary_case_map(workspace: Path) -> Dict[str, str]:
    glossary_path = workspace / "entity_glossary.json"
    if not glossary_path.is_file():
        return {}
    try:
        gloss = json.loads(glossary_path.read_text(encoding="utf-8"))
        return {
            str(k).lower().strip(): str(k).strip()
            for k in gloss.keys()
            if len(str(k).strip()) >= 3
        }
    except Exception:
        return {}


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
    case_map = _extract_glossary_case_map(workspace)
    case_map.update(_extract_dictionary_case_map())
    glossary = _extract_glossary_terms(workspace)
    title = _extract_stream_title(workspace)
    hint = _build_domain_hint(title, sorted(list(glossary)))
    return GroundingContext(
        known_canonical_terms=frozenset(case_map.keys()),
        stream_title=title,
        domain_hint=hint,
        canonical_case_map=case_map,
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


def is_grounded_target(
    target: str,
    whisper_segment: str,
    context: GroundingContext,
    garbled: str = "",
) -> bool:
    """Verify target exists in canonical dictionary, entity glossary, stream title, or Whisper segment."""
    target_clean = target.strip().lower()
    if not target_clean:
        return False
    if target_clean in context.known_canonical_terms:
        return True
    if context.stream_title and target_clean in context.stream_title.lower():
        return True
    if whisper_segment and target_clean in whisper_segment.lower():
        return True
    return _is_close_latin_corrupt(garbled, target_clean)
