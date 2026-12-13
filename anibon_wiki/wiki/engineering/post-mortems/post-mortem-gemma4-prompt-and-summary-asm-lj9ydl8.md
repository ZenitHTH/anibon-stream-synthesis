---
title: "Post-Mortem: Gemma 4 Local Prompting, Visual Signatures & Summary Overhaul (AsM-Lj9yDL8)"
category: "post-mortem"
updated: "2026-12-02"
tags: ["post-mortem", "gemma-4", "prompt-fixer", "visual-signatures", "summarizer", "prune", "asm-lj9ydl8"]
sources: ["[[code-change-visual-signatures-summary-2026-12-02]]", "[[stream-asm-lj9ydl8]]"]
status: "active"
---

# Post-Mortem: Gemma 4 Local Prompting, Visual Signatures & Summary Overhaul (`AsM-Lj9yDL8`)

- **Commits**: `26206a5`, `4f01492`, `deb1790` ([[code-change-visual-signatures-summary-2026-12-02]])
- **Diagnostic Agent Discipline**: `agents/anibon-local-prompt-fixer.md` — [anibon-local-prompt-fixer.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/agents/anibon-local-prompt-fixer.md) (*Core Separation Law*: strictly separating `FORMAT_RULE`, `MISSING_CONTEXT`, and `WRONG_CONTEXT` without polluting general prompt rules with per-game trivia)
- **Touched Modules**: [[prompts-py]], [[process-chunks-local-py]], [[assembly-py]], [[prep-first-full-context-48k]], `lib/process/{prune.py, summarizer.py, summarizer_prompt.py, multimodal.py}`, `lib/download/ytdlp.py`, `lib/process/knowledge/reader.py`

---

## 1. Blurry Storyboards & Gemma 4 Vision Token Sweet Spot (`320x180` -> `960x540`)
- **Symptom**: During the `AsM-Lj9yDL8` simulation (`chunk_173..181`, *Digimon Alysion* -> *Yu-Gi-Oh! Master Duel*), YouTube's native `sb0` sheets (`960x540` total = `320x180` per tile) smeared HUD labels and card/mode banners, leaving `google/gemma-4-12b-qat` unable to read on-screen text reliably.
- **Benchmark (`http://100.115.25.30:1234`, `google/gemma-4-12b-qat`)**:
  - `320x180` → `102` prompt tokens
  - `640x360` → `122` prompt tokens
  - **`960x540` → `238` prompt tokens** (`< TOKENS_PER_IMAGE = 260`, reading `"Ranked Match"` and `"bottom-left corner"` crisply at 9× the pixel area of `320x180`)
  - `1280x720` → `423` prompt tokens (exceeds `260` token budget)
