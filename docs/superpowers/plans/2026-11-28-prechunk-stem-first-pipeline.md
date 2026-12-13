# Pre-Chunk Stem-First 48kHz Stereo Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Standardize audio extraction, Shazam scanning, and Whisper transcription on 48kHz stereo PCM WAV (removing 16kHz mono downsampling), add a stem-first pre-chunk transcription mode (`audio.cpp` vocal separation + `shazamio` instrumental anchoring before Whisper), and wire Whisper fallback + local garbled dictionary cleaning into `prepare_video.py` and `process_chunks_local.py`.

**Architecture:**
- **48kHz Stereo Standard & Strict 44.1kHz Boundary:** Audio extraction (`extract_slice_wav()`), `whisper.cpp`, and `shazamio` operate on 48kHz stereo (`-ar 48000 -ac 2 -c:a pcm_s16le`) without 16kHz mono downsampling. Only `separate_via_audiocpp_api()` converts its input strictly to 44.1kHz stereo via `ensure_44k_stereo_wav()` because `audio.cpp` HTDemucs requires 44100 Hz stereo input.
- **Stem-First Slice Pipeline:** `lib/process/stem_transcribe.py` orchestrates per-slice separation via `separate_via_audiocpp_api()`, routes the vocals stem directly to `whisper.cpp`, runs `shazamio` on the instrumental stem (`recognize_shazam_slice()`), falls back cleanly to raw audio if `audio.cpp` fails, and persists `music_anchors.json`. `scripts/batch_transcribe_slices.py` exposes `--stem-first`, `--slice-sec`, `--audiocpp-url`, and `--no-shazam`.
- **Fallback & Cleaning Wiring:** `scripts/prepare_video.py` gains `--whisper-fallback`, `--stem-first`, `--whisper-endpoint`, and `--audiocpp-url` so missing YouTube captions trigger `batch_transcribe_slices.py` + `fix_hallucinations.py` before chunking. `process_chunks_local.py` enables `garbled_replacements.json` for local Whisper transcripts as well as YouTube auto-subs (skipping only explicitly manual/human-verified sources).

**Tech Stack:** Python 3, stdlib `unittest`, `ffmpeg`, `shazamio`, `audio.cpp` HTTP API (`htdemucs`), `whisper.cpp` (`whisper-cli` / `whisper-server`).

## Global Constraints

- Files `< 200` lines; functions `< 20` lines; max `3` parameters per function (bundle via dataclasses); no boolean flag arguments on library functions.
- Every `.py` file using modern union/generic type annotations must start with `from __future__ import annotations`.
- Test runner is `python3 -m unittest` (`pytest` is not installed).
- Preserve `ensure_44k_stereo_wav()` strictly inside `separate_via_audiocpp_api()` for HTDemucs compatibility; all other extraction/Whisper/Shazam paths use 48kHz stereo without 16kHz mono conversion.

---

### Task 1: 48kHz Stereo Format Standardization & Direct Vocal Transcription

**Files:**
- Modify: `lib/process/audio_separator_engine.py`
- Modify: `lib/process/music/chunk_scanner.py`
- Create: `tests/test_audio_format_48k.py`

- [ ] **Step 1: Write the failing tests in `tests/test_audio_format_48k.py`**
  - Assert `ensure_48k_stereo_wav(input_path, output_path)` invokes `ffmpeg` with `-ar 48000 -ac 2 -c:a pcm_s16le`.
  - Assert `recover_speech_from_mixed_audio()` does not invoke `convert_audio_to_16k_mono()` and passes `vocals_path` directly to `run_whisper_transcription()`.
  - Assert `chunk_scanner._transcribe_vocals()` does NOT call `convert_audio_to_16k_mono()` and passes `vocals_wav` directly to `run_whisper_slice()`.
- [ ] **Step 2: Run `PYTHONPATH="lib" python3 -m unittest tests/test_audio_format_48k.py` to confirm FAIL.**
- [ ] **Step 3: Implement `ensure_48k_stereo_wav()` and remove 16k mono conversion**
  - Add `ensure_48k_stereo_wav(input_path: Path, output_path: Path) -> Path` (<20 lines) in `lib/process/audio_separator_engine.py` using `-ar 48000 -ac 2 -c:a pcm_s16le`.
  - Keep `ensure_44k_stereo_wav()` strictly for `separate_via_audiocpp_api()`.
  - Update `recover_speech_from_mixed_audio()` in `lib/process/audio_separator_engine.py` and `_transcribe_vocals()` in `lib/process/music/chunk_scanner.py` to pass `voc`/`vocals_wav` directly to Whisper without `convert_audio_to_16k_mono()`.
- [ ] **Step 4: Run `PYTHONPATH="lib" python3 -m unittest tests/test_audio_format_48k.py` and verify PASS.**

---

### Task 2: Stem-First Pre-Chunk Separation & Shazam Anchoring

**Files:**
- Create: `lib/process/stem_transcribe.py` (<120 lines, functions <20 lines)
- Modify: `lib/process/music/sensor.py`
- Modify: `scripts/batch_transcribe_slices.py`
- Create: `tests/test_stem_transcribe.py`

