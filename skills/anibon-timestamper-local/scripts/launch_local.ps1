param(
    [Parameter(Mandatory=$true, Position=0)]
    [Alias("Workspace", "VideoId")]
    [string]$Target,
    [Parameter(Position=1)]
    [string]$Endpoint = "100.115.25.30",
    [Parameter(Position=2)]
    [string]$Model = "auto",
    [Parameter(Position=3)]
    [string]$Lang = "th",
    [Parameter(Position=4)]
    [string]$Mode = "recursive",
    [switch]$NoResume,
    [string]$AdditionalArgs = ""
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# UTF-8 & service environment (safe for Thai and non-English locales)
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $Utf8NoBom
[Console]::OutputEncoding = $Utf8NoBom
$OutputEncoding = $Utf8NoBom
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
if (-not $env:WHISPER_ENDPOINT) { $env:WHISPER_ENDPOINT = "http://100.115.25.30:8082/inference" }
if (-not $env:AUDIOCPP_URL) { $env:AUDIOCPP_URL = "http://100.115.25.30:8080/v1/tasks/run" }
if (-not $env:USE_AUDIOCPP) { $env:USE_AUDIOCPP = "1" }

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $ScriptDir))
$RunnerScript = Join-Path $ScriptDir "process_chunks_local.py"

function Fail-Exit([string]$Message, [int]$Code = 1) {
    [Console]::Error.WriteLine("Error: $Message")
    exit $Code
}

function Extract-VideoId([string]$InputVal) {
    if ($InputVal -match "^[A-Za-z0-9_-]{11}$") { return $InputVal }
    if ($InputVal -match "[?&]v=([A-Za-z0-9_-]{11})") { return $Matches[1] }
    if ($InputVal -match "youtu\.be/([A-Za-z0-9_-]{11})") { return $Matches[1] }
    if ($InputVal -match "youtube\.com/(?:live|shorts|embed)/([A-Za-z0-9_-]{11})") { return $Matches[1] }
    return ""
}

$VideoId = ""
$VideoUrl = ""
$WorkspacePath = ""

if (Test-Path $Target -PathType Container) {
    $WorkspacePath = (Resolve-Path $Target).Path
    $UrlFile = Join-Path $WorkspacePath ".video_url"
    if (Test-Path $UrlFile -PathType Leaf) {
        $VideoUrl = ([string](Get-Content -Raw -Encoding UTF8 $UrlFile -ErrorAction SilentlyContinue)).Trim()
        $VideoId = Extract-VideoId $VideoUrl
    }
    if (-not $VideoId -and $WorkspacePath -match "youtube_([A-Za-z0-9_-]{11})_workspace") {
        $VideoId = $Matches[1]
        if (-not $VideoUrl) { $VideoUrl = "https://www.youtube.com/watch?v=$VideoId" }
    }
} else {
    $VideoId = Extract-VideoId $Target
    if (-not $VideoId) {
        Fail-Exit "Invalid YouTube ID/URL or missing workspace directory: $Target"
    }
    $VideoUrl = "https://www.youtube.com/watch?v=$VideoId"
    $WorkspacePath = Join-Path $HOME "youtube_${VideoId}_workspace"
    New-Item -ItemType Directory -Force -Path $WorkspacePath | Out-Null
}

# Active worker PID guard
$PidFile = Join-Path $WorkspacePath "timestamper.pid"
if (Test-Path $PidFile -PathType Leaf) {
    $ExistingPidText = ([string](Get-Content -Raw $PidFile -ErrorAction SilentlyContinue)).Trim()
    if ($ExistingPidText -match "^\d+$") {
        $Proc = Get-Process -Id ([int]$ExistingPidText) -ErrorAction SilentlyContinue
        if ($Proc) {
            Write-Host "Timestamper is already running for this workspace (PID: $ExistingPidText)."
            Write-Host "To stop it first: Stop-Process -Id $ExistingPidText"
            exit 0
        }
    }
}

