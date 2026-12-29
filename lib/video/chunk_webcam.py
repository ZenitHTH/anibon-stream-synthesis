"""Per-chunk Pass 1 webcam closeup sampler reusing OBS layout and ffmpeg helpers."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from common.config import PASS1_WEBCAM_FRAMES, WEBCAM_CORNER
from common.time import fmt_ts
from video.face_detector import check_afk_room_cues, is_dark_blank_jpeg, verify_rendered_crop_has_face
from video.face_motion import _export_vf, _render_single_jpeg
from video.motion_types import FaceBox, LayoutSegment, WindowBounds
from video.obs_layout import detect_obs_layout
from video.webcam_storyboard import assemble_webcam_storyboard

_WC_EXPORT_SIZE = 320


@dataclass(frozen=True)
class ChunkWebcamRequest:
    """Bundled inputs for sampling Pass 1 cropped webcam keyframes per chunk."""

    workspace: Path
    source: Optional[Path | str]
    chunk: dict
    target_secs: Tuple[int, ...] = ()
    preferred: str = WEBCAM_CORNER
    max_frames: int = PASS1_WEBCAM_FRAMES
    webcam_box: Optional[FaceBox] = None
    layout_fn: Optional[Callable[..., LayoutSegment]] = None
    render_fn: Optional[Callable[..., bool]] = None
    pack_sheets: bool = True
    render_workers: int = 1


def _is_valid_media(source: Optional[Path | str]) -> bool:
    """Check whether video source is a remote URL or existing file."""
    return bool(source) and (str(source).startswith(("http://", "https://")) or Path(str(source)).is_file())


def _select_fallback_seconds(items: list, max_frames: int) -> List[int]:
    """Select evenly spaced fallback timestamps across chunk items."""
    if not items or max_frames <= 0:
        return []
    lo = int(float(items[0].get("start", 0) or 0))
    hi = int(float(items[-1].get("start", lo) or lo)) + 5
    if max_frames == 1 or (hi - lo) < 20:
        return [(lo + hi) // 2]
    step = max(15, (hi - lo) // (max_frames + 1))
    return [lo + step * (i + 1) for i in range(max_frames) if (lo + step * (i + 1)) < hi][:max_frames]


def _load_or_render_wc(req: ChunkWebcamRequest, sec: int, vf: str) -> Optional[Tuple[str, Path, str, str]]:
    """Return cached or freshly rendered 320x320 webcam frame 4-tuple, skipping blank frames."""
    out_jpg = Path(req.workspace) / "frames" / "webcam_chunk" / f"wc_{sec:06d}.jpg"
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    if out_jpg.is_file() and is_dark_blank_jpeg(out_jpg):
        out_jpg.unlink(missing_ok=True)
    if not out_jpg.is_file() or out_jpg.stat().st_size == 0:
        ok = (req.render_fn or _render_single_jpeg)((str(req.source), vf), out_jpg, float(sec))
        if not ok or not out_jpg.is_file():
            return None
        if is_dark_blank_jpeg(out_jpg):
            out_jpg.unlink(missing_ok=True)
            return None
    b64 = base64.b64encode(out_jpg.read_bytes()).decode("ascii")
    return (fmt_ts(sec), out_jpg, b64, "WEBCAM CLOSEUP")


def _chunked_sheets(frames: list, ws: Path, ch_idx: int) -> List[Tuple[str, Path, str, str]]:
    """Pack webcam frames into 1 or 2 tiled storyboard sheets (<= 9 frames per sheet)."""
    if len(frames) < 2:
        return frames
    sheets: List[Tuple[str, Path, str, str]] = []
    for part, start in enumerate(range(0, len(frames), 9)):
        batch = frames[start : start + 9]
        sheet_path = ws / "frames" / "webcam_chunk" / f"wc_sheet_{ch_idx:02d}_{part}.jpg"
        sheet = assemble_webcam_storyboard(batch, sheet_path)
        if sheet is None:
            return frames
        sheets.append(sheet)
    return sheets


def is_verified_webcam_frame(img_path: Path) -> bool:
    """Return True when rendered crop shows verified streamer face+cues or empty AFK desk."""
    if verify_rendered_crop_has_face(img_path, require_cues=True):
        return True
    if verify_rendered_crop_has_face(img_path, require_cues=False):
        return False
    return check_afk_room_cues(img_path)


def _filter_verified_webcam_frames(frames: list) -> list:
    """Keep face+mic+sticker frames or empty-desk AFK room frames; drop zero-face/non-streamer UI garbage."""
    if not frames:
        return frames
    face_ok = [f for f in frames if verify_rendered_crop_has_face(Path(f[1]), require_cues=False)]
    cue_ok = [f for f in face_ok if verify_rendered_crop_has_face(Path(f[1]), require_cues=True)]
    face_set = {id(f) for f in face_ok}
    afk_ok = [f for f in frames if id(f) not in face_set and check_afk_room_cues(Path(f[1]))]
    if cue_ok or afk_ok:
        cue_set = {id(f) for f in (cue_ok + afk_ok)}
        return [f for f in frames if id(f) in cue_set]
    return face_ok


def _render_with_blank_reprobe(req: ChunkWebcamRequest, sec: int, vf: str) -> Optional[Tuple[str, Path, str, str]]:
    """Render with initial vf; if dark/blank under auto mode, re-probe this timestamp once."""
    frame = _load_or_render_wc(req, sec, vf)
    if frame is not None or req.preferred != "auto":
        return frame
    layout = (req.layout_fn or detect_obs_layout)(
        req.source, WindowBounds(max(0.0, sec - 2.0), sec + 4.0), preferred="auto"
    )
    new_box = layout.webcam_box if (layout and layout.layout not in ("auto-tracked", "none")) else None
    if new_box is None:
        return None
    return _load_or_render_wc(req, sec, _export_vf(new_box, _WC_EXPORT_SIZE))


def _render_frames_parallel(req: ChunkWebcamRequest, secs: List[int], vf: str) -> list:
    """Render frames for secs concurrently (ffmpeg network seeks dominate), preserving order."""
    workers = max(1, min(int(req.render_workers), len(secs)))
    if workers == 1:
        results = [_render_with_blank_reprobe(req, sec, vf) for sec in secs]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda sec: _render_with_blank_reprobe(req, sec, vf), secs))
    return [f for f in results if f is not None]


def sample_chunk_webcam_frames(req: ChunkWebcamRequest) -> List[Tuple[str, Path, str, str]]:
    """Sample cropped HD webcam closeup JPEGs and pack as storyboard sheet(s) for Pass 1."""
    if not _is_valid_media(req.source) or req.max_frames <= 0:
        return []
    secs = sorted(req.target_secs[:req.max_frames]) if req.target_secs else _select_fallback_seconds(req.chunk.get("items", []), req.max_frames)
    if not secs:
        return []
    box = req.webcam_box
    if box is None:
        layout = (req.layout_fn or detect_obs_layout)(req.source, WindowBounds(max(0.0, secs[0] - 3.0), secs[0] + 5.0), preferred=req.preferred)
        box = layout.webcam_box
    if box is None:
        return []
    vf = _export_vf(box, _WC_EXPORT_SIZE)
    frames = _render_frames_parallel(req, secs, vf)
    from video.chunk_webcam_reprobe import ReprobePlan, reprobe_switched_frames
    frames = reprobe_switched_frames(req, frames, ReprobePlan(secs, box, lambda b: _export_vf(b, _WC_EXPORT_SIZE), _load_or_render_wc))
    frames = _filter_verified_webcam_frames(frames)
    if not req.pack_sheets:
        return frames
    return _chunked_sheets(frames, Path(req.workspace), int(req.chunk.get("_idx", 0) or 0))


__all__ = ["ChunkWebcamRequest", "sample_chunk_webcam_frames"]
