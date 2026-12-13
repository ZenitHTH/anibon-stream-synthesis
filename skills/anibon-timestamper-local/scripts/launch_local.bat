@echo off
setlocal EnableExtensions
if "%~1"=="" (
    echo Usage: launch_local.bat VIDEO_ID_OR_URL_OR_WORKSPACE [ENDPOINT_OR_IP] [MODEL] [LANG] [MODE]
    exit /b 1
)

set "TARGET=%~1"
set "ENDPOINT=%~2"
if "%ENDPOINT%"=="" set "ENDPOINT=100.115.25.30"
set "MODEL=%~3"
if "%MODEL%"=="" set "MODEL=auto"
set "LANG=%~4"
if "%LANG%"=="" set "LANG=th"
set "MODE=%~5"
if "%MODE%"=="" set "MODE=recursive"

setlocal EnableDelayedExpansion
chcp 65001 >nul
set "PYTHONUNBUFFERED=1"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if "!WHISPER_ENDPOINT!"=="" set "WHISPER_ENDPOINT=http://100.115.25.30:8082/inference"
if "!AUDIOCPP_URL!"=="" set "AUDIOCPP_URL=http://100.115.25.30:8080/v1/tasks/run"
if "!USE_AUDIOCPP!"=="" set "USE_AUDIOCPP=1"

set "SCRIPT_DIR=%~dp0"
pushd "!SCRIPT_DIR!..\..\.." >nul
set "REPO_ROOT=!CD!"
set "RUNNER_SCRIPT=!REPO_ROOT!\skills\anibon-timestamper-local\scripts\process_chunks_local.py"

:: ── Input Resolution (Video ID / URL / Existing Workspace) ─────────────────
set "VIDEO_ID="
set "VIDEO_URL="
set "WORKSPACE="
set "ID_TMP=!TEMP!\anibon_id_!RANDOM!.tmp"

if exist "!TARGET!\NUL" (
    pushd "!TARGET!" >nul
    set "WORKSPACE=!CD!"
    popd >nul
    if exist "!WORKSPACE!\.video_url" (
        set /p VIDEO_URL=<"!WORKSPACE!\.video_url"
    )
    python -X utf8 -c "import re,sys; u=sys.argv[1].strip(); w=sys.argv[2]; m=re.fullmatch(r'[A-Za-z0-9_-]{11}',u) or re.search(r'(?:[?&]v=|youtu\.be/|youtube\.com/(?:live|shorts|embed)/)([A-Za-z0-9_-]{11})',u) or re.search(r'youtube_([A-Za-z0-9_-]{11})_workspace',w); vid=m.group(0) if (m and m.lastindex is None) else (m.group(1) if m else ''); url=u or ('https://www.youtube.com/watch?v='+vid if vid else ''); print('VID='+(vid or 'NONE')+'\nURL='+(url or 'NONE'))" "!VIDEO_URL!" "!WORKSPACE!" > "!ID_TMP!"
) else (
    python -X utf8 -c "import re,sys; s=sys.argv[1].strip(); m=re.fullmatch(r'[A-Za-z0-9_-]{11}',s) or re.search(r'(?:[?&]v=|youtu\.be/|youtube\.com/(?:live|shorts|embed)/)([A-Za-z0-9_-]{11})',s); vid=m.group(0) if (m and m.lastindex is None) else (m.group(1) if m else ''); print('VID='+(vid or 'NONE')+'\nURL='+('https://www.youtube.com/watch?v='+vid if vid else 'NONE'))" "!TARGET!" > "!ID_TMP!"
)

for /f "usebackq tokens=1,* delims==" %%A in ("!ID_TMP!") do (
    if "%%A"=="VID" if not "%%B"=="NONE" set "VIDEO_ID=%%B"
    if "%%A"=="URL" if not "%%B"=="NONE" set "VIDEO_URL=%%B"
)
del /f /q "!ID_TMP!" >nul 2>&1

if "!WORKSPACE!"=="" (
    if "!VIDEO_ID!"=="" (
        echo Error: Invalid YouTube ID/URL or missing workspace directory: "!TARGET!" 1>&2
        popd >nul
        exit /b 1
    )
    set "WORKSPACE=%USERPROFILE%\youtube_!VIDEO_ID!_workspace"
    if not exist "!WORKSPACE!" mkdir "!WORKSPACE!"
)

:: ── Active Worker PID Guard ────────────────────────────────────────────────
set "PID_FILE=!WORKSPACE!\timestamper.pid"
if exist "!PID_FILE!" (
    set "EXISTING_PID="
    set /p EXISTING_PID=<"!PID_FILE!"
    if not "!EXISTING_PID!"=="" (
        tasklist /FI "PID eq !EXISTING_PID!" 2>nul | findstr /R "\<!EXISTING_PID!\>" >nul
        if not errorlevel 1 (
            echo Timestamper is already running for this workspace ^(PID: !EXISTING_PID!^).
            echo To stop it first: taskkill /PID !EXISTING_PID! /F
            popd >nul
            exit /b 0
        )
    )
)