- **Fix**:
  - Added `STORYBOARD_TILE_WIDTH = 960` & `STORYBOARD_TILE_HEIGHT = 540` in [config.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/config.py#L216-L217), upgraded `launch_local.{sh,ps1,bat}` + `ytdlp.py` to prefer `video_720p.mp4` (`height<=720`) and tile `2880x1620` 3×3 sheets (`-q:v 2`), and updated [multimodal.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/multimodal.py) for resolution-independent 3×3 cropping.

---

## 2. Game Misattribution & Poisoned Context (`WRONG_CONTEXT` / `MISSING_CONTEXT`)
- **Symptom**: On Digimon Alysion chunks (`chunk_174..179`), local VLM hallucinated *Fate/Grand Order* / unrelated games because (a) YAML frontmatter on `anibon_wiki` pages consumed top `WI_SNIPPET_LIMIT` budget, (b) `resources/knowledge.json` had an ambiguous `"norma"` → `Zenless_Zone_Zero.md` collision, (c) Yu-Gi-Oh! cards were absent from `knowledge/reader.py`, and (d) no concise top-of-file visual signature existed for instant HUD disambiguation.
- **Fix**:
  - Rolled out single-line `> **Visual Signature:** **Art:** ... | **HUD:** ... | **Trap:** ...` within `<= 1,800` post-frontmatter characters across all playable game files (`72/72 PASS` via [audit_visual_signatures.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/skills/anibon-world-identity/scripts/audit_visual_signatures.py)).
  - Updated `_format_reference_snippet()` ([prompts.py#L49-L65](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py#L49-L65)) to strip YAML frontmatter before slicing, added domain-agnostic `VISUAL SIGNATURE CHECK` ([prompts.py#L725](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py#L725)), removed `"norma"` from [knowledge.json](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/resources/knowledge.json), wired `ygo_cards.db` into [reader.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/knowledge/reader.py), and gated `load_world_identity_context()` low confidence (`< 0.28`) only when `confidence` or `candidates` are provided ([prompts.py#L135-L138](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py#L135-L138)).
- **Simulation Result (`chunk_173..181`)**: Zero FGO hallucinations on Digimon gameplay (`chunk_174..179`), `chunk_173` anchored at `06:31:10`, and clean game-switch break at `chunk_180` (`06:45:15`).

---

## 3. Pass 1 State Drift & Non-Thai BGM False Short-Circuit
- **Symptom**: Pass 1 rolling summaries conflated active on-screen visuals with spoken banter (confusing downstream chunks on game switches), `_resolve_next_topic_title()` overwrote `current_topic_title` even when `is_continuation=True`, and a subsequent `_THAI_WORD_RE` tweak caused `_is_non_thai_bgm_chunk()` to misclassify continuous unspaced Thai utterances (1 regex run < 2) and short `< 8`-char non-song test chunks as BGM.
- **Fix**:
  - Enforced Dual-Track `Screen: <Active Game or Browser/Talk> | Topic: <running thread <45 words>` in [prompts.py#L737](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py#L737).
  - Locked `current_topic_title` on `is_continuation=True` in `_resolve_next_topic_title()` ([recursive.py#L233-L241](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L233-L241)).
  - Restored `not has_song and len(combined) < 8 -> False` and accepted either `>= 2` Thai runs or `>= 8` contiguous Thai run chars in `_is_non_thai_bgm_chunk()` ([recursive.py#L447-L460](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py#L447-L460)).

---

## 4. Pass 2 Pruner Bottleneck (`174.0s` -> `46.3s`) & Summarizer Overhaul (`39.3s`)
- **Symptom**:
  - Asking local Gemma 4 in `prune.py` to copy verbatim Thai timestamp strings consumed `6,926` prompt + `1,307` completion tokens (**`174.0s`**) and dropped real game transitions (`06:49:47` White Forest, `07:10:53` 7 UR, `07:14:35` 4× Zeus).
  - Asking `summarizer_prompt.py` for uniform `4–18` line quotas split single games or produced generic/hallucinated headers (*GTA 6*, *เล่าเรื่องทั่วไป*), while `_render_summarized_parts` risked dropping leading `[Intro]` lines.
- **Fix**:
  - **Index-Based Pruning ([prune.py#L64-L147](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prune.py#L64-L147))**: Switched prompt/parser to `[001]..[NNN]` indices (keeping legacy verbatim fallback), added `[Intro]` to `_MILESTONE_TAGS`, and added `_score_gap_candidate()` ([prune.py#L24-L29](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prune.py#L24-L29)) prioritizing `[Gameplay]/[Gacha]/[Talk]` over `[Reaction]` when filling `>10m` gaps.
  - **Activity-Period Summarizer ([summarizer_prompt.py#L26-L62](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/summarizer_prompt.py#L26-L62), [summarizer.py#L114-L131](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/summarizer.py#L114-L131))**: Replaced line-count quotas with Activity-Period + Hard Break rules (`<= 20` lines cap), moved `"เตรียมสลับไปเล่น <Game B>"` transitions cleanly, and clamped `idx == 0` `start_sec = 0` to preserve leading stamps.
- **Live Verification (`AsM-Lj9yDL8`, `205` raw stamps)**: `prune_essential()` kept **`72/205` in `46.3s`** (`3.75×` speedup vs `174.0s`), and `run_local_summarizer_pass()` emitted **`6` clean Parts in `39.3s`** (`P1 10L`, `P2 20L`, `P3 11L`, `P4 14L`, `P5 5L`, `P6 12L` combining Digimon + Yu-Gi-Oh! + `[Ending]`). *(Minor residual observed: `06:31:10` opening Digimon line stayed at tail of `P5` while `P6` began at `06:36:36`.)*
