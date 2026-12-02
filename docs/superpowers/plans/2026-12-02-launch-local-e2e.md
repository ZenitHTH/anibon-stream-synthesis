# End-to-End `launch_local` Chaining & `yt-dlp` Client Scan Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn `launch_local.sh`, `launch_local.bat`, and `launch_local.ps1` into one-command end-to-end foreground runners accepting a `VIDEO_ID` (or URL / existing workspace), scanning available `yt-dlp` `youtube:player_client` options before downloading `video_360p.mp4`, validating OpenAI-compatible endpoints without fallback or auto-launch, and running `process_chunks_local.py` plus final gate checks to completion.

**Architecture:** All three launcher scripts stay self-contained CLI wrappers chaining existing repository scripts (`scripts/prepare_video.py`, `yt-dlp`, `skills/anibon-timestamper-local/scripts/process_chunks_local.py`, `scripts/audit_gaps.py`, `scripts/check_sections.py`) from `REPO_ROOT`. No new Python wrapper script or `lib/` edits are introduced; behavior is verified via subprocess-driven `unittest` tests using stubbed CLI tools for `launch_local.sh` and static contract checks across `.sh`, `.bat`, and `.ps1`.

**Tech Stack:** Bash, Windows Batch (`cmd.exe`), PowerShell, `yt-dlp`, `curl` / `Invoke-WebRequest`, Python `unittest`

**Spec:** `docs/superpowers/specs/2026-12-01-launch-local-e2e-design.md`

## Global Constraints

