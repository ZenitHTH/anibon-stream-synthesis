"""Incremental SQLite FTS5 knowledge bundle builder for anibon-world-identity."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_CARD_SPLIT_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)
_BULLET_RE = re.compile(r"^-\s+\*\*([^*:]+):\*\*\s*(.+)$")
_BOLD_THAI_RE = re.compile(r"\*\*([^*()]+?)\s*(?:\(([^)]+)\))?\*\*")
_TABLE_SKIP_HEADERS = {"รายการ", "ตัวละคร", "เวอร์ชัน", "event", "publisher", "english name", "ชื่อ"}


@dataclass(frozen=True)
class ParsedEntity:
    """Normalized entity record ready for SQLite FTS5 indexing."""

    source_path: str
    domain: str
    franchise: str
    entity: str
    aliases: list[str]
    entity_type: str
    body: str


def _init_schema(conn: sqlite3.Connection) -> None:
    """Create source tracking, entity metadata, and Thai-safe FTS5 tables."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS source_files (
            path TEXT PRIMARY KEY,
            mtime REAL NOT NULL,
            entity_count INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS entity_meta (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_path TEXT NOT NULL,
            domain TEXT NOT NULL,
            franchise TEXT NOT NULL,
            entity TEXT NOT NULL,
            aliases TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            body TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS identities_fts USING fts5(
            franchise,
            entity,
            aliases,
            body,
            content='entity_meta',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 0'
        );
        """
    )


def _parse_frontmatter(text: str) -> tuple[Dict[str, str], str]:
    """Extract simple key: value YAML frontmatter and return remaining body."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta: Dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip("\"'")
    return meta, text[match.end() :]


def _infer_franchise_and_domain(path: Path, meta: Dict[str, str], body: str) -> tuple[str, str]:
    """Infer franchise and domain from frontmatter, H1 heading, or file path."""
    franchise = meta.get("franchise") or meta.get("name")
    if not franchise:
        h1 = _H1_RE.search(body)
        franchise = re.sub(r"\s*-\s*Deep Knowledge Base.*$", "", h1.group(1)).strip() if h1 else path.stem.replace("_", " ")
    domain = meta.get("domain") or (path.parent.name if path.parent.name != "references" else "reference")
    return franchise, domain


def _parse_cards(body: str, source_path: str, domain: str, franchise: str) -> List[ParsedEntity]:
    """Parse `## Entity` identity cards with `- **key:** value` bullets."""
    matches = list(_CARD_SPLIT_RE.finditer(body))
    entities: List[ParsedEntity] = []
    for idx, match in enumerate(matches):
        name = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        fields = _extract_card_fields(body[start:end])
        if not fields:
            continue
        aliases = [a.strip() for a in fields.get("aliases", "").split(",") if a.strip()]
        desc_parts = [fields[k] for k in ("identity", "keywords") if fields.get(k)]
        entities.append(
            ParsedEntity(
                source_path=source_path,
                domain=domain,
                franchise=franchise,
                entity=name,
                aliases=aliases,
                entity_type=fields.get("type", "entity"),
                body=" ".join(desc_parts) or name,
            )
        )
    return entities


def _extract_card_fields(section_text: str) -> Dict[str, str]:
    """Extract `- **key:** value` pairs from a single card section."""
    fields: Dict[str, str] = {}
    for line in section_text.splitlines():
        m = _BULLET_RE.match(line.strip())
        if m:
            fields[m.group(1).strip().lower()] = m.group(2).strip()
    return fields


