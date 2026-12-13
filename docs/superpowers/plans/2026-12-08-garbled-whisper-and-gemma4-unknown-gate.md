# Garbled Whisper System & Gemma 4 Unknown-Word Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate mid-word transcript corruption, speed up and phonetically sharpen `whisper.cpp` sliding verification, calibrate Gemma 4's closed-world knowledge gate for high recall + structural pre-filtering, and lock stream-title knowledge signals so genuine unknowns resolve cleanly without wasting Exa searches.

**Architecture:** Two coupled tracks implemented as modular Clean Code helpers: Track A upgrades [cleaner.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/cleaner.py), extracts phoneme-normalized sliding alignment (`whisper_phonetic.py`) and a persistent `whisper-server` pool (`whisper_server.py`), and pre-filters/caches work in [whisper_dispatcher.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/whisper_dispatcher.py); Track B recalibrates `CLOSED_WORLD_GATE_RULE` in [prompts.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py), generalizes structural/title-seeded filtering in [gate_filter.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/knowledge/gate_filter.py), retains stream-title anchors in [detector.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/signals/detector.py), and bridges mixed-script garbles to Whisper before Exa in [recursive.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py).

**Tech Stack:** Python 3.14 (`.venv`), `pytest`, `whisper.cpp` (`whisper-server` / `whisper-cli`), `ffmpeg`, stdlib `difflib` / `re` / `http.client` / `urllib`.

**Spec:** Derived from the 48-chunk Gemma 4 experiment (`exp_24chunks.json`, `exp_14chunks_probe.json`, `exp_10chunks_strict_old.json`), 244 full-stream `knowledge_gate_log.jsonl` entries (`UYgk08WrcZc`, `7BmVDKJ2os0`), and audit of `whisper_dispatcher.py` / `cleaner.py` / `gate_filter.py`.

## Global Constraints

- **Clean Code limits**: Keep newly created modules under `200` lines and every new/modified function `<= 20` lines with `<= 3` parameters (group configs in dataclasses).
- **Zero per-stream hardcoding**: Never add stream-specific typo lists (`_NON_ESSENTIAL_WORDS`) in `gate_filter.py`.
- **Zero new heavy runtime deps**: Must run inside existing `.venv` using Python stdlib + installed `ffmpeg` / `whisper.cpp` (no `pythainlp` requirement).
- **Safe reference policy**: Chunk runs must never auto-write to permanent `skills/anibon-world-identity/references/*.md`.
- **Branch discipline**: Commit incrementally to `dev` branch only.

## Review Focus

- **Boundary-less short Thai/Latin dictionary rules corrupting neighboring Thai words** (e.g. `"superช"`, `"ซat"`, `"swี่"`) when no spaces separate Thai tokens -> pinned by Task 1 tests.
- **Cross-script or tone-drifted Thai ASR alignment scoring 0 in `difflib.SequenceMatcher`** during standby offset detection -> pinned by Task 2 phonetic sliding tests.
- **`whisper-server` binary absent, busy port, or crash leaving orphan child processes** -> pinned by Task 4 fallback + cleanup tests.
- **Turn-1 prompt over-suppression (`0/38`) vs raw over-rejection (`10/10`)** when a grounded headline co-exists with one passing mangled token -> pinned by Task 5 & Task 6 tests.
- **True mid-stream game switch (`bleach_endfield` or multi-game variety stream)** getting overridden if stream-title retention is too strong -> pinned by Task 7 pivot-override test.

---

### Task 1: Boundary-Safe Cleaner & Short-Pattern Dictionary Audit

**Files:**
- Modify: `lib/common/cleaner.py:22-25,105-135`
- Modify: `resources/garbled_replacements.json:4061-4074,5702-5714`
- Test: `tests/test_cleaner_v2.py`

**Interfaces:**
- Consumes: `resources/garbled_replacements.json`
- Produces: `compile_pattern(pat: str, flags: int = re.IGNORECASE) -> re.Pattern`, `pad_ascii_replacement(text: str, start: int, end: int, rep: str) -> str`