- Follow `anibon-timestamper-local/SKILL.md` pipeline order: Prepare & Chunk -> `video_360p.mp4` -> Verify endpoint/model -> `process_chunks_local.py` -> `audit_gaps.py` & `check_sections.py`.
- No new Python orchestrator script; no changes to `process_chunks_local.py`, `prepare_video.py`, or `lib/`.
- Probe `yt-dlp` `youtube:player_client` candidates in order `android`, `ios`, `mweb`, `tv`, `web`, `default` (`default` omits `--extractor-args`) via `--simulate --no-warnings -O "%(format_id)s %(height)sp %(ext)s"` before downloading `video_360p.mp4` (`--merge-output-format mp4`).
- OpenAI-compatible ("OpenGPT") endpoint normalization accepts bare `IP` (`-> http://<IP>:1234/v1/chat/completions`), `host:port` (`-> http://<host>:<port>/v1/chat/completions`), base URL without path (`-> <base>/v1/chat/completions`), or full URL with custom path (e.g., `/api/v1/chat/completions`).
- Never fall back to `127.0.0.1` when the configured endpoint fails; never auto-launch LM Studio or auto-load a model. Print resolved URL/host/port and failure reason, then exit non-zero.
- Use `-X utf8`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8` (and `chcp 65001` / UTF-8 console encoding on Windows); never overwrite an existing UTF-8 locale (such as `th_TH.UTF-8` or `ja_JP.UTF-8`) with `LC_ALL=en_US.UTF-8`—only set `LC_CTYPE` fallback if current locale is non-UTF-8. Export `WHISPER_ENDPOINT`, `AUDIOCPP_URL`, `USE_AUDIOCPP=1`.

## Review Focus

- URL/ID parsing edge cases (`youtu.be/<ID>?si=...`, `youtube.com/live/<ID>`, `watch?v=<ID>&t=60`, bare 11-char ID, and existing workspace dir without `.video_url`).
- Endpoint normalization edge cases (`host:8080` without double `:1234`, custom `/api/v1/chat/completions` deriving `/api/v1/models`, and Bearer token header forwarding when `TOKENME_API_KEY`/`LM_API_KEY`/`OPENAI_API_KEY` is set).
- Endpoint failure clarity (unreachable host/port, HTTP `401`/`403`/`500`, and LM Studio `/api/v1/models` with 0 loaded instances all exit non-zero with exact URL + reason and never rewrite to `127.0.0.1`).
- `yt-dlp` scan failover and clean failure (`android` fails -> selects `ios`/`web`/`default`, refuses 0-byte `video_360p.mp4` on partial failure, and exits non-zero with client summary if all fail).
- Resume & PID safety (existing `chunks/chunk_00.txt` skips `prepare_video.py`; existing non-empty `video_360p.mp4` skips `yt-dlp`; live `timestamper.pid` aborts duplicate run).

---

### Task 1: Add End-to-End Test Suite for `launch_local.sh` and Cross-Platform Contracts

**Files:**
- Create: `skills/anibon-timestamper-local/tests/test_launch_local.py`

**Interfaces:**
- Consumes: CLI contract of `skills/anibon-timestamper-local/scripts/launch_local.sh`, `launch_local.bat`, `launch_local.ps1`.
- Produces: `unittest.TestCase` suite (`TestLaunchLocalSh`, `TestLaunchLocalCrossPlatformContracts`) covering input parsing, `yt-dlp` client scanning, endpoint normalization/failure, foreground pipeline chaining, resume skips, and `.bat`/`.ps1` parity checks.

- [ ] **Step 1: Write the failing test file `skills/anibon-timestamper-local/tests/test_launch_local.py`**

Create `TestLaunchLocalSh` using a temporary directory with `HOME=<tmp_home>` and `PATH=<tmp_bin>:$PATH` containing lightweight stub executables (`python3`, `yt-dlp`, `curl`) that record all invocations to JSON/text logs and simulate pass/fail scenarios:
  1. `test_video_id_runs_full_pipeline_and_scans_ytdlp_clients`:
     - Invokes `bash launch_local.sh dQw4w9WgXcQ 10.0.0.5:8080 auto th` with stub `yt-dlp` failing on `android` and succeeding on `ios`.
     - Asserts exit code `0`, workspace `~/youtube_dQw4w9WgXcQ_workspace` created, `prepare_video.py` called with `https://www.youtube.com/watch?v=dQw4w9WgXcQ`, `--format txt`, `--block 150`, `--overlap 15`, `--live-chat`, `--whisper-fallback`.
     - Asserts `yt-dlp` probed `android` then `ios`, downloaded `video_360p.mp4` using `ios` with `--merge-output-format mp4`.
     - Asserts `process_chunks_local.py` called with `--endpoint http://10.0.0.5:8080/v1/chat/completions`, `--reaction-verify`, `--video-file .../video_360p.mp4`, `--video-url https://www.youtube.com/watch?v=dQw4w9WgXcQ`, `--live-chat`, and `USE_AUDIOCPP=1`.
     - Asserts `audit_gaps.py` and `check_sections.py` ran at the end.
  2. `test_url_variants_and_existing_workspace_resolution`:
     - Verifies `https://youtu.be/AbCdEf12345?si=xyz` and `https://www.youtube.com/live/ZyXwVu98765?t=10` derive exact 11-char IDs and workspaces.
     - Verifies passing an existing `<tmp>/youtube_AbCdEf12345_workspace` containing `chunks/chunk_00.txt` and non-empty `video_360p.mp4` skips both `prepare_video.py` and `yt-dlp`.
  3. `test_endpoint_normalization_and_no_127_fallback`:
     - Verifies bare IP (`100.115.25.30`) -> `http://100.115.25.30:1234/v1/chat/completions`, custom URL (`https://api.tokenme.limited/api/v1/chat/completions`) probes `https://api.tokenme.limited/api/v1/models` with `Authorization: Bearer ...` when `TOKENME_API_KEY` is set.
     - Verifies when endpoint probe fails (stub `curl` returns exit `7` / connection refused), script exits non-zero, stdout/stderr contains the target URL/host, and `127.0.0.1` is NEVER queried or passed to `process_chunks_local.py`.
  4. `test_loaded_model_zero_exits_without_autolaunch`:
     - Stub LM Studio `/api/v1/models` returning `{"models": [{"key": "gemma-4", "loaded_instances": []}]}` causes non-zero exit with diagnostic message and never invokes `process_chunks_local.py` or any model load/launch call.
  5. `test_all_ytdlp_clients_fail_exits_nonzero_with_summary`:
     - Stub `yt-dlp` failing for all clients exits non-zero, reports tried clients, and does not leave an empty `video_360p.mp4`.
  6. `test_live_pid_prevents_duplicate_run`:
     - Writing a live PID (e.g. `os.getpid()`) to `timestamper.pid` causes `launch_local.sh` to exit cleanly/safely without invoking `process_chunks_local.py`.
  7. `test_preserves_thai_utf8_locale_without_forcing_en_us`:
     - Invoking `launch_local.sh` with `LANG=th_TH.UTF-8` and `LC_ALL=th_TH.UTF-8` preserves `th_TH.UTF-8` (never overwrites with `en_US.UTF-8`), while exporting `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8`.
  8. `TestLaunchLocalCrossPlatformContracts`:
     - Checks `launch_local.bat` and `launch_local.ps1` both contain `prepare_video.py`, `youtube:player_client`, candidate clients (`android`, `ios`, `mweb`, `tv`, `web`), `process_chunks_local.py`, `audit_gaps.py`, `check_sections.py`, `-X utf8`, `PYTHONUTF8`, `PYTHONIOENCODING`, and do NOT contain `127.0.0.1` fallback, `/models/load`, or `LC_ALL=en_US.UTF-8`.

