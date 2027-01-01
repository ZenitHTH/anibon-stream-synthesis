---
name: anibon-timestamper-local
description: Use when generating YouTube timestamps and topic summaries for long livestreams locally on a single GPU (Tesla P100, LM Studio, Ollama), or when pausing, resuming, or checking progress of an active local timestamper worker. For cloud parallel subagents, use anibon-timestamper.
---

# Anibon Timestamper (Local P100 Edition)

## Overview

Single-GPU local pipeline for YouTube timestamps/summaries via Dynamic Recursive Rolling Summary (`--mode recursive`) or `--mode group`, storyboard/LiveChat fusion, and two-pass formatting.

## When to Use

- Local runs (Tesla P100 16GB, Apple Silicon, LM Studio, Ollama, TokenMe) without cloud API costs.
- Cooperative pause/resume/status without killing PID: `skills/anibon-timestamper-local/scripts/control_chunks_local.py`.
- **When NOT to use**: Cloud/frontier parallel subagents -> `anibon-timestamper`.

## Companion Skills

- **`anibon-world-identity` (MANDATORY)**: Verify names, Pokémon (`ชื่อไทย (English Name)`), and lore against `references/*.md`, `atlas_fgo.db`, `pokemon.db`, `garbled_replacements.json`.
- **`anibon-search` / `anibon_wiki` (Cross-Stream & `/llm-wiki`)**: Query `anibon_wiki/scripts/wiki_tool.py search "<YYYY-MM-DD>"` for unlabeled cross-stream callbacks. With `/llm-wiki`, run `acquire_streams.py` -> update `wiki/` -> `wiki_tool.py lint` before archiving.
- **`anibon-livechat-analysis`**, **`whisper-corruption-recovery`**, **`anibon-local-transcription`**: LiveChat/OCR pulses (`mood_555.json`), Whisper loop re-render, local `whisper.cpp` ASR.
- **`masking-royal-news` (ON TRIGGER)**: Mask royal/monarchy/112-royal headers & stamps in `anibon_timestamps.md` and `all_timestamps.txt`.
- **`anibon-local-prompt-fixer` (ON OUTPUT ERRORS)**: Dispatch `anibon-local-prompt-fixer` (`agents/anibon-local-prompt-fixer.md`) to audit `chunk_NN` + `raw_transcript` + `signals.json` + `lm_think_trace.jsonl` and fix Format Rules (`prompts.py`) vs. `MISSING_CONTEXT` vs. `WRONG_CONTEXT`.

## Pipeline Stages

All commands run from plugin root (`anibon-stream-synthesis`). Shared utilities live in `scripts/` and `lib/`; local runners live in `skills/anibon-timestamper-local/scripts/`.

| Stage | Entrypoint / Modules | Role |
|---|---|---|
| **1. Prepare & Chunk** | `scripts/prepare_video.py` | Downloads subtitles, storyboards, chunks (`--keep-silent-chunks`), `--live-chat`, `mood_555.json`. |
| **2. Prep-First Enrichment** | `scripts/enrich_chunks.py`, `lib/process/chunk_enrichment.py` | Pre-caches `enrichment/chunk_NN.json` (tiles, webcam crops, Shazam/audio/whisper) (`--no-enrich` to skip). |
| **2.5 Clean, Pre-Pass Garbled Loop & Glossary** | `lib/process/preclean_loop.py`, `preclean_scanner.py`, `garbled_collector.py`, `audit.py` | Applies dicts, loops `Clean -> UTF-8 Scan -> whisper.cpp -> LLM Resolve -> Dict Sync` (`--preclean-loop` default ON for auto-transcripts; `--no-preclean-loop` skips), then writes `signals.json` + `entity_glossary.json`. |
| **3. Pass 1 Segmentation** | `skills/anibon-timestamper-local/scripts/process_chunks_local.py`, `control_chunks_local.py` | Feeds tiles, webcam sheets, song/transcript/livechat, and World Identity via `lib/chunk/state.py` → `all_timestamps.txt`. |
| **5. Pass 2 Summary & Gates** | `lib/process/summarizer.py`, `byte_cap.py`, `parity_gates.py` | Prunes essential stamps (~40–60), assembles 4–6 parts (`<= 20`L/`<= 3,500B`) → `anibon_timestamps.md`. |
| **5.1 Behavior Scan (opt-in)** | `skills/anibon-timestamper-local/scripts/scan_behaviors.py`, `lib/video/hls_source.py` | Crops `320×320` webcams via `lib/video/chunk_webcam.py` (local or HLS `480p` `231`), logs `presence`/`wardrobe`/`emotion` → `anibon_wiki/raw/behaviors/`. |
| **5.5 Edited VOD Shift** | `scripts/reconcile_edited_stream.py` | Detects YouTube Studio trims via 1000Hz FFT and shifts timestamps. |

**Modes**: `--mode recursive` (default; `SAME_TOPIC` merges; `TOPIC_SHIFT` 1–2 stamps `>=45s` apart) vs `--mode group` (4-chunk groups). Run `--help` for flags.

## Golden-Path Commands

