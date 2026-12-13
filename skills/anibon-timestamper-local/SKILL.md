---
name: anibon-timestamper-local
description: Use when generating YouTube timestamps and topic summaries for long livestreams locally on a single GPU (Tesla P100, LM Studio, Ollama), or when pausing, resuming, or checking progress of an active local timestamper worker. For cloud parallel subagents, use anibon-timestamper.
---

# Anibon Timestamper (Local P100 Edition)

## Overview

Single-GPU local pipeline for generating YouTube timestamps and summaries from long livestreams via Dynamic Recursive Rolling Summary (`--mode recursive`) or group batching (`--mode group`), storyboard/LiveChat fusion, and two-pass YouTube comment formatting.

## When to Use

- Processing livestreams locally (Tesla P100 16GB, Apple Silicon, LM Studio, Ollama, TokenMe) without cloud API costs.
- Pausing, holding, resuming, or inspecting an active local worker cleanly without killing its PID: use `skills/anibon-timestamper-local/scripts/control_chunks_local.py`.
- **When NOT to use**: For cloud/frontier parallel subagents (Claude, Gemini Pro), use `anibon-timestamper`.

## Companion Skills

- **`anibon-world-identity` (MANDATORY)**: Verify names, Pokémon (`ชื่อไทย (English Name)`), and lore against `references/*.md`, `atlas_fgo.db`, `pokemon.db`, `garbled_replacements.json`.
- **`anibon-search` / `anibon_wiki` (Cross-Stream Grounding & `/llm-wiki`)**: Query `anibon_wiki/scripts/wiki_tool.py search "<YYYY-MM-DD>"` when resolving unlabeled cross-stream callbacks. When paired with `/llm-wiki`, run `anibon_wiki/scripts/acquire_streams.py` -> update `wiki/sources/` + category pages + `wiki/index.md`/`overview.md`/`log.md` -> `wiki_tool.py lint` (pure Markdown, no InfraNodus required), then feed resolved context back to refine final timestamps before archiving.
- **`anibon-livechat-analysis`**, **`whisper-corruption-recovery`**, **`anibon-local-transcription`**: LiveChat/OCR pulses (`mood_555.json`), Whisper loop re-render, local `whisper.cpp` ASR.
- **`masking-royal-news` (ON TRIGGER)**: When royals/monarchy/112-royal context appears, mask timestamps & headers in `anibon_timestamps.md` and `all_timestamps.txt`.
- **`anibon-local-prompt-fixer` (Subagent — ON OUTPUT ERRORS)**: When local outputs show format drift, wrong summaries, or hallucinated names, dispatch `anibon-local-prompt-fixer` (`agents/anibon-local-prompt-fixer.md`) to audit `chunk_NN` + `raw_transcript` + `signals.json` + `lm_think_trace.jsonl` and fix Format Rules (`prompts.py`) vs. Missing Context (`MISSING_CONTEXT`) vs. Wrong/Poisoned Context Injection (`WRONG_CONTEXT`) in one verified pass.

## Pipeline Stages

All commands run from plugin root (`anibon-stream-synthesis`). Shared utilities live in `scripts/` and `lib/`; local runners live in `skills/anibon-timestamper-local/scripts/`.

