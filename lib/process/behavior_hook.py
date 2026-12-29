"""Orchestration hook wiring chunk_webcam/HLS crops into behavior_scanner for local runs."""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from common.log import log_info, log_warn
from common.resources import plugin_root
from process.behavior_scanner import (
    DEFAULT_WIKI_ROOT,
    BehaviorScanConfig,
    BehaviorTarget,
    collect_webcam_chunk_samples,
    extract_video_id,
    scan_workspace_behaviors,
)
from video.hls_source import (
    WebcamSampleConfig,
    resolve_hls_stream,
    sample_stream_webcam_crops,
)

_LOCAL_VIDEOS = ("video_720p.mp4", "video.mp4", "video_360p.mp4")


@dataclass(frozen=True)
class BehaviorJob:
    """Resolved runtime parameters for scanning one workspace or remote stream."""

    workspace: Path
    video_id: str
    endpoint: str
    model: str
    step_sec: int = 300
    workers: int = 4
    preferred_corner: str = "auto"
    duration_sec: float = 0.0
    video_source: Optional[Path | str] = None
    pause_file: Optional[Path] = None
    resume: bool = True
    dry_run: bool = False
    write_wiki: bool = False
    rebuild_index: bool = False
    wiki_root: Path = DEFAULT_WIKI_ROOT


def _probe_duration_sec(workspace: Path) -> float:
    """Read stream duration from workspace metadata JSON if present."""
    for name in ("info.json", "video_info.json"):
        meta_path = workspace / name
        if not meta_path.is_file():
            continue
        try:
            dur = float(json.loads(meta_path.read_text(encoding="utf-8")).get("duration") or 0.0)
            if dur > 0:
                return dur
        except (OSError, ValueError, TypeError):
            continue
    return 0.0


def _local_video_file(workspace: Path) -> Optional[Path]:
    return next((workspace / name for name in _LOCAL_VIDEOS if (workspace / name).is_file()), None)


def _resolve_crop_source(job: BehaviorJob) -> Tuple[Optional[Path | str], float, str]:
    """Resolve local MP4 or remote HLS 480p m3u8 source plus duration and source kind."""
    if job.video_source:
        src_str = str(job.video_source)
        if src_str.startswith(("http://", "https://")) and ".m3u8" in src_str:
            return src_str, job.duration_sec or _probe_duration_sec(job.workspace), "hls_webcam_480p"
        if Path(src_str).is_file():
            return Path(src_str), job.duration_sec or _probe_duration_sec(job.workspace), "local_webcam_chunk"
    local_mp4 = _local_video_file(job.workspace)
    if local_mp4:
        return local_mp4, job.duration_sec or _probe_duration_sec(job.workspace), "local_webcam_chunk"
    if job.video_id:
        hls = resolve_hls_stream(job.video_id)
        if hls:
            return hls.url, job.duration_sec or hls.duration_sec, "hls_webcam_480p"
    return None, 0.0, "local_webcam_chunk"


def _build_target(job: BehaviorJob) -> Optional[BehaviorTarget]:
    """Reuse cached wc_*.jpg when dense enough, otherwise sample via lib.video.chunk_webcam."""
    cached = collect_webcam_chunk_samples(job.workspace, job.step_sec)
    src, dur, kind = _resolve_crop_source(job)
    expected = max(1, int(dur // max(1, job.step_sec))) if dur > 0 else 0
    if cached and (not src or dur <= 0 or len(cached) >= max(3, expected // 2)):
        return BehaviorTarget(
            workspace=job.workspace,
            video_id=job.video_id,
            source_kind="local_webcam_chunk",
            dry_run=job.dry_run,
            explicit_samples=tuple(cached),
        )
    if not src or dur <= 0:
        return None
    if job.dry_run:
        return BehaviorTarget(workspace=job.workspace, video_id=job.video_id, source_kind=kind, dry_run=True)
    res = sample_stream_webcam_crops(
        WebcamSampleConfig(
            workspace=job.workspace,
            source=src,
            duration_sec=dur,
            step_sec=job.step_sec,
            preferred_corner=job.preferred_corner,
            pause_file=job.pause_file,
        )
    )
    if res.paused:
        return None
    return BehaviorTarget(
        workspace=job.workspace,
        video_id=job.video_id,
        source_kind=kind,
        dry_run=job.dry_run,
        explicit_samples=res.kept,
        no_webcam_secs=res.no_webcam_secs,
    )


def rebuild_behaviors_index(wiki_root: Path) -> bool:
    """Rebuild anibon_wiki/wiki/topics/boat-behaviors.md after scanning."""
    script = wiki_root / "scripts" / "build_behaviors_index.py"
    if not script.is_file():
        return False
    res = subprocess.run([sys.executable, "-X", "utf8", str(script), "--write-sources"], check=False)
    return res.returncode == 0


def run_behavior_job(job: BehaviorJob) -> str:
    """Execute one crop+classify behavior job and optionally rebuild wiki index."""
    target = _build_target(job)
    if target is None:
        log_warn("behavior", f"{job.video_id}: no webcam crops or paused before scan")
        return "empty"
    cfg = BehaviorScanConfig(
        endpoint=job.endpoint,
        model=job.model,
        step_sec=job.step_sec,
        workers=job.workers,
        pause_file=job.pause_file,
        resume=job.resume,
        write_wiki=job.write_wiki,
        wiki_root=job.wiki_root,
    )
    status = scan_workspace_behaviors(target, cfg)
    log_info("behavior", f"{job.video_id}: status={status} mode={target.source_kind}")
    if status == "done" and job.rebuild_index:
        rebuild_behaviors_index(job.wiki_root)
    return status


def run_post_timestamp_behavior_scan(workspace: Path, runtime: Tuple[str, str], args: object) -> str:
    """Run optional post-assembly behavior scan reusing the active LM Studio model."""
    if not getattr(args, "scan_behaviors", False):
        return "skipped"
    endpoint, model = runtime
    vid = extract_video_id(workspace)
    pause_raw = getattr(args, "behavior_pause_file", "") or ""
    job = BehaviorJob(
        workspace=workspace,
        video_id=vid,
        endpoint=endpoint,
        model=model,
        step_sec=int(getattr(args, "behavior_step_sec", 300) or 300),
        workers=1,
        preferred_corner=str(getattr(args, "webcam_corner", "auto") or "auto"),
        video_source=getattr(args, "video_file", None),
        pause_file=Path(pause_raw) if pause_raw else (workspace / ".pause"),
        resume=not bool(getattr(args, "no_resume", False)),
        write_wiki=bool(getattr(args, "behavior_write_wiki", False)),
        rebuild_index=bool(getattr(args, "behavior_write_wiki", False)),
    )
    try:
        return run_behavior_job(job)
    except Exception as exc:
        log_warn("behavior", f"post-assembly behavior scan skipped: {exc}")
        return "error"


__all__ = [
    "BehaviorJob",
    "rebuild_behaviors_index",
    "run_behavior_job",
    "run_post_timestamp_behavior_scan",
]
