#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
whisper_dispatcher.py — Hardware-Aware Audio Slicer & Whisper.cpp Queue Dispatcher.

Orchestrates ground-truth audio verification for garbled transcript notes:
1. Profiles hardware (CPU cores, Apple Silicon Metal GPU, CUDA) to determine safe concurrency.
2. Auto-discovers local whisper.cpp binary and GGML models.
3. Ingests spotter garble candidates from garbled_notes_raw/ or JSON.
4. Clusters nearby timestamps into unified audio slices (deduplication).
5. Slices audio via ffmpeg (16kHz Mono PCM WAV).
6. Dispatches slices through a parallel worker pool to whisper-cli.
7. Aligns phonetic ground truth and writes clean garbled_notes.json.

Exit codes:
  0 = Success
  1 = Runtime error / Missing audio or whisper engine
  64 = Usage / Validation error
"""

import argparse
import concurrent.futures
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from process.whisper_phonetic import normalize_phonetic_thai, sliding_phonetic_match
from process.whisper_server import (
    WhisperServerSession,
    build_whisper_initial_prompt,
    parse_server_segments,
    query_whisper_server_http,
)

_LIB_DIR = str(Path(__file__).resolve().parent.parent)
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)


# ==============================================================================
# 1. Hardware Profiler
# ==============================================================================

class HardwareProfile:
    def __init__(self):
        self.os_type = platform.system().lower()
        self.machine = platform.machine().lower()
        self.cpu_cores = os.cpu_count() or 4
        self.is_apple_silicon = (self.os_type == "darwin" and "arm" in self.machine)
        self.device_id = None
        
        if self.is_apple_silicon:
            self.max_workers = min(3, max(1, self.cpu_cores // 4))
            self.threads_per_worker = 4
            self.backend_name = "Apple Silicon Metal GPU"
        elif self.os_type == "windows":
            # Check for Tesla P100 (Vulkan device 1)
            self.max_workers = 2
            self.threads_per_worker = 4
            self.device_id = 1
            self.backend_name = "Tesla P100 Vulkan GPU (device 1)"
        else:
            self.max_workers = 1
            self.threads_per_worker = max(1, self.cpu_cores - 1)
            self.backend_name = f"CPU Thread Pool ({self.threads_per_worker} threads)"

    def __repr__(self) -> str:
        return (f"<HardwareProfile os={self.os_type} arch={self.machine} "
                f"cores={self.cpu_cores} backend='{self.backend_name}' "
                f"workers={self.max_workers} threads={self.threads_per_worker}>")


# ==============================================================================
# 2. Binary & Model Discovery
# ==============================================================================

def find_whisper_cli(custom_path: Optional[str] = None) -> Optional[str]:
    if custom_path and os.path.isfile(custom_path) and os.access(custom_path, os.X_OK):
        return custom_path
    if os.environ.get("WHISPER_ENDPOINT"):
        return "remote-server"
    
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "whisper.cpp", "build", "bin", "whisper-cli"),
        os.path.join(home, "whisper.cpp", "main"),
        "/opt/homebrew/bin/whisper-cli",
        "/usr/local/bin/whisper-cli",
        shutil.which("whisper-cli") or "",
        shutil.which("whisper") or ""
    ]
    for p in candidates:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
        if p and os.name == "nt" and os.path.isfile(p + ".exe"):
            return p + ".exe"
    return None


def find_whisper_model(custom_path: Optional[str] = None) -> Optional[str]:
    if custom_path and os.path.isfile(custom_path):
        return custom_path
    if os.environ.get("WHISPER_ENDPOINT"):
        return "remote-model"
    
    home = os.path.expanduser("~")
    model_dirs = [
        os.path.join(home, "whisper.cpp", "models"),
        os.path.join(home, ".cache", "whisper"),
        os.path.join(home, ".whisper")
    ]
    
    preferred = [
        "ggml-large-v3-turbo.bin",
        "ggml-large-v3.bin",
        "ggml-large.bin",
        "ggml-medium.bin",
        "ggml-small.bin",
        "ggml-base.bin"
    ]
    
    for m_dir in model_dirs:
        if not os.path.isdir(m_dir):
            continue
        for pref in preferred:
            p = os.path.join(m_dir, pref)
            if os.path.isfile(p):
                return p
        for p in glob.glob(os.path.join(m_dir, "*.bin")):
            if os.path.isfile(p):
                return p
    return None


def load_master_dictionary_matcher() -> List[Tuple[re.Pattern, str]]:
    """Load compiled patterns from garbled_replacements.json to pre-resolve known tokens."""
    from common.cleaner import load_replacements
    return load_replacements()


# ==============================================================================
# 3. Candidate Ingestion & Timestamp Clustering
# ==============================================================================

def parse_time_str(ts: str) -> int:
    parts = [int(p) for p in ts.strip().split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    elif len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return int(ts)


def format_time_sec(sec: int) -> str:
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def detect_repetition_anomaly(transcript_text: str, max_repeat_ratio: float = 0.20) -> bool:
    """Detect Whisper attention collapse / repetition loops in Thai/mixed speech."""
    if not transcript_text or len(transcript_text.strip()) < 10:
        return False
    text = transcript_text.strip()
    match = re.search(r"(.{1,40}?)(?:\s*\1){3,}", text)
    if match:
        span_ratio = len(match.group(0)) / len(text)
        if span_ratio >= max_repeat_ratio or len(match.group(0)) >= 30:
            return True
    words = text.split()
    if len(words) < 4:
        return False
    from collections import Counter
    counts = Counter(words)
    most_common, freq = counts.most_common(1)[0]
    return freq >= 4 and (freq * len(most_common) / len(text)) >= max_repeat_ratio


def scrub_repetition_loop(text: str) -> str:
    """Scrub attention-collapse repetition loops down to a single clean utterance."""
    if not text:
        return ""
    cleaned = re.sub(r"(.{2,40}?)(?:\s*\1){2,}", r"\1", text)
    cleaned = re.sub(r"(.)\1{4,}", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= 3 and len(text) >= 15:
        return ""
    return cleaned


def load_raw_candidates(notes_dir_or_file: str) -> List[Dict]:
    candidates = []
    
    if os.path.isfile(notes_dir_or_file) and notes_dir_or_file.endswith(".json"):
        with open(notes_dir_or_file, "r", encoding="utf-8") as f:
            data = json.load(f)
            items = data.get("notes", data) if isinstance(data, dict) else data
            for it in items:
                if isinstance(it, dict) and "ts" in it:
                    candidates.append({
                        "ts": it["ts"],
                        "sec": parse_time_str(it["ts"]),
                        "garbled": it.get("garbled", ""),
                        "chunk": it.get("chunk", ""),
                        "correct": it.get("correct", None)
                    })
        return candidates

    txt_files = []
    if os.path.isdir(notes_dir_or_file):
        txt_files = sorted(glob.glob(os.path.join(notes_dir_or_file, "*.txt")))
    elif os.path.isfile(notes_dir_or_file):
        txt_files = [notes_dir_or_file]
        
    for p in txt_files:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # Match quoted ("word") or unquoted (word) candidates, with optional leading dash
                m = re.search(r'^(?:-\s*)?(?:"([^"]+)"|([^\s@\->]+(?:\s+[^\s@\->]+)*))(?:\s*->\s*([^@]+?))?\s*@\s*(\d{1,2}:\d{2}:\d{2})\s*(?:\((chunk_\d+)\))?', line)
                if m:
                    g = (m.group(1) or m.group(2) or "").strip()
                    correct_raw = (m.group(3) or "").strip()
                    is_unknown = not correct_raw or correct_raw.upper() in ["UNKNOWN", "NULL", "NONE"]
                    correct = None if is_unknown else correct_raw
                    ts = m.group(4).strip()
                    ch = m.group(5) or ""
                    if len(ts.split(":")[0]) == 1:
                        ts = "0" + ts
                    sec = parse_time_str(ts)
                    candidates.append({
                        "ts": ts,
                        "sec": sec,
                        "garbled": g,
                        "chunk": ch,
                        "correct": correct
                    })

    return candidates


def cluster_candidates(candidates: List[Dict], max_gap: int = 12) -> List[Dict]:
    if not candidates:
        return []
    
    sorted_cand = sorted(candidates, key=lambda x: x["sec"])
    clusters = []
    
    current_cluster = {
        "start_sec": max(0, sorted_cand[0]["sec"] - 7),
        "end_sec": sorted_cand[0]["sec"] + 8,
        "items": [sorted_cand[0]]
    }
    
    for c in sorted_cand[1:]:
        if c["sec"] - current_cluster["end_sec"] <= max_gap:
            current_cluster["end_sec"] = max(current_cluster["end_sec"], c["sec"] + 8)
            current_cluster["items"].append(c)
        else:
            clusters.append(current_cluster)
            current_cluster = {
                "start_sec": max(0, c["sec"] - 7),
                "end_sec": c["sec"] + 8,
                "items": [c]
            }
    clusters.append(current_cluster)
    
    for idx, cl in enumerate(clusters):
        cl["cluster_id"] = idx
        cl["duration"] = cl["end_sec"] - cl["start_sec"]
        
    return clusters


# ==============================================================================
# 4. Audio Slicer & Worker Execution
# ==============================================================================

def slice_audio(audio_file: str, start_sec: int, duration: int, output_wav: str) -> bool:
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-t", str(duration),
        "-i", audio_file,
        "-ar", "16000",
        "-ac", "1",
        "-c:a", "pcm_s16le",
        output_wav
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return os.path.exists(output_wav) and os.path.getsize(output_wav) > 0
    except Exception as e:
        sys.stderr.write(f"[!] FFmpeg slicing failed for {output_wav}: {e}\n")
        return False


def extract_google_context(
    events: List[Dict],
    target_sec: int,
    window_before_sec: int = 5,
    window_after_sec: int = 5
) -> str:
    """Extract surrounding Google ASR sentence words from raw_transcript.th-orig.json3."""
    target_ms = target_sec * 1000
    before_ms = window_before_sec * 1000
    after_ms = window_after_sec * 1000
    tokens = []
    for ev in events:
        t = ev.get("tStartMs", 0)
        d = ev.get("dDurationMs", 0) or 0
        if t + d >= target_ms - before_ms and t <= target_ms + after_ms:
            for s in ev.get("segs", []):
                txt = s.get("utf8", "")
                if txt.strip():
                    tokens.append(txt.strip())
    return " ".join(tokens)


def align_whisper_segments(
    whisper_segments: List[Dict],
    rel_sec: float,
    tolerance_sec: float = 2.5
) -> str:
    """Find the specific Whisper segment(s) closest to the candidate relative timestamp."""
    matched = []
    for seg in whisper_segments:
        offsets = seg.get("offsets", {})
        start_sec = offsets.get("from", 0) / 1000.0
        end_sec = offsets.get("to", 0) / 1000.0
        if start_sec - tolerance_sec <= rel_sec <= end_sec + tolerance_sec:
            matched.append(seg)
    if not matched and whisper_segments:
        closest = min(
            whisper_segments,
            key=lambda s: abs((s.get("offsets", {}).get("from", 0) + s.get("offsets", {}).get("to", 0)) / 2000.0 - rel_sec)
        )
        matched = [closest]
    texts = [s.get("text", "").strip() for s in matched if s.get("text", "").strip()]
    return " ".join(texts)


def _parse_server_segments(raw_segments: List[Dict]) -> List[Dict]:
    """Normalize whisper.cpp server segment schema to internal offsets format."""
    return parse_server_segments(raw_segments)


def _query_whisper_server(
    endpoint: str, slice_wav: str, prompt_bias: str = ""
) -> Tuple[str, List[Dict]]:
    """Query whisper.cpp server with audio slice over Python HTTP multipart POST."""
    return query_whisper_server_http(endpoint, slice_wav, prompt_bias=prompt_bias)


@dataclass(frozen=True)
class _CliSliceOpts:
    whisper_bin: str
    model_bin: str
    threads: int = 4
    device_id: Optional[int] = None
    prompt_bias: str = ""


def _read_whisper_json(json_out: str) -> Optional[Tuple[str, List[Dict]]]:
    if not (os.path.exists(json_out) and os.path.getsize(json_out) > 0):
        return None
    try:
        with open(json_out, "r", encoding="utf-8", errors="replace") as f:
            segments = json.load(f).get("transcription", [])
        full_text = " ".join(s.get("text", "").strip() for s in segments if s.get("text", "").strip())
        return full_text, segments
    except Exception:
        return None


def _build_cli_cmd(opts: _CliSliceOpts, slice_wav: str, json_base: Optional[str]) -> List[str]:
    cmd = [opts.whisper_bin, "-m", opts.model_bin, "-f", slice_wav, "-l", "th"]
    cmd.extend(["-oj", "-of", json_base] if json_base else ["-nt"])
    cmd.extend(["-t", str(opts.threads), "-nf", "-bo", "1", "-bs", "1"])
    if opts.device_id is not None:
        cmd.extend(["-dev", str(opts.device_id)])
    if opts.prompt_bias:
        cmd.extend(["--prompt", opts.prompt_bias])
    return cmd


def _run_cli_fallback(opts: _CliSliceOpts, slice_wav: str) -> Tuple[str, List[Dict]]:
    try:
        res = subprocess.run(_build_cli_cmd(opts, slice_wav, None), capture_output=True, text=True, check=True)
        return res.stdout.strip().replace("\n", " "), []
    except Exception as e:
        sys.stderr.write(f"[!] Whisper fallback inference failed on {slice_wav}: {e}\n")
        return "", []


def _run_cli_json_or_fallback(
    opts: _CliSliceOpts, slice_wav: str, base_no_ext: str
) -> Tuple[str, List[Dict]]:
    try:
        subprocess.run(
            _build_cli_cmd(opts, slice_wav, base_no_ext),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        parsed = _read_whisper_json(base_no_ext + ".json")
        if parsed is not None:
            return parsed
    except Exception as e:
        sys.stderr.write(f"[!] Whisper inference with JSON output failed on {slice_wav}: {e}\n")
    return _run_cli_fallback(opts, slice_wav)


def run_whisper_slice(
    whisper_bin: str,
    model_bin: str,
    slice_wav: str,
    threads: int = 4,
    device_id: Optional[int] = None,
    prompt_bias: str = "",
    server_endpoint: Optional[str] = None,
) -> Tuple[str, List[Dict]]:
    """Run whisper-server HTTP or whisper-cli on audio slice and extract segments."""
    if endpoint := (server_endpoint or os.environ.get("WHISPER_ENDPOINT")):
        return _query_whisper_server(endpoint, slice_wav, prompt_bias=prompt_bias)
    base_no_ext = os.path.splitext(slice_wav)[0]
    if (cached := _read_whisper_json(base_no_ext + ".json")) is not None:
        return cached
    opts = _CliSliceOpts(whisper_bin, model_bin, threads, device_id, prompt_bias)
    return _run_cli_json_or_fallback(opts, slice_wav, base_no_ext)


def get_youtube_stream_url(video_url: str) -> Optional[str]:
    """Retrieve direct HTTPS stream URL via Android client or browser cookies."""
    # 1. Try Android client first
    cmd = [
        "yt-dlp",
        "--extractor-args", "youtube:player_client=android",
        "-g",
        "-f", "18/ba/b",
        video_url
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        url = res.stdout.strip().splitlines()[0].strip()
        if url.startswith("http"):
            # Verify stream URL is playable
            check = subprocess.run(["ffmpeg", "-y", "-ss", "0", "-t", "1", "-i", url, "-f", "null", "-"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if check.returncode == 0:
                return url
    except Exception:
        pass

    # 2. Fallback to browser cookies (Chrome, Brave, Firefox, Edge, Safari)
    for b in ["chrome", "brave", "firefox", "edge", "safari"]:
        try:
            cmd = ["yt-dlp", "--cookies-from-browser", b, "-g", "-f", "140/ba/b", video_url]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and res.stdout.strip().startswith("http"):
                url = res.stdout.strip().splitlines()[0].strip()
                return url
        except Exception:
            continue

    sys.stderr.write(f"[!] Warning: failed to fetch playable YouTube stream URL for {video_url}\n")
    return None


def _collect_opening_speech_parts(events: List[Dict], max_scan_sec: float = 600.0) -> Tuple[str, float]:
    """Collect raw opening speech text window, preferring earliest Thai speech."""
    thai_re = re.compile(r"[\u0e00-\u0e7f]")
    anchor_sec, ref_parts, fb_parts, fb_sec = None, [], [], 0.0
    for ev in events:
        t = ev.get("tStartMs", 0) / 1000.0
        txt = "".join(s.get("utf8", "") for s in ev.get("segs", [])).strip()
        if t > max_scan_sec:
            break
        if not txt or txt.startswith("["):
            continue
        if t <= 30.0:
            fb_sec, fb_parts = fb_sec or t, [*fb_parts, txt]
        if anchor_sec is None and thai_re.search(txt):
            anchor_sec = t
        if anchor_sec is not None:
            if t > anchor_sec + 30.0:
                break
            ref_parts.append(txt)
    return ("".join(ref_parts), anchor_sec) if anchor_sec is not None else ("".join(fb_parts), fb_sec)


def _extract_opening_speech_ref(events: List[Dict], max_scan_sec: float = 600.0) -> Tuple[str, float]:
    """Extract alphanumeric reference speech window, preferring earliest Thai speech."""
    raw_ref, anchor_sec = _collect_opening_speech_parts(events, max_scan_sec=max_scan_sec)
    return "".join(c for c in raw_ref if c.isalnum()), anchor_sec


def _cleanup_temp_probe(prefix: str) -> None:
    """Remove temporary WAV and JSON probe files if present."""
    for ext in (".wav", ".json"):
        p = f"{prefix}{ext}"
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def _phonetic_match_score(probe: str, ref_phon: str) -> Tuple[int, int]:
    norm_probe = normalize_phonetic_thai(probe)
    m_len, m_idx = sliding_phonetic_match(norm_probe, ref_phon)
    if m_len < 15 and ref_phon and not re.search(r"[\u0E31\u0E34-\u0E3A]", ref_phon):
        cons_probe = re.sub(r"[\u0E31\u0E34-\u0E3A]", "", norm_probe)
        alt_len, alt_idx = sliding_phonetic_match(cons_probe, ref_phon)
        if alt_len > m_len:
            return alt_len, alt_idx
    return m_len, m_idx


def _probe_direct_sync(
    audio_source: str, anchor_sec: float, ref_clean: str,
    whisper_bin: str, model_bin: str, threads: int, device_id: Optional[int]
) -> bool:
    """Verify whether audio and transcript are directly aligned at anchor_sec (0s offset)."""
    import tempfile
    probe_prefix = os.path.join(tempfile.gettempdir(), "_sync_probe_0")
    _cleanup_temp_probe(probe_prefix)
    probe_start = max(0, int(anchor_sec) - 2)
    if not slice_audio(audio_source, probe_start, 25, f"{probe_prefix}.wav"):
        return False
    txt0, _ = run_whisper_slice(whisper_bin, model_bin, f"{probe_prefix}.wav", threads=threads, device_id=device_id)
    _cleanup_temp_probe(probe_prefix)
    m0, _ = _phonetic_match_score(txt0, normalize_phonetic_thai(ref_clean))
    return m0 >= 15


@dataclass(frozen=True)
class _OffsetCtx:
    ref_phon: str
    first_speech_sec: float
    events: List[Dict]
    w_bin: str
    m_bin: str
    threads: int
    device_id: Optional[int]


def _detect_silence_candidates(audio_source: str) -> List[int]:
    silence_ends: List[float] = []
    try:
        res = subprocess.run(
            ["ffmpeg", "-t", "900", "-i", audio_source, "-af", "silencedetect=noise=-30dB:d=3", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        for line in res.stderr.splitlines():
            if "silence_end:" in line:
                silence_ends.append(float(line.split("silence_end:")[1].split("|")[0].strip()))
    except Exception:
        pass
    return sorted(list(set([int(s) for s in silence_ends] + list(range(120, 900, 120)))))


def _find_best_coarse_candidate(
    audio_source: str, candidates: List[int], ctx: _OffsetCtx
) -> Tuple[int, int]:
    import tempfile
    tmp_dir = tempfile.gettempdir()
    best_sec, best_len = 0, 0
    for cand in candidates:
        cand_prefix = os.path.join(tmp_dir, f"_cand_probe_{cand}")
        _cleanup_temp_probe(cand_prefix)
        if not slice_audio(audio_source, cand, 25, f"{cand_prefix}.wav"):
            continue
        txt, _ = run_whisper_slice(ctx.w_bin, ctx.m_bin, f"{cand_prefix}.wav", threads=ctx.threads, device_id=ctx.device_id)
        _cleanup_temp_probe(cand_prefix)
        m_len, _ = _phonetic_match_score(txt, ctx.ref_phon)
        if m_len > best_len:
            best_len, best_sec = m_len, cand
        if m_len >= 25:
            break
    return best_sec, best_len


def _find_matched_transcript_sec(events: List[Dict], anchor_sec: float, match_b: int) -> float:
    curr_chars = 0
    for ev in events:
        t = ev.get("tStartMs", 0) / 1000.0
        if t + 1e-6 < anchor_sec:
            continue
        for s in ev.get("segs", []):
            w_p = normalize_phonetic_thai(s.get("utf8", ""))
            if curr_chars + len(w_p) >= match_b:
                return t
            curr_chars += len(w_p)
    return anchor_sec


def _fine_align_offset(audio_source: str, best_sec: int, ctx: _OffsetCtx) -> float:
    import tempfile
    fine_start = max(0, best_sec - 10)
    fine_prefix = os.path.join(tempfile.gettempdir(), "_fine_align_slice")
    _cleanup_temp_probe(fine_prefix)
    if not slice_audio(audio_source, fine_start, 45, f"{fine_prefix}.wav"):
        return float(best_sec)
    _, segments = run_whisper_slice(ctx.w_bin, ctx.m_bin, f"{fine_prefix}.wav", threads=ctx.threads, device_id=ctx.device_id)
    _cleanup_temp_probe(fine_prefix)
    best_seg, best_len, best_b = None, 0, 0
    for seg in segments or ():
        m_len, m_b = _phonetic_match_score(seg.get("text", ""), ctx.ref_phon)
        if m_len > best_len:
            best_seg, best_len, best_b = seg, m_len, m_b
    if best_seg and best_len >= 5:
        matched_t = _find_matched_transcript_sec(ctx.events, ctx.first_speech_sec, best_b)
        audio_event_time = fine_start + best_seg.get("offsets", {}).get("from", 0) / 1000.0
        return round(max(0.0, audio_event_time - matched_t), 1)
    return float(best_sec)


def _load_transcript_events(path: str) -> List[Dict]:
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f).get("events", [])
    except Exception:
        return []


def detect_audio_transcript_offset(
    audio_source: str,
    raw_th_orig_path: str,
    whisper_bin: str,
    model_bin: str,
    threads: int = 4,
    device_id: Optional[int] = None
) -> float:
    """Detect standby/intro time offset between raw Google transcript and actual audio stream."""
    events = _load_transcript_events(raw_th_orig_path)
    raw_ref, first_sec = _collect_opening_speech_parts(events)
    ref_phon = normalize_phonetic_thai(raw_ref)
    if not ref_phon or _probe_direct_sync(audio_source, first_sec, raw_ref, whisper_bin, model_bin, threads, device_id):
        return 0.0
    ctx = _OffsetCtx(ref_phon, first_sec, events, whisper_bin, model_bin, threads, device_id)
    best_sec, best_len = _find_best_coarse_candidate(audio_source, _detect_silence_candidates(audio_source), ctx)
    return 0.0 if best_len < 10 else _fine_align_offset(audio_source, best_sec, ctx)


# ==============================================================================
# 5. Dispatcher Pipeline
# ==============================================================================

def _resolve_local_audio_source(
    workspace: str,
    audio_file: Optional[str] = None,
    video_file: Optional[str] = None,
) -> Optional[str]:
    """Return existing local audio or video track in priority order before network fetch."""
    for direct in (audio_file, video_file):
        if direct and os.path.isfile(direct) and os.path.getsize(direct) > 0:
            return direct
    for cand_name in ("audio.opus", "audio.m4a", "audio.wav", "audio.mp3", "video_720p.mp4", "video_1080p.mp4", "video.mp4", "video_360p.mp4"):
        candidate = os.path.join(workspace, cand_name)
        if os.path.isfile(candidate) and os.path.getsize(candidate) > 0:
            return candidate
    return None


def _build_glossary_lookup(glossary: Optional[dict]) -> Dict[str, str]:
    lookup: Dict[str, str] = {}
    if not isinstance(glossary, dict):
        return lookup
    for key, meta in glossary.items():
        canon = str(key).strip()
        if not canon:
            continue
        lookup.setdefault(canon.lower(), canon)
        if isinstance(meta, dict):
            for field in ("en", "th"):
                val = str(meta.get(field, "") or "").strip()
                if val:
                    lookup.setdefault(val.lower(), canon)
            for trap in meta.get("asr_traps", []) or []:
                if isinstance(trap, str) and trap.strip():
                    lookup.setdefault(trap.strip().lower(), canon)
    return lookup


def _match_candidate(garbled: str, dict_matchers: list, gloss_map: Dict[str, str]) -> Optional[str]:
    for pat, rep in dict_matchers or ():
        if pat.search(garbled):
            return rep
    return gloss_map.get(garbled.strip().lower())


def filter_unresolved_candidates(
    candidates: List[Dict], dict_matchers: list, glossary: Optional[dict] = None
) -> Tuple[List[Dict], List[Dict]]:
    """Split candidates into pre-resolved (dict/glossary hits) and pending Whisper verification."""
    gloss_map = _build_glossary_lookup(glossary)
    resolved: List[Dict] = []
    pending: List[Dict] = []
    for item in candidates:
        existing = item.get("correct")
        match = existing or _match_candidate(item.get("garbled", ""), dict_matchers, gloss_map)
        if match:
            resolved.append({**item, "correct": match})
        else:
            pending.append(item)
    return resolved, pending


def load_cached_offset(workspace: Path) -> Optional[float]:
    """Read cached audio_offset_sec from workspace/anibon_timestamper_state.json."""
    state_path = Path(workspace) / "anibon_timestamper_state.json"
    if not state_path.is_file():
        return None
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        val = data.get("audio_offset_sec") if isinstance(data, dict) else None
        return float(val) if isinstance(val, (int, float)) else None
    except Exception:
        return None


def save_cached_offset(workspace: Path, offset_sec: float) -> None:
    """Persist audio_offset_sec into workspace/anibon_timestamper_state.json."""
    ws = Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    state_path = ws / "anibon_timestamper_state.json"
    data: Dict = {}
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass
    data["audio_offset_sec"] = float(offset_sec)
    state_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@dataclass(frozen=True)
class _OffsetProbeOpts:
    raw_th_orig: str
    w_bin: str
    m_bin: str
    threads: int
    device_id: Optional[int]
    offset_sec: Optional[float]


@dataclass(frozen=True)
class _WorkerCtx:
    slices_dir: str
    audio_source: Optional[str]
    offset_sec: float
    w_bin: str
    m_bin: str
    threads: int
    device_id: Optional[int]
    prompt_bias: str
    server_endpoint: Optional[str]
    fail_lock: threading.Lock
    failed_slices: List[int]
    fail_state: List[int]


def _load_workspace_glossary(workspace: str) -> dict:
    path = os.path.join(workspace, "entity_glossary.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _find_raw_transcript(workspace: str) -> str:
    for cand in ("raw_transcript.th-orig.json3", "raw_transcript.json", "raw_transcript.th.json3"):
        p = os.path.join(workspace, cand)
        if os.path.exists(p):
            return p
    return os.path.join(workspace, "raw_transcript.th-orig.json3")


def _load_google_events(raw_th_orig: str) -> List[Dict]:
    if not os.path.exists(raw_th_orig):
        return []
    try:
        with open(raw_th_orig, "r", encoding="utf-8") as f:
            return json.load(f).get("events", [])
    except Exception as e:
        sys.stderr.write(f"[*] Note: could not load Google transcript {raw_th_orig}: {e}\n")
        return []


def _resolve_video_url(workspace: str, video_url: Optional[str]) -> Optional[str]:
    if video_url:
        return video_url
    url_file = os.path.join(workspace, ".video_url")
    if os.path.isfile(url_file):
        try:
            with open(url_file, "r", encoding="utf-8") as uf:
                if val := uf.read().strip():
                    return val
        except Exception:
            pass
    m = re.search(r"youtube_([a-zA-Z0-9_-]{11})_workspace", os.path.abspath(workspace))
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else None


def _resolve_offset_value(
    workspace: str, audio_source: Optional[str], probe: _OffsetProbeOpts
) -> float:
    if probe.offset_sec is not None:
        sys.stderr.write(f"[*] Using timeline offset: +{probe.offset_sec:.1f}s\n")
        return probe.offset_sec
    cached = load_cached_offset(Path(workspace))
    if cached is not None:
        sys.stderr.write(f"[*] Using cached audio-to-transcript offset: +{cached:.1f}s\n")
        return cached
    if not audio_source:
        return 0.0
    sys.stderr.write("[*] Calibrating audio-to-transcript timeline offset...\n")
    detected = detect_audio_transcript_offset(
        audio_source, probe.raw_th_orig, probe.w_bin, probe.m_bin,
        probe.threads, device_id=probe.device_id,
    )
    save_cached_offset(Path(workspace), detected)
    return float(detected or 0.0)


def _slice_name_for(cl: Dict, offset_sec: float) -> str:
    cid = cl["cluster_id"]
    return f"cluster_{cid:03d}_{cl['start_sec']}_off{int(offset_sec)}.wav" if offset_sec else f"cluster_{cid:03d}_{cl['start_sec']}.wav"


def _collect_missing_clusters(clusters: List[Dict], slices_dir: str, offset_sec: float) -> List[Dict]:
    missing = []
    for cl in clusters:
        slice_wav = os.path.join(slices_dir, _slice_name_for(cl, offset_sec))
        if not (os.path.exists(slice_wav) and os.path.getsize(slice_wav) > 0):
            missing.append(cl)
    return missing


def _slice_cluster_if_missing(cl: Dict, ctx: _WorkerCtx, slice_wav: str) -> bool:
    if os.path.exists(slice_wav) and os.path.getsize(slice_wav) > 0:
        return True
    slice_start = max(0, int(cl["start_sec"] + ctx.offset_sec))
    if slice_audio(ctx.audio_source, slice_start, cl["duration"], slice_wav):
        return True
    with ctx.fail_lock:
        ctx.failed_slices.append(cl["cluster_id"])
        ctx.fail_state[0] += 1
        if ctx.fail_state[0] == 5:
            sys.stderr.write("\n[!] CRITICAL ALERT: 5 consecutive FFmpeg slicing failures detected!\n")
    return False


def _run_cluster_worker(cl: Dict, ctx: _WorkerCtx) -> Tuple[int, str, List[Dict]]:
    cid = cl["cluster_id"]
    slice_wav = os.path.join(ctx.slices_dir, _slice_name_for(cl, ctx.offset_sec))
    if not _slice_cluster_if_missing(cl, ctx, slice_wav):
        return cid, "", []
    with ctx.fail_lock:
        ctx.fail_state[0] = 0
    full_text, segments = run_whisper_slice(
        ctx.w_bin, ctx.m_bin, slice_wav, ctx.threads,
        device_id=ctx.device_id, prompt_bias=ctx.prompt_bias, server_endpoint=ctx.server_endpoint,
    )
    if detect_repetition_anomaly(full_text):
        full_text = scrub_repetition_loop(full_text)
    return cid, full_text, segments


def _execute_cluster_pool(
    clusters: List[Dict], ctx: _WorkerCtx, num_workers: int
) -> Tuple[Dict[int, str], Dict[int, List[Dict]]]:
    transcripts: Dict[int, str] = {}
    segments_map: Dict[int, List[Dict]] = {}
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [executor.submit(_run_cluster_worker, cl, ctx) for cl in clusters]
        for fut in concurrent.futures.as_completed(futures):
            cid, text, segs = fut.result()
            transcripts[cid] = text
            segments_map[cid] = segs
    elapsed = max(1.0, time.time() - t0)
    sys.stderr.write(f"[+] All clusters processed in {time.time() - t0:.2f}s ({len(clusters) / elapsed:.1f} clusters/sec)\n")
    return transcripts, segments_map


def _build_verified_note(item: Dict, google_events: List[Dict], span_and_seg: Tuple[str, str]) -> Dict:
    span, whisper_seg = span_and_seg
    return {
        "garbled": item["garbled"],
        "google_sentence": extract_google_context(google_events, item["sec"]) if google_events else "",
        "whisper_segment": whisper_seg,
        "correct": item.get("correct"),
        "chunk": item["chunk"],
        "ts": item["ts"],
        "cluster_span": span,
    }


def _append_preresolved_notes(
    resolved_cands: List[Dict], google_events: List[Dict], seen: set
) -> List[Dict]:
    notes: List[Dict] = []
    for item in resolved_cands:
        key = (item["ts"], item["garbled"])
        if key not in seen:
            seen.add(key)
            ts_span = f"{format_time_sec(item['sec'])}-{format_time_sec(item['sec'])}"
            notes.append(_build_verified_note(item, google_events, (ts_span, "")))
    return notes


def _append_cluster_notes(
    clusters: List[Dict], results: Tuple[Dict[int, str], Dict[int, List[Dict]], List[Dict], float], seen: set
) -> List[Dict]:
    transcripts, segments_map, google_events, offset_sec = results
    notes: List[Dict] = []
    for cl in clusters:
        raw_text = transcripts.get(cl["cluster_id"], "")
        segs = segments_map.get(cl["cluster_id"], [])
        slice_start = max(0, int(cl["start_sec"] + offset_sec))
        span = f"{format_time_sec(cl['start_sec'])}-{format_time_sec(cl['end_sec'])}"
        for item in cl["items"]:
            key = (item["ts"], item["garbled"])
            if key in seen:
                continue
            seen.add(key)
            rel_sec = max(0.0, (item["sec"] + offset_sec) - slice_start)
            w_seg = (align_whisper_segments(segs, rel_sec) if segs else raw_text) or raw_text
            notes.append(_build_verified_note(item, google_events, (span, w_seg)))
    return notes


def _merge_notes(
    resolved_cands: List[Dict], clusters: List[Dict], results: Tuple[Dict[int, str], Dict[int, List[Dict]], List[Dict], float]
) -> List[Dict]:
    seen: set = set()
    notes = _append_preresolved_notes(resolved_cands, results[2], seen)
    notes.extend(_append_cluster_notes(clusters, results, seen))
    return notes


@dataclass(frozen=True)
class _DispatchInputs:
    workspace: str
    raw_notes_dir: str
    audio_file: Optional[str] = None
    video_url: Optional[str] = None
    stream_url: Optional[str] = None
    whisper_bin: Optional[str] = None
    model_bin: Optional[str] = None
    output_json: Optional[str] = None
    workers_override: Optional[int] = None
    offset_sec: Optional[float] = None
    video_file: Optional[str] = None


def _write_dispatch_payload(out_path: str, payload: Dict) -> int:
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    sys.stderr.write(f"[✓] Successfully generated verified notes at: {out_path} (Status: {payload['status']})\n")
    return 0


def _prepare_dispatch_audio(
    req: _DispatchInputs, clusters: List[Dict], bins: Tuple[str, str, HardwareProfile]
) -> Tuple[Optional[str], str, float]:
    w_bin, m_bin, profile = bins
    v_url = _resolve_video_url(req.workspace, req.video_url)
    audio_src = _resolve_local_audio_source(req.workspace, audio_file=req.audio_file, video_file=req.video_file) or req.stream_url
    if clusters and not audio_src and v_url:
        audio_src = get_youtube_stream_url(v_url)
    raw_th = _find_raw_transcript(req.workspace)
    probe = _OffsetProbeOpts(raw_th, w_bin, m_bin, profile.threads_per_worker, profile.device_id, req.offset_sec)
    eff_off = _resolve_offset_value(req.workspace, audio_src, probe) if clusters else (
        req.offset_sec if req.offset_sec is not None else (load_cached_offset(Path(req.workspace)) or 0.0)
    )
    if _collect_missing_clusters(clusters, os.path.join(req.workspace, "audio_slices"), eff_off) and not audio_src and v_url:
        audio_src = get_youtube_stream_url(v_url)
    return audio_src, raw_th, eff_off


def _run_dispatch_pipeline(req: _DispatchInputs) -> int:
    profile = HardwareProfile()
    w_bin, m_bin = find_whisper_cli(req.whisper_bin), find_whisper_model(req.model_bin)
    if not w_bin or not m_bin:
        sys.stderr.write("[!] Error: whisper-cli or GGML model binary not found.\n")
        return 1
    out_path = req.output_json or os.path.join(req.workspace, "garbled_notes.json")
    candidates = load_raw_candidates(req.raw_notes_dir)
    if not candidates:
        return _write_dispatch_payload(out_path, {"version": 1, "notes": [], "status": "SUCCESS"})
    resolved_cands, pending_cands = filter_unresolved_candidates(
        candidates, load_master_dictionary_matcher(), glossary=_load_workspace_glossary(req.workspace)
    )
    clusters = cluster_candidates(pending_cands)
    slices_dir = os.path.join(req.workspace, "audio_slices")
    os.makedirs(slices_dir, exist_ok=True)
    return _finish_dispatch(req, (w_bin, m_bin, profile, out_path, slices_dir), (resolved_cands, clusters))


def _execute_session_clusters(
    clusters: List[Dict], req: _DispatchInputs, base_ctx: Tuple[str, str, str, HardwareProfile, float, Optional[str]]
) -> Tuple[Dict[int, str], Dict[int, List[Dict]], List[int]]:
    slices_dir, w_bin, m_bin, profile, eff_off, audio_src = base_ctx
    failed_slices: List[int] = []
    if not clusters:
        return {}, {}, failed_slices
    prompt_bias = build_whisper_initial_prompt(Path(req.workspace))
    with WhisperServerSession(m_bin, hardware=profile, prompt_bias=prompt_bias, threads=profile.threads_per_worker) as ep:
        ctx = _WorkerCtx(
            slices_dir, audio_src, eff_off, w_bin, m_bin,
            profile.threads_per_worker, profile.device_id, prompt_bias, ep,
            threading.Lock(), failed_slices, [0],
        )
        transcripts, segments_map = _execute_cluster_pool(clusters, ctx, req.workers_override or profile.max_workers)
    return transcripts, segments_map, failed_slices


def _finish_dispatch(
    req: _DispatchInputs, env: Tuple[str, str, HardwareProfile, str, str], items: Tuple[List[Dict], List[Dict]]
) -> int:
    w_bin, m_bin, profile, out_path, slices_dir = env
    resolved_cands, clusters = items
    audio_src, raw_th, eff_off = _prepare_dispatch_audio(req, clusters, (w_bin, m_bin, profile))
    if _collect_missing_clusters(clusters, slices_dir, eff_off) and not audio_src:
        sys.stderr.write("[!] Error: audio clusters need slicing, but no audio source found.\n")
        return 1
    transcripts, segments_map, failed = _execute_session_clusters(
        clusters, req, (slices_dir, w_bin, m_bin, profile, eff_off, audio_src)
    )
    notes = _merge_notes(resolved_cands, clusters, (transcripts, segments_map, _load_google_events(raw_th), eff_off))
    status = "PARTIAL_FAILURE_NETWORK_SUSPENDED" if (clusters and len(failed) / len(clusters) > 0.2) else "SUCCESS"
    return _write_dispatch_payload(out_path, {
        "version": 1, "engine": "whisper.cpp", "model": os.path.basename(m_bin),
        "backend": profile.backend_name, "audio_offset_sec": eff_off, "status": status,
        "total_clusters": len(clusters), "failed_slices": len(failed), "total_requests": len(notes), "notes": notes,
    })


def dispatch_verification(
    workspace: str,
    raw_notes_dir: str,
    audio_file: Optional[str] = None,
    video_url: Optional[str] = None,
    stream_url: Optional[str] = None,
    whisper_bin: Optional[str] = None,
    model_bin: Optional[str] = None,
    output_json: Optional[str] = None,
    workers_override: Optional[int] = None,
    offset_sec: Optional[float] = None,
    verbose: bool = False,
    video_file: Optional[str] = None,
) -> int:
    req = _DispatchInputs(
        workspace, raw_notes_dir, audio_file, video_url, stream_url,
        whisper_bin, model_bin, output_json, workers_override, offset_sec, video_file,
    )
    return _run_dispatch_pipeline(req)


# ==============================================================================
# 6. CLI Entrypoint
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Hardware-Aware Whisper.cpp Audio Slicer & Queue Dispatcher."
    )
    parser.add_argument(
        "workspace",
        help="Workspace directory containing audio.opus and garbled_notes_raw/"
    )
    parser.add_argument(
        "--raw-notes-dir", "-r",
        help="Directory or text file containing raw garbled spotter notes (default: <workspace>/garbled_notes_raw)"
    )
    parser.add_argument(
        "--audio-file", "-a",
        help="Path to full audio track (default: <workspace>/audio.opus)"
    )
    parser.add_argument(
        "--video-file",
        help="Path to local downloaded video file (default: <workspace>/video_360p.mp4)"
    )
    parser.add_argument(
        "--video-url", "-u",
        help="YouTube video URL. If local audio/video is missing, fetches direct stream URL to slice clusters."
    )
    parser.add_argument(
        "--stream-url",
        help="Direct HTTPS stream URL for on-the-fly slicing without local audio track."
    )
    parser.add_argument(
        "--whisper-bin",
        help="Path to whisper-cli executable (auto-discovered if omitted)"
    )
    parser.add_argument(
        "--model", "-m",
        help="Path to GGML Whisper model binary (auto-discovered if omitted)"
    )
    parser.add_argument(
        "--workers", "-w",
        type=int,
        help="Override worker concurrency (default: auto-tuned by hardware profiler)"
    )
    parser.add_argument(
        "--offset-sec",
        type=float,
        default=None,
        help="Audio-to-transcript time offset in seconds (auto-detected if omitted)"
    )
    parser.add_argument(
        "--output", "-o",
        help="Output JSON path (default: <workspace>/garbled_notes.json)"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Print verbose hardware profiling details to stderr"
    )

    args = parser.parse_args()
    
    ws = os.path.abspath(args.workspace)
    raw_dir = args.raw_notes_dir or os.path.join(ws, "garbled_notes_raw")
    
    ret = dispatch_verification(
        workspace=ws,
        raw_notes_dir=raw_dir,
        audio_file=args.audio_file,
        video_file=args.video_file,
        video_url=args.video_url,
        stream_url=args.stream_url,
        whisper_bin=args.whisper_bin,
        model_bin=args.model,
        output_json=args.output,
        workers_override=args.workers,
        offset_sec=args.offset_sec,
        verbose=args.verbose
    )
    sys.exit(ret)


if __name__ == "__main__":
    main()
