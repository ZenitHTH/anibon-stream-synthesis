# Local Timestamper Accuracy & Grounding Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminate post-pass claim fabrication, cross-topic signal carryover bleed, prompt-induced `[Reaction]`/negation/outro errors, and misaligned Whisper dictionary poisoning observed on local Gemma 4 26B runs.

**Architecture:** Four self-contained fixes across the local timestamper pipeline: neutralize claim-inventing verb synonyms in `world_sanitizer.py`, tighten gaming continuity decay in `signals/detector.py` so generic words do not lock unrelated talk chunks, harden prompt rules plus final-chunk outro signaling in `prompts.py`/`runners/recursive.py`, and add a phonetic/whisper similarity guard in `garbled_grounding.py`.

**Tech Stack:** Python 3.10+, `unittest`, `lib/process/` modules (`world_sanitizer.py`, `signals/detector.py`, `prompts.py`, `runners/recursive.py`, `garbled_grounding.py`).

**Spec:** Root-cause diagnosis from `https://www.youtube.com/watch?v=tVcmeXE_VW0` (`209` chunks, `google/gemma-4-26b-a4b-qat` Stage 5 audit in this session).

## Global Constraints

- Preserve Clean Code rules: functions `<= 20` lines, guard clauses, no duplicated logic, no boolean flag arguments where two clear paths work.
- Run all unit tests from plugin root `/Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis` with `PYTHONPATH="lib" python3 -m unittest ...`.
- Preserve all existing passing tests in `test_world_sanitizer.py`, `test_signal_detector.py`, `test_prompts.py`, and `test_garbled_collector.py`.
- Keep prompt additions concise so peak per-chunk tokens stay well inside local VRAM budgets (do not remove the 2-sentence thinking cap in `lib/common/lmstudio.py` or `lib/process/multimodal.py`).
- Commit work to `dev` branch only; never push to `main`.

## Review Focus

- **Negation/refusal polarity flip in talk chunks**: Streamer says `"หักห้ามใจไม่เล่น PoE ต่อ"` or `"ขี้เกียจพูดซ้ำ... ไม่ขอพูด"` -> prompt rules forbid emitting positive action `"จะเล่น PoE"` or `"ถกประเด็น..."` (tested in Task 3).
- **Talk/movie chunk using generic words `"เกม"` / `"เล่น"` after a game chunk**: `_has_gaming_continuity_signal` must decay prior game weights instead of locking `Genshin_Impact.md` onto *Harry Potter* talk (tested in Task 2).
- **Continuous speech + `loud_peak` webcam frame**: Prompt must not allow `[Reaction] ชะงักนิ่ง...` unless transcript shows a `>= 4s` pause or explicit gasp/exclamation, and must never invent unmentioned UI actions like `"ใน Google Search"` (tested in Task 3).
- **Final 2 chunks containing donor list + closing goodbye**: `build_recursive_prompt` receives final-chunk context (`total_chunks`) so sticky `is_continuation: true` does not swallow outro `[Donation]` and `[Ending]` (tested in Task 3).
- **Time-offset-misaligned Whisper segment pairing common phrase `"Aner being"` with canonical `"Avengers: Doomsday"`**: `is_grounded_target` must reject ASCII/mixed targets lacking literal `whisper_segment` presence or minimum phonetic overlap with `garbled` (tested in Task 4).

---

### Task 1: Neutralize Claim-Fabricating Verb Synonyms in `world_sanitizer.py`

**Files:**
- Modify: `lib/process/world_sanitizer.py:49-54`
- Test: `skills/anibon-timestamper-local/tests/test_world_sanitizer.py`

**Interfaces:**
- Consumes: `VERB_ROTATION_POOLS: Dict[str, List[str]]` in `lib/process/world_sanitizer.py`
- Produces: `diversify_repetitive_stamps(text: str) -> str` keeping neutral factual intent when rotating `"พูดถึง"`

- [ ] **Step 1: Write the failing test**

Add to `TestWorldSanitizer` in `skills/anibon-timestamper-local/tests/test_world_sanitizer.py`:

