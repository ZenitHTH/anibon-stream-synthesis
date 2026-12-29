#!/usr/bin/env python3
"""Compatibility wrapper delegating HLS 480p webcam crop sampling to lib.video.hls_source."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional, Tuple

_LIB_DIR = str(Path(__file__).resolve().parents[2] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from video.hls_source import (
    HlsStream,
    PREFERRED_HLS_IDS as _PREFERRED_HLS_IDS,
    WebcamCropResult,
    WebcamSampleConfig,
    plan_sample_timestamps as plan_timestamps,
    probe_initial_webcam_box,
    resolve_hls_stream as _resolve_hls_obj,
    sample_stream_webcam_crops,
)


def resolve_hls_stream(vid: str) -> Optional[Tuple[str, float, str]]:
    """Return (m3u8_url, duration_sec, format_id) or None."""
    stream = _resolve_hls_obj(vid)
    if not stream:
        return None
    return stream.url, stream.duration_sec, stream.format_id


__all__ = [
    "HlsStream",
    "WebcamCropResult",
    "WebcamSampleConfig",
    "_PREFERRED_HLS_IDS",
    "plan_timestamps",
    "probe_initial_webcam_box",
    "resolve_hls_stream",
    "sample_stream_webcam_crops",
]
