---
title: "process_chunks_local.py (skills/anibon-timestamper-local/scripts/process_chunks_local.py)"
category: "engineering-script"
updated: "2026-12-05"
script_path: "skills/anibon-timestamper-local/scripts/process_chunks_local.py"
tags: ["python", "script", "entrypoint", "pass1", "pass2", "local", "telemetry"]
sources: ["[[code-change-prep-first-48k]]", "[[code-change-stage5-guards-fgo-np-2026-11-25]]", "[[code-change-visual-signatures-summary-2026-12-02]]"]
status: "active"
---

# `process_chunks_local.py`

- **Source File**: [skills/anibon-timestamper-local/scripts/process_chunks_local.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py)
- **Unit Tests**: [tests/test_prep_first_order.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_prep_first_order.py), [tests/test_post_reaction_optin.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_post_reaction_optin.py), [tests/test_stage5_pipeline_guards.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_stage5_pipeline_guards.py), [tests/test_recursive_runner.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_recursive_runner.py)
- **Pipeline**: [[prep-first-full-context-48k]]
- **Related Scripts**: [[chunk-enrichment-py]], [[dynamic-chunk-py]], [[prompts-py]], [[signal-detector-py]], [[domain-db-and-fgo-py]]
- **Post-Mortems**: [[post-mortem-signal-and-chain-drift-yjlrzr2ffy]]

## Purpose & Responsibility
Main CLI orchestrator for `anibon-timestamper-local`. Coordinates Stage 2 Prep-First Enrichment (`_run_prep_stage`), domain signal/glossary loading, Pass 1 VLM chunk timestamping, Stage 3 acoustic garbled verification (`whisper.cpp`), and Pass 2 macro-thematic pruning/assembly.

## Key CLI Flags & Functions
- `--enrich` (default `True`) / `--no-enrich` ([process_chunks_local.py:67](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py#L67-L70)): Runs Stage 2 Prep-First Enrichment before Pass 1 by default.
- `--post-reaction-verify` (default `False`) ([process_chunks_local.py:72](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py#L72-L74)): Opt-in post-Pass-1 reaction verification pass (disabled by default because webcam sheets are now fed directly into Pass 1).
- `_run_prep_stage(workspace, args)` & `_assert_prep_complete(workspace, chunk_files)` ([process_chunks_local.py:130](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py#L130-L157)): Resolves audio/video media, forwards `AUDIOCPP_URL` and `WHISPER_URL` to `SongScanConfig`, and calls `enrich_workspace_chunks()`.
- **BGM/AFK Chunk Short-Circuit** ([recursive.py:444-483, 522-525](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L444-L483)): In Thai streams, `_is_non_thai_bgm_chunk(chunk, enrichment)` short-circuits pure non-Thai BGM/AFK windows (`< 5` Thai chars across transcript + `recovered_items`) via `_short_circuit_bgm_chunk()` (emits `00:00:00 - [Intro]` on `chunk_00` or `CONTINUATION (0 stamps)` later without invoking the VLM). `_estimate_prompt_tokens()` estimates Thai-weighted text + frame tokens.
- **`lm-think` Trace Telemetry** ([lm_think_log.py:177](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/lm_think_log.py#L177), [process_chunks_local.py:470](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py#L470)): `summarize_lm_trace()` aggregates `prompt_tokens` and `total_tok_per_sec`, printed alongside `calls` and `gen` tok/s.

## Modification & Bug-Fix History
- **`2026-11-21` (`0428ec2`)**: Switched `--enrich` to default `True` and re-ordered `_run_active_pipeline()` so `_run_prep_stage()` executes before `_load_or_detect_signals()` and Pass 1.
- **`2026-11-21` (`d3e997a`)**: Added `--post-reaction-verify` opt-in flag.
- **`2026-11-25` (uncommitted `dev`)**: Added non-Thai BGM chunk short-circuit in `recursive.py`, Thai-aware `_estimate_prompt_tokens()`, and `prompt_tokens` / `total_tok_per_sec` trace telemetry ([[code-change-stage5-guards-fgo-np-2026-11-25]]).
- **`2026-12-02` (`26206a5`, `deb1790`)**: `_resolve_next_topic_title()` ([recursive.py:233-241](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L233-L241)) locks `current_topic_title` on `is_continuation=True`, and `_is_non_thai_bgm_chunk()` ([recursive.py:447-460](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L447-L460)) preserves `< 8`-char non-song pass-through while accepting single-run unspaced Thai speech (`>= 8` run chars) ([[code-change-visual-signatures-summary-2026-12-02]]).
- **`2026-12-03` (`dev`)**: Added `_should_reset_rolling_summary_pre()`, `_resolve_signal_reset_and_prev()`, and `_is_clear_response_pivot()` in `recursive.py` ([recursive.py:244-357](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L244-L357), [653-665](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L653-L665)) to reset stale `rolling_summary` when signal `best_file` shifts across games or pivots to non-gaming talk/outro, while preserving `is_continuation=True` title locking ([[post-mortem-signal-and-chain-drift-yjlrzr2ffy]]).
- **`2026-12-04` (`dev`)**: Added pre-flight unknown-entity detector [lib/process/unknown_entities.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/unknown_entities.py) (`find_unknown_entities`, `save_unknown_entities`, and `main()` CLI with `--top`/`--save`), fixed import in [process_chunks_local.py:144](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/process_chunks_local.py#L144) (`from process.unknown_entities import save_unknown_entities`), and wired `[Stage 1c] unknown_entities.py` into [launch_local.sh:266-269](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/scripts/launch_local.sh#L266-L269) + `anibon-timestamper-local/SKILL.md`.
