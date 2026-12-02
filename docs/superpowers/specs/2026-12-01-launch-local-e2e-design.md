# End-to-End `launch_local` Chaining & `yt-dlp` Client Scan Design

## Intent
Run the full `anibon-timestamper-local` workflow from a single `VIDEO_ID` (or YouTube URL) in one foreground invocation of `launch_local.sh`, `launch_local.bat`, or `launch_local.ps1`, without failing when `youtube:player_client=android` is unavailable.

## Scope
- **Modified files**:
  - `skills/anibon-timestamper-local/scripts/launch_local.sh`
  - `skills/anibon-timestamper-local/scripts/launch_local.bat`
  - `skills/anibon-timestamper-local/scripts/launch_local.ps1`
- **Non-goals**:
  - No new Python orchestrator script; scripts chain the existing repository CLI entrypoints directly.
  - No changes to `process_chunks_local.py`, `prepare_video.py`, or `lib/` modules.
  - No automatic fallback to `127.0.0.1` when the target endpoint is unreachable, and no automatic launching or loading of a local LLM.
  - No automatic Stage 5 LLM/World-Identity manual editing (remains post-run per `SKILL.md`).

## Approaches Considered
1. **Shared Python runner (`run_local_pipeline.py`) + `lib/download/ytdlp.py` scanner** — Rejected per user preference for minimal CLI chaining directly inside the three launcher scripts.
2. **Direct CLI chaining in `launch_local.sh`, `launch_local.bat`, and `launch_local.ps1` (Chosen)** — Keeps all stages transparent as direct CLI invocations matching `SKILL.md`, with inline `yt-dlp` `player_client` probing prior to video download.

## Design
1. **Input Resolution (`<VIDEO_ID_OR_URL_OR_WORKSPACE>`)**:
   - Accept either an existing workspace directory (preserving backward compatibility and reading `.video_url` or matching `youtube_<ID>_workspace`) or a raw `VIDEO_ID` / YouTube URL (deriving `https://www.youtube.com/watch?v=<ID>` and `~/youtube_<ID>_workspace` or `%USERPROFILE%\youtube_<ID>_workspace`).
   - Resolve `REPO_ROOT` (`../../..` relative to script directory) and execute Python scripts from `REPO_ROOT`.
2. **Stage 1 — Prepare & Chunk**:
   - If `<WORKSPACE>/chunks/chunk_00.txt` (or `chunk_00.*`) is absent, run:
     `prepare_video.py "<VIDEO_URL>" --workspace "<WORKSPACE>" --format txt --block 150 --overlap 15 --live-chat --whisper-fallback`
3. **Stage 1b — `yt-dlp` Client Scan & `video_360p.mp4` Download**:
   - If `<WORKSPACE>/video_360p.mp4` is absent, probe candidate `youtube:player_client` values in order: `android`, `ios`, `mweb`, `tv`, `web`, `default` (where `default` omits `--extractor-args`).
   - Probe via `yt-dlp [--extractor-args "youtube:player_client=<CLIENT>"] -f "18/best[height<=360][ext=mp4]/bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]" --simulate --no-warnings -O "%(format_id)s %(height)sp %(ext)s" "<VIDEO_URL>"`.
   - Select the first client returning exit code 0 and non-empty format info, log the chosen client/format, and download `<WORKSPACE>/video_360p.mp4` with `--merge-output-format mp4`. Exit non-zero if all clients fail.
4. **Stage 2 — OpenAI-Compatible Endpoint Normalization & Reachability Check (Read-Only, Fail-Fast)**:
   - Accept either a full OpenAI-compatible ("OpenGPT") URL (e.g. `https://api.example.com/v1/chat/completions`, `https://api.tokenme.limited/api/v1/chat/completions`, `http://host:8080`) or a bare IP/host[:port] (e.g. `100.115.25.30` -> `http://100.115.25.30:1234/v1/chat/completions`, `host:8080` -> `http://host:8080/v1/chat/completions`).
   - Check reachability of the configured `<ENDPOINT>` directly; do **not** fall back to `127.0.0.1`. If TCP/HTTP connection fails, print a clear diagnostic error (resolved endpoint URL, host/port, and failure reason) and exit non-zero.
   - Query the server's OpenAI-compatible models endpoint (`<endpoint>` with `/chat/completions` replaced by `/models`, sending `Authorization: Bearer` when `TOKENME_API_KEY` / `LM_API_KEY` / `OPENAI_API_KEY` is set; plus `/api/v1/models` if LM Studio) as a read-only preflight check. Do **not** auto-launch LM Studio or auto-load a model; if auth fails (`401`/`403`), the endpoint errors, or 0 loaded models are reported, print the exact reason and exit non-zero.
5. **Stage 3 — End-to-End Local Processing (Foreground)**:
   - Export `PYTHONUNBUFFERED=1`, UTF-8 flags (`-X utf8`), `WHISPER_ENDPOINT`, `AUDIOCPP_URL`, and `USE_AUDIOCPP=1`.
   - Run `process_chunks_local.py "<WORKSPACE>" --endpoint "<ENDPOINT>" --model "<MODEL>" --lang "<LANG>" --mode "<MODE>" --reaction-verify --video-file "<WORKSPACE>/video_360p.mp4" --video-url "<VIDEO_URL>" --live-chat` synchronously until exit (which runs lyrics resolution, pre-chunk enrichment, Pass 1, garbled collector, Pass 2 assembly, and parity gates while retaining `timestamper.pid` pause/continue support).
6. **Stage 4 — Final Gate Checks**:
   - Run `scripts/audit_gaps.py` on `anibon_timestamps.md` and `all_timestamps.txt`, and `scripts/check_sections.py` on `anibon_timestamps.md`, then print completion paths.

## Left to Implementation
- Exact Windows CMD/PowerShell syntax parity (`setlocal EnableDelayedExpansion` in `.bat`, `Invoke-RestMethod` / `Test-NetConnection` or `TcpClient` in `.ps1`) and syntax/dry-run verification.
