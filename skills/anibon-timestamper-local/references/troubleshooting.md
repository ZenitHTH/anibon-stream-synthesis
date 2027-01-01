# Troubleshooting & Manual Fallbacks Reference

Load this reference when automatic LiveChat/Whisper/storyboard stages fail, when re-running/preserving an existing workspace, or when diagnosing runtime LM Studio / vision errors.

## 1. Manual LiveChat & Visual OCR Fallback (Edited VODs)

**4-Step Manual LiveChat Pipeline** (runs from plugin root):

```bash
yt-dlp --sub-langs live_chat --write-sub --skip-download "https://www.youtube.com/watch?v=<VIDEO_ID>" -o "<workspace>/%(id)s.%(ext)s"
python3 -X utf8 skills/anibon-livechat-analysis/scripts/parse_live_chat.py <workspace>/<id>.live_chat.json --chunk-minutes 90 --raw-events <workspace>/livechat_events.txt -o <workspace>/livechat_90/
python3 -X utf8 scripts/align_live_chat.py --events <workspace>/livechat_events.txt --chunks <workspace>/chunks/ -o <workspace>/livechat/
python3 -X utf8 scripts/analyze_555.py --livechat ~/youtube_<id>_workspace/livechat/ --index ~/youtube_<id>_workspace/livechat/livechat_index.json --out ~/youtube_<id>_workspace/mood_555.json
```

Outputs: `<workspace>/livechat/livechat_chunk_NN.txt`, `livechat/livechat_index.json`, `mood_555.json`.

**Visual Chat OCR Fallback** (when YouTube Studio trim permanently deleted `.live_chat.json`):

```bash
python3 -X utf8 skills/anibon-livechat-analysis/scripts/extract_visual_livechat.py --video-id <VIDEO_ID> --range HH:MM:SS-HH:MM:SS -o <workspace>/visual_livechat_events.txt
python3 -X utf8 scripts/align_live_chat.py --events <workspace>/visual_livechat_events.txt --chunks <workspace>/chunks/ -o <workspace>/livechat/
```

## 2. Manual Whisper & Garbled Dictionary Sync

```bash
WHISPER_ENDPOINT="http://100.115.25.30:8082/inference" \
python3 scripts/whisper_dispatcher.py ~/youtube_<VIDEO_ID>_workspace \
    --video-url "https://www.youtube.com/watch?v=<VIDEO_ID>" --verbose

python3 skills/cleaning-auto-transcripts/scripts/update_garbled_dictionary.py \
    --from-notes ~/youtube_<VIDEO_ID>_workspace/garbled_notes.json \
    --workspace ~/youtube_<VIDEO_ID>_workspace
```

## 3. Workspace Re-Run & Selective Cache Hygiene

**Preserve Text-Only Output Before Multimodal Re-Run:**

```bash
cd ~/youtube_<VIDEO_ID>_workspace
cp -a . ~/youtube_<VIDEO_ID>_workspace_text_backup
cp anibon_timestamps.md anibon_timestamps_text_only.md
cp all_timestamps.txt all_timestamps_text_only.txt
mv recursive_outputs recursive_outputs_text_only && mkdir -p recursive_outputs
cp anibon_timestamper_state.json anibon_timestamper_state_text_only.json
rm -f anibon_timestamper_state.json all_timestamps.txt anibon_timestamps.md timestamper.pid
```

- **Full Clean Re-Run**: Pass `--no-resume` to unlink stale `recursive_outputs/chunk_*.json` and clear `.pause`.
- **Selective Cache Hygiene**: For map-grass or 1-frame webcam glitches, inspect `frames/webcam_chunk/wc_sheet_*`; delete **only** affected `recursive_outputs/chunk_XX.json` + matching `wc_*` / `wc_sheet_*` files instead of wiping healthy chunks.

## 4. Runtime Failure & Edge-Case Catalog