- [ ] **Step 1: Write the failing test in `tests/test_cleaner_v2.py`**

```python
def test_short_latin_pattern_does_not_corrupt_midword_thai():
    from common.cleaner import compile_mapping_entries, clean_text_with_count
    compiled = compile_mapping_entries([
        {"correct": "Super Chat", "patterns": ["superช"]},
        {"correct": "Nintendo Direct", "patterns": ["N dirก"]},
    ])
    cleaned, _ = clean_text_with_count("เทกะsuperชฟช superช ไฮbridก", compiled)
    assert "เทกะSuper Chatฟช" not in cleaned
    assert "Super Chat" in cleaned
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_cleaner_v2.py -k midword_thai -v`
Expected: FAIL because `"เทกะSuper Chatฟช"` is produced without boundaries.

- [ ] **Step 3: Implement boundary-safe compilation and spacing in `lib/common/cleaner.py` & audit `garbled_replacements.json`**

Add boundary lookarounds `(?<![A-Za-z0-9\u0E00-\u0E7F])...(?![A-Za-z0-9\u0E00-\u0E7F])` when a plain pattern has mixed Thai/ASCII or length `<= 6` without explicit `\b`, pad replacement with spaces when adjacent to `[\u0E00-\u0E7F]`, and remove unsafe bare substrings (`"ซat"`, `"swี่"`, `"superช"`, `"N dirก"` or scope them with spaces/word boundaries) from `resources/garbled_replacements.json`.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_cleaner_v2.py -v`
Expected: PASS (all `test_cleaner_v2.py` assertions pass).

- [ ] **Step 5: Commit**

```bash
git add lib/common/cleaner.py resources/garbled_replacements.json tests/test_cleaner_v2.py
git commit -m "fix(cleaner): enforce word boundaries and spacing on short/mixed patterns"
```

---

### Task 2: Phoneme-Normalized Sliding Window Alignment

**Files:**
- Create: `lib/process/whisper_phonetic.py` (`< 120` lines)
- Modify: `lib/process/whisper_dispatcher.py:525-542,600-648`
- Test: `tests/test_whisper_phonetic.py`

**Interfaces:**
- Consumes: `difflib.SequenceMatcher`
- Produces: `normalize_phonetic_thai(text: str) -> str`, `sliding_phonetic_match(probe: str, reference: str) -> tuple[int, int]` (returns `(match_len, ref_start_idx)`)

- [ ] **Step 1: Write the failing test in `tests/test_whisper_phonetic.py`**

```python
from process.whisper_phonetic import normalize_phonetic_thai, sliding_phonetic_match

def test_sliding_phonetic_match_handles_tone_and_homophone_drift():
    ref = normalize_phonetic_thai("สวัสดีทุกคนครับวันนี้อาคารุยมาก")
    probe = normalize_phonetic_thai("สะหวัดดีทูกคนครับวันนี้อาคาลุย")
    match_len, ref_idx = sliding_phonetic_match(probe, ref)
    assert match_len >= 12
    assert ref_idx >= 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_phonetic.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.whisper_phonetic'`.

- [ ] **Step 3: Implement `lib/process/whisper_phonetic.py` and wire into `detect_audio_transcript_offset`**

