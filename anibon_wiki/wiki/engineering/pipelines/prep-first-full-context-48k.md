---
title: "Prep-First & Full-Context 48K Pipeline Architecture"
category: "engineering-pipeline"
updated: "2026-12-02"
tags: ["engineering", "pipeline", "lm-studio", "p100", "vlm", "prep-first", "stage5"]
sources: ["[[code-change-prep-first-48k]]", "[[code-change-stage5-guards-fgo-np-2026-11-25]]", "[[code-change-visual-signatures-summary-2026-12-02]]", "[[stream-cqll7dq35bw]]"]
status: "active"
---

# Prep-First & Full-Context 48K Pipeline Architecture (`anibon-timestamper-local`)

- **Skill Spec**: [SKILL.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/SKILL.md)
- **Config File**: [config.json](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/config.json) / [config.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/config.py)
- **Launcher**: [launch_local.sh](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/launch_local.sh)
- **Stage 1 Acquisition & Dictionary Scripts**: [[prepare-video-py]], [[update-garbled-dictionary-py]]
- **Stage 2 Prep-First Enrichment & Media Scripts**: [[chunk-enrichment-py]], [[chunk-storyboard-prep-py]], [[audio-webcam-cues-py]], [[obs-layout-py]], [[webcam-storyboard-py]], [[chunk-scanner-py]]
- **Stage 3–5 Inference, Assembly & QA Gates**: [[process-chunks-local-py]], [[dynamic-chunk-py]], [[signal-detector-py]], [[prompts-py]], [[domain-db-and-fgo-py]], [[assembly-py]], [[audit-gaps-and-check-sections]]
- **Wiki Knowledge Automation**: [[anibon-wiki-tools]]
- **Post-Mortem Verification**: [[post-mortem-scrutinize-cqll7dq35bw]], [[post-mortem-gemma4-prompt-and-summary-asm-lj9ydl8]], [[post-mortem-signal-and-chain-drift-yjlrzr2ffy]]

## 1. Architectural Shift: Why Prep-First & Full-Context 48K?
Prior to commit `3a5a039`, `anibon-timestamper-local` truncated chunk transcripts to 65 lines, capped livechat to 10 lines, dropped screen storyboard tiles whenever webcam frames were injected (`trim_storyboard_frames`), and ran with `context_length: 24576` (which reached 81–98% saturation on dense chunks, causing context-brim hallucinations).

The **Prep-First & Full-Context 48K** architecture solves this in two steps:
1. **Stage 2 Prep-First Enrichment (`--enrich` default `True`)**: Before Pass 1 inference begins, [[chunk-enrichment-py]] iterates through all 150s chunks and writes `enrichment/chunk_NN.json` containing:
   - `storyboard_frames`: 10 cropped full-screen storyboard tiles via [[chunk-storyboard-prep-py]].
   - `webcam_sheets`: Up to 9 cropped `320x320` webcam panels at audio RMS peaks (`loud_peak`), silence drops (`silence_drop`), `(0, -2s, +2s)` onset/follow-through offsets, and deictic speech cues (`ดูกล้อง`, `ดูนี่`), normalized with `,setsar=1` into a single 3×2 or 3×3 grid JPEG with a panel timestamp legend via [[webcam-storyboard-py]].
   - `song` & `recovered_items`: Shazam song detection → `audio.cpp` (`:8080`) Demucs vocal split → `whisper.cpp` (`:8081`) speech recovery.
2. **2× Context Headroom (`context_length: 49152`, `parallel: 1`)**: Doubling the context window on Tesla P100 16GB (`gemma-4-12b-it-qat@q4_k_xl`) keeps peak prompt usage (`~19.9k` tokens on [[stream-cqll7dq35bw]]) below 41% of capacity, eliminating context-brim hallucinations while sending 100% of transcript lines, livechat, 10 screen tiles, and the 9-panel webcam sheet untrimmed.

## 2. Pipeline Dataflow
```mermaid
flowchart LR
    A["prepare_video.py<br/>150s chunks + slides + audio"] --> B["chunk_enrichment.py<br/>Stage 2 Prep-First"]
    B --> C["enrichment/chunk_NN.json<br/>10 screen tiles + 9-panel webcam sheet + song speech"]
    C --> D["process_chunks_local.py<br/>Pass 1 VLM (49152 ctx)"]
    D --> E["assembly.py<br/>Stage 3 Garbled Whisper + Pass 2 Pruning"]
    E --> F["anibon_timestamps.md<br/>+ all_timestamps.txt"]
```