| Symptom | Cause | Fix |
|---|---|---|
| 60s stalls from LM Studio model eviction | LM Studio unloads Gemma 4 and reloads another model | Keep `--model auto`; `resolve_model` latches onto the active VRAM model. |
| Blank or truncated output from Gemma 4 | Output budget consumed in `reasoning_content` | Built-in prompt caps thinking `<2` sentences; regex extractor parses JSON from content or reasoning. |
| Phonetic ASR drift (`"นครโตะ"` vs `Naucrate`) | Thai ASR phonetic spelling error | Automatic: `process_chunks_local.py` loads `resources/default_mappings.json` + TF-IDF signal detection pre-prompt. |
| Vision says *"I cannot see an image or video"* | GGUF loaded without companion `mmproj-*.gguf` | Attach `mmproj` in LM Studio or `llama-server --mmproj`, or switch to unified vision model (`Qwen2.5-VL-7B`). |
| Finishes in 1s with `[skip] chunk_XX` after transcript edit | Cached `recursive_outputs/chunk_XX.json` + state file reused | Pass `--no-resume` or remove `recursive_outputs/` and `anibon_timestamper_state.json`. |
| Outro cut off 30–60 min before VOD end | `is_continuation=True` swallowed closing segment | Inspect final 5 minutes of `chunks/` for closing tokens and emit `[Ending]`. |
| `prepare_storyboard_slides()` extracts 0 slides from 20MB+ `.mhtml` | YouTube packages slides as `Content-type: image/webp` | `lib/process/multimodal.py` handles both `image/jpeg` and `image/webp` via FFmpeg without PIL. |
| `download_storyboard()` exits 0 with empty `slides_clean/` | Passed `--skip-download` with `-f sb0/sb1/sb2/sb3`, or empty dir false-positive | Never pass `--skip-download` for storyboards; check `clean_dir.is_dir() and any(clean_dir.glob("slide_*.jpg"))`. |
| `call_multimodal()` raises `KeyError: 'choices'` | Bare `http://host:1234` hit root instead of `/v1/chat/completions` | Normalize `url` to append `/v1/chat/completions`. |
| `yt-dlp -f sb0/sb1/sb2/sb3` reports `Requested format is not available` | VOD has no YouTube MHTML storyboard stream | Synthesize 960×540 3×3 slides from 144p video (`-f 160`, see below). |
| Summarizer/pruner fails HTTP 400 Bad Request | Positional arg 6 passed `timeout` into `call_local(..., system_prompt)` | Pass `timeout=` by keyword (`lib/common/lmstudio.py` also guards `isinstance(system_prompt, (int, float))`). |
| Need to pause for MTP speculative decoding / VRAM tweak | Changing LM Studio runtime config mid-run | Park via `control_chunks_local.py <ws> pause`, reconfigure, and `continue` (or relaunch same command) with zero re-billing. |
| `[multimodal] fallback to text-only for chunk_XX: The read operation timed out` | Remote latency spiked past `multimodal_timeout_sec` | Non-fatal: pipeline falls back to text-only for that single chunk and resumes multimodal on subsequent chunks. |
| Past hour 4, `tile_XXXXXX.jpg` shows events 5–7 min ahead of transcript/livechat | `lib/process/multimodal.py` defaults `sec_per_slide=88.94` vs MHTML `X.yt-dlp.Duration: 89.959916` (`+1.15%` drift) | Cross-check the burned-in LiveChat clock or `livechat/*.txt` inside tiles past hour 4 instead of trusting `tile_XXXXXX` seconds alone. |
| macOS `_wait_for_network_recovery` falsely treats remote host as down | Unconfigured Homebrew `tailscale` CLI vs Tailscale GUI app | Query `/Applications/Tailscale.app/Contents/MacOS/Tailscale status`. |
| `yt-dlp` hangs silently on macOS or fails `en` captions with `HTTP 429` | `--cookies-from-browser` triggers macOS Keychain modal prompt; YouTube throttles `en` auto-subs | Never pass `--cookies-from-browser` in non-interactive macOS shells; use `--extractor-args "youtube:player_client=android"` and rely on `th-orig`/`th` + `live_chat`. |
| `yt-dlp` fails `[Merger] Conversion failed!` leaving `*.f*.mp4` + `*.f*.m4a` + `*.temp.mp4` | Disk full (`< 2×` video size free during `ffmpeg` mux on `8–10h+` VODs) | Check `df -h`; delete `video_720p.temp.mp4` + stale `>30`-day media in `backed_up/`, then mux directly: `ffmpeg -y -i video_720p.f*.mp4 -i video_720p.f*.m4a -c copy video_720p.mp4 && rm -f video_720p.f*`. |
| Mid-run `endpoint 100.115.25.30:1234 unreachable` + repeated `retrying` on 1 chunk | LM Studio restarted mid-run and auto-reloaded the model at default `ctx: 262144` (262k hang trap) | Probe `GET /api/v1/models`; if `context_length` is `262144`, unload and reload at `49152` (`eval_batch_size: 512`, `flash_attention: true`). |

**144p (`-f 160`) Fallback Storyboard Synthesis** (when `sb0..sb3` unavailable):

