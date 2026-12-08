# Garbled Dictionary Cleanup & Pipeline Gap-Fix Implementation Plan

> **For agentic execution:** Use `/executing-plans /swarm` with disjoint file ownership across workers after plan approval.

**Goal:** Restore the end-to-end garbled + knowledge-gate workflow (`garbled_replacements.json` pre-clean -> `clean_workspace_chunks` -> chunk timestamping + Whisper bridge -> `garbled_collector` + `whisper.cpp` -> verified sync back) by scrubbing legacy hazardous patterns from `resources/garbled_replacements.json` and fixing the 5 newly discovered pipeline regressions/gaps.

**Architecture:** Keep Pass 1 deterministic (pure-Thai patterns unblocked while short ASCII and mixed Thai+ASCII patterns stay boundary-guarded), sanitize legacy corrupted rules without deleting valid pure-Thai manual curations, synchronize `audio_offset_sec` across `state.py` and `whisper_bridge.py`, expose new flags on `process_chunks_local.py`, and make `WhisperServerSession` lazy during Pass 1 to protect single-GPU VRAM.

---

### Task 1: Audit & Scrub Legacy Hazardous Rules in `resources/garbled_replacements.json`
**Owner:** `garbled-dict`  
**Files:**
- Modify: `resources/garbled_replacements.json`
- Modify: `skills/cleaning-auto-transcripts/scripts/update_garbled_dictionary.py`
- Create: `tests/test_garbled_dictionary_integrity.py`

**Observed Legacy Issues (verified scan of 3,654 patterns):**
1. **11 combining-mark prefix patterns** (and broken key `"ิติคอล"`): `'ีดอฟ'`, `'ูทโปรโตไทpe'`, `'ูลีquมป'`, `'ิกmindซต'`, `'ีมฮีล'`, `'ิซโร'`, `'ูียอet'`, `'ิกกี้โอ'`, `'ูดาวน'`, `'ีอคชั'`, `'ิtical'`.
2. **232 mixed Thai+ASCII patterns with `< 2` non-Thai chars** (e.g., `'อิp'`, `'fิโนะ'`, `'Bทน'`, `'บิdช'`, `'adม'`, `'forช'`, `'accา'`, `'แbox'`, `'บot'`, `'โate'`).
3. **Pre-corrupted / particle-polluted compounds & inverted Thai common words:** e.g. `'อทoSpright Elfิส'`, `'Le Noirmalityงั้นเหรอ'`, `'อคังตุกะ'`/`'อคาตุกะ'`/`'อาคตุกะ'` -> `'Amataka Akira'`, and ultra-short pure-Thai stubs (`<= 3` chars like `'อซบ'`, `'แี่'`). Keep valid curated pure-Thai rules (`>= 4` chars like `'เซนฟุ'`, `'ไอคาสึ'`).
4. **60 conflicting duplicate patterns (case-insensitive):**
   - Merge case-variant duplicate target keys (`"Easy"`/`"easy"`, `"Bundle"`/`"bundle"`, `"Calculate"`/`"calculate"`, etc.) into canonical TitleCase/primary key.
   - Remove ambiguous cross-target duplicates (`'บีed'`: `'Bleed'` vs `'บลีช'`; `'อลET'`: `'Arcueid'` vs `'Gareth'`; `'อmตี้'`: `'empty'` vs `'The Almighty'`; `'dirกมา'`: `'Direct มา'` vs `'Nintendo Direct'`).

**Steps:**
1. Write failing integrity test `tests/test_garbled_dictionary_integrity.py` asserting:
   - Zero combining-mark prefixes on keys or patterns (`_starts_thai_combining_mark`).
   - Zero mixed Thai+ASCII patterns with `< 2` non-Thai chars or `len < 4` (excluding explicit regexes).
   - Zero duplicate conflicting pattern mappings (case-insensitive).
   - Zero pre-corrupted embedded canonical compounds (`_has_embedded_canonical`).
   - Valid pure-Thai curations like `"เซนฟุ" -> "เซโนลู (Xenolhu)"` and `"ไอคาสึ" -> "Aikatsu!"` remain intact.
2. Run test -> verify FAIL on current `resources/garbled_replacements.json`.
3. Harden `is_blocked_pattern()` / `validate_and_sort_mappings()` in `update_garbled_dictionary.py` so `--sync-only` rejects combining-mark starts, single-ASCII mixed fragments, pre-corrupted compounds, and deduplicates cross-target conflicts deterministically while keeping `>= 4`-char pure-Thai manual rules.
4. Run cleanup pass (preserving reviewable log of removed entries) to update `resources/garbled_replacements.json`.
5. Run `tests/test_garbled_dictionary_integrity.py` -> verify PASS.

---

### Task 2: Fix `_needs_boundary` Regression in `lib/common/cleaner.py`
**Owner:** `cleaner`  
**Files:**
- Modify: `lib/common/cleaner.py`
- Modify: `tests/test_cleaner_v2.py`

**Steps:**
1. Add regression tests in `tests/test_cleaner_v2.py`:
   - `clean_text("ของเซนฟุ ในDiscord") == "ของเซโนลู (Xenolhu) ในDiscord"` (pure-Thai `<= 6` chars works adjacent to Thai without spaces).
   - `"เล่น2SKO"` matches `"2SKO"` -> `"เล่น 2XKO"`, while `"12SKO99"` still does NOT match.
   - `"เทกะsuperชฟช"` still does NOT match mixed mid-word splice.