| Stage | Entrypoint / Modules | Role |
|---|---|---|
| **1. Prepare & Chunk** | `scripts/prepare_video.py` | Downloads subtitles, storyboards, chunks (`--keep-silent-chunks`), aligns `--live-chat`, writes `mood_555.json`. |
| **2. Prep-First Enrichment** | `scripts/enrich_chunks.py`, `lib/process/chunk_enrichment.py`, `chunk_storyboard_prep.py` | Pre-caches `enrichment/chunk_NN.json` (screen tiles, webcam peak/silence crops, Shazam -> `audio.cpp` -> `whisper.cpp`) before Pass 1 via `process_chunks_local.py` (`--no-enrich` to skip). |
| **2.5 Clean & Glossary** | `lib/process/audit.py`, `lib/process/knowledge/` | Applies `garbled_replacements.json` + `default_mappings.json`, writes `signals.json` + `entity_glossary.json`. |
| **3. Pass 1 Segmentation** | `skills/anibon-timestamper-local/scripts/process_chunks_local.py`, `control_chunks_local.py`, `scripts/validate_mood.py` | Feeds untrimmed screen tiles, webcam sheets, song speech, full transcript/livechat, and World Identity via `lib/chunk/state.py` / `pause.py` → `all_timestamps.txt`. |
| **4. Garbled Collector** | `lib/process/garbled_collector.py`, `scripts/whisper_dispatcher.py` | Slices `garbled_notes_raw/` via `whisper.cpp`, updates `garbled_replacements.json`, cleans `all_timestamps.txt` & `chunks/`. |
| **5. Pass 2 Summary & Gates** | `lib/process/summarizer.py`, `byte_cap.py`, `parity_gates.py` | Prunes essential stamps (~40–60), assembles 4–6 parts (`<= 20` lines/part), runs glossary/gap/section gates → `anibon_timestamps.md` (`--post-reaction-verify` opt-in). |
| **5.5 Edited VOD Shift** | `scripts/reconcile_edited_stream.py` | Detects YouTube Studio trims via 1000Hz FFT and shifts timestamps. |

**Modes**: `--mode recursive` (default; `SAME_TOPIC` merges; `TOPIC_SHIFT` 1–2 stamps `>=45s` apart) vs `--mode group` (4-chunk groups). Run `--help` for flags.

## Golden-Path Commands

**Pre-Flight Domain & Unknown-Entity Gate (MANDATORY after Step 1)**:
1. Always check the **stream title** (`info.json` / `yt-dlp --dump-json`) against `anibon-world-identity/references/` **and** run `python3 lib/process/unknown_entities.py ~/youtube_<VIDEO_ID>_workspace --top 30 --save` after `prepare_video.py` (Thai Whisper fallback transcribes English game/DLC names phonetically into Thai, so `unknown_entities.json` can read `0` even when a title game/DLC is missing).
2. If unknown game/entity/person terms appear -> **STOP** before `enrich_chunks.py` / `process_chunks_local.py`, research & update `skills/anibon-world-identity/references/<Topic>.md`, `INDEX.md`, and `resources/knowledge.json` (plus `garbled_replacements.json` for ASR garbles).
3. Only then run `enrich_chunks.py` -> `process_chunks_local.py`. For single-game streams, inspect `<workspace>/signals.json` and lock non-intro chunks' `allowed_sources` to that game's reference file.

### 1. Prepare & Chunk (Skip if `chunks/chunk_00.txt` exists)

```bash
python3 scripts/prepare_video.py "https://www.youtube.com/watch?v=<VIDEO_ID>" \
  --workspace ~/youtube_<VIDEO_ID>_workspace --format txt --block 150 --overlap 15 --live-chat
yt-dlp -f "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/18/best[ext=mp4]" \
  --merge-output-format mp4 -o ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 "https://www.youtube.com/watch?v=<VIDEO_ID>"
```

> **Note**: Avoid forcing `--extractor-args "youtube:player_client=android"` unless default `yt-dlp` (`tv`/`visionos` + `deno`) fails; YouTube SABR-only experiments frequently block `android` HTTPS formats (`Requested format is not available`).

> **No `detect_signals.py` on `--format txt`**: Targets `.xml` (`chunks_processed: 0`); let `process_chunks_local.py` build `signals.json` (`--overlap 20` vlogs). If YouTube lacks captions or ASR loops, run `batch_transcribe_slices.py` + `fix_hallucinations.py` ([`references/troubleshooting.md`](references/troubleshooting.md)).

### 2. Verify Model Resident in VRAM (MANDATORY)

```bash
curl -s --max-time 8 http://100.115.25.30:1234/api/v1/models | jq '.models[] | select(.loaded_instances | length > 0) | .key'
```

- **Default model**: `gemma-4-12b-it-qat@q4_k_xl` (`"parallel": 1`, `"context_length": 49152` — 2× headroom over peak ~24k tokens, `"eval_batch_size": 49152`). Sends full transcript, livechat, World Identity, and storyboard + webcam frames untrimmed. Smoke-test `--max-chunks 1` first.
- **Ollama `*:cloud` Trap**: Never use Ollama `*:cloud` tags (`HTTP 402` blackout loop). If LM Studio (`100.115.25.30:1234`) is down, ask user to start it. Load payloads, `12b` vs `26b`, TokenMe → [`references/hardware-and-endpoints.md`](references/hardware-and-endpoints.md).

