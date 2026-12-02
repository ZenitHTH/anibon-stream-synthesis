"""SQLite domain database connectors and JIT archetype entity resolver.

Supports:
- Yu-Gi-Oh (ygo_cards.db) — archetype-level card filtering
- FGO (atlas_fgo.db) — servant class/rarity lookup
- Pokémon (pokemon.db) — Thai official & English sound naming
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Any

from common.resources import plugin_root
from process.knowledge.phonetic_bridge import load_phonetic_bridge, match_phonemes

_ROOT = plugin_root()
DEFAULT_FGO_DB = _ROOT / "skills" / "reference" / "FGO and DATA" / "atlas_fgo.db"
DEFAULT_YGO_DB = _ROOT / "skills" / "reference" / "Yu-Gi-Oh DATA" / "ygo_cards.db"
DEFAULT_POKE_DB = _ROOT / "skills" / "anibon-world-identity" / "references" / "Pokemon DATA" / "pokemon.db"


def query_ygo_by_archetype(
    archetype: str,
    limit: int = 5,
    db_path: Optional[Path] = None,
) -> List[str]:
    """Query Yu-Gi-Oh cards belonging to an archetype, strictly limited."""
    p = Path(db_path) if db_path else DEFAULT_YGO_DB
    if not p.is_file():
        return []
    try:
        with sqlite3.connect(p) as conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM cards WHERE archetype = ? LIMIT ?", (archetype, limit))
            return [row[0] for row in cur.fetchall() if row[0]]
    except Exception:
        return []


def _has_servant_np(cur: sqlite3.Cursor) -> bool:
    """Return True if the optional servant_np table exists."""
    cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='servant_np'")
    return cur.fetchone() is not None


def _build_fgo_query(num_names: int, with_np: bool) -> str:
    """Build FGO servant lookup SQL with optional servant_np left join."""
    placeholders = ",".join("?" for _ in range(num_names))
    if not with_np:
        return (
            "SELECT name, className, rarity FROM basic_servant "
            f"WHERE name COLLATE NOCASE IN ({placeholders})"
        )
    return (
        "SELECT s.name, s.className, s.rarity, "
        "COALESCE(n.np_name, ''), COALESCE(n.np_card, '') "
        "FROM basic_servant s LEFT JOIN servant_np n ON s.id = n.servant_id "
        f"WHERE s.name COLLATE NOCASE IN ({placeholders})"
    )


def _format_fgo_row(row: tuple, with_np: bool) -> Dict[str, Any]:
    """Convert a SQLite servant row into a metadata dict."""
    entry: Dict[str, Any] = {"name": row[0], "className": row[1], "rarity": row[2]}
    if with_np:
        entry["np_name"] = row[3]
        entry["np_card"] = row[4]
    return entry


def query_fgo_servants(
    names: List[str],
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Query FGO servant metadata (name, className, rarity, optional NP) by names."""
    p = Path(db_path) if db_path else DEFAULT_FGO_DB
    if not p.is_file() or not names:
        return []
    try:
        with sqlite3.connect(p) as conn:
            cur = conn.cursor()
            with_np = _has_servant_np(cur)
            cur.execute(_build_fgo_query(len(names), with_np), names)
            return [_format_fgo_row(r, with_np) for r in cur.fetchall()]
    except Exception:
        return []


def query_pokemon(
    name: str,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Query Pokémon by English name or Thai phonetic transliteration."""
    p = Path(db_path) if db_path else DEFAULT_POKE_DB
    if not p.is_file() or not name:
        return None
    try:
        with sqlite3.connect(p) as conn:
            cur = conn.cursor()
            query = (
                "SELECT name_en, name_th_official, name_th_english_sound "
                "FROM pokemon WHERE name_en = ? OR name_th_official = ? OR name_th_english_sound = ? LIMIT 1"
            )
            cur.execute(query, (name, name, name))
            row = cur.fetchone()
            if row:
                return {
                    "name_en": row[0],
                    "name_th_official": row[1] or "",
                    "name_th_english_sound": row[2] or "",
                }
    except Exception:
        pass
    return None


def resolve_entities_for_chunk(
    chunk_text: str,
    bridge: Optional[Dict[str, Any]] = None,
    max_entities: int = 12,
    allowed_domains: Optional[set] = None,
) -> List[str]:
    """Extract and resolve grounded entities for chunk text using phonetic bridge and SQLite."""
    if not chunk_text:
        return []

    hits = match_phonemes(chunk_text, bridge)
    resolved: List[str] = []
    seen: set = set()

    for h in hits:
        en = h.get("en", "")
        th = h.get("th", "")
        domain = h.get("domain", "")
        if allowed_domains is not None and domain and domain not in allowed_domains:
            continue
        archetype = h.get("archetype")

        # Format label
        label = f"{th} ({en})" if (th and en and th != en) else (th or en)
        if label and label not in seen:
            seen.add(label)
            resolved.append(label)

        # 1. Yu-Gi-Oh: Archetype lookup
        if domain == "yugioh" and archetype:
            cards = query_ygo_by_archetype(archetype, limit=4)
            for c in cards:
                if c not in seen:
                    seen.add(c)
                    resolved.append(c)

        # 2. Pokémon: Mandatory Thai + EN formatting
        elif domain == "pokemon" and en:
            p_data = query_pokemon(en)
            if p_data:
                th_sound = p_data.get("name_th_english_sound") or p_data.get("name_th_official")
                if th_sound:
                    formatted = f"{th_sound} ({en})"
                    if formatted not in seen:
                        seen.add(formatted)
                        resolved.append(formatted)

        if len(resolved) >= max_entities:
            break

    return resolved[:max_entities]