2. Update `lib/common/cleaner.py`:
   - Replace `_needs_boundary` / `compile_pattern` boundary logic with script-aware boundaries:
     - Pure Thai (no ASCII alnum): no automatic lookarounds.
     - Pure ASCII (`len <= 6`, no Thai): `(?<![A-Za-z0-9]){expr}(?![A-Za-z0-9])`.
     - Mixed Thai+ASCII: `(?<![A-Za-z0-9\u0E00-\u0E7F]){expr}(?![A-Za-z0-9\u0E00-\u0E7F])`.
3. Run `tests/test_cleaner_v2.py` and `skills/anibon-timestamper-local/tests/test_pipeline_e2e.py` -> verify PASS.

---

### Task 3: Sync `audio_offset_sec` Across `state.py` & `whisper_bridge.py`
**Owner:** `offset-sync`  
**Files:**
- Modify: `lib/chunk/state.py`
- Modify: `lib/process/knowledge/whisper_bridge.py`
- Modify: `tests/test_whisper_dispatcher.py`
- Modify: `tests/test_knowledge_gate_runner.py`

**Steps:**
1. Write failing tests:
   - `save_state(workspace, {...})` preserves existing `audio_offset_sec` in `anibon_timestamper_state.json`.
   - `_transcribe_audio_window` in `whisper_bridge.py` adds cached `audio_offset_sec` before slicing `max(0, int(sec + offset_sec) - 4)`.
2. Update `lib/chunk/state.py` (`save_state`) to preserve `audio_offset_sec` from existing state file if omitted from `state`.
3. Update `lib/process/knowledge/whisper_bridge.py` to import `load_cached_offset` and add offset when calculating `start_sec` in `_transcribe_audio_window`.
4. Run `tests/test_whisper_dispatcher.py` and `tests/test_knowledge_gate_runner.py` -> verify PASS.

---

### Task 4: Wire CLI Flags (`--lock-topic`, `--strict-unknown-gate`) & Guard `--mode group`
**Owner:** `cli-wiring`  
**Files:**
- Modify: `skills/anibon-timestamper-local/scripts/process_chunks_local.py`
- Modify: `skills/anibon-timestamper-local/scripts/signal_detector.py`
- Modify: `tests/test_detect_signals.py`
- Modify: `skills/anibon-timestamper-local/tests/test_process_chunks_resume.py` (or targeted CLI test)

**Steps:**
1. Add `--lock-topic` to `signal_detector.py` CLI and `process_chunks_local.py` parser; pass `lock_topic=args.lock_topic` to `detect_signals_for_chunks(...)` and bypass stale `signals.json` cache when `--lock-topic` is explicitly enabled.
2. Add `--strict-unknown-gate` to `process_chunks_local.py` (`action="store_true"`).
3. Emit a clear `log_warn` in `_dispatch_pipeline_mode` if `--knowledge-gate` / `--strict-unknown-gate` is combined with `--mode group` (since gate + Whisper fallback run in `--mode recursive`).
4. Verify via targeted unit/CLI argument parsing & signal tests.

---

### Task 5: Lazy `WhisperServerSession`, Complete Pending Unknown Logging & `updater.py` Fix
**Owner:** `gate-runner`  
**Files:**
- Modify: `lib/process/runners/recursive.py`
- Modify: `lib/process/knowledge/updater.py`
- Modify: `tests/test_knowledge_gate_runner.py`

**Steps:**
1. Write failing tests in `tests/test_knowledge_gate_runner.py`:
   - `WhisperServerSession` is NOT booted at start of `run_recursive_mode` when 0 chunks trigger Franken-token fallback, and IS booted lazily once on the first Franken-token hit (cleanly closed on `ExitStack` exit).
   - In `_resolve_essential_unknowns`, when `exa_enabled=False` and `whisper_resolved` succeeds on one token while another essential unknown remains in `unknowns`, the unresolved unknown IS still recorded in `pending_unknowns.json`.
2. Implement `_LazyWhisperEndpoint` callable/helper in `lib/process/runners/recursive.py` (passing `HardwareProfile` and cleaning up via `ExitStack`), update `_resolve_essential_unknowns`, and add `from __future__ import annotations` at top of `lib/process/knowledge/updater.py`.
3. Run `tests/test_knowledge_gate_runner.py` and `tests/test_skill_structure.py::TestSkillStructure::test_future_annotations_in_pep604_modules` -> verify PASS.

---

### Task 6: Final Cross-Suite Verification
**Owner:** `verifier`  
1. Run `PYTHONPATH=.:lib ./.venv/bin/pytest tests/test_cleaner_v2.py tests/test_garbled_dictionary_integrity.py tests/test_detect_signals.py tests/test_whisper_phonetic.py tests/test_whisper_dispatcher.py tests/test_whisper_server.py tests/test_knowledge_gate_prompts.py tests/test_knowledge_gate_runner.py tests/test_recursive_runner.py skills/anibon-timestamper-local/tests/test_pipeline_e2e.py skills/anibon-timestamper-local/tests/test_garbled_collector.py skills/anibon-timestamper-local/tests/test_prompts.py -q`.
2. Run `--dry-run` / `--sync-only` check on `update_garbled_dictionary.py`.
3. Report final clean test counts and git commit to `dev`.
