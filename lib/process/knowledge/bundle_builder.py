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
_CARD_REQUIRED_KEYS = {"aliases", "identity", "keywords"}
_TABLE_META_COL0 = {"รายการ", "field", "key", "attribute", "หัวข้อ"}
_TABLE_COL1_ENTITY_TRIGGERS = (
    "เวอร์ชัน", "version", "season", "patch", "faction", "canto",
    "บท", "ช่วงเวลา", "date", "tier", "category", "สังกัด",
)
_PLAIN_THAI_RE = re.compile(r"^([^()]+?)\s*(?:\(([^)]+)\))?$")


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
        if not fields or not (_CARD_REQUIRED_KEYS & set(fields)):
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
    """Extract entities from legacy markdown tables, handling col-0 and col-1 layouts."""
    entities: List[ParsedEntity] = []
    in_table = False
    skip_table = False
    entity_col = 0
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            in_table, skip_table, entity_col = False, False, 0
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2 or all(set(c.replace(":", "").replace("-", "").strip()) <= {""} for c in cells):
            continue
        if not in_table:
            in_table = True
            col0_clean = re.sub(r"[*`]", "", cells[0]).strip().lower()
            skip_table = any(col0_clean.startswith(h) for h in _TABLE_META_COL0)
            entity_col = 1 if any(col0_clean.startswith(h) for h in _TABLE_COL1_ENTITY_TRIGGERS) else 0
            continue
        if skip_table or entity_col >= len(cells):
            continue
        parsed_cell = _extract_entity_from_cell(cells[entity_col])
        if not parsed_cell:
            continue
        name, aliases = parsed_cell
        desc = " | ".join(c for idx, c in enumerate(cells) if idx != entity_col and c and c != "---")
        entities.append(
            ParsedEntity(source_path, domain, franchise, name, aliases, "reference", desc[:400])
        )
    return entities


def _extract_entity_from_cell(cell: str) -> Optional[tuple[str, List[str]]]:
    """Extract (canonical_name, aliases) from a bold or plain table cell."""
    m = _BOLD_THAI_RE.search(cell)
    if m:
        name = m.group(1).strip()
        aliases = [a.strip() for a in (m.group(2) or "").split("/") if a.strip()]
        return (name, aliases) if name and not re.fullmatch(r"[\d.\s–-]+", name) else None
    plain = re.sub(r"[*`]", "", cell).strip()
    if not plain or plain in {"---", "TBD", "N/A"} or re.fullmatch(r"[\d.\s–-]+", plain):
        return None
    pm = _PLAIN_THAI_RE.match(plain)
    if not pm:
        return None
    name = pm.group(1).strip()
    aliases = [a.strip() for a in (pm.group(2) or "").split("/") if a.strip()]
    return (name, aliases) if len(name) >= 2 else None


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
    cards = _parse_cards(body, rel_path, domain, franchise)
    tables = _parse_table_rows(body, rel_path, domain, franchise)
    seen_names: set[str] = set()
    parsed: List[ParsedEntity] = []
    for item in [*cards, *tables]:
        key = item.entity.lower()
        if key not in seen_names:
            seen_names.add(key)
            parsed.append(item)
    if not bridge_aliases:
        return parsed
    enriched: List[ParsedEntity] = []
    for item in parsed:
        lookup_keys = [item.entity.lower(), *(a.lower() for a in item.aliases)]
        extra = [p for k in lookup_keys for p in bridge_aliases.get(k, [])]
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
        bridge_path = refs_dir / "thai_phonetic_bridge.json"
        bridge_mtime = bridge_path.stat().st_mtime if bridge_path.is_file() else 0.0
        bridge_changed = existing.get("__bridge__") != bridge_mtime
        bridge_aliases = _load_bridge_aliases(refs_dir)

        files_removed = 0
        files_indexed = 0
        warnings = 0
        changed = False

        for stale in set(existing) - set(current_rel) - {"__bridge__"}:
            _remove_file_rows(conn, stale)
            files_removed += 1
            changed = True

        for rel, path in current_rel.items():
            mtime = path.stat().st_mtime
            if not bridge_changed and existing.get(rel) == mtime:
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

        if bridge_changed:
            conn.execute("DELETE FROM source_files WHERE path = '__bridge__'")
            conn.execute("INSERT INTO source_files(path, mtime, entity_count) VALUES ('__bridge__', ?, 0)", (bridge_mtime,))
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
