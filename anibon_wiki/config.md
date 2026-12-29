---
title: "Anibon Stream & Engineering Wiki"
wiki_id: "anibon-wiki-local"
mode: "hybrid-custom-taxonomy"
llm_wiki_engine: "1.0.0"
validator: "scripts/wiki_tool.py lint"
updated: "2026-12-26"
---

# Anibon Stream & Engineering Wiki Config

This wiki follows `nvk/llm-wiki` Markdown-only conventions with a custom heavy-tier taxonomy managed by `scripts/wiki_tool.py` and `scripts/build_index.py`:

- **Primary index:** `wiki/index.md` (mirrored from root `_index.md` for `wiki-query` compatibility)
- **Operation log:** `wiki/log.md` (mirrored/linked from root `log.md`)
- **Custom raw dirs:** `raw/streams/`, `raw/code-changes/`, `raw/behaviors/`, `raw/references/`, `raw/notes/`, `raw/assets/`
- **Custom wiki dirs:** `wiki/sources/`, `wiki/games/`, `wiki/entities/`, `wiki/topics/`, `wiki/engineering/{scripts,pipelines,post-mortems}/`
- **Important:** Run `python3 anibon_wiki/scripts/wiki_tool.py lint` instead of `bin/llm-wiki lint --fix` so custom folders are not altered.