```python
    def test_diversify_phut_thueng_uses_neutral_synonyms_only(self):
        raw = (
            "00:10:00 - [Talk] พูดถึงหนังเรื่อง A\n"
            "00:20:00 - [Talk] พูดถึงหนังเรื่อง B\n"
            "00:30:00 - [Talk] พูดถึงหนังเรื่อง C\n"
            "00:40:00 - [Talk] พูดถึงหนังเรื่อง D\n"
            "00:50:00 - [Talk] พูดถึงหนังเรื่อง E\n"
        )
        cleaned = diversify_repetitive_stamps(raw)
        for forbidden in ("เล่าเบื้องหลัง", "อัปเดต", "รำลึก"):
            self.assertNotIn(forbidden, cleaned)
        self.assertNotIn("00:20:00 - [Talk] พูดถึง", cleaned)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_sanitizer.py -k test_diversify_phut_thueng_uses_neutral_synonyms_only -v`
Expected: FAIL (`AssertionError: 'เล่าเบื้องหลัง' unexpectedly found in ...`).

- [ ] **Step 3: Update `VERB_ROTATION_POOLS["พูดถึง"]` in `lib/process/world_sanitizer.py:53`**

Replace `["เม้าท์มอย", "แวะคุย", "เล่าเบื้องหลัง", "อัปเดต", "รำลึก"]` with neutral synonyms `["เม้าท์มอย", "แวะคุย", "เอ่ยถึง", "คุยเรื่อง", "พาดพิง"]`.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_sanitizer.py -v`
Expected: PASS (all tests in `test_world_sanitizer.py` OK).

- [ ] **Step 5: Commit**

```bash
git add lib/process/world_sanitizer.py skills/anibon-timestamper-local/tests/test_world_sanitizer.py
git commit -m "fix(sanitizer): replace claim-inventing synonyms in verb rotation pool"
```

---

### Task 2: Prevent Generic Words (`"เกม"`, `"เล่น"`) From Carrying Over Game Signals

**Files:**
- Modify: `lib/process/signals/detector.py:539-546` (`_has_gaming_continuity_signal`)
- Test: `skills/anibon-timestamper-local/tests/test_signal_detector.py`

**Interfaces:**
- Consumes: `matched_kws: dict[str, dict]`, `standing_kws: list[str]`, `_STRONG_STANDING_WORDS: set[str]` in `lib/process/signals/detector.py`
- Produces: `_has_gaming_continuity_signal(matched_kws: dict[str, dict], standing_kws: list[str]) -> bool` returning `True` only on strong combat/gacha standing cues (`_STRONG_STANDING_WORDS`) or `>= 2` standing keywords, not generic `gaming-stream.md` words alone.

- [ ] **Step 1: Write the failing test**

Add to `TestSignalDetector` in `skills/anibon-timestamper-local/tests/test_signal_detector.py`:

```python
    def test_generic_play_words_do_not_carryover_game_into_talk_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "เล่น Genshin Impact เปิดกาชา Fontaine", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "พูดถึงซีรีส์ Harry Potter และนักแสดงที่มารับบทเล่นเป็น Snape ในเกมการเมือง",
                encoding="utf-8",
            )
            (chunks / "chunk_02.txt").write_text(
                "วิเคราะห์เรื่อง Harry Potter ต่อว่าเล่นบทนี้เหมาะไหม เกมนี้ดราม่าเยอะ",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            self.assertIn("genshin_impact", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertIsNone(signals["chunk_01"]["best_file"])
            self.assertIsNone(signals["chunk_02"]["best_file"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_signal_detector.py -k test_generic_play_words_do_not_carryover_game_into_talk_chunks -v`
Expected: FAIL (`AssertionError: '.../Genshin_Impact.md' is not None`).

- [ ] **Step 3: Narrow `_has_gaming_continuity_signal` in `lib/process/signals/detector.py:539-546`**

Remove the `info.get("file") == "references/stream/gaming-stream.md"` branch so `_has_gaming_continuity_signal` returns `True` only when `len(standing_kws) >= 2` or `any(kw in _STRONG_STANDING_WORDS for kw in standing_kws)`.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_signal_detector.py tests/test_detect_signals.py -v`
Expected: PASS (all signal detector tests pass without regressing `Chaos Zero Nightmare` standing-word chaining).

- [ ] **Step 5: Commit**

```bash
git add lib/process/signals/detector.py skills/anibon-timestamper-local/tests/test_signal_detector.py
git commit -m "fix(signals): stop generic play/game words from carrying over game context"
```

---

### Task 3: Harden Recursive Prompt Guards & Final-Chunk Outro Signaling

**Files:**
- Modify: `lib/process/prompts.py:460-491, 630-660, 734-764`
- Modify: `lib/process/runners/recursive.py:997-1020` (plus caller threading `total_chunks`)
- Test: `skills/anibon-timestamper-local/tests/test_prompts.py`

**Interfaces:**
- Consumes: `build_recursive_prompt(..., total_chunks: Optional[int] = None)` in `lib/process/prompts.py`; `chunks` list length in `lib/process/runners/recursive.py`
- Produces:
  1. `_format_previous_topic_section(..., total_chunks: Optional[int] = None) -> str` emitting `OUTRO / FINAL CHUNKS RULE` when `total_chunks` is provided and `chunk_idx >= total_chunks - 2`.
  2. Prompt rules in `build_recursive_prompt` enforcing: continuous-speech guard on `ชะงักนิ่ง`, negation/refusal polarity & chat-vs-speaker attribution guard, and current-chunk override + backward lead-in scanning.

- [ ] **Step 1: Write the failing test**

Add to `TestPrompts` in `skills/anibon-timestamper-local/tests/test_prompts.py`:

```python
    def test_recursive_prompt_guards_negation_reaction_and_final_outro(self):
        chunk = {
            "_idx": 207,
            "items": [{"timestamp": "07:45:45", "start": 27945.0, "text": "ขอบคุณทุกคนมากครับ ฝันดี"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="คุยเรื่องข่าว",
            rolling_summary="ข่าวทั่วไป",
            lang="th",
            total_chunks=209,
        )
        self.assertIn("OUTRO / FINAL CHUNKS RULE", prompt)
        self.assertIn("NEGATION & REFUSAL GUARD", prompt)
        self.assertIn("ไม่เล่น", prompt)
        self.assertIn("CONTINUOUS-SPEECH REACTION GUARD", prompt)
        self.assertIn("NEVER copy an earlier trailer/title from Rolling Context Chain", prompt)

    def test_non_final_chunk_omits_outro_rule(self):
        chunk = {
            "_idx": 50,
            "items": [{"timestamp": "02:00:00", "start": 7200.0, "text": "คุยต่อ"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="คุยต่อ",
            rolling_summary="คุยต่อ",
            lang="th",
            total_chunks=209,
        )
        self.assertNotIn("OUTRO / FINAL CHUNKS RULE", prompt)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_prompts.py -k test_recursive_prompt_guards_negation_reaction_and_final_outro -v`
Expected: FAIL (`TypeError: build_recursive_prompt() got an unexpected keyword argument 'total_chunks'`).

- [ ] **Step 3: Implement prompt guards and `total_chunks` wiring**

1. In `lib/process/prompts.py`:
   - Add `total_chunks: Optional[int] = None` to `_format_previous_topic_section` and `build_recursive_prompt`.
   - When `total_chunks is not None and total_chunks > 0 and chunk_idx >= total_chunks - 2`, append `OUTRO / FINAL CHUNKS RULE: If closing farewells (ขอบคุณทุกคน, ฝันดี, ราตรีสวัสดิ์, เจอกัน) or final donor shoutout lists appear, DO NOT hide them under is_continuation=true; emit [Donation] for the donor list and [Ending] for the farewell.`
   - Under `PRIORITY OVERRIDE` (`line 480`), append `NEVER copy an earlier trailer/title from Rolling Context Chain onto a new clip when current-chunk transcript/chat names a different title.`
   - Under `REACTION VISUAL ONSET` (`line 741`), add `CONTINUOUS-SPEECH REACTION GUARD: NEVER emit 'ชะงักนิ่ง...' when transcript speech is continuous without >=4s silence or explicit gasp/exclamation, and NEVER invent unmentioned browser/search actions (e.g. 'ใน Google Search').`
   - Under `GROUNDING` (`line 757`), add `NEGATION & REFUSAL GUARD: NEVER flip explicit streamer negations/refusals ('ไม่เล่นเกมแล้วกัน', 'งดเล่น', 'ขี้เกียจพูด/ไม่ขอพูดซ้ำ', 'ขอข้าม', 'ยังไม่ได้อ่าน') into positive claims, and NEVER attribute unendorsed [LIVECHAT] opinions to Pu Boat.`
2. In `lib/process/runners/recursive.py:997-1064`:
   - Add `total_chunks: Optional[int] = None` to `_prepare_chunk_prompt_and_frames` (`line 997`) and forward `total_chunks=total_chunks` to `build_recursive_prompt` (`line 1010`).
   - At `line 1061` inside `_process_single_recursive_chunk` (which already receives `total_chunks: int` at `line 1042`), pass `total_chunks=total_chunks` into `_prepare_chunk_prompt_and_frames`.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_prompts.py tests/test_pass1_full_frames.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/prompts.py lib/process/runners/recursive.py skills/anibon-timestamper-local/tests/test_prompts.py
git commit -m "fix(prompts): guard negation flips, continuous-speech reactions, and final-chunk outros"
```

---

### Task 4: Block Phonetically Unrelated Canonical Bleed in `garbled_grounding.py`

**Files:**
- Modify: `lib/process/garbled_grounding.py:197-242` (`is_grounded_target`)
- Test: `skills/anibon-timestamper-local/tests/test_garbled_collector.py`

**Interfaces:**
- Consumes: `is_grounded_target(target: str, whisper_segment: str, context: GroundingContext, garbled: str = "", chunk: str = "") -> bool`
- Produces: Rejects `garbled` -> `target` pairs where `garbled` contains `>= 4` ASCII characters, `target` is absent from `whisper_segment.lower()`, and ASCII similarity (`SequenceMatcher`) between `garbled` and `target` is `< 0.35` (stopping misaligned Whisper segments from mapping `"Aner being"` -> `"Avengers: Doomsday"` or `"exra recค"` -> `"Fate/EXTRA Record"`).

- [ ] **Step 1: Write the failing test**

Add to `TestGarbledCollector` in `skills/anibon-timestamper-local/tests/test_garbled_collector.py`:

```python
    def test_rejects_phonetically_unrelated_canonical_bleed_from_misaligned_whisper(self):
        from process.garbled_grounding import GroundingContext, is_grounded_target

        ctx = GroundingContext(
            known_canonical_terms=frozenset({"avengers: doomsday", "fate/extra record", "robert downey jr."}),
            stream_glossary_terms=frozenset({"avengers: doomsday", "fate/extra record", "robert downey jr."}),
        )
        # Misaligned whisper does NOT contain target and garbled ASCII has low similarity to target
        self.assertFalse(
            is_grounded_target(
                "Avengers: Doomsday",
                "คุยเรื่องหนังในการตลาด",
                ctx,
                garbled="Aner being",
                chunk="chunk_13",
            )
        )
        self.assertFalse(
            is_grounded_target(
                "Fate/EXTRA Record",
                "วางแผนอะไรอยู่",
                ctx,
                garbled="exra recค",
                chunk="chunk_86",
            )
        )
        # Close phonetic corruption still passes
        self.assertTrue(
            is_grounded_target(
                "Avengers: Doomsday",
                "พูดถึงหนัง",
                ctx,
                garbled="Avengure Doom Day",
                chunk="chunk_09",
            )
        )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_garbled_collector.py -k test_rejects_phonetically_unrelated_canonical_bleed_from_misaligned_whisper -v`
Expected: FAIL (`AssertionError: True is not false` on `"Aner being"` -> `"Avengers: Doomsday"`).

- [ ] **Step 3: Implement `_has_plausible_ascii_overlap` guard in `lib/process/garbled_grounding.py`**

Add helper `_has_plausible_ascii_overlap(garbled: str, target_clean: str, whisper_segment: str) -> bool`:
- If `not garbled` or `target_clean in (whisper_segment or "").lower()`, return `True`.
- Extract ASCII-alnum `g_ascii = re.sub(r"[^a-z0-9]", "", garbled.lower())` and `t_ascii = re.sub(r"[^a-z0-9]", "", target_clean)`.
- If `len(g_ascii) < 4` or `len(t_ascii) < 4`, return `True`.
- Return `SequenceMatcher(None, g_ascii, t_ascii).ratio() >= 0.35` (or `any(len(tok) >= 4 and tok in t_ascii for tok in re.findall(r"[a-z0-9]+", garbled.lower()))`).
Call it inside `is_grounded_target` before returning `True` on `target_clean in term_pool` when `has_ascii`.

- [ ] **Step 4: Run tests to verify pass**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_garbled_collector.py tests/test_garbled_dictionary_integrity.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/garbled_grounding.py skills/anibon-timestamper-local/tests/test_garbled_collector.py
git commit -m "fix(garbled): block misaligned whisper canonical bleed on unrelated ASCII tokens"
```

---

### Task 5: Real-Data Replay & Live `google/gemma-4-26b-a4b-qat` Verification on `youtube_tVcmeXE_VW0_workspace`

**Files:**
- Read-only target workspace: `/Users/zenithth/youtube_tVcmeXE_VW0_workspace` (chunks, enrichment frames, `livechat/`, `entity_glossary.json`, `garbled_notes.json`)
- Temporary scratch output dir: `tempfile.TemporaryDirectory()` (never overwrite audited `anibon_timestamps.md` / `all_timestamps.txt`)

**Interfaces:**
- Consumes: `detect_signals_for_chunks`, `load_grounding_context`, `is_grounded_target`, `_process_single_recursive_chunk`, `audit_and_sanitize_final_markdown`, live LM Studio endpoint `http://100.115.25.30:1234/v1/chat/completions` with `google/gemma-4-26b-a4b-qat`
- Produces: Verified real-data signal, garbled-grounding, verb-rotation, and live Gemma 4 26B chunk inference outputs on the actual failing chunks (`chunk_23`, `chunk_31`, `chunk_68`, `chunk_86`, `chunk_87`, `chunk_205`, `chunk_207`, `chunk_208`)

- [ ] **Step 1: Verify real-data signal detection & garbled grounding in memory on `~/youtube_tVcmeXE_VW0_workspace`**

Run a one-shot Python verification against `/Users/zenithth/youtube_tVcmeXE_VW0_workspace`:
- Call `detect_signals_for_chunks(ws)` and assert `signals["chunk_86"]["best_file"] is None` (no `Genshin_Impact.md` carryover).
- Load `ws / "garbled_notes.json"` and assert `is_grounded_target` returns `False` for `"Aner being" -> "Avengers: Doomsday"` and `"exra recค" -> "Fate/EXTRA Record"`, while returning `True` for `"Avengure Doom Day" -> "Avengers: Doomsday"`.

- [ ] **Step 2: Run live `google/gemma-4-26b-a4b-qat` inference on real failing chunks (using cached enrichment + real frames)**

Verify `google/gemma-4-26b-a4b-qat` is resident on `100.115.25.30:1234`, then call `_process_single_recursive_chunk` writing into a `tempfile.TemporaryDirectory()` (passing the prior chunk's real `recursive_outputs/chunk_{N-1}.json` state as `current_topic_title` / `rolling_summary` / `all_timestamps[-5:]`) for:
- `chunk_23`: verify output does NOT claim `"จะเล่น Path of Exile ต่อ"`.
- `chunk_31`: verify output names *The Hunt for Gollum*, NOT *The Rings of Power*.
- `chunk_68`: verify output does NOT claim `"ถกประเด็น Blue Archive กับ Project KV"`.
- `chunk_87`: verify output does NOT invent `[Reaction] ชะงักนิ่ง... Google Search`.
- `chunk_205` + `audit_and_sanitize_final_markdown`: verify `"เล่าเบื้องหลัง"` does not appear.
- `chunk_207` and `chunk_208`: verify closing `[Donation]` / `[Ending]` are emitted (`is_continuation: false` or closing stamp present).

- [ ] **Step 3: Run the full existing local test suite**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_sanitizer.py skills/anibon-timestamper-local/tests/test_signal_detector.py skills/anibon-timestamper-local/tests/test_prompts.py skills/anibon-timestamper-local/tests/test_garbled_collector.py tests/test_pass1_full_frames.py -v`
Expected: All tests PASS.