def _parse_table_rows(body: str, source_path: str, domain: str, franchise: str) -> List[ParsedEntity]:
    """Extract entities from legacy markdown tables (`| **Name (Thai)** | ... |`)."""
    entities: List[ParsedEntity] = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.startswith("| :") or stripped.startswith("|:"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        first_clean = re.sub(r"[*`]", "", cells[0]).strip().lower()
        if any(first_clean.startswith(h) for h in _TABLE_SKIP_HEADERS):
            continue
        m = _BOLD_THAI_RE.search(cells[0])
        if not m:
            continue
        name = m.group(1).strip()
        aliases = [a.strip() for a in (m.group(2) or "").split("/") if a.strip()]
        desc = " | ".join(c for c in cells[1:] if c and c != "---")
        entities.append(
            ParsedEntity(
                source_path=source_path,
                domain=domain,
                franchise=franchise,
                entity=name,
                aliases=aliases,
                entity_type="reference",
                body=desc[:400],
            )
        )
    return entities


def _load_bridge_aliases(refs_dir: Path) -> Dict[str, List[str]]:
    """Load `thai_phonetic_bridge.json` as lowercase canonical EN -> Thai/phoneme aliases."""
    bridge_path = refs_dir / "thai_phonetic_bridge.json"
    if not bridge_path.is_file():
        return {}
    try:
        data = json.loads(bridge_path.read_text(encoding="utf-8"))
        mappings = data.get("mappings", data)
    except Exception:
        return {}
    grouped: Dict[str, List[str]] = {}
    for phoneme, meta in mappings.items():
        if isinstance(meta, dict) and meta.get("en"):
            key = str(meta["en"]).strip().lower()
            grouped.setdefault(key, []).append(str(phoneme).strip())
            if meta.get("th"):
                grouped[key].append(str(meta["th"]).strip())
    return grouped


def parse_reference_file(
    path: Path,
    rel_path: str,
    bridge_aliases: Optional[Dict[str, List[str]]] = None,
) -> List[ParsedEntity]:
    """Parse a markdown reference file into normalized entities."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    meta, body = _parse_frontmatter(text)
    franchise, domain = _infer_franchise_and_domain(path, meta, body)
    parsed = _parse_cards(body, rel_path, domain, franchise)
    if not parsed:
        parsed = _parse_table_rows(body, rel_path, domain, franchise)
    if not bridge_aliases:
        return parsed
    enriched: List[ParsedEntity] = []
    for item in parsed:
        extra = bridge_aliases.get(item.entity.lower(), [])
        merged = list(dict.fromkeys([*item.aliases, *extra]))
        enriched.append(
            ParsedEntity(item.source_path, item.domain, item.franchise, item.entity, merged, item.entity_type, item.body)
        )
    return enriched


def _remove_file_rows(conn: sqlite3.Connection, rel_path: str) -> None:
    """Delete source tracking and entity rows for a removed or modified file."""
    conn.execute("DELETE FROM entity_meta WHERE source_path = ?", (rel_path,))
    conn.execute("DELETE FROM source_files WHERE path = ?", (rel_path,))


def build_bundle(
    refs_dir: Path,
    db_path: Path,
    *,
    rebuild: bool = False,
    validate: bool = False,
) -> Dict[str, int]:
    """Build or incrementally update the SQLite FTS5 world identity index."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if rebuild and db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        _init_schema(conn)
        existing = dict(conn.execute("SELECT path, mtime FROM source_files").fetchall())
        md_files = sorted(p for p in refs_dir.rglob("*.md") if p.name != "INDEX.md")
        current_rel = {str(p.relative_to(refs_dir)): p for p in md_files}
        bridge_aliases = _load_bridge_aliases(refs_dir)

        files_removed = 0
        files_indexed = 0
        warnings = 0
        changed = False

        for stale in set(existing) - set(current_rel):
            _remove_file_rows(conn, stale)
            files_removed += 1
            changed = True

        for rel, path in current_rel.items():
            mtime = path.stat().st_mtime
            if existing.get(rel) == mtime:
                continue
            _remove_file_rows(conn, rel)
            entities = parse_reference_file(path, rel, bridge_aliases)
            if validate:
                warnings += _count_validation_warnings(entities)
            conn.executemany(
                "INSERT INTO entity_meta(source_path, domain, franchise, entity, aliases, entity_type, body) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(e.source_path, e.domain, e.franchise, e.entity, ", ".join(e.aliases), e.entity_type, e.body) for e in entities],
            )
            conn.execute("INSERT INTO source_files(path, mtime, entity_count) VALUES (?, ?, ?)", (rel, mtime, len(entities)))
            files_indexed += 1
            changed = True

        if changed:
            conn.execute("INSERT INTO identities_fts(identities_fts) VALUES('rebuild')")
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM entity_meta").fetchone()[0]
        return {"files_indexed": files_indexed, "files_removed": files_removed, "entities_total": total, "warnings": warnings}
    finally:
        conn.close()


def _count_validation_warnings(entities: List[ParsedEntity]) -> int:
    """Count duplicate entity names or oversized cards (>600 chars)."""
    seen: set[str] = set()
    warnings = 0
    for e in entities:
        key = f"{e.franchise.lower()}::{e.entity.lower()}"
        if key in seen or len(e.body) > 600:
            warnings += 1
        seen.add(key)
    return warnings