**Pre-Flight Domain & Unknown-Entity Gate (MANDATORY after Step 1)**:
1. Check **stream title** (`info.json`) against `anibon-world-identity/references/` **and** run `python3 lib/process/unknown_entities.py ~/youtube_<VIDEO_ID>_workspace --top 30 --save` (Thai Whisper may transcribe English names phonetically, so `unknown_entities.json` can still read `0`).
2. If unknown games/entities appear -> **STOP** before `enrich_chunks.py` / `process_chunks_local.py`, update `references/<Topic>.md`, `INDEX.md`, `resources/knowledge.json`, and `garbled_replacements.json`.
3. Only then run `enrich_chunks.py` -> `process_chunks_local.py`. For single-game streams, lock non-intro chunks' `allowed_sources` in `signals.json` to that game's reference file.

### 1. Prepare & Chunk (Skip if `chunks/chunk_00.txt` exists)

```bash
python3 scripts/prepare_video.py "https://www.youtube.com/watch?v=<VIDEO_ID>" \
  --workspace ~/youtube_<VIDEO_ID>_workspace --format txt --block 150 --overlap 15 --live-chat
yt-dlp -c --http-chunk-size 10M -N 4 \
  -f "bestvideo[height>=480][height<=720][ext=mp4]+bestaudio[ext=m4a]/135+140/best[height<=720][ext=mp4]/best[ext=mp4]" \
  --merge-output-format mp4 -o ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 "https://www.youtube.com/watch?v=<VIDEO_ID>"
```

> **Note**: Avoid `--extractor-args "youtube:player_client=android"` unless default `yt-dlp` fails (SABR often blocks `android` HTTPS formats). When cookies are required for `>=480p`, save to scratch with `chmod 600`, never echo values, pass `--cookies`, and `rm -f` right after merge. No `detect_signals.py` on `--format txt` (targets `.xml`); let `process_chunks_local.py` build `signals.json` (`--overlap 20` vlogs). Missing captions / ASR loops -> `batch_transcribe_slices.py` + `fix_hallucinations.py` ([`references/troubleshooting.md`](references/troubleshooting.md)). **Media rules**: keep Whisper slices at `48kHz` stereo (`-ar 48000 -ac 2`); download video at **`720p` recommended, `480p` minimum** (avoid `360p`/`-f 18` unless blocked); on `post_live` streams use `-N 8` (see `references/troubleshooting.md`).

### 2. Verify Model Resident in VRAM (MANDATORY)

```bash
curl -s --max-time 8 http://100.115.25.30:1234/api/v1/models | jq '.models[] | select(.loaded_instances | length > 0) | {key, ctx: [.loaded_instances[].config.context_length], parallel: [.loaded_instances[].config.parallel]}'
```

- **Default model**: `google/gemma-4-26b-a4b-qat` (`"context_length": 64000` only — never exceed 64K; CLI `--eval-batch-size 49152 --max-chunk-frames 16`). Fallback on strict 16GB P100 VRAM: `gemma-4-12b-it-qat@q4_k_xl` (`"parallel": 1`, `"context_length": 49152`). Smoke-test `--max-chunks 1` first.
- **Ollama `*:cloud` Trap**: Never use `*:cloud` tags (`HTTP 402`). Payloads, `12b` vs `26b`, TokenMe → [`references/hardware-and-endpoints.md`](references/hardware-and-endpoints.md).

### 3. Run Timestamper / Detached Launch / Pause Control

```bash
# Pre-enrich soundwave audio cues, webcam crops, and Shazam -> audio.cpp -> whisper.cpp (verify-first default):
WHISPER_ENDPOINT="http://100.115.25.30:8082/inference" \
AUDIOCPP_URL="http://100.115.25.30:8080/v1/tasks/run" USE_AUDIOCPP=1 \
python3 -X utf8 scripts/enrich_chunks.py ~/youtube_<VIDEO_ID>_workspace \
  --video-file ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 \
  --audiocpp-url "http://100.115.25.30:8080/v1/tasks/run"

# Foreground (verify-first: storyboard + enrichment + --reaction-verify; add --scan-behaviors for Stage 5.1):
WHISPER_ENDPOINT="http://100.115.25.30:8082/inference" \
AUDIOCPP_URL="http://100.115.25.30:8080/v1/tasks/run" USE_AUDIOCPP=1 \
python3 -X utf8 skills/anibon-timestamper-local/scripts/process_chunks_local.py ~/youtube_<VIDEO_ID>_workspace \
  --endpoint http://100.115.25.30:1234/v1/chat/completions \
  --mode recursive --lang th --reaction-verify \
  --video-file ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 \
  --video-url "https://www.youtube.com/watch?v=<VIDEO_ID>"

# End-to-end launcher (SCAN_BEHAVIORS=1 enables Stage 5.1):
bash skills/anibon-timestamper-local/scripts/launch_local.sh <VIDEO_ID> 100.115.25.30 auto th

# Cooperative pause / status / continue (never kill PID; mid-run knowledge reload: stop -> rm chunk_{K..}.json -> reset current_chunk -> rm .pause):
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace pause
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace status
python3 skills/anibon-timestamper-local/scripts/control_chunks_local.py ~/youtube_<VIDEO_ID>_workspace continue
```

