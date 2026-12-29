---
title: "Anibon Wiki Topic Guide (schema.md)"
schema_state: "curated"
updated: "2026-12-26"
---

# Anibon Stream & Engineering Wiki — Topic Guide

This file provides the `nvk/llm-wiki` v1.0.0 topic guide (`schema.md`) for `anibon_wiki`. Full operational workflows live in [AGENTS.md](AGENTS.md) and [CLAUDE.md](CLAUDE.md).

## Identity & Naming Invariants
- **Streamer name:** Exclusively `ปู่โบ๊ต` (never `ปู่บอท`, `ลุงบอท`, or `ปู่โบต`).
- **Filenames:** `kebab-case.md`.
- **Cross-references:** Dual citations using `[[page-slug]]` plus clickable `file://` source links with `HH:MM:SS` (streams) or commit/line refs (engineering).

## Custom Taxonomy (Managed by `scripts/wiki_tool.py`)
- **Raw sources (`raw/`):** `streams/`, `code-changes/`, `behaviors/`, `references/`, `notes/`, `assets/`.
- **Compiled wiki (`wiki/`):** `sources/`, `games/`, `entities/`, `topics/`, `engineering/scripts/`, `engineering/pipelines/`, `engineering/post-mortems/`.
- **Indexes & logs:** `wiki/index.md` (rebuilt via `scripts/build_index.py`), `wiki/overview.md`, `wiki/log.md`.

## Tooling Compatibility
- Use the Antigravity `llm-wiki` plugin (`wiki` / `wiki-query`) in **Markdown-only mode** (no InfraNodus uploads).
- Use `python3 anibon_wiki/scripts/wiki_tool.py lint` for structural/link/index checks; do **not** run `bin/llm-wiki lint --fix` on this root unless migrating the custom taxonomy first.
- Use `python3 anibon_wiki/scripts/wiki_tool.py search "<query>"` for fast archive lookup.