- [ ] **Step 2: Run test suite to verify it fails**

Run: `python3 -m unittest skills/anibon-timestamper-local/tests/test_launch_local.py -v`
Expected: FAIL because `launch_local.sh`, `.bat`, and `.ps1` still expect an existing workspace only and lack `prepare_video.py`, `yt-dlp` client scanning, and OpenAI endpoint checks.

---

### Task 2: Implement End-to-End Chaining & Client Scan in `launch_local.sh`

**Files:**
- Modify: `skills/anibon-timestamper-local/scripts/launch_local.sh:1-93`
- Test: `skills/anibon-timestamper-local/tests/test_launch_local.py`

**Interfaces:**
- Consumes: CLI args `<VIDEO_ID_OR_URL_OR_WORKSPACE> [ENDPOINT_OR_IP] [MODEL] [LANG] [MODE] [extra args...]`
- Produces: Executable Bash end-to-end launcher running Stage 1 -> Stage 1b -> Stage 2 -> Stage 3 -> Stage 4 synchronously.

- [ ] **Step 1: Update `skills/anibon-timestamper-local/scripts/launch_local.sh`**

Implement:
  1. `REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"` and `cd "$REPO_ROOT"`.
  2. Input resolution helper: if `$1` is an existing directory, set `WORKSPACE="$1"` and resolve `VIDEO_URL` from `.video_url` or `youtube_([a-zA-Z0-9_-]{11})_workspace`; else extract 11-char `VIDEO_ID` from URL (`v=`, `youtu.be/`, `/live/`, `/shorts/`) or bare 11-char ID, set `VIDEO_URL="https://www.youtube.com/watch?v=${VIDEO_ID}"`, `WORKSPACE="${HOME}/youtube_${VIDEO_ID}_workspace"`, and `mkdir -p "$WORKSPACE"`. Exit 1 if neither valid workspace nor valid 11-char video ID.
  3. PID guard on `${WORKSPACE}/timestamper.pid`: if live PID, print message and exit 1 (or 0 without clobbering; match existing `exit 0` or warn clearly — wait: keep existing `exit 0` message `"Timestamper is already running..."`).
  4. Stage 1 (`prepare_video.py`): if no `${WORKSPACE}/chunks/chunk_00.*` exists, run `python3 -X utf8 "${REPO_ROOT}/scripts/prepare_video.py" "$VIDEO_URL" --workspace "$WORKSPACE" --format txt --block 150 --overlap 15 --live-chat --whisper-fallback`.
  5. Stage 1b (`yt-dlp` scan & download): if `${WORKSPACE}/video_360p.mp4` does not exist or is 0 bytes (`! -s`):
     - Loop `client` in `android ios mweb tv web default`.
     - Build `--extractor-args "youtube:player_client=${client}"` unless `client == "default"`.
     - Probe with `yt-dlp ... -f "18/best[height<=360][ext=mp4]/bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]" --simulate --no-warnings -O "%(format_id)s %(height)sp %(ext)s" "$VIDEO_URL"`.
     - On first exit-0 non-empty probe, download to temporary `${WORKSPACE}/video_360p.mp4.part` (or `-o "${WORKSPACE}/video_360p.mp4" --merge-output-format mp4`), verify non-empty file, else fail. If all clients fail, print tried clients + last error and exit 1.
  6. Stage 2 (OpenAI-compatible endpoint normalization & read-only check):
     - Normalize `ENDPOINT`: prepend `http://` if missing `^https?://`; append `:1234` only if authority has no `:port` and scheme is `http://` with bare IP/host (no existing port); append `/v1/chat/completions` only if URL has no path beyond host:port (i.e. `^https?://[^/]+/?$`).
     - Derive `MODELS_URL` by replacing `/chat/completions$` with `/models` (or appending `/v1/models`). Derive `BASE_URL` (`https?://[^/]+`).
     - Determine auth header from `TOKENME_API_KEY`, `LM_API_KEY`, or `OPENAI_API_KEY` if set.
     - Run `curl -sS --max-time 8 -w "\n%{http_code}"` (no `127.0.0.1` fallback!) on `MODELS_URL`. If curl fails or HTTP >= 400, print exact `ENDPOINT`, `MODELS_URL`, curl/HTTP error, and exit 1.
     - Also probe `${BASE_URL}/api/v1/models` (ignore 404 for non-LM-Studio OpenAI servers): if HTTP 200 JSON contains `"models"` with 0 total `loaded_instances`, print `"Error: No model loaded in VRAM at ${BASE_URL}; load a model first (auto-launch disabled)."` and exit 1.
  7. Stage 3 & 4: Export `PYTHONUNBUFFERED=1`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `WHISPER_ENDPOINT`, `AUDIOCPP_URL`, `USE_AUDIOCPP=1`. Preserve existing UTF-8 `LC_ALL`/`LANG`/`LC_CTYPE` (e.g. `th_TH.UTF-8`); only fall back to `C.UTF-8` (if available) or `en_US.UTF-8` in `LC_CTYPE`/`LANG` when no UTF-8 locale is active (never force `LC_ALL=en_US.UTF-8`). Run `python3 -u -X utf8 "$RUNNER_SCRIPT" "$WORKSPACE" --endpoint "$ENDPOINT" --model "$MODEL" --lang "$LANG" --mode "$MODE" --reaction-verify --video-file "${WORKSPACE}/video_360p.mp4" --video-url "$VIDEO_URL" --live-chat "${EXTRA_ARGS[@]}"` synchronously in foreground.
  8. On success, run `scripts/audit_gaps.py` (for `anibon_timestamps.md` and `all_timestamps.txt` if present) and `scripts/check_sections.py` (`anibon_timestamps.md` if present), printing warnings if exit != 0 without failing the run, then print output paths.