:: ── Stage 1a: Scan yt-dlp player_client & Download video_720p.mp4 ──────────
set "VIDEO_OUT=!WORKSPACE!\video_720p.mp4"
set "HAS_V720=0"
set "HAS_VALT=0"
set "HAS_V360=0"
if exist "!VIDEO_OUT!" (
    for %%F in ("!VIDEO_OUT!") do if %%~zF GTR 0 set "HAS_V720=1"
)
if exist "!WORKSPACE!\video.mp4" (
    for %%F in ("!WORKSPACE!\video.mp4") do if %%~zF GTR 0 set "HAS_VALT=1"
)
if exist "!WORKSPACE!\video_360p.mp4" (
    for %%F in ("!WORKSPACE!\video_360p.mp4") do if %%~zF GTR 0 set "HAS_V360=1"
)

if "!HAS_V720!"=="0" if "!HAS_VALT!"=="0" if "!HAS_V360!"=="0" (
    if "!VIDEO_URL!"=="" (
        echo Error: Missing video_720p.mp4 in !WORKSPACE! and no VIDEO_URL available to download. 1>&2
        popd >nul
        exit /b 1
    )
    set "FMT_SPEC=bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/18/best[height<=360][ext=mp4]/best[ext=mp4]"
    set "CHOSEN_CLIENT="
    set "PROBE_TMP=!TEMP!\anibon_probe_!RANDOM!.tmp"
    echo [Stage 1a] Scanning available yt-dlp player_client for !VIDEO_ID! ^(720p^)...
    for %%C in (android ios mweb tv web default) do (
        if "!CHOSEN_CLIENT!"=="" (
            set "PROBE_OUT="
            if "%%C"=="default" (
                yt-dlp -f "!FMT_SPEC!" --simulate --no-warnings -O "%%(format_id)s %%(height)sp %%(ext)s" "!VIDEO_URL!" > "!PROBE_TMP!" 2>nul
            ) else (
                yt-dlp --extractor-args "youtube:player_client=%%C" -f "!FMT_SPEC!" --simulate --no-warnings -O "%%(format_id)s %%(height)sp %%(ext)s" "!VIDEO_URL!" > "!PROBE_TMP!" 2>nul
            )
            if not errorlevel 1 (
                set /p PROBE_OUT=<"!PROBE_TMP!"
            )
            if not "!PROBE_OUT!"=="" (
                set "CHOSEN_CLIENT=%%C"
                echo   -^> Selected client '%%C' ^(format: !PROBE_OUT!^)
            ) else (
                echo   -^> Client '%%C' unavailable.
            )
        )
    )
    del /f /q "!PROBE_TMP!" >nul 2>&1

    if "!CHOSEN_CLIENT!"=="" (
        echo Error: No working yt-dlp player_client found ^(tried: android ios mweb tv web default^). 1>&2
        popd >nul
        exit /b 1
    )
    if "!CHOSEN_CLIENT!"=="default" (
        yt-dlp -f "!FMT_SPEC!" --merge-output-format mp4 -o "!VIDEO_OUT!" "!VIDEO_URL!"
    ) else (
        yt-dlp --extractor-args "youtube:player_client=!CHOSEN_CLIENT!" -f "!FMT_SPEC!" --merge-output-format mp4 -o "!VIDEO_OUT!" "!VIDEO_URL!"
    )
    if errorlevel 1 (
        if exist "!VIDEO_OUT!" del /f /q "!VIDEO_OUT!" >nul 2>&1
        echo Error: yt-dlp download failed with client '!CHOSEN_CLIENT!' for !VIDEO_URL!. 1>&2
        popd >nul
        exit /b 1
    )
    set "DL_OK=0"
    if exist "!VIDEO_OUT!" for %%F in ("!VIDEO_OUT!") do if %%~zF GTR 0 set "DL_OK=1"
    if "!DL_OK!"=="0" (
        if exist "!VIDEO_OUT!" del /f /q "!VIDEO_OUT!" >nul 2>&1
        echo Error: Downloaded video_720p.mp4 is missing or empty. 1>&2
        popd >nul
        exit /b 1
    )
    set "HAS_V720=1"
)

:: ── Stage 1b: Prepare & Chunk ──────────────────────────────────────────────
if not exist "!WORKSPACE!\chunks\chunk_00.*" (
    if "!VIDEO_URL!"=="" (
        echo Error: No chunks found in !WORKSPACE! and no VIDEO_URL available to prepare. 1>&2
        popd >nul
        exit /b 1
    )
    echo [Stage 1b] Preparing transcript, 960x540 storyboard, and livechat in !WORKSPACE!...
    python -u -X utf8 "!REPO_ROOT!\scripts\prepare_video.py" "!VIDEO_URL!" --workspace "!WORKSPACE!" --format txt --block 150 --overlap 15 --live-chat --whisper-fallback
    if errorlevel 1 (
        popd >nul
        exit /b 1
    )
)

