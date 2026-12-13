#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
batch_transcribe_slices.py - Sliced audio transcription via whisper-server.
Supports optional --stem-first vocal/instrumental separation via audio.cpp + Shazam.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

_LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from process.audio_separator_engine import DEFAULT_AUDIOCPP_URL
from process.stem_transcribe import (
    DEFAULT_WHISPER_ENDPOINT,
    StemSliceConfig,
    save_shazam_anchors,
    separate_and_scan_slice,
)


def fmt_timestamp(seconds: float) -> str:
    """Format seconds into HH:MM:SS string."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def get_audio_duration(audio_path: Path) -> float:
    """Extract audio duration in seconds via ffprobe."""
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def extract_slice_wav(audio_path: Path, offset: float, duration: float, out_wav: Path) -> bool:
    """Extract a 48kHz stereo 16-bit PCM WAV slice from audio using ffmpeg."""
    cmd = [
        "ffmpeg", "-y", "-ss", str(offset), "-t", str(duration),
        "-i", str(audio_path), "-ar", "48000", "-ac", "2",
        "-c:a", "pcm_s16le", str(out_wav),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 0


def query_whisper_server(endpoint: str, wav_path: Path, timeout: int = 300) -> dict | None:
    """Post WAV slice to whisper.cpp server and parse verbose_json response."""
    cmd = [
        "curl", "-s", "--fail", "--max-time", str(timeout), endpoint,
        "-H", "Content-Type: multipart/form-data",
        "-F", f"file=@{wav_path}",
        "-F", "language=th",
        "-F", "temperature=0.0",
        "-F", "temperature_inc=0.2",
        "-F", "response_format=verbose_json",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return None


def _read_cached_anchor(slice_json: Path) -> Optional[dict]:
    """Read cached shazam_anchor from slice JSON if present."""
    try:
        data = json.loads(slice_json.read_text(encoding="utf-8"))
        anchor = data.get("shazam_anchor")
        return anchor if isinstance(anchor, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _process_slice_with_anchor(
    audio_path: Path,
    idx: int,
    offset: float,
    dur: float,
    cache_dir: Path,
    endpoint: str,
    stem_cfg: Optional[StemSliceConfig] = None,
    slice_delay: float = 0.0,
) -> tuple[bool, Optional[dict]]:
    """Process one slice (with optional stem separation) and return (ok, shazam_anchor)."""
    slice_json = cache_dir / f"slice_{idx:04d}.json"
    if slice_json.is_file() and slice_json.stat().st_size > 50:
        return True, _read_cached_anchor(slice_json)

    tmp_wav = cache_dir / f"_temp_slice_{idx:04d}.wav"
    stem_dir = cache_dir / f"_stems_{idx:04d}"
    for attempt in range(3):
        try:
            if not extract_slice_wav(audio_path, offset, dur, tmp_wav):
                continue
            whisper_wav, anchor = (
                separate_and_scan_slice(tmp_wav, stem_dir, stem_cfg, offset_sec=offset)
                if stem_cfg is not None
                else (tmp_wav, None)
            )
            result = query_whisper_server(endpoint, whisper_wav)
            if result and "segments" in result:
                if anchor:
                    result["shazam_anchor"] = anchor
                slice_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                if slice_delay > 0:
                    time.sleep(slice_delay)
                return True, anchor
        except Exception as e:
            sys.stderr.write(f"[!] Slice {idx:04d} attempt {attempt+1} error: {e}\n")
        finally:
            if tmp_wav.exists():
                tmp_wav.unlink()
            if stem_dir.exists():
                shutil.rmtree(stem_dir, ignore_errors=True)
        if slice_delay > 0:
            time.sleep(slice_delay)
    return False, None


def process_slice(
    audio_path: Path,
    idx: int,
    offset: float,
    dur: float,
    cache_dir: Path,
    endpoint: str,
    stem_cfg: Optional[StemSliceConfig] = None,
) -> bool:
    """Process a single slice: check cache, extract WAV, query server, save JSON."""
    ok, _ = _process_slice_with_anchor(audio_path, idx, offset, dur, cache_dir, endpoint, stem_cfg)
    return ok


def parse_and_shift_segment(seg: dict, offset: float) -> dict | None:
    """Shift slice-relative segment timestamps to absolute video timestamps."""
    text = seg.get("text", "").strip()
    if not text:
        return None
    start_sec = offset + float(seg.get("start", 0))
    end_sec = offset + float(seg.get("end", 0))
    return {
        "text": text,
        "start": round(start_sec, 2),
        "duration": round(max(0.0, end_sec - start_sec), 2),
        "timestamp": fmt_timestamp(start_sec),
    }


def stitch_all_slices(cache_dir: Path, num_slices: int, slice_dur: float, out_file: Path) -> int:
    """Stitch all cached slice segments into unified raw_transcript.json."""
    all_items: list[dict] = []
    for idx in range(num_slices):
        slice_json = cache_dir / f"slice_{idx:04d}.json"
        if not slice_json.is_file():
            continue
        try:
            data = json.loads(slice_json.read_text(encoding="utf-8"))
            offset = idx * slice_dur
            for s in data.get("segments", []):
                item = parse_and_shift_segment(s, offset)
                if item:
                    all_items.append(item)
        except Exception as e:
            sys.stderr.write(f"[!] Warning reading {slice_json.name}: {e}\n")

    all_items.sort(key=lambda x: x["start"])
    out_file.write_text(json.dumps(all_items, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(all_items)


def run_batch_transcription(
    audio: Path,
    cache_dir: Path,
    out_json: Path,
    endpoint: str,
    workers: int = 1,
    slice_dur: float = 600.0,
    stem_cfg: Optional[StemSliceConfig] = None,
    slice_delay: float = 0.0,
) -> bool:
    """Run batch sliced transcription across all slices with optional stem-first pass."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    total_dur = get_audio_duration(audio)
    num_slices = max(1, int((total_dur + slice_dur - 1) // slice_dur))
    print(f"[*] Audio: {total_dur:.1f}s ({num_slices} slices of {slice_dur}s)", file=sys.stderr)

    anchors: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {}
        for idx in range(num_slices):
            offset = idx * slice_dur
            dur = min(slice_dur, total_dur - offset)
            f = executor.submit(
                _process_slice_with_anchor, audio, idx, offset, dur, cache_dir, endpoint, stem_cfg, slice_delay
            )
            futures[f] = idx

        for fut in concurrent.futures.as_completed(futures):
            idx = futures[fut]
            try:
                ok, anchor = fut.result()
                if anchor:
                    anchors.append(anchor)
                    anchors.sort(key=lambda a: a.get("offset_ms", 0))
                    save_shazam_anchors(anchors, out_json.parent)
                status = "OK" if ok else "FAILED"
                print(f"[{status}] Slice {idx:04d}/{num_slices:04d}", file=sys.stderr)
            except Exception as e:
                print(f"[ERROR] Slice {idx:04d}: {e}", file=sys.stderr)

    count = stitch_all_slices(cache_dir, num_slices, slice_dur, out_json)
    print(f"[*] Stitched {count} segments into {out_json}", file=sys.stderr)
    return count > 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Sliced audio transcription via whisper-server.")
    ap.add_argument("audio", type=Path, help="Path to audio file (audio.opus / audio.wav)")
    ap.add_argument("--workspace", "-w", type=Path, required=True, help="Workspace directory")
    ap.add_argument("--endpoint", "-e", default=DEFAULT_WHISPER_ENDPOINT, help="whisper-server endpoint")
    ap.add_argument("--workers", "-j", type=int, default=1, help="Number of parallel workers")
    ap.add_argument("--stitch-only", action="store_true", help="Only stitch existing cached slices")
    ap.add_argument("--stem-first", action="store_true", help="Separate vocals/inst via audio.cpp before Whisper")
    ap.add_argument("--slice-sec", type=float, default=None, help="Slice duration (120s w/ --stem-first, else 600s)")
    ap.add_argument("--audiocpp-url", default=DEFAULT_AUDIOCPP_URL, help="audio.cpp server URL")
    ap.add_argument("--shazam", action="store_true", help="Enable optional Shazam lookup on instrumental stem")
    ap.add_argument("--no-shazam", action="store_true", help="Disable Shazam scan on instrumental stem")
    ap.add_argument("--shazam-delay", type=float, default=0.5, help="Seconds to wait before each Shazam API call")
    ap.add_argument("--slice-delay", type=float, default=0.25, help="Seconds to sleep after each slice")
    args = ap.parse_args()

    slice_sec = args.slice_sec if args.slice_sec is not None else (120.0 if args.stem_first else 600.0)
    cache_dir = args.workspace / "whisper_slices_cache"
    out_json = args.workspace / "raw_transcript.json"

    if args.stitch_only:
        total_dur = get_audio_duration(args.audio)
        num_slices = max(1, int((total_dur + slice_sec - 1) // slice_sec))
        c = stitch_all_slices(cache_dir, num_slices, slice_sec, out_json)
        print(f"[*] Stitched {c} segments into {out_json}")
        return 0 if c > 0 else 1

    stem_cfg = (
        StemSliceConfig(
            slice_sec=slice_sec,
            audiocpp_url=args.audiocpp_url,
            whisper_endpoint=args.endpoint,
            run_shazam=bool(args.shazam and not args.no_shazam),
            shazam_delay_sec=args.shazam_delay,
        )
        if args.stem_first
        else None
    )
    ok = run_batch_transcription(
        args.audio, cache_dir, out_json, args.endpoint,
        workers=args.workers, slice_dur=slice_sec, stem_cfg=stem_cfg, slice_delay=args.slice_delay,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
