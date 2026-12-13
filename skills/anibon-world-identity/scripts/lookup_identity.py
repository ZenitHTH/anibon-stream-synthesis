#!/usr/bin/env python3
"""CLI wrapper for querying the World Identity SQLite FTS5 index."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SKILL_DIR = Path(__file__).resolve().parents[1]
_LIB_DIR = Path(__file__).resolve().parents[3] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from process.knowledge.identity_store import WorldIdentityStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Lookup World Identity entities from FTS5 bundle.")
    parser.add_argument("--db", type=Path, default=_SKILL_DIR / "data" / "world_identity.db")
    parser.add_argument("--query", type=str, default="", help="Search query string.")
    parser.add_argument("--transcript", type=Path, default=None, help="Transcript file to scan.")
    parser.add_argument("--franchise", type=str, default=None, help="Optional franchise hint.")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-chars", type=int, default=2500)
    args = parser.parse_args()

    text = args.transcript.read_text(encoding="utf-8", errors="ignore") if args.transcript else args.query
    if not text:
        parser.error("Provide --query or --transcript.")

    store = WorldIdentityStore(args.db)
    out = store.match_transcript(
        text, franchise_hint=args.franchise, limit=args.limit, max_chars=args.max_chars
    )
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
