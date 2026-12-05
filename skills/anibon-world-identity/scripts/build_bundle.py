#!/usr/bin/env python3
"""CLI wrapper for building/updating skills/anibon-world-identity/data/world_identity.db."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SKILL_DIR = Path(__file__).resolve().parents[1]
_LIB_DIR = Path(__file__).resolve().parents[3] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from process.knowledge.bundle_builder import build_bundle  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or update the World Identity SQLite FTS5 index.")
    parser.add_argument("--refs-dir", type=Path, default=_SKILL_DIR / "references")
    parser.add_argument("--db", type=Path, default=_SKILL_DIR / "data" / "world_identity.db")
    parser.add_argument("--rebuild", action="store_true", help="Drop and rebuild index from scratch.")
    parser.add_argument("--validate", action="store_true", help="Count duplicate/oversized card warnings.")
    args = parser.parse_args()

    stats = build_bundle(args.refs_dir, args.db, rebuild=args.rebuild, validate=args.validate)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
