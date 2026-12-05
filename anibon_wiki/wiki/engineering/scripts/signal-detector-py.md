---
title: "detector.py (lib/process/signals/detector.py)"
category: "engineering-script"
updated: "2026-12-03"
script_path: "lib/process/signals/detector.py"
tags: ["python", "script", "signals", "tf-idf", "thai-boundary", "carryover"]
sources: ["[[prep-first-full-context-48k]]", "[[post-mortem-signal-and-chain-drift-yjlrzr2ffy]]"]
status: "active"
---

# `detector.py`

- **Source File**: [lib/process/signals/detector.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py)
- **Unit Tests**: [tests/test_detect_signals.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/tests/test_detect_signals.py), [skills/anibon-timestamper-local/tests/test_signal_detector.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-timestamper-local/tests/test_signal_detector.py)
- **Related Pages**: [[prep-first-full-context-48k]], [[process-chunks-local-py]], [[prompts-py]], [[post-mortem-signal-and-chain-drift-yjlrzr2ffy]]

## Purpose & Responsibility
Runs corpus-level TF-IDF domain detection with temporal weight chaining across 150s workspace chunks to produce `signals.json` (`best_file`, `confidence`, `candidates`, `matched_keywords`, `weighted_files`) before Pass 1 prompt construction.

## Key Functions & Boundaries
- `_thai_short_pattern(kw_l)` & `_count_keyword_hits(text, kw_l)` ([detector.py:384-417](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L384-L417)): Boundary-guarded keyword matcher preventing short ASCII tokens (`<= 4`) and short Thai tokens (`<= 5`, e.g. `'ริโอ'` inside `'โอริโอ'`) from firing on unrelated substrings.
- `detect_signals_for_chunks(workspace, knowledge_path=None, chain_decay=0.88)` ([detector.py:610-641](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L610-L641)): Computes corpus IDF weights, seeds opening `meta_anchors` (chunks `< 5`), and steps `_evaluate_single_chunk_signal()` sequentially.
- `_evaluate_single_chunk_signal()` ([detector.py:591-607](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py#L591-L607)): Uses `_has_gaming_continuity_signal()`, `_effective_decay()`, and `_update_chained_weights()` (`_MAX_CARRYOVER_WEIGHT = 25.0`, fast `chain_decay * 0.35` non-continuity decay) and suppresses `best_file`/`candidates` output when a chunk lacks direct game matches, active anchors, and gaming continuity cues.

## Modification & Bug-Fix History
- **`2026-12-03` (`dev`)**: Fixed ghost carryover on `YJlJrzR2FfY` non-game chunks (`chunk_45`, `chunk_220`) and added Thai leading/syllable-start boundary guards (`chunk_66` `'รสโอริโอ'`), verified in [[post-mortem-signal-and-chain-drift-yjlrzr2ffy]].