:: ── Stage 2: OpenAI-Compatible Endpoint Normalization & Read-Only Check ────
set "EP_TMP=!TEMP!\anibon_ep_!RANDOM!.tmp"
python -X utf8 -c "import json,os,re,sys,urllib.error,urllib.request; from urllib.parse import urlparse,urlunparse; raw=sys.argv[1].strip(); had_scheme=raw.startswith(('http://','https://')); raw=raw if had_scheme else 'http://'+raw; p=urlparse(raw); auth=p.netloc or ''; auth=auth+':1234' if (not had_scheme and p.scheme=='http' and ':' not in auth) else auth; path=p.path.rstrip('/'); path='/v1/chat/completions' if not path else (path+'/chat/completions' if path in ('/v1','/api/v1') else path); base=f'{p.scheme}://{auth}'; ep=urlunparse((p.scheme,auth,path,'','','')); murl=re.sub(r'/chat/completions$','/models',ep) if ep.endswith('/chat/completions') else f'{base}/v1/models'; key=os.environ.get('TOKENME_API_KEY') or os.environ.get('LM_API_KEY') or os.environ.get('OPENAI_API_KEY') or ''; hdr={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}; (hdr.update({'Authorization':f'Bearer {key}'}) if key else None); ns={'req':urllib.request,'hdr':hdr,'murl':murl,'ep':ep,'base':base,'body':'','sys':sys}; exec('try:\n body=req.urlopen(req.Request(murl,headers=hdr),timeout=8).read().decode(\x27utf-8\x27,\x27replace\x27)\nexcept Exception as exc:\n sys.stderr.write(\x27Error: LLM endpoint check failed for \x27+ep+\x27 (probed \x27+murl+\x27): \x27+str(exc)+\x27\\n\x27)\n sys.exit(1)',ns); lms_url=f'{base}/api/v1/models'; ns['lms_url']=lms_url; ns['lms_body']=ns['body'] if murl==lms_url else ''; exec('if not lms_body:\n try:\n  lms_body=req.urlopen(req.Request(lms_url,headers=hdr),timeout=5).read().decode(\x27utf-8\x27,\x27replace\x27)\n except Exception:\n  pass',ns); d=json.loads(ns['lms_body']) if ns['lms_body'].strip().startswith('{') else {}; models=d.get('models'); loaded=any(m.get('loaded_instances') for m in models) if isinstance(models,list) else True; sys.exit(f'Error: No model loaded in VRAM at {base}. Load a model manually first (auto-launch disabled).') if not loaded else print(ep)" "!ENDPOINT!" > "!EP_TMP!"
if errorlevel 1 (
    del /f /q "!EP_TMP!" >nul 2>&1
    popd >nul
    exit /b 1
)
set /p ENDPOINT=<"!EP_TMP!"
del /f /q "!EP_TMP!" >nul 2>&1

:: ── Stage 3: End-to-End Local Processing (Foreground) ──────────────────────
set "VIDEO_ARGS="
if "!HAS_V720!"=="1" (
    set "VIDEO_ARGS=--video-file "!VIDEO_OUT!""
) else if "!HAS_VALT!"=="1" (
    set "VIDEO_ARGS=--video-file "!WORKSPACE!\video.mp4""
) else if "!HAS_V360!"=="1" (
    set "VIDEO_ARGS=--video-file "!WORKSPACE!\video_360p.mp4""
)
if not "!VIDEO_URL!"=="" set "VIDEO_ARGS=!VIDEO_ARGS! --video-url "!VIDEO_URL!""

echo [Stage 3] Running process_chunks_local.py in foreground...
python -u -X utf8 "!RUNNER_SCRIPT!" "!WORKSPACE!" --endpoint "!ENDPOINT!" --model "!MODEL!" --lang "!LANG!" --mode "!MODE!" --reaction-verify --live-chat !VIDEO_ARGS!
if errorlevel 1 (
    popd >nul
    exit /b 1
)

:: ── Stage 4: Final Gate Checks ─────────────────────────────────────────────
echo [Stage 4] Running final gap and section audits...
if exist "!WORKSPACE!\anibon_timestamps.md" (
    python -u -X utf8 "!REPO_ROOT!\scripts\audit_gaps.py" "!WORKSPACE!\anibon_timestamps.md" --chunks-dir "!WORKSPACE!\chunks" || echo Warning: audit_gaps flagged gaps in anibon_timestamps.md
    python -u -X utf8 "!REPO_ROOT!\scripts\check_sections.py" "!WORKSPACE!\anibon_timestamps.md" || echo Warning: check_sections flagged warnings in anibon_timestamps.md
)
if exist "!WORKSPACE!\all_timestamps.txt" (
    python -u -X utf8 "!REPO_ROOT!\scripts\audit_gaps.py" "!WORKSPACE!\all_timestamps.txt" --chunks-dir "!WORKSPACE!\chunks" || echo Warning: audit_gaps flagged gaps in all_timestamps.txt
)

echo Done! Outputs in !WORKSPACE!:
echo   - !WORKSPACE!\anibon_timestamps.md
echo   - !WORKSPACE!\all_timestamps.txt
popd >nul
exit /b 0