- [ ] **Step 1: Update `lib/process/music/sensor.py`**
  - In `recognize_shazam_slice()`, catch `ImportError` on `from shazamio import Shazam` and log a one-time warning via `common.log.log_warn` instead of silently returning `None`.
- [ ] **Step 2: Write failing tests in `tests/test_stem_transcribe.py`**
  - Verify `StemSliceConfig(slice_sec=120.0, audiocpp_url=..., whisper_endpoint=..., run_shazam=True)`.
  - Verify `separate_and_scan_slice(raw_wav, work_dir, cfg, offset_sec=0.0) -> tuple[Path, Optional[dict]]` routes `vocals` to Whisper input and `inst` to Shazam returning an anchor dict, and falls back to `(raw_wav, None)` on `audio.cpp` `RuntimeError`.
  - Verify `save_shazam_anchors(anchors, workspace) -> Path` writes `music_anchors.json`.
- [ ] **Step 3: Run `PYTHONPATH="lib" python3 -m unittest tests/test_stem_transcribe.py` to confirm FAIL.**
- [ ] **Step 4: Implement `lib/process/stem_transcribe.py` and update `scripts/batch_transcribe_slices.py`**
  - Extract `48000 Hz` stereo (`-ar 48000 -ac 2 -c:a pcm_s16le`) in `extract_slice_wav()`.
  - Add `--stem-first`, `--slice-sec` (default `120.0` when `--stem-first`, else `600.0`), `--audiocpp-url`, and `--no-shazam` CLI flags.
  - When `--stem-first` is set, default `workers=1`, call `separate_and_scan_slice()` per slice, transcribe the vocals WAV via `query_whisper_server()`, cache slice JSON in `whisper_slices_cache/`, and write Shazam anchors to `workspace/music_anchors.json`.
- [ ] **Step 5: Run `PYTHONPATH="lib" python3 -m unittest tests/test_stem_transcribe.py` and verify PASS.**

---

### Task 3: `prepare_video.py` Whisper Fallback & Local Garbled Dictionary Enablement

**Files:**
- Modify: `scripts/prepare_video.py`
- Modify: `skills/anibon-timestamper-local/scripts/process_chunks_local.py`
- Create: `tests/test_prepare_video_fallback.py`

- [ ] **Step 1: Write failing tests in `tests/test_prepare_video_fallback.py`**
  - Verify `_prepare_transcript_mappings(workspace)` loads `garbled_replacements.json` and enables cleaning (`clean_enabled=True`) when `raw_transcript.json` is a local Whisper list (`source=whisper` or unknown), skipping only when explicitly marked human/manual verified.
  - Verify `prepare_video.py` accepts `--whisper-fallback`, `--stem-first`, `--whisper-endpoint`, and `--audiocpp-url`, and when `download_transcript()` finds no captions with `--whisper-fallback`, runs `batch_transcribe_slices.py` (forwarding `--stem-first` if enabled) + `skills/whisper-corruption-recovery/scripts/fix_hallucinations.py` prior to chunking.
- [ ] **Step 2: Run `PYTHONPATH="lib:skills/anibon-timestamper-local/scripts" python3 -m unittest tests/test_prepare_video_fallback.py` to confirm FAIL.**
- [ ] **Step 3: Implement changes in `scripts/prepare_video.py` and `process_chunks_local.py`** (keeping functions `< 20` lines and preserving existing `download_transcript()` callers).
- [ ] **Step 4: Run `PYTHONPATH="lib:skills/anibon-timestamper-local/scripts" python3 -m unittest tests/test_prepare_video_fallback.py skills/anibon-timestamper-local/tests/test_process_chunks_resume.py` and verify PASS.**

---

### Task 4: Combined Test Suite, `shazamio` Environment Check & Live 1-Slice Smoke Test

**Files:**
- Verify: `.venv` (`shazamio`)
- Verify: Unit tests and 1-slice live integration smoke test

- [ ] **Step 1: Install and verify `shazamio` in `.venv`**
  - Run `.venv/bin/pip install shazamio && .venv/bin/python -c "import shazamio; print('shazamio OK')"`.
- [ ] **Step 2: Run the combined unit test suite**
  - Run `PYTHONPATH="lib:skills/anibon-timestamper-local/scripts" .venv/bin/python -m unittest tests/test_audio_format_48k.py tests/test_stem_transcribe.py tests/test_prepare_video_fallback.py skills/anibon-timestamper-local/tests/test_local_skill_budget.py skills/anibon-timestamper-local/tests/test_summarizer.py skills/anibon-timestamper-local/tests/test_process_chunks_resume.py`.
- [ ] **Step 3: Execute 1-slice live smoke test**
  - Slice `00:01:00` to `00:02:00` of `/Users/zenithth/youtube__jQjve5alBg_workspace/video_360p.mp4` into a temp directory and invoke `process.stem_transcribe.separate_and_scan_slice()` against `audio.cpp` (`http://100.115.25.30:8080/v1/tasks/run`) and `whisper.cpp` (`http://100.115.25.30:8082/inference`) to verify `vocals.wav` + `instrumental.wav`, non-empty Whisper segments on vocals, and `shazamio` execution without `ImportError`.