- **Remote Endpoint Guard**: Warm-probe `curl -sS -m 5 http://100.115.25.30:1234/v1/models` first (`resolve_endpoint()` uses a `1.0s` TCP timeout).
- **Knowledge-Gated Exa Search (`--knowledge-gate`)**: Turn-1 unknown detection + Exa `deep` search (`EXA_API_KEY`) → `knowledge_gate_log.jsonl`.

### 4. Pre-Pass Garbled Loop & Stage 5.1 Behavior Scan
Runs `Clean -> Scan -> whisper.cpp -> LLM Resolve -> Dict Sync` **before** Pass 1 (`--preclean-loop` on by default for auto-transcripts; `--no-preclean-loop` skips). The legacy post-Pass-1 garbled pass has been removed. Standalone Stage 5.1 scan (cropped webcams only — never full-frame guesses):

```bash
python3 -X utf8 skills/anibon-timestamper-local/scripts/scan_behaviors.py ~/youtube_<VIDEO_ID>_workspace --write-wiki --rebuild-index
python3 -X utf8 skills/anibon-timestamper-local/scripts/scan_behaviors.py --video-id <VIDEO_ID> --pause-file /tmp/behavior.pause --write-wiki
```

### 5. Mandatory Stage 5 Audit & Gate Re-Run
1. Delegate to `anibon-timestamp-auditor` (`anibon-world-identity`, `masking-royal-news`, [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md)).
2. Sync `anibon_timestamps.md` and `all_timestamps.txt`, then run gates:

```bash
python3 scripts/audit_gaps.py ~/youtube_<VIDEO_ID>_workspace/anibon_timestamps.md --chunks-dir ~/youtube_<VIDEO_ID>_workspace/chunks
python3 scripts/audit_gaps.py ~/youtube_<VIDEO_ID>_workspace/all_timestamps.txt --chunks-dir ~/youtube_<VIDEO_ID>_workspace/chunks
python3 scripts/check_sections.py ~/youtube_<VIDEO_ID>_workspace/anibon_timestamps.md
```

## On-Demand References (Read ONLY When Triggered)

| Trigger / Situation | Reference File |
|---|---|
| VRAM loading, `12b`/`26b`, TokenMe, `config.json`, `--reaction-verify`, behavior scan, pause internals | [`references/hardware-and-endpoints.md`](references/hardware-and-endpoints.md) |
| **Pre-delivery**: LiveChat check, boundary audit, Dual-Track Desync, `reaction_verify_log.json` | [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md) |
| LiveChat/OCR/Whisper fallbacks, `-f 160`, `lm_think_trace.jsonl`, runtime errors (`mmproj`, `88.94s`, Tailscale) | [`references/troubleshooting.md`](references/troubleshooting.md) |
| YouTube emote IDs and mood pulse weights | [`references/anibon_emoji_dictionary.md`](references/anibon_emoji_dictionary.md) |
| Cross-session `anibon_timestamper_state.json` handoff | [`references/timestamper-handoff.md`](references/timestamper-handoff.md) |

## Discipline & Red Flags

**Global Invariants**: Follow `GEMINI.md` (`ปู่โบ๊ต`, anti-guessing, Caveman style, `<= 20` lines/`<= 3,500B` per part, 40–60 stamps, garbled safety, knowledge harvesting).

**Iron Rule**: `NEVER TIME-LOCK TOPICS TO ARBITRARY MINUTE BOUNDARIES`

| Rationalization | Reality | Counter-Measure |
|---|---|---|
| *"Single chunk is faster."* | Emits 35+ micro-stamps. | Use `--mode recursive`. |
| *"Invent `[วิเคราะห์]` tag."* | Breaks parsers. | Remap to `[Talk]`. |
| *"1-prompt whole 3h VOD."* | Degrades attention & recall. | Chunk-by-chunk multimodal + rolling state. |
| *"Custom Python is faster."* | Breaks resume & UTF-8. | Use `process_chunks_local.py` flags. |
| *"Kill PID to pause."* | Risks duplicate PIDs. | `control_chunks_local.py <ws> pause`/`continue`. |
| *"Skip World Identity."* | Hallucinates names. | `anibon-world-identity` + `stage5-audit-checklist.md`. |

**Red Flags — STOP and Reset:**
- Delivering without `anibon-world-identity` + [`references/stage5-audit-checklist.md`](references/stage5-audit-checklist.md), or omitting `[Ending]` / Dual-Track gameplay state.
- Killing `process_chunks_local.py` PID (`kill`/`SIGTERM`), writing `timestamper.log`, or spawning duplicate workers without `ps aux | grep process_chunks_local` first.
- Running before `whisper-corruption-recovery`, forgetting `-X utf8`, or mistaking pre-roll BGM for WatchParty.
- Emitting `>35` stamps (2h VOD), `>6–8` micro-parts, or non-whitelisted tags (`[วิเคราะห์]`, `[เปิดตัว]`).
