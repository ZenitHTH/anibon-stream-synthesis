---
title: "Code Change: 960x540 Storyboard, Visual Signatures, Summary Overhaul & Test Fixes (2026-12-02)"
category: "source"
updated: "2026-12-02"
tags: ["code-change", "storyboard", "visual-signatures", "summarizer", "prune", "tests"]
sources: []
status: "active"
---

# Code Change: 960x540 Storyboard, Visual Signatures, Summary Overhaul & Test Fixes (`2026-12-02`)

- **Commits (`dev`)**: `26206a5`, `4f01492`, `deb1790` (beyond `9a58460`)
- **Raw Diff Snapshot**: [code-change-visual-signatures-summary-2026-12-02.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/raw/code-changes/code-change-visual-signatures-summary-2026-12-02.md)

## Summary of Changes
1. **720p Download & `960x540` Per-Tile Storyboards**:
   - Added `STORYBOARD_TILE_WIDTH=960` and `STORYBOARD_TILE_HEIGHT=540` in [config.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/config.py#L216-L217), generating `2880x1620` 3×3 storyboard sheets (`~238` tokens per tile on Gemma 4 vs `423` at `1280x720`) from `video_720p.mp4` (`height<=720`) via [ytdlp.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/download/ytdlp.py) and resolution-independent cropping in [multimodal.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/multimodal.py).
2. **Visual Signature Rollout & YGO DB Lookup**:
   - Added single-line `> **Visual Signature:** **Art:** ... | **HUD:** ... | **Trap:** ...` within `<= 1,800` post-frontmatter characters across all playable [anibon-world-identity/references/](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-world-identity/references) (`41` initially + `Weiss_Schwarz.md`) and `30` [anibon_wiki/wiki/games/](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/wiki/games) pages, verified by [audit_visual_signatures.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-world-identity/scripts/audit_visual_signatures.py) (`72/72 PASS`).
   - Updated `_format_reference_snippet` in [prompts.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py#L49-L65) to strip YAML frontmatter before clipping, wired `ygo_cards.db` into [reader.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/knowledge/reader.py), and removed the `"norma"` ZZZ alias collision in [knowledge.json](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/resources/knowledge.json).
3. **Pass 1 & Pass 2 Summary/Prune Overhaul**:
   - Separated Dual-Track `Screen: <Active Game or Browser/Talk> | Topic: <running thread>` state in [prompts.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py) and locked `current_topic_title` during `is_continuation=True` in [recursive.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L233-L241).
   - Replaced verbatim Thai copying in [prune.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prune.py) with numbered `[001]..[NNN]` index selection (`46.3s` vs `174.0s` on `AsM-Lj9yDL8`), switched [summarizer_prompt.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/summarizer_prompt.py) to Activity-Period + Hard Break rules, and preserved leading stamps when `idx == 0` in [summarizer.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/summarizer.py).
4. **BGM Guard & Confidence Gate Fixes (`deb1790`)**:
   - Fixed `_is_non_thai_bgm_chunk` in [recursive.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L447-L460) so continuous unspaced Thai utterances (`>= 8` run chars) and short `< 8`-char non-song chunks do not falsely short-circuit, and gated low confidence in `load_world_identity_context` only when confidence/candidates are present.

## Affected Pipeline Docs
- [[prep-first-full-context-48k]]
- [[post-mortem-gemma4-prompt-and-summary-asm-lj9ydl8]]
- [[prompts-py]]
- [[process-chunks-local-py]]
- [[assembly-py]]
