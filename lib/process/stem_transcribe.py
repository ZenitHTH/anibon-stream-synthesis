"""Stem-first slice processing: audio.cpp vocal/inst split + Shazam anchor scan."""
from __future__ import annotations

import array
import asyncio
from dataclasses import dataclass
import math
from pathlib import Path
import time
from typing import Optional
import wave

from common.log import log_warn
from process.audio_separator_engine import DEFAULT_AUDIOCPP_URL, separate_via_audiocpp_api
from process.music.sensor import TrackMetadata, recognize_shazam_slice
from process.signals.detector import save_music_anchors

DEFAULT_WHISPER_ENDPOINT = "http://100.115.25.30:8082/inference"


@dataclass(frozen=True)
class StemSliceConfig:
    """Configuration for stem-first audio slice separation and Shazam scanning."""

    slice_sec: float = 120.0
    audiocpp_url: str = DEFAULT_AUDIOCPP_URL
    whisper_endpoint: str = DEFAULT_WHISPER_ENDPOINT
    run_shazam: bool = False
    shazam_timeout_sec: float = 15.0
    shazam_delay_sec: float = 0.0
    music_rms_threshold: float = 0.025


def _scan_instrumental_shazam(
    inst_wav: Path, offset_sec: float, cfg: StemSliceConfig
) -> Optional[dict]:
    """Run bounded Shazam recognition on instrumental stem and return anchor dict."""
    if not cfg.run_shazam:
        return None
    if cfg.shazam_delay_sec > 0:
        time.sleep(cfg.shazam_delay_sec)
    try:
        coro = asyncio.wait_for(recognize_shazam_slice(str(inst_wav)), timeout=cfg.shazam_timeout_sec)
        track: Optional[TrackMetadata] = asyncio.run(coro)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        log_warn("stem", f"shazam scan failed at {offset_sec:.0f}s ({detail})")
        return None
    if not track:
        return None
    offset_ms = int(round(offset_sec * 1000))
    return {
        "source": "shazam",
        "title": track.title,
        "artist": track.artist,
        "genre": track.genre,
        "about": track.about,
        "offset_ms": offset_ms,
        "start_ms": offset_ms,
        "duration_sec": cfg.slice_sec,
    }


def measure_wav_rms(wav_path: Path) -> float:
    """Compute normalized RMS amplitude (0.0..1.0) of a 16-bit PCM WAV file."""
    if not wav_path.is_file():
        return 0.0
    try:
        with wave.open(str(wav_path), "rb") as wf:
            if wf.getsampwidth() != 2 or wf.getnframes() == 0:
                return 0.0
            sum_sq, n_samples = 0.0, 0
            while chunk := wf.readframes(16384):
                arr = array.array("h")
                arr.frombytes(chunk)
                sum_sq += sum(s * s for s in arr)
                n_samples += len(arr)
            return math.sqrt(sum_sq / n_samples) / 32768.0 if n_samples else 0.0
    except (OSError, EOFError, wave.Error):
        return 0.0


def detect_instrumental_music(
    inst_wav: Path, offset_sec: float, cfg: StemSliceConfig
) -> Optional[dict]:
    """Detect active BGM/song from separated instrumental stem RMS without external API."""
    rms = measure_wav_rms(inst_wav)
    if rms < cfg.music_rms_threshold:
        return None
    offset_ms = int(round(offset_sec * 1000))
    return {
        "source": "stem_rms",
        "type": "music_bgm",
        "title": "",
        "artist": "",
        "rms": round(rms, 4),
        "offset_ms": offset_ms,
        "start_ms": offset_ms,
        "duration_sec": cfg.slice_sec,
    }


def separate_and_scan_slice(
    raw_wav: Path,
    work_dir: Path,
    cfg: StemSliceConfig,
    offset_sec: float = 0.0,
) -> tuple[Path, Optional[dict]]:
    """Separate raw slice via audio.cpp; return (vocals_wav, anchor_or_none)."""
    try:
        vocals_wav, inst_wav = separate_via_audiocpp_api(
            raw_wav, work_dir, server_url=cfg.audiocpp_url
        )
    except Exception as exc:
        log_warn("stem", f"audio.cpp failed at {offset_sec:.0f}s ({exc}); using raw mix")
        return raw_wav, None
    anchor = _scan_instrumental_shazam(inst_wav, offset_sec, cfg) if cfg.run_shazam else None
    if anchor is None:
        anchor = detect_instrumental_music(inst_wav, offset_sec, cfg)
    return vocals_wav, anchor


def save_shazam_anchors(anchors: list[dict], workspace: Path) -> Path:
    """Persist detected music anchors to workspace/music_anchors.json."""
    return save_music_anchors(anchors, workspace)


__all__ = [
    "DEFAULT_WHISPER_ENDPOINT",
    "StemSliceConfig",
    "detect_instrumental_music",
    "measure_wav_rms",
    "save_shazam_anchors",
    "separate_and_scan_slice",
]
