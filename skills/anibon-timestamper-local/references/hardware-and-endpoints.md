# Hardware, Endpoints & Runtime Tuning Reference

Load this reference when provisioning LM Studio / remote APIs, sizing VRAM on 16GB GPUs, tuning multimodal/webcam reaction flags, overriding `config.json`, running on Windows, or inspecting pause mechanics.

## 1. LM Studio Model Loading & Shared-Host VRAM Sizing

`/v1/models` lists models on disk, not those resident in VRAM. If inference starts without an active loaded model, calls time out after 60s or return `"Model is unloaded."`. Check resident models first:

```bash
curl -s --max-time 8 http://100.115.25.30:1234/api/v1/models | jq '.models[] | select(.loaded_instances | length > 0) | {key, ctx: [.loaded_instances[].config.context_length], parallel: [.loaded_instances[].config.parallel]}'
```

> **Resident Context Guard (`262144` Hang Trap) & Duplicate `:2` Instance Guard**: Even after a desktop wake or auto-JIT reload, LM Studio may silently keep `"context_length": 262144`, spilling KV cache out of P100 16GB VRAM and hanging multimodal chunks (e.g. `chunk_04`). Conversely on resume, a short `--max-time 8` curl can return empty while the host is busy; blindly calling `POST /api/v1/models/load` then spawns a duplicate `:2` instance (`gemma-4-12b-it-qat@q4_k_xl:2`) doubling VRAM/RAM. Always check HTTP 200 + retry once before calling `/models/load`, verify single resident `ctx <= 65536`, and immediately `POST /api/v1/models/unload` with `{"instance_id": "<key>:2"}` if a `:2` copy appears.

> **Pause-Before-Reload Guard (Zero-Race Recovery)**: Never call `POST /api/v1/models/unload` + `/models/load` while an active `process_chunks_local.py` worker is running/retrying — a worker request arriving during the unload gap triggers LM Studio JIT auto-load at `context_length: 262144, parallel: 4`, while `/models/load` simultaneously spawns a duplicate `:2` instance (`"you call 2 model"`). Always run `control_chunks_local.py <ws> pause` first (wait for `[pause] Paused safely`), then `/models/unload` → `/models/load` (`49152`, `parallel: 1`) → verify single resident instance via `GET /api/v1/models` → `control_chunks_local.py <ws> continue`.

> **LM Studio Unreachable vs. Ollama `*:cloud` Trap**: If `100.115.25.30:1234` refuses or times out, check Tailscale status (an empty 5–8s probe reply can be UDP wake-up — retry once if `active`). If the desktop host is idle, ask the user to start LM Studio before falling back. **Never** point `process_chunks_local.py` at local Ollama `*:cloud` tags (e.g. `gemma4:cloud`): `HTTP 402: Payment Required` forces `lib/common/lmstudio.py` into blackout-recovery retries.

Load payload (`POST http://100.115.25.30:1234/api/v1/models/load`):

```json
{
  "model": "gemma-4-12b-it-qat@q4_k_xl",
  "parallel": 1,
  "context_length": 49152,
  "eval_batch_size": 1024,
  "flash_attention": true,
  "offload_kv_cache_to_gpu": false
}
```