- [ ] **Step 2: Run `test_launch_local.py` (`TestLaunchLocalSh`) and verify it passes**

Run: `python3 -m unittest skills/anibon-timestamper-local/tests/test_launch_local.py -k TestLaunchLocalSh -v`
Expected: PASS on all `TestLaunchLocalSh` cases.

- [ ] **Step 3: Commit** (optional/when ready)

```bash
git add skills/anibon-timestamper-local/scripts/launch_local.sh skills/anibon-timestamper-local/tests/test_launch_local.py
git commit -m "feat(local): chain end-to-end pipeline and yt-dlp client scan in launch_local.sh"
```

---

### Task 3: Implement End-to-End Chaining & Client Scan in `launch_local.ps1` and `launch_local.bat`

**Files:**
- Modify: `skills/anibon-timestamper-local/scripts/launch_local.ps1:1-66`
- Modify: `skills/anibon-timestamper-local/scripts/launch_local.bat:1-16`
- Test: `skills/anibon-timestamper-local/tests/test_launch_local.py`

**Interfaces:**
- Consumes:
  - PowerShell: `-Target` (alias `-Workspace`, `-VideoId`) `[Endpoint] [Model] [Lang] [Mode] [NoResume] [AdditionalArgs]`
  - Batch: `<VIDEO_ID_OR_URL_OR_WORKSPACE> [ENDPOINT_OR_IP] [MODEL] [LANG] [MODE]`
- Produces: Windows PowerShell and CMD parity with `launch_local.sh` across Stages 1–4.

- [ ] **Step 1: Update `skills/anibon-timestamper-local/scripts/launch_local.ps1`**

Implement exact parity with Task 2 in PowerShell:
  1. Keep `-Workspace` as alias on mandatory positional parameter `$Target` so both `-Workspace ...` and positional `<VIDEO_ID>` work.
  2. Resolve `$RepoRoot` (`Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $ScriptDir))`) and `Push-Location $RepoRoot` (`try/finally Pop-Location`).
  3. Resolve `$Workspace` and `$VideoUrl` (existing dir or 11-char ID/URL regex).
  4. Stage 1: run `python -X utf8 scripts\prepare_video.py ... --format txt --block 150 --overlap 15 --live-chat --whisper-fallback` if `chunks\chunk_00.*` missing; check `$LASTEXITCODE -ne 0`.
  5. Stage 1b: scan `android`, `ios`, `mweb`, `tv`, `web`, `default` with `yt-dlp` `--simulate --no-warnings -O "%(format_id)s %(height)sp %(ext)s"`, download `video_360p.mp4` with `--merge-output-format mp4`, exit non-zero on failure.
  6. Stage 2: normalize `$Endpoint` (IP, `host:port`, base URL, or full OpenAI URL; NO `127.0.0.1` fallback), probe `$ModelsUrl` via `Invoke-RestMethod` (with Bearer key if `$env:TOKENME_API_KEY` / `$env:LM_API_KEY` / `$env:OPENAI_API_KEY` set) + read-only `/api/v1/models` loaded-instance check (NO auto-launch/load). Print clear error and `exit 1` on any failure.
  7. Stage 3 & 4: set UTF-8 console output (`[Console]::OutputEncoding`, `$OutputEncoding`), `PYTHONUNBUFFERED=1`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `WHISPER_ENDPOINT`, `AUDIOCPP_URL`, `USE_AUDIOCPP=1` defaults, run `python -u -X utf8 ...process_chunks_local.py` foreground (`& python ...`), then run `audit_gaps.py` and `check_sections.py`.

