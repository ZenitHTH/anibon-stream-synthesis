"""Two-stage World Identity retrieval store backed by SQLite FTS5."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from common.resources import plugin_root

DEFAULT_BUNDLE_DB = plugin_root() / "skills" / "anibon-world-identity" / "data" / "world_identity.db"
_EN_TOKEN_RE = re.compile(r"[A-Za-z0-9]{3,}")
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_THAI_COMBINING_RE = re.compile(r"[\u0E31\u0E34-\u0E3A\u0E47-\u0E4E]")
_MAX_FTS_TOKENS = 16
_FTS_STOPWORDS: Set[str] = {
    "the", "and", "for", "that", "this", "with", "you", "are", "not", "but",
    "have", "from", "they", "will", "what", "all", "can", "just", "like",
    "one", "out", "get", "now", "how", "when", "why", "who", "yes", "yeah",
    "okay", "live", "chat", "stream", "video", "youtube", "music", "good",
    "bad", "new", "old", "time", "way", "day", "make", "take", "come",
    "very", "much", "here", "there", "then", "than", "them", "their", "your",
    "our", "his", "her", "its", "also", "only", "even", "still", "well",
    "game", "games", "play", "playing", "mood", "screen", "topic", "recovered",
    "speech", "unknown", "fun",
}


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
                "SELECT id, source_path, domain, franchise, entity, aliases, entity_type, body FROM entity_meta"
            ).fetchall()
        except sqlite3.Error:
            return
        finally:
            conn.close()

        for row_id, source_path, domain, franchise, entity, aliases_str, entity_type, body in rows:
            self._rows_by_id[row_id] = {
                "id": row_id, "source_path": source_path, "domain": domain, "franchise": franchise,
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
            self._alias_index.append((norm, row_id, _build_boundary_pattern(norm)))

    def search(
        self,
        query: str,
        *,
        franchise_hint: Optional[str] = None,
        allowed_sources: Optional[Set[str]] = None,
        limit: int = 10,
        max_chars: int = 2500,
    ) -> List[Dict[str, Any]]:
        """Run Stage 1 alias scan + Stage 2 FTS5 BM25 and return capped, deduplicated records."""
        if not self._available or not query or limit <= 0 or max_chars <= 0:
            return []
        ordered_ids = self._stage1_alias_ids(query, franchise_hint, allowed_sources)
        seen_ids = set(ordered_ids)
        for row_id in self._stage2_fts_ids(query, franchise_hint, allowed_sources, limit * 2):
            if row_id not in seen_ids:
                seen_ids.add(row_id)
                ordered_ids.append(row_id)
            if len(ordered_ids) >= limit * 2:
                break
        return self._collect_capped_records(ordered_ids, limit, max_chars)

    def _collect_capped_records(self, ordered_ids: List[int], limit: int, max_chars: int) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen_entities: set[tuple[str, str]] = set()
        used_chars = 0
        for row_id in ordered_ids:
            rec = self._rows_by_id[row_id]
            ent_key = (rec["franchise"].lower(), rec["entity"].lower())
            if ent_key in seen_entities:
                continue
            seen_entities.add(ent_key)
            line_len = len(_format_card_line(rec)) + 1
            if results and used_chars + line_len > max_chars:
                break
            if not results and line_len > max_chars:
                prefix_len = len(_format_card_line({**rec, "body": ""}))
                avail = max(0, max_chars - prefix_len)
                results.append({**rec, "body": rec["body"][:avail]})
                break
            results.append(rec)
            used_chars += line_len
            if len(results) >= limit:
                break
        return results

    def _passes_scope(
        self, rec: Dict[str, Any], hint_lower: Optional[str], allowed_sources: Optional[Set[str]]
    ) -> bool:
        if hint_lower and hint_lower not in rec["franchise"].lower():
            return False
        if allowed_sources is not None and Path(rec["source_path"]).name not in allowed_sources:
            return False
        return True

    def _stage1_alias_ids(
        self, text: str, franchise_hint: Optional[str], allowed_sources: Optional[Set[str]]
    ) -> List[int]:
        text_lower = text.lower()
        hint_lower = franchise_hint.lower() if franchise_hint else None
        hits: List[int] = []
        seen: set[int] = set()
        for norm, row_id, pattern in self._alias_index:
            if row_id in seen or not self._passes_scope(self._rows_by_id[row_id], hint_lower, allowed_sources):
                continue
            matched = bool(pattern.search(text_lower)) if pattern is not None else (norm in text_lower)
            if matched:
                seen.add(row_id)
                hits.append(row_id)
        return hits

    def _stage2_fts_ids(
        self, query: str, franchise_hint: Optional[str], allowed_sources: Optional[Set[str]], limit: int
    ) -> List[int]:
        raw_tokens = [t for t in dict.fromkeys(_EN_TOKEN_RE.findall(query)) if t.lower() not in _FTS_STOPWORDS]
        tokens = [f'"{tok}"' for tok in raw_tokens[:_MAX_FTS_TOKENS]]
        if not tokens:
            return []
        sql = (
            "SELECT m.id FROM identities_fts f "
            "JOIN entity_meta m ON m.id = f.rowid "
            "WHERE identities_fts MATCH ? "
        )
        params: List[Any] = [" OR ".join(tokens)]
        if franchise_hint:
            sql += "AND LOWER(m.franchise) LIKE ? "
            params.append(f"%{franchise_hint.lower()}%")
        sql += "ORDER BY bm25(identities_fts, 1.5, 5.0, 4.0, 1.0) LIMIT ?"
        params.append(limit)
        try:
            conn = self._connect_ro()
            try:
                rows = [r[0] for r in conn.execute(sql, params).fetchall()]
            finally:
                conn.close()
        except sqlite3.Error:
            return []
        if allowed_sources is None:
            return rows
        return [rid for rid in rows if Path(self._rows_by_id[rid]["source_path"]).name in allowed_sources]

    def match_transcript(
        self,
        transcript_text: str,
        *,
        franchise_hint: Optional[str] = None,
        allowed_sources: Optional[Set[str]] = None,
        limit: int = 10,
        max_chars: int = 2500,
    ) -> str:
        """Format matched identity cards as a prompt-ready bullet list under max_chars."""
        records = self.search(
            transcript_text,
            franchise_hint=franchise_hint,
            allowed_sources=allowed_sources,
            limit=limit,
            max_chars=max_chars,
        )
        if not records:
            return ""
        return "\n".join(_format_card_line(r) for r in records)[:max_chars]


def _build_boundary_pattern(norm: str) -> Optional[re.Pattern[str]]:
    """Enforce boundary checks for short Thai (<=4 base chars) or short ASCII (<=4 chars) aliases."""
    if _THAI_RE.search(norm):
        base_len = len(_THAI_COMBINING_RE.sub("", norm))
        if base_len <= 4:
            return re.compile(rf"(?<![\u0E00-\u0E7FA-Za-z0-9]){re.escape(norm)}(?![\u0E00-\u0E7FA-Za-z0-9])")
        return None
    if len(norm) <= 4:
        return re.compile(rf"\b{re.escape(norm)}\b")
    return None


def _format_card_line(rec: Dict[str, Any]) -> str:
    """Render a compact single-line identity card for prompt injection."""
    return f"- **{rec['entity']}** ({rec['franchise']}) [{rec['entity_type']}]: {rec['body']}"