### 3. Run Timestamper / Detached Launch / Pause Control

```bash
# Pre-enrich soundwave audio cues, webcam crops, and Shazam -> audio.cpp -> whisper.cpp (verify-first default):
WHISPER_ENDPOINT="http://100.115.25.30:8082/inference" \
AUDIOCPP_URL="http://100.115.25.30:8080/v1/tasks/run" USE_AUDIOCPP=1 \
python3 -X utf8 scripts/enrich_chunks.py ~/youtube_<VIDEO_ID>_workspace \
  --video-file ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 \
  --audiocpp-url "http://100.115.25.30:8080/v1/tasks/run"

# Foreground (verify-first default: storyboard + cached enrichment + --reaction-verify on local video_720p.mp4):
WHISPER_ENDPOINT="http://100.115.25.30:8082/inference" \
AUDIOCPP_URL="http://100.115.25.30:8080/v1/tasks/run" USE_AUDIOCPP=1 \
python3 -X utf8 skills/anibon-timestamper-local/scripts/process_chunks_local.py ~/youtube_<VIDEO_ID>_workspace \
  --mode recursive --lang th --reaction-verify \
  --video-file ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 \
  --video-url "https://www.youtube.com/watch?v=<VIDEO_ID>"

# End-to-end launcher (accepts <VIDEO_ID>, URL, or workspace; scans yt-dlp player_client; runs prepare -> process -> gates):
bash skills/anibon-timestamper-local/scripts/launch_local.sh <VIDEO_ID> 100.115.25.30 auto th

# Cooperative pause / status / continue (NEVER kill/SIGTERM worker PID or write timestamper.log):
# NOTE: On user `pause`, ALWAYS run `control_chunks_local.py <ws> pause` (NEVER `manage_task kill`).
# `pause` holds the active PID asleep; when reloading `knowledge.json` mid-run, stop the paused task first,
# and if re-running only gameplay from chunk K onward, remove `recursive_outputs/chunk_{K..}.json`, reset `anibon_timestamper_state.json` `current_chunk` to K (keeping `0..K-1`), and remove `.pause` before relaunching.
# On `pause`, also cancel any pending `schedule` progress timer (keep the worker task alive).
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace pause
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace status
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace continue
```

- **Knowledge-Gated Exa Search (`--knowledge-gate`)**: Enables closed-world Turn-1 unknown-entity detection (`visual_context` + `unknown_words`), batched 4-part Exa `deep` search (`EXA_API_KEY` from env or `~/.zshrc`), and Turn-2 retry (`max_tokens >= 8192`). Logs full Turn-1/Exa/Turn-2 trace to `<workspace>/knowledge_gate_log.jsonl` and low/medium items to `<workspace>/pending_unknowns.json`; permanent `skills/anibon-world-identity/references/*.md` updates remain **manual** (never auto-written from Exa).

### 4. Garbled Collector (Automatic Pre-Pass 2 / Post-Pass 1)

Runs `whisper.cpp` on `<workspace>/garbled_notes_raw/` automatically after Pass 1 / before Pass 2 summarization (`--video-url` enables on-the-fly stream slicing; `--no-garbled-collector` skips).

### 5. Mandatory Stage 5 Audit & Gate Re-Run

1. Invoke `anibon-world-identity` (plus `masking-royal-news` if royal/monarchy/112-royal signals appear) AND read [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md) before delivering any timestamp file.
2. After any manual Stage 5 edit, sync **both** `anibon_timestamps.md` and `all_timestamps.txt` and re-run plugin-root gates:

```bash
python3 scripts/audit_gaps.py ~/youtube_<VIDEO_ID>_workspace/anibon_timestamps.md --chunks-dir ~/youtube_<VIDEO_ID>_workspace/chunks
python3 scripts/audit_gaps.py ~/youtube_<VIDEO_ID>_workspace/all_timestamps.txt --chunks-dir ~/youtube_<VIDEO_ID>_workspace/chunks
python3 scripts/check_sections.py ~/youtube_<VIDEO_ID>_workspace/anibon_timestamps.md
```