- [ ] **Step 2: Update `skills/anibon-timestamper-local/scripts/launch_local.bat`**

Implement parity with Task 2 in Windows Batch (`setlocal EnableExtensions EnableDelayedExpansion`):
  1. Resolve `REPO_ROOT` (`%~dp0..\..\..`), `pushd "%REPO_ROOT%"`.
  2. If `%TARGET%` is an existing directory (`if exist "%TARGET%\NUL"`), extract ID from `.video_url` or folder name; else treat `%TARGET%` as `VIDEO_ID` or URL (extract 11-char ID via short inline `for /f` or `python -c` URL-ID regex? Even cleaner: pure batch for bare ID / `v=` split, or 1-line `python -c` for regex — wait: bare `for /f` handles `v=`, `youtu.be/`, `/live/`, and 11-char ID cleanly, or `yt-dlp --get-id`? Actually `python -c` is guaranteed installed since `python` is required!). Let's keep URL-ID parsing & endpoint HTTP check clean with `curl.exe` (built into Windows 10/11) or `powershell -NoProfile -Command` / `python -c` single-liners if needed — wait: `curl.exe` is standard on Windows 10+ and `python` is required! Using `curl.exe` + simple `set` / `for /f` keeps `.bat` fast and pure CLI chaining.
  3. Stage 1 (`prepare_video.py`), Stage 1b (`for %%C in (android ios mweb tv web default) do ... yt-dlp`), Stage 2 (endpoint normalization + `curl` check, NO `127.0.0.1` fallback, NO auto-launch), Stage 3 (`chcp 65001 >nul`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, `python -u -X utf8 ... process_chunks_local.py`), Stage 4 (`audit_gaps.py`, `check_sections.py`), `popd`.

- [ ] **Step 3: Run full `test_launch_local.py` and existing `skills/anibon-timestamper-local/tests` suite**

Run: `python3 -m unittest skills/anibon-timestamper-local/tests/test_launch_local.py skills/anibon-timestamper-local/tests/test_local_skill_budget.py -v`
Expected: PASS on all tests.

- [ ] **Step 4: Commit** (when ready)

```bash
git add skills/anibon-timestamper-local/scripts/launch_local.ps1 skills/anibon-timestamper-local/scripts/launch_local.bat
git commit -m "feat(local): align launch_local.ps1 and launch_local.bat with end-to-end pipeline"
```

---

### Task 4: Update `SKILL.md` / `hardware-and-endpoints.md` Examples for Single-Command `VIDEO_ID` Launch (If Needed)

**Files:**
- Modify: `skills/anibon-timestamper-local/SKILL.md:82-84` (optional single-line example showing `<VIDEO_ID>` usage while keeping `bash skills/anibon-timestamper-local/scripts/launch_local.sh` token intact for `test_local_skill_budget.py`)
- Modify: `skills/anibon-timestamper-local/references/hardware-and-endpoints.md:99-111` (update `.ps1` / `.bat` example while preserving `launch_local.ps1` and `launch_local.bat` tokens)
- Test: `skills/anibon-timestamper-local/tests/test_local_skill_budget.py`

- [ ] **Step 1: Update doc examples cleanly without exceeding `SKILL.md` 180-line / 12,500-byte budget**
- [ ] **Step 2: Run `python3 -m unittest skills/anibon-timestamper-local/tests/test_local_skill_budget.py -v` and verify PASS**
- [ ] **Step 3: Commit**

```bash
git add skills/anibon-timestamper-local/SKILL.md skills/anibon-timestamper-local/references/hardware-and-endpoints.md
git commit -m "docs(local): document one-command video_id usage for launch_local"
```