Push-Location $RepoRoot
try {
    # Stage 1a: Scan yt-dlp player_client & Download video_720p.mp4
    $VideoOut = Join-Path $WorkspacePath "video_720p.mp4"
    $AltVideo = Join-Path $WorkspacePath "video.mp4"
    $LegacyVideo = Join-Path $WorkspacePath "video_360p.mp4"
    $HasVideoOut = (Test-Path $VideoOut -PathType Leaf) -and ((Get-Item $VideoOut).Length -gt 0)
    $HasAltVideo = (Test-Path $AltVideo -PathType Leaf) -and ((Get-Item $AltVideo).Length -gt 0)
    $HasLegacyVideo = (Test-Path $LegacyVideo -PathType Leaf) -and ((Get-Item $LegacyVideo).Length -gt 0)

    if (-not $HasVideoOut -and -not $HasAltVideo -and -not $HasLegacyVideo) {
        if (-not $VideoUrl) {
            Fail-Exit "Missing video_720p.mp4 in $WorkspacePath and no VideoUrl available to download."
        }
        $FmtSpec = "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/18/best[height<=360][ext=mp4]/best[ext=mp4]"
        $CandidateClients = @("android", "ios", "mweb", "tv", "web", "default")
        $ChosenClient = ""
        $LastErr = ""

        Write-Host "[Stage 1a] Scanning available yt-dlp player_client for $VideoId (720p)..."
        foreach ($Client in $CandidateClients) {
            $ProbeArgs = @("-f", $FmtSpec, "--simulate", "--no-warnings", "-O", "%(format_id)s %(height)sp %(ext)s", $VideoUrl)
            if ($Client -ne "default") {
                $ProbeArgs = @("--extractor-args", "youtube:player_client=$Client") + $ProbeArgs
            }
            $PrevPref = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $ProbeOut = (& yt-dlp @ProbeArgs 2>&1 | Out-String).Trim()
                $ProbeCode = $LASTEXITCODE
            } finally {
                $ErrorActionPreference = $PrevPref
            }
            if ($ProbeCode -eq 0 -and $ProbeOut) {
                $ChosenClient = $Client
                $FirstLine = ($ProbeOut -split "`r?`n")[0]
                Write-Host "  -> Selected client '$Client' (format: $FirstLine)"
                break
            } else {
                $LastErr = $ProbeOut
                Write-Host "  -> Client '$Client' unavailable."
            }
        }

        if (-not $ChosenClient) {
            Fail-Exit "No working yt-dlp player_client found (tried: $($CandidateClients -join ', ')).`nLast yt-dlp error: $LastErr"
        }

        $DlArgs = @("-f", $FmtSpec, "--merge-output-format", "mp4", "-o", $VideoOut, $VideoUrl)
        if ($ChosenClient -ne "default") {
            $DlArgs = @("--extractor-args", "youtube:player_client=$ChosenClient") + $DlArgs
        }
        & yt-dlp @DlArgs
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VideoOut -PathType Leaf) -or ((Get-Item $VideoOut).Length -le 0)) {
            if (Test-Path $VideoOut) { Remove-Item -Force $VideoOut -ErrorAction SilentlyContinue }
            Fail-Exit "yt-dlp download failed with client '$ChosenClient' for $VideoUrl."
        }
    }

    # Stage 1b: Prepare & Chunk
    $ChunksDir = Join-Path $WorkspacePath "chunks"
    $HasChunks = (Test-Path $ChunksDir -PathType Container) -and ((Get-ChildItem -Path $ChunksDir -Filter "chunk_00.*" -ErrorAction SilentlyContinue).Count -gt 0)
    if (-not $HasChunks) {
        if (-not $VideoUrl) {
            Fail-Exit "No chunks found in $WorkspacePath and no VideoUrl available to prepare."
        }
        Write-Host "[Stage 1b] Preparing transcript, 960x540 storyboard, and livechat in $WorkspacePath..."
        & python -u -X utf8 (Join-Path $RepoRoot "scripts\prepare_video.py") $VideoUrl `
            --workspace $WorkspacePath --format txt --block 150 --overlap 15 --live-chat --whisper-fallback
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    # Stage 2: OpenAI-Compatible Endpoint Normalization & Read-Only Check (no fallback, no auto-launch)
    $RawEndpoint = $Endpoint.Trim()
    $HadScheme = $RawEndpoint -match "^https?://"
    if (-not $HadScheme) {
        $RawEndpoint = "http://$RawEndpoint"
    }
    try {
        $Builder = [System.UriBuilder]::new($RawEndpoint)
    } catch {
        Fail-Exit "Invalid LLM endpoint format: $Endpoint"
    }
    if (-not $HadScheme -and $Builder.Scheme -eq "http" -and $Builder.Uri.IsDefaultPort) {
        $Builder.Port = 1234
    }
    $EpPath = $Builder.Path.TrimEnd("/")
    if (-not $EpPath) {
        $EpPath = "/v1/chat/completions"
    } elseif ($EpPath -eq "/v1" -or $EpPath -eq "/api/v1") {
        $EpPath = "${EpPath}/chat/completions"
    }
    $Builder.Path = $EpPath
    $Endpoint = $Builder.Uri.AbsoluteUri
    $BaseBuilder = [System.UriBuilder]::new($Builder.Uri)
    $BaseBuilder.Path = ""
    $BaseBuilder.Query = ""
    $BaseBuilder.Fragment = ""
    $BaseUrl = $BaseBuilder.Uri.AbsoluteUri.TrimEnd("/")

    if ($Endpoint -match "/chat/completions$") {
        $ModelsUrl = $Endpoint -replace "/chat/completions$", "/models"
    } else {
        $ModelsUrl = "${BaseUrl}/v1/models"
    }

    $ApiKey = $env:TOKENME_API_KEY
    if (-not $ApiKey) { $ApiKey = $env:LM_API_KEY }
    if (-not $ApiKey) { $ApiKey = $env:OPENAI_API_KEY }
    $Headers = @{ "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36" }
    if ($ApiKey) { $Headers["Authorization"] = "Bearer $ApiKey" }

    Write-Host "[Stage 2] Checking LLM endpoint $Endpoint (via $ModelsUrl)..."
    try {
        $ModelsResp = Invoke-RestMethod -Uri $ModelsUrl -Headers $Headers -TimeoutSec 8 -ErrorAction Stop
    } catch {
        Fail-Exit "LLM endpoint check failed for $Endpoint (probed $ModelsUrl): $($_.Exception.Message)"
    }

    $LmsModelsUrl = "${BaseUrl}/api/v1/models"
    $LmsResp = $null
    if ($ModelsUrl -eq $LmsModelsUrl) {
        $LmsResp = $ModelsResp
    } else {
        try {
            $LmsResp = Invoke-RestMethod -Uri $LmsModelsUrl -Headers $Headers -TimeoutSec 5 -ErrorAction Stop
        } catch {
            $LmsResp = $null
        }
    }
    if ($LmsResp -and ($null -ne $LmsResp.models)) {
        $LoadedCount = @($LmsResp.models | Where-Object { $_.loaded_instances -and $_.loaded_instances.Count -gt 0 }).Count
        if ($LoadedCount -eq 0) {
            Fail-Exit "No model loaded in VRAM at $BaseUrl. Load a model manually first (auto-launch disabled)."
        }
    }

    # Stage 3: End-to-End Local Processing (Foreground)
    $ProcArgs = @(
        "-u", "-X", "utf8", $RunnerScript, $WorkspacePath,
        "--endpoint", $Endpoint,
        "--model", $Model,
        "--lang", $Lang,
        "--mode", $Mode,
        "--reaction-verify",
        "--live-chat"
    )
    if ((Test-Path $VideoOut -PathType Leaf) -and ((Get-Item $VideoOut).Length -gt 0)) {
        $ProcArgs += @("--video-file", $VideoOut)
    } elseif ((Test-Path $AltVideo -PathType Leaf) -and ((Get-Item $AltVideo).Length -gt 0)) {
        $ProcArgs += @("--video-file", $AltVideo)
    } elseif ((Test-Path $LegacyVideo -PathType Leaf) -and ((Get-Item $LegacyVideo).Length -gt 0)) {
        $ProcArgs += @("--video-file", $LegacyVideo)
    }
    if ($VideoUrl) { $ProcArgs += @("--video-url", $VideoUrl) }
    if ($NoResume) { $ProcArgs += "--no-resume" }
    if ($AdditionalArgs) {
        $ExtraSplit = @($AdditionalArgs -split "\s+" | Where-Object { $_ })
        if ($ExtraSplit.Count -gt 0) { $ProcArgs += $ExtraSplit }
    }

    Write-Host "[Stage 3] Running process_chunks_local.py in foreground..."
    & python @ProcArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    # Stage 4: Final Gate Checks
    Write-Host "[Stage 4] Running final gap and section audits..."
    $OutMd = Join-Path $WorkspacePath "anibon_timestamps.md"
    $OutAll = Join-Path $WorkspacePath "all_timestamps.txt"
    $AuditScript = Join-Path $RepoRoot "scripts\audit_gaps.py"
    $SectionsScript = Join-Path $RepoRoot "scripts\check_sections.py"

    if (Test-Path $OutMd -PathType Leaf) {
        & python -u -X utf8 $AuditScript $OutMd --chunks-dir $ChunksDir
        if ($LASTEXITCODE -ne 0) { Write-Warning "audit_gaps flagged gaps in anibon_timestamps.md" }
        & python -u -X utf8 $SectionsScript $OutMd
        if ($LASTEXITCODE -ne 0) { Write-Warning "check_sections flagged warnings in anibon_timestamps.md" }
    }
    if (Test-Path $OutAll -PathType Leaf) {
        & python -u -X utf8 $AuditScript $OutAll --chunks-dir $ChunksDir
        if ($LASTEXITCODE -ne 0) { Write-Warning "audit_gaps flagged gaps in all_timestamps.txt" }
    }

    Write-Host "Done! Outputs in ${WorkspacePath}:"
    Write-Host "  - $OutMd"
    Write-Host "  - $OutAll"
    exit 0
} finally {
    Pop-Location
}