In `normalize_phonetic_thai`, lowercase ASCII, strip Thai tone/diacritics `[\u0E47-\u0E4E]`, strip whitespace/punctuation, and collapse Thai homophone consonant equivalents (`ขคฅฆ->ค`, `ซศษส->ส`, `พภ->พ`, `ทฑฒธ->ท`, `ญย->ย`, `ณน->น`, `รลฬ->ล`). Update `_probe_direct_sync` and `detect_audio_transcript_offset` in `whisper_dispatcher.py` to normalize `ref_clean` and `txt` via `normalize_phonetic_thai` before calling `sliding_phonetic_match`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_phonetic.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/whisper_phonetic.py lib/process/whisper_dispatcher.py tests/test_whisper_phonetic.py
git commit -m "feat(whisper): add phoneme-normalized Thai sliding tape matcher"
```

---

### Task 3: Pre-Filter Known Candidates & Cache Standby Offset in `whisper_dispatcher.py`

**Files:**
- Modify: `lib/process/whisper_dispatcher.py:678-803`
- Test: `tests/test_whisper_dispatcher.py`

**Interfaces:**
- Consumes: `load_master_dictionary_matcher()`, `cluster_candidates()`, `workspace / "anibon_timestamper_state.json"`
- Produces: `filter_unresolved_candidates(candidates: List[Dict], dict_matchers: list, glossary: Optional[dict] = None) -> Tuple[List[Dict], List[Dict]]`, `load_cached_offset(workspace: Path) -> Optional[float]`, `save_cached_offset(workspace: Path, offset_sec: float) -> None`

- [ ] **Step 1: Write the failing test in `tests/test_whisper_dispatcher.py`**

```python
def test_filter_unresolved_candidates_skips_dict_and_glossary_before_clustering():
    import re
    from process.whisper_dispatcher import filter_unresolved_candidates
    cands = [
        {"garbled": "2SKO", "sec": 10, "ts": "00:00:10", "chunk": "chunk_01"},
        {"garbled": "ValCodUnknown", "sec": 120, "ts": "00:02:00", "chunk": "chunk_02"},
    ]
    matchers = [(re.compile(r"\b2SKO\b"), "2XKO")]
    resolved, pending = filter_unresolved_candidates(cands, matchers, glossary={})
    assert [r["garbled"] for r in resolved] == ["2SKO"]
    assert [p["garbled"] for p in pending] == ["ValCodUnknown"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_dispatcher.py -k filter_unresolved -v`
Expected: FAIL with `ImportError: cannot import name 'filter_unresolved_candidates'`.

- [ ] **Step 3: Implement pre-filtering, offset caching, and `audio.opus` preference in `whisper_dispatcher.py`**

Run `filter_unresolved_candidates` before `cluster_candidates` in `dispatch_verification` (only slice/transcribe `pending` clusters, then merge `resolved` back into `verified_notes`). Read/write `audio_offset_sec` in `anibon_timestamper_state.json` so re-runs skip the 900s `silencedetect` probe loop. Prefer `audio.opus` / `audio.m4a` before `video_720p.mp4` in `_resolve_local_audio_source`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_dispatcher.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/whisper_dispatcher.py tests/test_whisper_dispatcher.py
git commit -m "perf(whisper): pre-filter dictionary hits and cache audio offset"
```

---

### Task 4: Persistent `whisper-server` Session & Domain `--prompt` Bias

**Files:**
- Create: `lib/process/whisper_server.py` (`< 160` lines)
- Modify: `lib/process/whisper_dispatcher.py:361-447,820-852`
- Test: `tests/test_whisper_server.py`

**Interfaces:**
- Consumes: `load_domain_hint(workspace)` from `lib/process/garbled_grounding.py`, `HardwareProfile`
- Produces: `WhisperServerSession(model_bin: str, hardware: Optional[HardwareProfile] = None, prompt_bias: str = "", threads: int = 4)` (context manager returning `endpoint_url` or `None`), `build_whisper_initial_prompt(workspace: Path, limit: int = 35) -> str`, `query_whisper_server_http(endpoint: str, slice_wav: str, prompt_bias: str = "") -> Tuple[str, List[Dict]]`

- [ ] **Step 1: Write the failing test in `tests/test_whisper_server.py`**

```python
from pathlib import Path
from process.whisper_server import build_whisper_initial_prompt, WhisperServerSession

def test_build_whisper_initial_prompt_caps_entities(tmp_path: Path):
    (tmp_path / "info.json").write_text('{"title": "Tokusatsu Watch Party"}', encoding="utf-8")
    (tmp_path / "entity_glossary.json").write_text(
        '{"Mesiaga-Lade": {}, "Metal Cardbot": {}, "Omega Horn": {}}', encoding="utf-8"
    )
    prompt = build_whisper_initial_prompt(tmp_path, limit=2)
    assert "Mesiaga-Lade" in prompt
    assert len(prompt.split(",")) <= 3

def test_whisper_server_session_falls_back_gracefully_when_binary_missing(monkeypatch):
    monkeypatch.setattr("process.whisper_server.find_whisper_server_bin", lambda: None)
    with WhisperServerSession("missing.bin", threads=4) as ep:
        assert ep is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_server.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.whisper_server'`.

- [ ] **Step 3: Implement `lib/process/whisper_server.py` and integrate into `whisper_dispatcher.py`**

In `whisper_server.py`, build multipart HTTP POST in Python (`http.client` / `urllib.request`, avoiding `curl` subprocesses), bind `whisper-server` on an ephemeral free localhost port (`127.0.0.1:0` check via `socket`) with poll-readiness on `/`, and terminate process cleanly in `__exit__`. Pass `prompt` (`prompt_bias`) to both `query_whisper_server_http` and `whisper-cli` fallback (`--prompt`).

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_whisper_server.py tests/test_whisper_dispatcher.py tests/test_whisper_repetition_watchdog.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/whisper_server.py lib/process/whisper_dispatcher.py tests/test_whisper_server.py
git commit -m "perf(whisper): add persistent whisper-server session and domain prompt bias"
```

---

### Task 5: Recalibrate `CLOSED_WORLD_GATE_RULE` Prompt for Recall Without Over-Suppression

**Files:**
- Modify: `lib/process/prompts.py:952-967`
- Test: `tests/test_knowledge_gate_prompts.py`

**Interfaces:**
- Produces: `CLOSED_WORLD_GATE_RULE` constant in `lib/process/prompts.py`

- [ ] **Step 1: Write the failing test in `tests/test_knowledge_gate_prompts.py`**

```python
def test_closed_world_gate_rule_avoids_ok_collapse_and_requires_do_not_guess():
    from process.prompts import CLOSED_WORLD_GATE_RULE
    assert "Default to status=\"ok\"" not in CLOSED_WORLD_GATE_RULE
    assert "your own reliable knowledge" not in CLOSED_WORLD_GATE_RULE
    assert "DO NOT guess" in CLOSED_WORLD_GATE_RULE
    assert "headline" in CLOSED_WORLD_GATE_RULE.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_knowledge_gate_prompts.py -k avoid_ok_collapse -v`
Expected: FAIL because current rule contains `Default to status="ok"`.

- [ ] **Step 3: Rewrite `CLOSED_WORLD_GATE_RULE` in `lib/process/prompts.py`**

Remove `"Default to status='ok'"` and the bloated 5-item `"NEVER reject on:"` wall (keep compact rules: `Known entities = GLOSSARY / WORLD_IDENTITY / standard Thai-English`, `DO NOT guess unknown proper nouns/titles/characters/toys needed as headline subject when is_continuation=false or GAP PREDICATE -> set status='rejected_unknown'`, skip common particles/short `<=3`-char fragments).

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_knowledge_gate_prompts.py skills/anibon-timestamper-local/tests/test_prompts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/prompts.py tests/test_knowledge_gate_prompts.py
git commit -m "fix(prompts): restore DO NOT guess gate recall without ok-collapse"
```

---

### Task 6: Generalize Structural Pre-Filter, Title Seeding & Grounded-Headline Bypass

**Files:**
- Modify: `lib/process/knowledge/gate_filter.py:1-96`
- Modify: `lib/process/runners/recursive.py:705-762,1047-1055`
- Test: `tests/test_knowledge_gate_runner.py`

**Interfaces:**
- Consumes: `is_mixed_thai_latin` from `lib/process/garbled_rules.py`, `sig` (`best_file`)
- Produces: `is_franken_token(word: str) -> bool`, `seed_active_title_cache(exa_cache: Dict[str, Any], signals_map: dict, glossary: dict) -> None`, `has_grounded_headline_bypass(t1_res: dict, unknowns: List[Dict[str, Any]], glossary: Optional[dict]) -> bool`, updated `filter_gate_unknowns(...)` partitioning `(essential, dropped, franken_tokens)` or filtering cleanly.

- [ ] **Step 1: Write the failing test in `tests/test_knowledge_gate_runner.py`**

```python
def test_gate_filter_detects_franken_tokens_short_mixed_and_seeded_title():
    from process.knowledge.gate_filter import filter_gate_unknowns, find_fuzzy_cached_entry, is_franken_token, seed_active_title_cache
    assert is_franken_token("pontiชียล") is True
    assert is_franken_token("เทกะSuper Chatฟช") is True
    assert is_franken_token("Godave") is False

    raw = [{"word": "Gฟ"}, {"word": "Vy"}, {"word": "pontiชียล"}, {"word": "สายเลเพีย"}, {"word": "เมชียกาเละ"}]
    kept, dropped = filter_gate_unknowns(raw, glossary={})
    assert [x["word"] for x in kept] == ["เมชียกาเละ"]
    assert len(dropped) == 4

    cache = {}
    seed_active_title_cache(cache, {"chunk_02": {"best_file": "../references/Arknights_Endfield.md"}}, {})
    assert find_fuzzy_cached_entry("Enfield", cache) is not None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_knowledge_gate_runner.py -k franken_tokens -v`
Expected: FAIL with `ImportError: cannot import name 'is_franken_token'`.

- [ ] **Step 3: Implement `is_franken_token`, `<=2`-char short mixed/ASCII guard, `สาย` prefix handling, `seed_active_title_cache`, and grounded-headline bypass**

Keep `gate_filter.py` strictly structural/data-driven (`< 200` lines, `<= 20` lines/fn). Seed `exa_cache` in `run_recursive_mode` with active `signals_map` `best_file` title stems/words (e.g. `Arknights Endfield`, `Endfield`) so `find_fuzzy_cached_entry` suppresses repeated active-title ASR variants (`Infield`, `Nfield`, `Mfield`) before chunk 1.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_knowledge_gate_runner.py tests/test_recursive_runner.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/knowledge/gate_filter.py lib/process/runners/recursive.py tests/test_knowledge_gate_runner.py
git commit -m "feat(knowledge-gate): filter Franken-tokens, short mixed cuts, and seed title cache"
```

---

### Task 7: Title-Anchored Signal Retention Against Mid-Stream Stray Hijacks

**Files:**
- Modify: `lib/process/signals/detector.py:610-642`
- Test: `tests/test_detect_signals.py`

**Interfaces:**
- Consumes: `meta_anchors`, `chained_weights` in `detect_signals_for_chunks`
- Produces: `detect_signals_for_chunks(workspace: Path, knowledge_path: Optional[Path] = None, chain_decay: float = 0.88, lock_topic: bool = False) -> dict`

- [ ] **Step 1: Write the failing test in `tests/test_detect_signals.py`**

```python
def test_detect_signals_retains_title_anchor_unless_strong_pivot(tmp_path: Path):
    from process.signals.detector import detect_signals_for_chunks
    (tmp_path / "info.json").write_text('{"title": "Tokusatsu Watch Party - Project R.E.D."}', encoding="utf-8")
    chunks = tmp_path / "chunks"
    chunks.mkdir()
    for i in range(8):
        txt = "(00:01:00) เซนไคเจอร์ Project RED" if i != 7 else "(00:30:00) โลกิ ดูเหมือนตัวนั้นเลย"
        (chunks / f"chunk_{i:02d}.txt").write_text(txt, encoding="utf-8")
    sigs = detect_signals_for_chunks(tmp_path)
    allowed = [Path(c["file"]).name for c in sigs["chunk_07"].get("candidates", [])]
    if sigs["chunk_07"].get("best_file"):
        allowed.append(Path(sigs["chunk_07"]["best_file"]).name)
    assert "Tokusatsu_Project_RED.md" in allowed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_detect_signals.py -k retains_title_anchor -v`
Expected: FAIL because `active_anchors` is `None` for `idx >= 5` and single keyword `โลกิ` hijacks `chunk_07` to `One_Piece.md`.

- [ ] **Step 3: Retain mild continuous `meta_anchors` (plus explicit `lock_topic=True` weight) in `detector.py`**

Change `active_anchors` for `idx >= 5` from `None` to `{f: w * (0.4 if lock_topic else 0.25) for f, w in chained_weights.items()}`, allowing genuine multi-keyword pivots (`>= 2` distinct domain keywords) to win while preventing 1-word stray matches from evicting the stream title's `.md` file.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_detect_signals.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/signals/detector.py tests/test_detect_signals.py
git commit -m "fix(signals): retain mild title anchor past chunk 5 to prevent single-word hijacks"
```

---

### Task 8: Bridge Mixed-Script / Corrupted `unknown_words` to Whisper Before Exa

**Files:**
- Create: `lib/process/knowledge/whisper_bridge.py` (`< 120` lines)
- Modify: `lib/process/runners/recursive.py:720-754,1047-1055`
- Test: `tests/test_knowledge_gate_runner.py`

**Interfaces:**
- Consumes: `WhisperServerSession` / `slice_audio` / `query_whisper_server_http`, `is_franken_token`
- Produces: `try_resolve_unknowns_via_whisper(unknowns: List[Dict[str, Any]], chunk: dict, workspace: Path, glossary: dict, server_endpoint: Optional[str]) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]]]` (returns `(resolved_items, remaining_unknowns)`)

- [ ] **Step 1: Write the failing test in `tests/test_knowledge_gate_runner.py`**

```python
def test_whisper_bridge_resolves_franken_token_from_glossary_without_exa(tmp_path: Path):
    from process.knowledge.whisper_bridge import try_resolve_unknowns_via_whisper
    (tmp_path / "audio.opus").write_bytes(b"fake")
    chunk = {"items": [{"timestamp": "00:09:41", "text": "เทกะSuper Chatฟช"}]}
    glossary = {"TegaSword": {"en": "TegaSword", "th": "เทกะซอร์ด"}}
    resolved, rem = try_resolve_unknowns_via_whisper(
        [{"word": "เทกะSuper Chatฟช", "quote": "00:09:41"}],
        chunk, tmp_path, glossary, server_endpoint="http://127.0.0.1:8080/inference",
        transcribe_fn=lambda ws, sec, ep: "เทกะซอร์ด",
    )
    assert resolved == [{"word": "เทกะSuper Chatฟช", "meaning": "TegaSword (เทกะซอร์ด)"}]
    assert rem == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_knowledge_gate_runner.py -k whisper_bridge -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.knowledge.whisper_bridge'`.

- [ ] **Step 3: Implement `whisper_bridge.py` and call it inside `resolve_and_retry_unknowns` before `_resolve_with_exa_cache`**

Only trigger `try_resolve_unknowns_via_whisper` when `is_franken_token(word)` or distorted ASR tokens occur AND a local audio source + warm Whisper endpoint (or callable `transcribe_fn`) exists; slice `[sec-4, sec+4]`, match Whisper output phonetically against `glossary`, and feed any `resolved_items` directly into Turn 2 without calling Exa.

- [ ] **Step 4: Run full suite to verify pass**

Run: `PYTHONPATH=lib ./.venv/bin/pytest tests/test_cleaner_v2.py tests/test_detect_signals.py tests/test_whisper_phonetic.py tests/test_whisper_dispatcher.py tests/test_whisper_server.py tests/test_knowledge_gate_prompts.py tests/test_knowledge_gate_runner.py tests/test_recursive_runner.py skills/anibon-timestamper-local/tests/test_prompts.py -v`
Expected: PASS (0 failed, 0 skipped).

- [ ] **Step 5: Commit**

```bash
git add lib/process/knowledge/whisper_bridge.py lib/process/runners/recursive.py tests/test_knowledge_gate_runner.py
git commit -m "feat(knowledge-gate): resolve mixed-script ASR garbles via Whisper before Exa"
```