- **2× Context Headroom Rule (`"context_length": 49152`, `"parallel": 1` — CRITICAL ANTI-HALLUCINATION)**: In Full-Context Prep-First mode (untrimmed transcript lines + full LiveChat + full World Identity + up to 24 storyboard frames + webcam peak/silence sheets + 4,096 output tokens), peak per-chunk token usage reaches `~20,000–24,500` tokens (average `~13,400`). Running at `24576` fills `81–98%` of the context window ("ปริ่มขอบ") and causes attention degradation and hallucinations. **Always double (`× 2`) the peak requirement to `"context_length": 49152` (48K, or `65536` / 64K)** with `"parallel": 1`, `"flash_attention": true`, and `"offload_kv_cache_to_gpu": false`. Because Gemma 4 12B uses Sliding Window Attention (SWA) on alternating layers, `49152` at `"parallel": 1` fits comfortably inside P100 16GB VRAM.
- **Verified 16GB Tesla P100 Full-Context Profile**: `gemma-4-12b-it-qat@q4_k_xl`, `"parallel": 1`, `"context_length": 49152`, `"context_checkpoints": 0`, `"eval_batch_size": 1024`, `"physical_batch_size": 1120`, `"offload_kv_cache_to_gpu": false` with CLI `--eval-batch-size 49152 --max-chunk-frames 24`.
- **Saved Human-Tuned P100 `google/gemma-4-26b-a4b-qat` 131K + MTP Profile (2026-12-29; unspecified = default)**:
  - `context_length: 131072`, `eval_batch_size: 2048`, `physical_batch_size: 1120`, `num_experts: 8`, `offload_kv_cache_to_gpu: true`
  - UI-only fields: `GPU offload: 22/30`, `CPU Thread Pool: 12/12`, `Unified KV Cache: on`, `Force MoE weights onto CPU: 8/30`, `K/V Cache Quant: Q4_0 / Q4_0`
  - MTP: `on` — `Mtp Gemma 4 26B A4B Instruct Q8_0`, `Max draft: 3`
- **Verified P100 `google/gemma-4-26b-a4b-qat` MoE Load Payload (REST API, 64K safe)** (`~174s` cold load, single resident instance, `~13.1 GB` VRAM with UI slider `7`):
  ```json
  {
    "model": "google/gemma-4-26b-a4b-qat",
    "parallel": 1,
    "context_length": 64000,
    "eval_batch_size": 2048,
    "physical_batch_size": 1120,
    "context_checkpoints": 0,
    "flash_attention": true,
    "offload_kv_cache_to_gpu": true,
    "num_experts": 8
  }
  ```
  - **UI-Only Slider Guard**: `"Number of layers for which to force MoE weights onto CPU (0-30)"` is **not** exposed by LM Studio's REST API (`7` ≈ `13.1 GB` VRAM on P100). If LM Studio already has a user-loaded instance (e.g. `google/gemma-4-26b-a4b`), **do not silently unload/reload it** (which can reset the UI slider) — ask first or smoke-test `--max-chunks 1` on the resident instance.
- Always smoke-test with `--max-chunks 1` before launching a 50+ chunk run.

## 1.5 Manual `signals.json` Locking Schema

When locking non-intro chunks to one reference file after the Pre-Flight Gate, **always derive from `detect_signals_for_chunks(ws)`** preserving **all 9 native keys**: `start_sec`, `primary_topic`, `best_file`, `confidence`, `candidates`, `special_keywords`, `standing_keywords`, `matched_keywords`, and `weighted_files`.
- **Two Failure Modes Avoided**:
  1. `matched_keywords` must remain `{keyword: {"count": int, "kind": str}}` (never `{file: [keywords]}`), or `detector.py:748` (`_is_tokusatsu_domain`) crashes with `AttributeError: 'list' object has no attribute 'get'`.
  2. Omitting `best_file`, `primary_topic`, and `confidence` causes `get_domain_guidance()` to silently return `tags=[], block_len=0` (dropping `[WatchParty]` / domain rules).
- **Pre-Launch Gate**: Verify both `get_domain_guidance(locked[ck])` (`block_len > 0` for domain streams) and `extract_entity_glossary(locked, wid)` before launching, and **omit `--lock-topic`** so `process_chunks_local.py` does not overwrite your locked `signals.json`.

## 2. Model Selection Benchmark (Tesla P100 16GB)

Controlled A/B across 5 multimodal chunks (`22.5 min`, 25 Storyboard keyframes, LiveChat + `entity_glossary.json`, `--eval-batch-size 8192 --max-chunk-frames 6`):

