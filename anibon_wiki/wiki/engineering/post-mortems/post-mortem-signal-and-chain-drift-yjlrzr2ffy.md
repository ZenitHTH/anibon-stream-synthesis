---
title: "Post-Mortem: Ghost Signal Carryover, Thai Substring Collision & Rolling-Summary Lock-In (YJlJrzR2FfY)"
category: "post-mortem"
updated: "2026-12-03"
tags: ["post-mortem", "gemma-4", "signal-detector", "rolling-summary", "thai-boundary", "yjlrzr2ffy"]
sources: ["[[prep-first-full-context-48k]]", "[[post-mortem-gemma4-prompt-and-summary-asm-lj9ydl8]]"]
status: "active"
---

# Post-Mortem: Ghost Signal Carryover, Thai Substring Collision & Rolling-Summary Lock-In (`YJlJrzR2FfY`)

- **Trigger Stream**: `YJlJrzR2FfY` (no `live_chat` subtitles; local `gemma-4-12b-it-qat@q4_k_xl`)
- **Diagnostic Rule**: [anibon-local-prompt-fixer.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/agents/anibon-local-prompt-fixer.md) (`WRONG_CONTEXT` — fixed at signal scoring & runner chain sources, zero `prompts.py` rule pollution)
- **Related Modules**: [[signal-detector-py]], [[process-chunks-local-py]], [[prompts-py]], [[prep-first-full-context-48k]]

---

## 1. Root Causes Diagnosed (`WRONG_CONTEXT`)
1. **Ghost Signal Carryover (`chunk_45`, `chunk_220`)**: In `_evaluate_single_chunk_signal()` ([detector.py:591-607](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L591-L607)), chunks with `raw_scores == {}` still decayed prior `chained_weights` slowly (`chain_decay * 0.78`) whenever `updated >= 3.0`. That injected stale `best_file` candidates into non-game chunks (`chunk_45` with `matched_keywords={}` inherited `Pokemon_PvP.md` at `conf=1.0`; outro `chunk_220` with only `'คุย'` inherited `Tokusatsu_Project_RED.md` at `conf=0.571`).
2. **Short Thai Substring Collision (`chunk_66`)**: `_count_keyword_hits()` ([detector.py:404-417](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L404-L417)) checked only trailing combining marks for `<= 5`-char Thai tokens, with no leading boundary. So `Blue_Archive.md` keyword `'ริโอ'` matched inside `'รสโอริโอ'`, flipping a donation/food chunk (`chunk_66`) to `Blue_Archive.md` (`conf=0.6311`).
3. **Rolling-Summary Lock-In (`chunk_54`–`58`, `chunk_220`)**: `_chain_rolling_summary()` ([recursive.py:334-357](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L334-L357)) kept appending `parts[-3:]` unless `is_continuation=False`, keeping stale or wrong topics chained across game/outro transitions.

---

## 2. Fixes Applied
- **[[signal-detector-py]] ([detector.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py))**:
  - Added `_thai_short_pattern()` ([detector.py:384-401](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L384-L401)) requiring non-Thai leading boundaries for `<= 4`-char non-leading-vowel tokens and syllable-start guards for `5`-char / leading-vowel tokens (`'ริโอ'` in `'โอริโอ'` -> `0` hits).
  - Added `_has_gaming_continuity_signal()`, `_effective_decay()`, `_update_chained_weights()` (`_MAX_CARRYOVER_WEIGHT = 25.0`, `chain_decay * 0.35` on non-continuity gaps), and suppressed stale `best_file`/candidate output when a chunk lacks direct game matches, active `meta_anchors`, and gaming continuity cues ([detector.py:530-607](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L530-L607)).
- **[[process-chunks-local-py]] ([recursive.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py))**:
  - Added `_should_reset_rolling_summary_pre()`, `_resolve_signal_reset_and_prev()`, `_is_clear_response_pivot()`, and updated `_chain_rolling_summary()` ([recursive.py:244-357](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L244-L357), [653-665](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L653-L665)) to reset `rolling_summary` when signal `best_file` shifts between distinct games (with lookback across cleared lull chunks) or clears onto non-gaming files (`_NON_GAME_SIGNAL_FILES`), while keeping `is_continuation=True` title locking intact.

---

## 3. Verification (`2026-12-03`)
- **Unit Tests**:
  - [test_detect_signals.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_detect_signals.py) + [test_recursive_runner.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_recursive_runner.py): **19 passed** (`0.085s`).
  - `tests/`: **240 ran, OK (`skipped=1`)** (`3.111s`; `test_real_workspace_chunks_detect_all_core_songs` skipped — missing local song chunks).
  - `skills/anibon-timestamper-local/tests/`: **357 passed** (`27.156s`).
- **`YJlJrzR2FfY` Signal + Rendered Pass 1 Prompt (`Step 4.2`) Check**:
  - `chunk_45`: `best_file=None`, `conf=0.0`, `prompt_len=12,439`, zero `Pokemon`.
  - `chunk_66`: `best_file=None`, `conf=0.0` (`['donate', 'donation']`), loads `donation-classifier`, zero `Blue_Archive`.
  - `chunk_212`: `best_file=Weiss_Schwarz.md`, `conf=1.0`, loads `Weiss_Schwarz` (`3,182` chars).
  - `chunk_220`: `best_file=None`, `conf=0.0`, triggers **`reset_pre=True`**, loads `talk-stream` (`9,953` chars), zero `Tokusatsu_Project_RED`.
- **Note on Intra-Event Drift**: `chunk_54 -> chunk_55` both score `Golden_Joystick_Awards_2026.md` (`reset_pre=False`), so intra-document spelling drift continues to rely on `PRIORITY OVERRIDE` in [[prompts-py]].