```bash
yt-dlp -f 160 -o "$WORKSPACE/frames/video_144p.mp4" "https://www.youtube.com/watch?v=<VIDEO_ID>"
mkdir -p "$WORKSPACE/frames/slides_clean"
# Interval ~ total_duration_sec / (350 * 9) or ~1 frame every 10s:
ffmpeg -i "$WORKSPACE/frames/video_144p.mp4" -vf "fps=1/10,scale=320:180,tile=3x3" -q:v 3 "$WORKSPACE/frames/slides_clean/slide_%04d.jpg"
```

## 5. LM Studio Think Trace Analysis & Prompt Probe

`process_chunks_local.py` logs full LM Studio thinking (`reasoning_content` / `<think>`), `prompt_meta`, token counts, and error flags (`THINK_OVERFLOW`, `REPETITION_LOOP`, `EMPTY_CONTENT`, `TRUNCATED_LENGTH`) to `<workspace>/lm_think_trace.jsonl`. `scripts/analyze_lm_think.py` uses `resolve_endpoint()` (defaults to Tailscale `100.115.25.30:1234`, falls back to `127.0.0.1:1234`, or pass `--endpoint`).

```bash
# Rank worst thinking/prompt failures in a completed or active workspace:
python3 scripts/analyze_lm_think.py analyze ~/youtube_<VIDEO_ID>_workspace/lm_think_trace.jsonl --top 5

# Live-test a prompt (or A/B compare two prompts) against Tailscale LM Studio:
python3 scripts/analyze_lm_think.py probe --prompt prompt_a.txt --compare prompt_b.txt --system system.txt
```

## 6. No-Auto-Captions Fallback & Whisper Loop Gate

When `prepare_video.py` exits `1` (`no automatic captions`, common on brand-new VODs):
1. Prefer `python3 scripts/prepare_video.py "<URL>" --whisper-fallback` (uses remote `whisper.cpp` at `100.115.25.30:8082` when `post_live` lacks captions; note storyboard will be empty/`text-only` if video is still `post_live`). If manual audio slicing is needed, download **`720p` recommended or `480p` minimum** (e.g. `244+140` on `post_live`, avoid `360p`/`-f 18` unless blocked) and run `scripts/batch_transcribe_slices.py` (`--endpoint http://100.115.25.30:8082/inference -j 1`) → writes `raw_transcript.json`.
2. **Mandatory Loop Recovery**: Never spot-check only `chunk_00`/final chunk. Run `skills/whisper-corruption-recovery/scripts/fix_hallucinations.py` (`--endpoint http://100.115.25.30:8082/inference --audiocpp-url http://100.115.25.30:8080/v1/tasks/run -w 2`) before `prepare_video.py` chunks the transcript.
3. **YouTube `429` / Bot-Check / SABR / PO-Token Recovery (`mweb` Fallback)**: When default `yt-dlp` and `android` fail (`HTTP 429`, bot-check, SABR skipping HTTPS formats) and `mweb` subtitles require a PO Token, `mweb` still serves `info.json`, `-f 18` (360p MP4), and `-f sb0` (`storyboard.mhtml`):
   ```bash
   mkdir -p ~/youtube_<VIDEO_ID>_workspace/frames
   yt-dlp --extractor-args "youtube:player_client=mweb" --dump-json "https://www.youtube.com/watch?v=<VIDEO_ID>" > ~/youtube_<VIDEO_ID>_workspace/info.json
   yt-dlp --extractor-args "youtube:player_client=mweb" -f 18 -o ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 "https://www.youtube.com/watch?v=<VIDEO_ID>"
   yt-dlp --extractor-args "youtube:player_client=mweb" -f sb0 -o ~/youtube_<VIDEO_ID>_workspace/frames/storyboard.mhtml "https://www.youtube.com/watch?v=<VIDEO_ID>"
   ffmpeg -y -i ~/youtube_<VIDEO_ID>_workspace/video_720p.mp4 -vn -c:a copy ~/youtube_<VIDEO_ID>_workspace/audio.m4a -loglevel error
   python3 -X utf8 scripts/batch_transcribe_slices.py ~/youtube_<VIDEO_ID>_workspace/audio.m4a --workspace ~/youtube_<VIDEO_ID>_workspace --endpoint http://100.115.25.30:8082/inference -j 1
   python3 -X utf8 skills/whisper-corruption-recovery/scripts/fix_hallucinations.py ~/youtube_<VIDEO_ID>_workspace/raw_transcript.json ~/youtube_<VIDEO_ID>_workspace/audio.m4a --endpoint http://100.115.25.30:8082/inference --audiocpp-url http://100.115.25.30:8080/v1/tasks/run -w 2
   PYTHONPATH=.:lib python3 -X utf8 -c "from pathlib import Path; from process.multimodal import prepare_storyboard_slides; from scripts.prepare_video import chunk_transcript; ws=Path('~/youtube_<VIDEO_ID>_workspace').expanduser(); (ws/'.video_url').write_text('https://www.youtube.com/watch?v=<VIDEO_ID>',encoding='utf-8'); prepare_storyboard_slides(ws); chunk_transcript(ws,150,15,'txt')"
   ```
