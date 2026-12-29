"""HLS 480p resolution and batch webcam crop sampling via lib.video.chunk_webcam."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from video.chunk_webcam import ChunkWebcamRequest, sample_chunk_webcam_frames
from video.motion_types import FaceBox, LayoutSegment, WindowBounds
from video.obs_layout import detect_obs_layout

PREFERRED_HLS_IDS: Tuple[str, ...] = ("231", "606", "311", "612", "230", "605")
_DEFAULT_BATCH_SIZE = 12
_DEFAULT_RENDER_WORKERS = 6
_MIN_SAFE_PROBE_SEC = 600


@dataclass(frozen=True)
class HlsStream:
    """Resolved YouTube HLS m3u8 playlist descriptor."""

    url: str
    duration_sec: float
    format_id: str


@dataclass(frozen=True)
class WebcamSampleConfig:
    """Inputs for extracting cropped 320x320 webcam frames via chunk_webcam."""

    workspace: Path
    source: Path | str
    duration_sec: float
    step_sec: int = 300
    preferred_corner: str = "auto"
    max_frames: int = 0
    batch_size: int = _DEFAULT_BATCH_SIZE
    render_workers: int = _DEFAULT_RENDER_WORKERS
    pause_file: Optional[Path] = None
    layout_fn: Optional[Callable[..., LayoutSegment]] = None
    render_fn: Optional[Callable[..., bool]] = None


@dataclass(frozen=True)
class WebcamCropResult:
    """Output of stream-wide webcam crop sampling."""

    kept: Tuple[Tuple[int, Path], ...]
    no_webcam_secs: Tuple[int, ...]
    paused: bool = False
    webcam_found: bool = False


def resolve_hls_stream(
    video_id: str,
    timeout: int = 45,
    cookies_from_browser: str = "",
    cookies_file: str = "",
) -> Optional[HlsStream]:
    """Return best <=480p/720p HLS m3u8 stream via yt-dlp without HTTP 403 MP4 seeks."""
    cmd = ["yt-dlp", "-J", "--no-playlist"]
    if cookies_file:
        cmd.extend(["--cookies", cookies_file])
    elif cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    cmd.append(f"https://www.youtube.com/watch?v={video_id}")
    try:
        raw = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout)
        meta = json.loads(raw)
    except (subprocess.SubprocessError, ValueError):
        return None
    formats = [f for f in meta.get("formats", []) if str(f.get("protocol", "")).startswith("m3u8")]
    by_id = {str(f.get("format_id", "")): f for f in formats}
    duration = float(meta.get("duration") or 0.0)
    for fid in PREFERRED_HLS_IDS:
        hit = by_id.get(fid)
        if hit and hit.get("url"):
            return HlsStream(url=str(hit["url"]), duration_sec=duration, format_id=fid)
    return None


def plan_sample_timestamps(duration_sec: float, step_sec: int) -> List[int]:
    """Return sorted sample seconds covering [0, duration_sec)."""
    step = max(1, int(step_sec))
    total = int(duration_sec)
    if total <= 0:
        return [0]
    return list(range(0, total, step))


def _safe_probe_candidates(duration_sec: float) -> List[int]:
    """Build probe seconds avoiding t=0 pre-roll standby cover."""
    total = max(0, int(duration_sec))
    if total <= 10:
        return [0]
    upper = max(0, total - 6)
    raw = (min(_MIN_SAFE_PROBE_SEC, total // 4), total // 2, (3 * total) // 4)
    seen: List[int] = []
    for cand in raw:
        sec = max(0, min(upper, cand))
        if sec not in seen:
            seen.append(sec)
    return seen


def probe_initial_webcam_box(cfg: WebcamSampleConfig) -> Optional[FaceBox]:
    """Locate initial OBS webcam box across non-standby candidate timestamps."""
    layout_fn = cfg.layout_fn or detect_obs_layout
    for sec in _safe_probe_candidates(cfg.duration_sec):
        if cfg.pause_file and cfg.pause_file.exists():
            return None
        bounds = WindowBounds(max(0.0, sec - 3.0), sec + 5.0)
        try:
            layout = layout_fn(cfg.source, bounds, preferred=cfg.preferred_corner)
        except Exception:
            continue
        if layout and layout.webcam_box is not None:
            return layout.webcam_box
    return None


def _frame_sec_from_path(path: Path, fallback: int) -> int:
    stem = path.stem
    if stem.startswith("wc_") and stem[3:].isdigit():
        return int(stem[3:])
    return fallback


def _sample_batch(
    cfg: WebcamSampleConfig, batch_idx: int, batch_secs: List[int], box: FaceBox
) -> List[Tuple[int, Path]]:
    req = ChunkWebcamRequest(
        workspace=Path(cfg.workspace),
        source=cfg.source,
        chunk={"_idx": batch_idx, "items": []},
        target_secs=tuple(batch_secs),
        preferred=cfg.preferred_corner,
        max_frames=len(batch_secs),
        webcam_box=box,
        layout_fn=cfg.layout_fn,
        render_fn=cfg.render_fn,
        pack_sheets=False,
        render_workers=cfg.render_workers,
    )
    rendered = sample_chunk_webcam_frames(req)
    return [(_frame_sec_from_path(Path(f[1]), batch_secs[0]), Path(f[1])) for f in rendered if len(f) >= 2]


def sample_stream_webcam_crops(cfg: WebcamSampleConfig) -> WebcamCropResult:
    """Sample verified 320x320 webcam crops across an entire stream in reprobe batches."""
    secs = plan_sample_timestamps(cfg.duration_sec, cfg.step_sec)
    if cfg.max_frames > 0:
        secs = secs[: cfg.max_frames]
    if cfg.pause_file and cfg.pause_file.exists():
        return WebcamCropResult(kept=(), no_webcam_secs=(), paused=True, webcam_found=False)

    box = probe_initial_webcam_box(cfg)
    if cfg.pause_file and cfg.pause_file.exists():
        return WebcamCropResult(kept=(), no_webcam_secs=(), paused=True, webcam_found=box is not None)
    if box is None:
        return WebcamCropResult(kept=(), no_webcam_secs=tuple(secs), paused=False, webcam_found=False)

    kept_by_sec: dict[int, Path] = {}
    no_webcam: List[int] = []
    step = max(1, int(cfg.batch_size))
    for idx, start in enumerate(range(0, len(secs), step)):
        if cfg.pause_file and cfg.pause_file.exists():
            return WebcamCropResult(
                kept=tuple(sorted(kept_by_sec.items())),
                no_webcam_secs=tuple(no_webcam),
                paused=True,
                webcam_found=True,
            )
        batch = secs[start : start + step]
        hits = _sample_batch(cfg, idx, batch, box)
        hit_secs = {sec for sec, _ in hits}
        for sec, path in hits:
            kept_by_sec[sec] = path
        no_webcam.extend(sec for sec in batch if sec not in hit_secs)
    return WebcamCropResult(
        kept=tuple(sorted(kept_by_sec.items())),
        no_webcam_secs=tuple(no_webcam),
        paused=False,
        webcam_found=True,
    )


__all__ = [
    "HlsStream",
    "PREFERRED_HLS_IDS",
    "WebcamCropResult",
    "WebcamSampleConfig",
    "plan_sample_timestamps",
    "probe_initial_webcam_box",
    "resolve_hls_stream",
    "sample_stream_webcam_crops",
]