| Metric / Dimension | `gemma-4-12b-it-qat@q4_k_xl` (Default) | `gemma-4-26b-a4b-it@q2_k_xl` |
|---|---|---|
| Architecture & Quant | 12B Dense, Q4_K_XL (QAT, 4 bpw) | 26B Total / 4B Active MoE, Q2_K_XL (2 bpw) |
| GGUF File Size | `6.93 GB` (`6,925,879,040` B) | `12.84 GB` (`12,838,138,581` B) |
| P100 VRAM Headroom | Safe at `context_length: 24576` (`90.50s` cold load) | OOM/drops at `24576` (`12.84 GB` + `mmproj` + KV > `14.5 GB`); requires `<= 16384` (`209.11s` load) |
| 5-Chunk + Pass 2 Wall Time | `293.24s` (`~48.9s` / call) | `172.89s` (`~28.8s` / call, 1.70× faster) |
| Pass 1 Topic Recall | **10 stamps** — `4/5` chunks detect `is_continuation: false` shifts | **7 stamps** — locks `is_continuation: true` across chunks `01`–`04`, drops 3 sub-topics |
| Proper Noun Retention | Retains `มาซึากะดันโจ` (`00:15:12`), `มาโฮโย` IMAX (`00:19:44`) | Collapses `มาโฮโย` to generic `"การรอชมอนิเมะในโรง IMAX"`; fixes `"Cero Nightman"` → `"Chaos Zero Nightmare"` |
| Pass 2 Summarizer & Gates | Occasional heuristic part fallback (`⚠️ Header appears truncated`); **0** verb warnings | Clean JSON headers, but over-splits 6 stamps into 3 micro-parts (`3L, 2L, 1L`) and repeats `"เม้าท์มอย"` (`>20%`) |

**Verified Human-Tuned P100 16GB Context Ceilings (LM Studio / `llama.cpp`, `q4_0` KV cache, `offload_kv_cache_to_gpu: false`, `opencode` text harness):**

| Model Preset | Tuned Context | Best Fit |
|---|---:|---|
| `gemma-4-26b-a4b@q4` (`google/gemma-4-26b-a4b-qat`) | **`65536`** | Best overall default (quality + 4B active MoE speed) |
| `gemma-4-26b-a4b-it@q2_k_xl` | **`92628`** | Mid-long text/coding context (64K–90K); note Q2 trade-offs above |
| `gemma-4-12b` (`google/gemma-4-12b-qat`) | **`262144`** | Max context (>90K multi-file sessions, no Q2 loss) |

*(For multimodal `anibon-timestamper-local` runs with `mmproj` + 16–24 frames loaded, keep `"parallel": 1` and allow extra VRAM headroom.)*

**Decision Rules:**
1. Prefer `google/gemma-4-26b-a4b-qat` (`context_length: 64000`–`65536` — never exceed `65536`; CLI `--eval-batch-size 49152 --max-chunk-frames 16`): faster MoE QAT run verified on `3jh5Iyfq5LQ` (`211` calls, `2.61M` prompt tok, `0` errors).
2. Fallback to `gemma-4-12b-it-qat@q4_k_xl` (`google/gemma-4-12b-qat`) on strict 16GB P100 VRAM when `26b-a4b-qat` cannot hold `64000` ctx (supports up to `262144` text-only with `q4_0` KV; use `49152` with `parallel: 1` for Anibon 2× headroom).
3. When using legacy `gemma-4-26b-a4b-it@q2_k_xl`, text-only (`opencode`, `q4_0` KV) fits up to `92628`, whereas multimodal vision runs on 16GB VRAM should cap lower (`<= 16384` without `q4_0` KV headroom tuning) and audit for swallowed sub-topics caused by sticky `is_continuation: true`.

## 3. Remote / TokenMe Endpoints & Config Overrides