4. **48kHz Stereo Rule & `post_live` Manifestless DASH (`http_dash_segments`)**:
   - **4GB RIFF WAV Limit (Long VODs)**: An `8h+` `48kHz stereo` PCM WAV exceeds the 4GB RIFF header limit (`5,696,799,358` bytes on `8h14m` VOD → broken WAV header). Always extract lossless **`audio.m4a` (`-vn -c:a copy`)** or pass `video_720p.mp4` into `batch_transcribe_slices.py` / `fix_hallucinations.py` (which slice per-window WAVs).
   - **48kHz Stereo Default & Measured Upload Bottleneck**: Default to `48kHz` stereo slices (`--slice-sec 180–300` to avoid the `300s` curl timeout). **Never diagnose upload speed from `ping` RTT alone** — measure live `Tailscale TX` throughput during an upload (`TfG4F21d8xk`: `452 KB/s` / `~3.6 Mbps` despite direct P2P `33–42 ms` RTT, making `57.6 MB` `300s` `48kHz stereo` uploads take `~127s` vs `~44s` GPU compute = `~74%` idle wait). Only switch to `16kHz` mono (`9.6 MB`, 6× smaller) if the user explicitly approves trading audio fidelity for upload speed.
   - **Separate-GPU Rule**: **`lm-studio` (`:1234`) and `whisper.cpp` (`:8082`) run on separate GPUs** — **do NOT** unload LM Studio before running `whisper.cpp`.
   - **`post_live` downloads**: Use `-N 8 --retries 3 --fragment-retries 3 --retry-sleep fragment:1 --abort-on-unavailable-fragment` (avoid default 1-thread crawl and `-N 16`, which triggers transient `HTTP 401`). **Never** pass `--skip-unavailable-fragments` on `401` (risks timestamp desync). Remux downloaded `.webm` + `.m4a` into `.mkv` (`ffmpeg -c copy`) for fast seeking.
   - **Mid-stream DASH drops**: If a slice repeatedly fails with `HTTP 400 Invalid request` and `ffprobe` / `ffmpeg` report `duration=N/A`, treat it as a real YouTube `post_live` drop — save an empty placeholder JSON for stitching and never invent timestamps inside that window.
   - **Thin `mlx_whisper` slices**: When mixing local `mlx_whisper` (`large-v3-turbo`) with remote `8082`, audit slices with `<10` segments and re-transcribe them on `8082` (`48kHz` stereo).
   - **Parallel storyboard synthesis (`has_sb == 0`)**: For `8h+` VODs, build `3×3` `960×540` slides (`sec_per_slide=88.94`) with parallel `-ss` seek workers (`6` workers built `356` slides in `~1m44s`).

## 7. HTTPS AV1 Throttling Fallback & CLI Path Notes

- **HTTPS AV1 (`f398`) Throttling → HLS `612+140`**: If default `yt-dlp` picks HTTPS AV1 (`f398`) and crawls at `110–230 KiB/s` (1–2h ETA), cancel, remove `*.part*`, and switch to HLS **`612+140`** (720p VP9 m3u8, fallback `231+140`) with `-c -N 8 --http-chunk-size 10M --retries 20 --fragment-retries 20` (verified `~4.0 MiB/s`, `1.4 GiB` actual merged size for 4h17m VOD, clean resume after transient network drops).
- **`enrich_chunks.py` Offline `:8080` Guard**: `scripts/enrich_chunks.py` defaults to `DEFAULT_AUDIOCPP_URL` (`100.115.25.30:8080`) even when `USE_AUDIOCPP` is unset — pass `--audiocpp-url ""` when `:8080` is offline, and re-probe `:8080` / `:8082` right before Stage 3.
- **Unit Test Path**: `test_knowledge_reader.py` lives at `skills/anibon-timestamper-local/tests/test_knowledge_reader.py` (run with `python3 -X utf8 -m unittest skills/anibon-timestamper-local/tests/test_knowledge_reader.py`).
- **Garbled Cycling Placement (Pre-Pass-1 Only)**: `--preclean-loop` runs by default for YouTube auto-transcripts (`--no-preclean-loop` opts out), executing `Clean -> Scan -> Whisper/LLM Verify` **before** signal detection and Pass 1 timestamping. The legacy post-Pass-1 `garbled_collector` hook in `assembly.py` has been removed.