## 3. Stage 5 Hardening & Optional FGO NP Enrichment (`2026-11-25`)
See [[code-change-stage5-guards-fgo-np-2026-11-25]]:
- **Pipeline Guards & Telemetry**: Non-Thai BGM chunk short-circuit (`_is_non_thai_bgm_chunk`, `_short_circuit_bgm_chunk` in `lib/process/runners/recursive.py`), donor handle & domain-switch guards in [[prompts-py]], Thai `[Tag]` normalization (`normalize_tag` in `lib/common/timestamps.py`), leaked-timestamp header checks in [[audit-gaps-and-check-sections]], and `prompt_tokens` / `total_tok_per_sec` reporting in [[process-chunks-local-py]].
- **Optional FGO NP Lookup**: `--with-np` / `servant_np` SQLite table in [[domain-db-and-fgo-py]] (`fetch_fgo_db.py`, `domain_db.py`).
- **World Identity & Skill Hardening**: Updated `skills/anibon-timestamper-local/{SKILL.md, references/hardware-and-endpoints.md, references/stage5-audit-checklist.md}` and World Identity references (`Annihilated.md`, `Loop_Hero.md`, `Bleach.md`, `Arknights_Endfield.md`, `Blue_Archive.md`, `Tokusatsu_Project_RED.md`, `Pokemon_PvP.md`, `INDEX.md`, `thai_phonetic_bridge.json`).
- **2026-11-26 (`/learn` Session Fixes from `gKUt2ek_4GY` & `GPN1Xljs72M`)**:
  - `update_garbled_dictionary.py`: switched `--add` to repeatable `action="append"` (`gKUt2ek_4GY` fix) so multi-word dictionary imports do not silently drop earlier `--add` arguments.
  - [garbled_collector.py:74-88](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/garbled_collector.py#L74-L88): logs actual `WHISPER_ENDPOINT` vs local fallback and enables `verbose=True` for Stage 3 visibility.
  - [hardware-and-endpoints.md:10-14](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/references/hardware-and-endpoints.md#L10-L14) & [stage5-audit-checklist.md:53-72](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/references/stage5-audit-checklist.md#L53-L72): added LM Studio resident `ctx <= 65536` guard (`262144` JIT hang trap), detached log hygiene, single-frame active-window checks (`ZZZ` vs `WuWa`, `Endfield`, Pokémon nicknames), and balanced `<10m` / `<=3500B` Stage 5 curation rules.

## 4. Auto-Lyrics Detection, `[Music]` Milestones & Separation Research (`2026-11-29`)
- Implemented in [[auto-lyrics-and-music-pipeline]] ([[code-change-auto-lyrics-and-music-tags-2026-11-29]]): adds LM-gated lyrics search (`lyrics_blocks.py`, `lyrics_search.py`, `lyrics_resolver.py`), `[Music]` tag whitelisting/deduplication, and benchmark results comparing `ERes2Net` routing vs `MossFormer2_SS_16K` waveform separation.

## 5. `960x540` Storyboards, Visual Signatures & Summary Pass Overhaul (`2026-12-02`)
See [[code-change-visual-signatures-summary-2026-12-02]] (`26206a5`, `4f01492`, `deb1790`):
- **High-Res 720p / `960x540` Storyboard Tiles**: `launch_local.{sh,ps1,bat}`, `ytdlp.py`, and `multimodal.py` now prefer `video_720p.mp4` (`height<=720`) and slice `2880x1620` 3×3 storyboard sheets (`960x540` per tile, `~238` tok/tile on Gemma 4 vs `423` at `720p`) with resolution-independent tile cropping.
- **Visual Signatures Across All Game Docs (`72/72`)**: Added top-`1,800` post-frontmatter `> **Visual Signature:**` headers to playable `skills/anibon-world-identity/references/` (`41` initially + `Weiss_Schwarz.md`) and `30` `wiki/games/` pages, enforced by [audit_visual_signatures.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-world-identity/scripts/audit_visual_signatures.py), plus YGO DB wiring (`ygo_cards.db`) in `knowledge/reader.py` and `"norma"` ZZZ alias purge.
- **Pass 1 / Pass 2 Summary & BGM Fix**: Added Dual-Track `Screen: ... | Topic: ...` rolling summary separation in [[prompts-py]], locked `current_topic_title` during `is_continuation=True` and fixed unspaced-Thai word-run matching in [[process-chunks-local-py]], switched Pass 2 pruning to fast `[NNN]` index selection (`46.3s` vs `174.0s`) with Activity-Period + Hard Break rules and leading-stamp preservation in [[assembly-py]], and added `mcp_app/` telemetry UI + `stem_transcribe.py` + `mood_context.py`.