- **Endpoint Auto-Probe**: `lib/common/lmstudio.py` (`resolve_endpoint()`) probes `http://100.115.25.30:1234` (1.0s TCP socket) and automatically falls back to `http://127.0.0.1:1234` when unreachable.
- **TokenMe & OpenAI-Compatible Remotes**: Target `--endpoint https://api.tokenme.limited/api/v1/chat/completions` (or `api.tokenme.limited`) with `TOKENME_API_KEY` / `LM_API_KEY` or `--api-key`:
  - **Max 8 Images**: Remote endpoints enforce `<= 8` images/request. Pass `--max-chunk-frames 8` (runner also auto-subsamples `<= 8` for TokenMe URLs).
  - **Case-Sensitive Model IDs**: Slugs are strictly case-sensitive (`google/gemma-4-31b-it`; `31B` returns HTTP 400 `Model not found`). Query `GET /api/v1/models` on 400 errors.
  - **HTTPS Recovery & Routing**: `_wait_for_network_recovery` resolves implicit port `443` (`https://`) and `80` (`http://`) before `1234`. Both `/v1/chat/completions` and `/api/v1/chat/completions` route automatically with `Authorization: Bearer <KEY>` and browser `User-Agent` (Cloudflare WAF code 1010 bypass). Vision uses base64 `image_url` payloads.
- **Configuration (`config.json` & `--config`)**: Numeric defaults, timeouts, temperatures, pruning bounds, and multimodal settings live in `skills/anibon-timestamper-local/config.json` and load via `lib/common/config.py` (zero dependencies). Keep secrets in gitignored `.env`. Override per run via `--config /path/to/config.json` (`--env-file` alias) or env vars (`ANIBON_CHUNK_MAX_TOKENS`, `ANIBON_TEMPERATURE`, etc.).

## 3.5 Remote `audio.cpp` & `whisper.cpp` Servers (P100 Host)

- **`audio.cpp` (`100.115.25.30:8080`)**: Set `AUDIOCPP_URL="http://100.115.25.30:8080/v1/tasks/run"` and `USE_AUDIOCPP=1` (or pass `--audiocpp-url` to `scripts/enrich_chunks.py`).
- **`whisper.cpp` (`100.115.25.30:8082`)**: Set `WHISPER_ENDPOINT="http://100.115.25.30:8082/inference"` for both `enrich_chunks.py` and Stage 3 `whisper_dispatcher.py`.
- **Separate-GPU Rule (Do NOT Unload LM Studio)**: On `100.115.25.30`, **`lm-studio` (`:1234`) and `whisper.cpp` (`:8082`) run on separate GPUs** — **do NOT** unload the LM Studio model before running `whisper.cpp`. Only P100 jobs (`enrich_chunks`, `process_chunks_local`, `summarizer`, `scan_behaviors`) must never overlap with each other.
- **Crash / Reachability Check**: Probe `GET http://100.115.25.30:8082/` and test one `audio_slices/cluster_*.wav` via `curl -F file=@...` if Stage 3 logs curl exit `56`/`28`. If `8082` remains down, omit `WHISPER_ENDPOINT` to fall back to local `whisper-cli` (`ggml-large-v3-turbo.bin`).

## 4. Multimodal Storyboard Tuning (`--multimodal-chunks`)

Storyboard keyframe sampling is enabled by default (`"multimodal_chunks": true`). Key tuning flags:

```bash
# Tune adaptive frame budget & sensitivity:
python3 skills/anibon-timestamper-local/scripts/process_chunks_local.py ~/youtube_<VIDEO_ID>_workspace \
  --eval-batch-size 12288 --max-chunk-frames 16 --scene-delta-threshold 0.06

# Fixed frame spacing (disable scene deduplication) or text-only opt-out:
python3 skills/anibon-timestamper-local/scripts/process_chunks_local.py ~/youtube_<VIDEO_ID>_workspace --no-scene-dedup --max-chunk-frames 12
python3 skills/anibon-timestamper-local/scripts/process_chunks_local.py ~/youtube_<VIDEO_ID>_workspace --no-multimodal
```

