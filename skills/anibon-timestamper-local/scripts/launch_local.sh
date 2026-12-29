#!/usr/bin/env bash
# launch_local.sh — End-to-end foreground runner for anibon-timestamper-local
set -euo pipefail

usage() {
    echo "Usage: $0 <VIDEO_ID_OR_URL_OR_WORKSPACE> [ENDPOINT_OR_IP] [MODEL] [LANG] [MODE] [EXTRA_ARGS...]"
    echo "  VIDEO_ID_OR_URL_OR_WORKSPACE: YouTube ID/URL or existing workspace path"
    echo "  ENDPOINT_OR_IP: OpenAI-compatible URL or IP[:PORT] (default: 100.115.25.30)"
    echo "  MODEL: Model identifier (default: auto)"
    echo "  LANG: Output language th|en (default: th)"
    echo "  MODE: recursive|group (default: recursive)"
    exit 1
}

if [[ $# -lt 1 ]]; then
    usage
fi

TARGET="$1"
ENDPOINT="${2:-100.115.25.30}"
MODEL="${3:-auto}"
LANG_CODE="${4:-th}"
MODE="${5:-recursive}"
EXTRA_ARGS=()
if [[ $# -ge 6 ]]; then
    EXTRA_ARGS=("${@:6}")
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
RUNNER_SCRIPT="${SCRIPT_DIR}/process_chunks_local.py"
cd "$REPO_ROOT"

# ── UTF-8 & service environment (preserve Thai/non-English UTF-8 locales) ───
export PYTHONUNBUFFERED=1
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
export WHISPER_ENDPOINT="${WHISPER_ENDPOINT:-http://100.115.25.30:8082/inference}"
export AUDIOCPP_URL="${AUDIOCPP_URL:-http://100.115.25.30:8080/v1/tasks/run}"
export USE_AUDIOCPP="${USE_AUDIOCPP:-1}"

_utf8_fallback() {
    if locale -a 2>/dev/null | grep -qiE '^C\.(UTF-8|utf8)$'; then
        echo "C.UTF-8"
    else
        echo "en_US.UTF-8"
    fi
}

if [[ -n "${LC_ALL:-}" ]]; then
    if [[ "$LC_ALL" != *UTF-8* && "$LC_ALL" != *utf8* ]]; then
        export LC_ALL="$(_utf8_fallback)"
    fi
else
    active_locale="${LC_CTYPE:-${LANG:-}}"
    if [[ "$active_locale" != *UTF-8* && "$active_locale" != *utf8* ]]; then
        export LC_CTYPE="$(_utf8_fallback)"
    fi
fi

# ── Input Resolution (Video ID / URL / Existing Workspace) ──────────────────
VIDEO_ID=""
VIDEO_URL=""
WORKSPACE=""

extract_video_id() {
    local input="$1"
    if [[ "$input" =~ ^[A-Za-z0-9_-]{11}$ ]]; then
        echo "$input"
    elif [[ "$input" =~ [?\&]v=([A-Za-z0-9_-]{11}) ]]; then
        echo "${BASH_REMATCH[1]}"
    elif [[ "$input" =~ youtu\.be/([A-Za-z0-9_-]{11}) ]]; then
        echo "${BASH_REMATCH[1]}"
    elif [[ "$input" =~ youtube\.com/(live|shorts|embed)/([A-Za-z0-9_-]{11}) ]]; then
        echo "${BASH_REMATCH[2]}"
    fi
}

if [[ -d "$TARGET" ]]; then
    WORKSPACE="$(cd "$TARGET" && pwd)"
    if [[ -f "${WORKSPACE}/.video_url" ]]; then
        VIDEO_URL="$(tr -d '\r\n' < "${WORKSPACE}/.video_url")"
        VIDEO_ID="$(extract_video_id "$VIDEO_URL" || true)"
    fi
    if [[ -z "$VIDEO_ID" && "$WORKSPACE" =~ youtube_([A-Za-z0-9_-]{11})_workspace ]]; then
        VIDEO_ID="${BASH_REMATCH[1]}"
        [[ -z "$VIDEO_URL" ]] && VIDEO_URL="https://www.youtube.com/watch?v=${VIDEO_ID}"
    fi
else
    VIDEO_ID="$(extract_video_id "$TARGET" || true)"
    if [[ -z "$VIDEO_ID" ]]; then
        echo "Error: Invalid YouTube ID/URL or missing workspace directory: $TARGET" >&2
        exit 1
    fi
    VIDEO_URL="https://www.youtube.com/watch?v=${VIDEO_ID}"
    WORKSPACE="${HOME}/youtube_${VIDEO_ID}_workspace"
    mkdir -p "$WORKSPACE"
fi

# ── Active Worker PID Guard ─────────────────────────────────────────────────
PID_FILE="${WORKSPACE}/timestamper.pid"
if [[ -f "$PID_FILE" ]]; then
    EXISTING_PID="$(cat "$PID_FILE" 2>/dev/null || echo "")"
    if [[ -n "$EXISTING_PID" ]] && kill -0 "$EXISTING_PID" 2>/dev/null; then
        echo "Timestamper is already running for this workspace (PID: $EXISTING_PID)."
        echo "To stop it first: kill $EXISTING_PID"
        exit 0
    fi
fi

# ── Stage 1a: Scan yt-dlp player_client & Download video_720p.mp4 ───────────
VIDEO_OUT="${WORKSPACE}/video_720p.mp4"
if [[ ! -s "$VIDEO_OUT" && ! -s "${WORKSPACE}/video.mp4" && ! -s "${WORKSPACE}/video_360p.mp4" ]]; then
    if [[ -z "$VIDEO_URL" ]]; then
        echo "Error: Missing video_720p.mp4 in $WORKSPACE and no VIDEO_URL available to download." >&2
        exit 1
    fi
    FMT_720="bestvideo[height>=480][height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height>=480][height<=720][ext=mp4]"
    FMT_FALLBACK="bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/18/best[height<=360][ext=mp4]/best[ext=mp4]"
    CANDIDATE_CLIENTS=(android ios mweb tv web default)
    CHOSEN_CLIENT=""
    CHOSEN_FMT=""
    LAST_ERR=""

    echo "[Stage 1a] Scanning available yt-dlp player_client for $VIDEO_ID (720p)..."
    for fmt_pass in "$FMT_720" "$FMT_FALLBACK"; do
        for client in "${CANDIDATE_CLIENTS[@]}"; do
            yt_args=(-f "$fmt_pass" --simulate --no-warnings -O "%(format_id)s %(height)sp %(ext)s")
            if [[ "$client" != "default" ]]; then
                yt_args=(--extractor-args "youtube:player_client=${client}" "${yt_args[@]}")
            fi
            if probe_out="$(yt-dlp "${yt_args[@]}" "$VIDEO_URL" 2>&1)" && [[ -n "$probe_out" ]]; then
                CHOSEN_CLIENT="$client"
                CHOSEN_FMT="$fmt_pass"
                echo "  -> Selected client '$client' (format: ${probe_out%%$'\n'*})"
                break 2
            else
                LAST_ERR="$probe_out"
                echo "  -> Client '$client' unavailable."
            fi
        done
    done

    if [[ -z "$CHOSEN_CLIENT" ]]; then
        echo "Error: No working yt-dlp player_client found (tried: ${CANDIDATE_CLIENTS[*]})." >&2
        [[ -n "$LAST_ERR" ]] && echo "Last yt-dlp error: $LAST_ERR" >&2
        exit 1
    fi

    dl_args=(-f "$CHOSEN_FMT" --merge-output-format mp4 -o "$VIDEO_OUT")
    if [[ "$CHOSEN_CLIENT" != "default" ]]; then
        dl_args=(--extractor-args "youtube:player_client=${CHOSEN_CLIENT}" "${dl_args[@]}")
    fi
    if ! yt-dlp "${dl_args[@]}" "$VIDEO_URL" || [[ ! -s "$VIDEO_OUT" ]]; then
        rm -f "$VIDEO_OUT"
        echo "Error: yt-dlp download failed with client '$CHOSEN_CLIENT' for $VIDEO_URL." >&2
        exit 1
    fi
fi

# ── Stage 1b: Prepare & Chunk (960x540-per-tile storyboard from local video) ─
if ! compgen -G "${WORKSPACE}/chunks/chunk_00.*" > /dev/null; then
    if [[ -z "$VIDEO_URL" ]]; then
        echo "Error: No chunks found in $WORKSPACE and no VIDEO_URL available to prepare." >&2
        exit 1
    fi
    echo "[Stage 1b] Preparing transcript, 960x540 storyboard, and livechat in $WORKSPACE..."
    python3 -u -X utf8 "${REPO_ROOT}/scripts/prepare_video.py" "$VIDEO_URL" \
        --workspace "$WORKSPACE" --format txt --block 150 --overlap 15 --live-chat --whisper-fallback
fi

# ── Stage 2: OpenAI-Compatible Endpoint Normalization & Read-Only Check ─────
HAD_SCHEME=0
if [[ "$ENDPOINT" =~ ^https?:// ]]; then
    HAD_SCHEME=1
else
    ENDPOINT="http://${ENDPOINT}"
fi
if [[ "$ENDPOINT" =~ ^(https?)://([^/]+)(/.*)?$ ]]; then
    SCHEME="${BASH_REMATCH[1]}"
    AUTH="${BASH_REMATCH[2]}"
    EP_PATH="${BASH_REMATCH[3]}"
    EP_PATH="${EP_PATH%/}"
    if [[ "$HAD_SCHEME" -eq 0 && "$SCHEME" == "http" && ! "$AUTH" =~ :[0-9]+$ ]]; then
        AUTH="${AUTH}:1234"
    fi
    if [[ -z "$EP_PATH" ]]; then
        EP_PATH="/v1/chat/completions"
    elif [[ "$EP_PATH" == "/v1" || "$EP_PATH" == "/api/v1" ]]; then
        EP_PATH="${EP_PATH}/chat/completions"
    fi
    BASE_URL="${SCHEME}://${AUTH}"
    ENDPOINT="${BASE_URL}${EP_PATH}"
else
    echo "Error: Invalid LLM endpoint format: $ENDPOINT" >&2
    exit 1
fi

if [[ "$ENDPOINT" == */chat/completions ]]; then
    MODELS_URL="${ENDPOINT%/chat/completions}/models"
else
    MODELS_URL="${BASE_URL}/v1/models"
fi

API_KEY="${TOKENME_API_KEY:-${LM_API_KEY:-${OPENAI_API_KEY:-}}}"
CURL_ARGS=(-sS --max-time 8 -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36")
if [[ -n "$API_KEY" ]]; then
    CURL_ARGS+=(-H "Authorization: Bearer ${API_KEY}")
fi

echo "[Stage 2] Checking LLM endpoint $ENDPOINT (via $MODELS_URL)..."
if ! raw_resp="$(curl "${CURL_ARGS[@]}" -w '\n%{http_code}' "$MODELS_URL" 2>&1)"; then
    echo "Error: LLM endpoint unreachable: $ENDPOINT" >&2
    echo "Probed URL : $MODELS_URL" >&2
    echo "Details    : $raw_resp" >&2
    exit 1
fi

http_code="${raw_resp##*$'\n'}"
if [[ ! "$http_code" =~ ^[0-9]{3}$ || "$http_code" -ge 400 ]]; then
    resp_body="${raw_resp%$'\n'*}"
    echo "Error: LLM endpoint check failed (HTTP $http_code) at $MODELS_URL" >&2
    echo "Target     : $ENDPOINT" >&2
    [[ -n "$resp_body" ]] && echo "Response   : $resp_body" >&2
    exit 1
fi

# Read-only LM Studio loaded-instance check (never auto-launches or auto-loads)
LMS_MODELS_URL="${BASE_URL}/api/v1/models"
if [[ "$MODELS_URL" == "$LMS_MODELS_URL" ]]; then
    lms_raw="$raw_resp"
else
    lms_raw="$(curl "${CURL_ARGS[@]}" -w '\n%{http_code}' "$LMS_MODELS_URL" 2>/dev/null || true)"
fi
if [[ -n "$lms_raw" ]]; then
    lms_code="${lms_raw##*$'\n'}"
    if [[ "$lms_code" == "200" ]]; then
        lms_compact="$(printf '%s' "${lms_raw%$'\n'*}" | tr -d '[:space:]')"
        if [[ "$lms_compact" == *'"models":[]'* ]] || [[ "$lms_compact" == *'"models":'* && "$lms_compact" != *'"loaded_instances":[{'* ]]; then
            echo "Error: No model loaded in VRAM at $BASE_URL. Load a model manually first (auto-launch disabled)." >&2
            exit 1
        fi
    fi
fi

# ── Stage 3: End-to-End Local Processing (Foreground) ───────────────────────

PROC_ARGS=(
    "$WORKSPACE"
    --endpoint "$ENDPOINT"
    --model "$MODEL"
    --lang "$LANG_CODE"
    --mode "$MODE"
    --reaction-verify
    --live-chat
)
if [[ -s "$VIDEO_OUT" ]]; then
    PROC_ARGS+=(--video-file "$VIDEO_OUT")
elif [[ -s "${WORKSPACE}/video.mp4" ]]; then
    PROC_ARGS+=(--video-file "${WORKSPACE}/video.mp4")
elif [[ -s "${WORKSPACE}/video_360p.mp4" ]]; then
    PROC_ARGS+=(--video-file "${WORKSPACE}/video_360p.mp4")
fi
if [[ -n "$VIDEO_URL" ]]; then
    PROC_ARGS+=(--video-url "$VIDEO_URL")
fi
if [[ "${SCAN_BEHAVIORS:-0}" == "1" ]]; then
    PROC_ARGS+=(--scan-behaviors)
fi
if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
    PROC_ARGS+=("${EXTRA_ARGS[@]}")
fi

echo "[Stage 1c] Running pre-flight unknown_entities.py..."
UNKNOWN_PY="/tmp/pythainlp_lab/bin/python"
[[ -x "$UNKNOWN_PY" ]] || UNKNOWN_PY="python3"
"$UNKNOWN_PY" -u -X utf8 "${REPO_ROOT}/lib/process/unknown_entities.py" "$WORKSPACE" --top 30 --save || echo "Warning: unknown_entities.py failed"

echo "[Stage 3] Running process_chunks_local.py in foreground..."
python3 -u -X utf8 "$RUNNER_SCRIPT" "${PROC_ARGS[@]}"

# ── Stage 4: Final Gate Checks ──────────────────────────────────────────────
echo "[Stage 4] Running final gap and section audits..."
if [[ -f "${WORKSPACE}/anibon_timestamps.md" ]]; then
    python3 -u -X utf8 "${REPO_ROOT}/scripts/audit_gaps.py" "${WORKSPACE}/anibon_timestamps.md" --chunks-dir "${WORKSPACE}/chunks" || echo "Warning: audit_gaps flagged gaps in anibon_timestamps.md"
    python3 -u -X utf8 "${REPO_ROOT}/scripts/check_sections.py" "${WORKSPACE}/anibon_timestamps.md" || echo "Warning: check_sections flagged warnings in anibon_timestamps.md"
fi
if [[ -f "${WORKSPACE}/all_timestamps.txt" ]]; then
    python3 -u -X utf8 "${REPO_ROOT}/scripts/audit_gaps.py" "${WORKSPACE}/all_timestamps.txt" --chunks-dir "${WORKSPACE}/chunks" || echo "Warning: audit_gaps flagged gaps in all_timestamps.txt"
fi

echo "Done! Outputs in $WORKSPACE:"
echo "  - ${WORKSPACE}/anibon_timestamps.md"
echo "  - ${WORKSPACE}/all_timestamps.txt"
