"""Two-stage World Identity retrieval store backed by SQLite FTS5."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.resources import plugin_root

DEFAULT_BUNDLE_DB = plugin_root() / "skills" / "anibon-world-identity" / "data" / "world_identity.db"
_EN_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")


class WorldIdentityStore:
    """Read-only two-stage entity store (Stage 1 alias match + Stage 2 FTS5 BM25)."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_BUNDLE_DB
        self._rows_by_id: Dict[int, Dict[str, Any]] = {}
        self._alias_index: List[tuple[str, int, Optional[re.Pattern[str]]]] = []
        self._available = False
        self._load_cache()

    def _connect_ro(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.db_path.resolve()}?mode=ro", uri=True)

    def _load_cache(self) -> None:
        if not self.db_path.is_file():
            return
        try:
            conn = self._connect_ro()
        except sqlite3.Error:
            return
        try:
            rows = conn.execute(
                "SELECT id, domain, franchise, entity, aliases, entity_type, body FROM entity_meta"
            ).fetchall()
        except sqlite3.Error:
            return
        finally:
            conn.close()

        for row_id, domain, franchise, entity, aliases_str, entity_type, body in rows:
            self._rows_by_id[row_id] = {
                "id": row_id, "domain": domain, "franchise": franchise,
                "entity": entity, "aliases": aliases_str, "entity_type": entity_type, "body": body,
            }
            self._index_aliases(row_id, entity, aliases_str)
        self._available = True

    def _index_aliases(self, row_id: int, entity: str, aliases_str: str) -> None:
        raw_terms = [entity] + [a.strip() for a in aliases_str.split(",") if a.strip()]
        for term in raw_terms:
            norm = term.lower()
            if len(norm) < 2:
                continue
            pattern = _build_boundary_pattern(norm)
            self._alias_index.append((norm, row_id, pattern))

    def search(
        self,
        query: str,
        *,
        franchise_hint: Optional[str] = None,
        limit: int = 10,
        max_chars: int = 2500,
    ) -> List[Dict[str, Any]]:
        """Run Stage 1 alias scan + Stage 2 FTS5 BM25 and return capped records."""
        if not self._available or not query or limit <= 0 or max_chars <= 0:
            return []
        ordered_ids = self._stage1_alias_ids(query, franchise_hint)
        seen = set(ordered_ids)
        for row_id in self._stage2_fts_ids(query, franchise_hint, limit * 2):
            if row_id not in seen:
                seen.add(row_id)
                ordered_ids.append(row_id)
            if len(ordered_ids) >= limit:
                break

        results: List[Dict[str, Any]] = []
        used_chars = 0
        for row_id in ordered_ids[:limit]:
            rec = self._rows_by_id[row_id]
            line_len = len(_format_card_line(rec)) + 1
            if results and used_chars + line_len > max_chars:
                break
            if not results and line_len > max_chars:
                clipped = dict(rec)
                clipped["body"] = rec["body"][: max(20, max_chars - len(rec["entity"]) - len(rec["franchise"]) - 20)]
                results.append(clipped)
                break
            results.append(rec)
            used_chars += line_len
        return results

    def _stage1_alias_ids(self, text: str, franchise_hint: Optional[str]) -> List[int]:
        text_lower = text.lower()
        hint_lower = franchise_hint.lower() if franchise_hint else None
        hits: List[int] = []
        seen: set[int] = set()
        for norm, row_id, pattern in self._alias_index:
            if row_id in seen:
                continue
            if hint_lower and hint_lower not in self._rows_by_id[row_id]["franchise"].lower():
                continue
            matched = bool(pattern.search(text_lower)) if pattern is not None else (norm in text_lower)
            if matched:
                seen.add(row_id)
                hits.append(row_id)
        return hits

    def _stage2_fts_ids(self, query: str, franchise_hint: Optional[str], limit: int) -> List[int]:
        tokens = [f'"{tok}"' for tok in list(dict.fromkeys(_EN_TOKEN_RE.findall(query)))[:16]]
        if not tokens:
            return []
        fts_query = " OR ".join(tokens)
        sql = (
            "SELECT m.id FROM identities_fts f "
            "JOIN entity_meta m ON m.id = f.rowid "
            "WHERE identities_fts MATCH ? "
        )
        params: List[Any] = [fts_query]
        if franchise_hint:
            sql += "AND LOWER(m.franchise) LIKE ? "
            params.append(f"%{franchise_hint.lower()}%")
        sql += "ORDER BY bm25(identities_fts, 1.5, 5.0, 4.0, 1.0) LIMIT ?"
        params.append(limit)
        try:
            conn = self._connect_ro()
            try:
                return [row[0] for row in conn.execute(sql, params).fetchall()]
            finally:
                conn.close()
        except sqlite3.Error:
            return []

    def match_transcript(
        self,
        transcript_text: str,
        *,
        franchise_hint: Optional[str] = None,
        limit: int = 10,
        max_chars: int = 2500,
    ) -> str:
        """Format matched identity cards as a prompt-ready bullet list under max_chars."""
        records = self.search(
            transcript_text, franchise_hint=franchise_hint, limit=limit, max_chars=max_chars
        )
        if not records:
            return ""
        lines = [_format_card_line(r) for r in records]
        return "\n".join(lines)[:max_chars]


def _build_boundary_pattern(norm: str) -> Optional[re.Pattern[str]]:
    """Enforce boundary checks for short Thai (<=4 chars) or short ASCII (<=3 chars) aliases."""
    if _THAI_RE.search(norm) and len(norm) <= 4:
        return re.compile(rf"(?<![\u0E00-\u0E7F]){re.escape(norm)}(?![\u0E00-\u0E7F])")
    if not _THAI_RE.search(norm) and len(norm) <= 3:
        return re.compile(rf"\b{re.escape(norm)}\b")
    return None


def _format_card_line(rec: Dict[str, Any]) -> str:
    """Render a compact single-line identity card for prompt injection."""
    return f"- **{rec['entity']}** ({rec['franchise']}) [{rec['entity_type']}]: {rec['body']}"