- **Token Budget vs. LM Studio Physical Batch (CRITICAL)**: LM Studio load payload `"eval_batch_size": 1024` is `llama.cpp`'s physical prefill batch size, whereas CLI `--eval-batch-size` sets the **combined text + image token budget** in `compute_frame_budget()` (`avail = eval_batch_size - text_tokens`, `260` tokens/frame). With `--live-chat` + World Identity active, `text_tokens` runs `~5,100–6,500`, so passing `--eval-batch-size 1024` or `4096` starves `avail` to `0` and clamps every chunk to **1 frame**. `config.json` defaults `"eval_batch_size"` to `16384` (and `"scene_delta_threshold": 0.12`); use `8192` (`--max-chunk-frames 6`) or `12288`/`16384` (`--max-chunk-frames 16` at `context_length >= 24576`).
- **Adaptive Selector (`scene_dedup=True`)**: Drops static talking-head screens to 1–2 frames; scales dynamic scenes up to `--max-chunk-frames` (16); pins frames on Thai deictic cues (`"ดูอันนี้"`, `"ในจอ"`, `"ตรงนี้"`, `"[?]"`); caches 16×9 432-byte RGB sidecars (`tile_XXXXXX.rgb`) alongside `.jpg` tiles.
- **`--no-resume` Clean Slate**: Automatically unlinks stale `recursive_outputs/chunk_*.json` files and clears any leftover `.pause` marker. Pass `--byte-cap` only when splitting sections under 3,500 bytes for single-comment YouTube pasting.

## 5. Webcam Reaction Gating & Mid-Stream Switch (`--reaction-verify`)

- **Verify-First Default**: Always run pre-chunk `scripts/enrich_chunks.py` + `--reaction-verify` first unless the user explicitly asks to skip verification. Download **`720p` recommended (minimum `480p`, never `360p`/`-f 18` unless higher formats are blocked)** once up front (e.g. `yt-dlp -c --http-chunk-size 10M -N 4 -f "bestvideo[height<=720][height>=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720][height>=480]+bestaudio/best[height<=720]" --merge-output-format mp4 -o <ws>/video_720p.mp4 "<URL>"`) so `enrich_chunks.py` and `--reaction-verify` seek locally instead of firing 199+ remote `--remote-snap` HTTP requests (`enrich_chunks.py` skips all chunks silently if neither local media nor `--remote-snap` is present).
  - **YouTube Throttling & Cookies**: Unauthenticated `android`/`ios`/`web_safari`/`tv` often drop to storyboards only; `mweb` exposes `format 18` (`360p`) only. For `>=480p` (`135+140`), pass `--cookies <scratch/cookies.txt>` (`chmod 600`, auto-delete right after merge) with `-c --http-chunk-size 10M -N 4` to avoid YouTube `~42 KiB/s` single-stream HTTPS throttling (lifts throughput to `5.5–11 MiB/s`).
- **Free-Talk Tradeoff**: Because `--reaction-verify` on Free-Talk streams still runs VLM rewrites, audit `reaction_verify_log.json` closely in Stage 5 to revert emotion-verb saturation (`"ตกใจ"`) and verdict flips.
- **Built-in Dynamic Switching (when `--reaction-verify` is on)**:
  - **Pass 1 (`lib/video/dynamic_balance.py`, `lib/video/chunk_peak_select.py`)**: Calm chunks stay `tier="low"` (`webcam=0`). Switches to `medium`/`high` (`4–12` webcam frames) when `mean_mad >= 0.095` (`>= 0.135` high), `EMOTION_REACTION_CUES` match, or `max_audio_z >= 2.5` (`>= 2.0` with LiveChat echo).
  - **Pass 2 (`needs_reaction_verify`)**: Snaps only `[Reaction]` tags, active co-triggers (`triggers.has_any`), or `score_item_situations >= 2.0`.
- **Mid-Stream Switch Recovery (when a talk run started without `--reaction-verify`)**:
  1. Let Pass 1 finish (or park via `control_chunks_local.py <ws> pause`).
  2. Delete **only** affected `recursive_outputs/chunk_XX.json` (+ `frames/webcam_chunk/wc_*`) and `anibon_timestamper_state.json`.
  3. Re-run `process_chunks_local.py` **without `--no-resume`**, adding `--reaction-verify --remote-snap` (or local `video*.mp4`).