## On-Demand References (Read ONLY When Triggered)

| Trigger / Situation | Reference File |
|---|---|
| Loading LM Studio VRAM, `12b` vs `26b` benchmark, TokenMe remote API (`HTTP 400`, 8-image cap), `config.json`/env overrides, `--eval-batch-size` frame math, `--reaction-verify` triggers/mid-stream switch, Windows commands, pause checkpoint internals | [`references/hardware-and-endpoints.md`](references/hardware-and-endpoints.md) |
| **Mandatory before final delivery**: LiveChat `[t-30s, t+90s]` cross-check, full-stream timing/boundary rewind, Dual-Track Desync, conciseness/verb saturation (`<=20%`, `วิพากษ์`), FGO/Tokusatsu/Yuri traps, `reaction_verify_log.json`, knowledge harvesting | [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md) |
| Manual LiveChat/OCR/Whisper/garbled fallbacks, workspace backup, missing storyboards (`-f 160`), cache wipe, `lm_think_trace.jsonl` / `analyze_lm_think.py` probing, runtime errors (`mmproj`, `88.94s`, `call_local`, Tailscale) | [`references/troubleshooting.md`](references/troubleshooting.md) |
| Channel-exclusive YouTube emote IDs (`:_CunnyBoat:`, `:_BoatSOM:`, etc.) and mood pulse weights | [`references/anibon_emoji_dictionary.md`](references/anibon_emoji_dictionary.md) |
| Saving/resuming `anibon_timestamper_state.json` across fresh sessions on context exhaustion (load *after* this skill) | [`references/timestamper-handoff.md`](references/timestamper-handoff.md) |

## Discipline & Red Flags

**Global Invariants**: Follow `GEMINI.md` (`ปู่โบ๊ต`, anti-guessing, Caveman style, 15–20 lines/part max 25, 40–60 stamps, garbled safety, knowledge harvesting).

**Iron Rule**: `NEVER TIME-LOCK TOPICS TO ARBITRARY MINUTE BOUNDARIES`

| Rationalization | Reality | Counter-Measure |
|---|---|---|
| *"Single chunk is faster."* | Emits 35+ micro-stamps. | Use `--mode recursive`. |
| *"Invent `[วิเคราะห์]` tag."* | Breaks parsers. | Remap to `[Talk]`. |
| *"1-prompt whole 3h VOD."* | Degrades attention & recall. | Chunk-by-chunk multimodal + rolling state. |
| *"Custom Python is faster."* | Breaks resume & UTF-8. | Use `process_chunks_local.py` flags. |
| *"Kill PID to pause."* | Risks duplicate PIDs. | `control_chunks_local.py <ws> pause` / `continue` (`--timeout 0`). |
| *"Skip World Identity."* | Hallucinates names. | Run `anibon-world-identity` + `stage5-audit-checklist.md`. |

**Red Flags — STOP and Reset:**
- Delivering timestamps without completing `anibon-world-identity` and [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md).
- Killing `process_chunks_local.py` PID (`kill`, `SIGTERM`, `Ctrl-C`) or writing `timestamper.log` instead of calling `control_chunks_local.py`.
- Spawning a second `process_chunks_local.py` while a paused worker task is still alive on the same workspace.
- Launching `process_chunks_local.py` after canceling a task without checking `ps aux | grep process_chunks_local` first (an orphaned worker causes duplicate chunk runs and duplicate entries in `knowledge_gate_log.jsonl`).
- Running timestamper before `whisper-corruption-recovery`, or forgetting `-X utf8`.
- Emitting `>35` stamps for a 2h stream, `>6–8` micro-parts, or non-whitelisted tags (`[วิเคราะห์]`, `[เปิดตัว]`).
- Omitting `[Ending]`, hallucinating unstated next-stream schedules, or mistaking pre-roll waiting BGM for an anime watchparty.
- Swallowing running gameplay state during a long talk tangent (Dual-Track Desync) or running suspect-only checks without auditing chunk tails/boundaries.