## 6. Windows Launchers & Pause Control Internals

**Windows (PowerShell / CMD):**

```powershell
# One-command end-to-end (accepts <VIDEO_ID>, URL, or -Workspace; scans yt-dlp player_client; runs prepare -> process -> gates):
powershell -ExecutionPolicy Bypass -File "skills\anibon-timestamper-local\scripts\launch_local.ps1" <VIDEO_ID> -Endpoint "100.115.25.30"
```

Add `--vision-verify` (via `-AdditionalArgs "--vision-verify"`) to inspect `[?]` / deictic markers when a local `video_720p.mp4` / `video_480p.mkv` / `video.mp4` is present.

```cmd
skills\anibon-timestamper-local\scripts\launch_local.bat <VIDEO_ID> 100.115.25.30 auto th
```

**Pause Control Mechanics (`control_chunks_local.py`, `lib/chunk/pause.py`):**
- `pause` (default `--timeout 180`, pass `--timeout 0` for non-blocking): verifies live `timestamper.pid` first (exits `1` without writing `.pause` if dead/stale), creates `<workspace>/.pause`, and waits for `"phase": "paused"` in `anibon_timestamper_state.json`. Pressing `Ctrl-C` during `pause` exits `0` while keeping `.pause` armed.
- **Checkpoints**: Parks cleanly after active chunk (`recursive`), active group (`group`), inside `_wait_for_network_recovery`, or `before assembly`, polling every `1.0s` with zero GPU/HTTP traffic.
- **Guards & Scope**: Only the worker prints `[pause]`/`[resume]` to stdout. `launch_local.sh` and `launch_local.ps1` refuse if `timestamper.pid` is already live. PID liveness (`os.kill(pid, 0)`) targets POSIX active loops (`--summarize-only` runs one-shot without PID/pause tracking).
- **Logs & Re-Attach Visibility**: Foreground `launch_local.*` streams progress directly to the terminal (or redirect/nohup `> <workspace>/timestamper.log 2>&1` for 50+ chunk VODs so logs survive Antigravity host restarts; inspect `ps` + `timestamper.pid` before relaunching).

## 7. Stage 5.1 Webcam Behavior Tracking (`chunk_webcam.py` + HLS `480p`)

- **Shared Modules**: `lib/video/hls_source.py` resolves YouTube HLS `m3u8` (`format_id=231`, `854×480`, avoiding MP4 `403`) and samples **only verified `320×320` cropped webcam JPEGs** via `lib/video/chunk_webcam.py` (`detect_obs_layout` + `reprobe_switched_frames` in batches of 9 + `is_verified_webcam_frame`, `pack_sheets=False`). No hardcoded corner guessing or full-frame prompts are used.
- **Standalone Classifier**: `lib/process/behavior_scanner.py` + `skills/anibon-timestamper-local/scripts/scan_behaviors.py` (`presence`: `at_desk|empty_chair_afk|lying_on_bed|no_webcam`, `wardrobe`: `shirt_on|shirt_off|unknown`, `emotion`, Thai `note`) with atomic JSON flush, `--pause-file`, network-drop safe pause, and refusal-to-`no_webcam` normalization.
- **Integration**: Pass `--scan-behaviors` (`--behavior-step-sec 300`, `--behavior-write-wiki`) to `process_chunks_local.py` (uses `workers=1` and the already-loaded LM Studio model to avoid reloads) or set `SCAN_BEHAVIORS=1` for `launch_local.sh`. Default `"scan_behaviors": false` in `config.json`.
- **Archive Backfill**: `anibon_wiki/scripts/backfill_behaviors_archive.py` reuses the same `lib/` modules (`--upgrade-legacy` re-scans old `storyboard_tiles` and uncropped `hls_480p` logs first, then unscanned streams, enforcing `err=0, bad_no_webcam=0` per stream).
