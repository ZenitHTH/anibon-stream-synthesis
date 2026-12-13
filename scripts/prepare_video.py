#!/usr/bin/env python3
"""scripts/prepare_video.py - Download and chunk a YouTube transcript for AI timestamping."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = str(_SCRIPT_DIR.parent / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from interface import (
    DEFAULT_SUB_LANGS,
    clean_text,
    correct_transcript,
    download_storyboard,
    download_transcript,
    load_default_mappings,
    load_replacements,
    load_transcript,
    prepare_livechat,
    save_metadata,
    write_chunk_json,
    write_chunk_txt,
    write_chunk_xml,
    ytdlp_cmd,
)
from process.signals.detector import extract_and_clean_music_anchors, save_music_anchors

_DEFAULT_WHISPER_ENDPOINT = os.environ.get("WHISPER_ENDPOINT", "http://100.115.25.30:8082/inference")
_DEFAULT_AUDIOCPP_URL = os.environ.get("AUDIOCPP_URL", "http://100.115.25.30:8080/v1/tasks/run")
_AUDIO_CANDIDATES = ("audio.opus", "audio.m4a", "audio.wav", "audio.mp3", "video_720p.mp4", "video_1080p.mp4", "video.mp4", "video_360p.mp4")


def _extract_and_save_anchors(cleaned: list, workspace: Path) -> None:
    compiled_replacements = load_replacements()
    anchors = []
    for item in cleaned:
        offset_ms = int(item.get("start", 0) * 1000)
        clean_t, item_anchors = extract_and_clean_music_anchors(item.get("text", ""), offset_ms=offset_ms)
        item["text"] = clean_text(clean_t, compiled_replacements)
        anchors.extend(item_anchors)
    if anchors:
        save_music_anchors(anchors, workspace)


@dataclass(frozen=True)
class ChunkBuildOptions:
    """Chunking window parameters for transcript splitting."""

    block: int = 150
    overlap: int = 15
    fmt: str = "json"


def _load_cleaned_transcript(workspace: Path) -> list:
    """Load, correct, and extract music anchors from workspace transcript."""
    transcript = load_transcript(workspace)
    cleaned = correct_transcript(transcript, load_default_mappings())
    if cleaned:
        _extract_and_save_anchors(cleaned, workspace)
    return cleaned


def _write_single_chunk(
    chunk_dir: Path, idx: int, window: tuple[int, int, list], opts: ChunkBuildOptions
) -> None:
    """Write one chunk file in txt, xml, or json format."""
    start, end, items = window
    path = chunk_dir / f"chunk_{idx:02d}.{opts.fmt}"
    if opts.fmt == "txt":
        write_chunk_txt(path, idx, start, end, opts.overlap, items)
    elif opts.fmt == "xml":
        write_chunk_xml(path, idx, start, end, items)
    else:
        write_chunk_json(path, start, end, items)


def _write_chunk_windows(
    workspace: Path, opts: ChunkBuildOptions, include_empty: tuple[bool]
) -> int:
    """Split cleaned transcript into sequential chunk files."""
    cleaned = _load_cleaned_transcript(workspace)
    if not cleaned:
        return 0
    chunk_dir = workspace / "chunks"
    chunk_dir.mkdir(exist_ok=True)
    total = int(cleaned[-1]["start"] + cleaned[-1].get("duration", 0))
    step = max(1, opts.block - opts.overlap)
    idx = 0
    keep_empty = include_empty[0]
    for start in range(0, total, step):
        end = start + opts.block
        items = [x for x in cleaned if start <= x["start"] < end]
        if not items and not keep_empty:
            continue
        _write_single_chunk(chunk_dir, idx, (start, end, items), opts)
        idx += 1
    return idx


def chunk_transcript(workspace: Path, block: int, overlap: int, fmt: str) -> int:
    """Load transcript, clean, and write non-empty chunk files. Returns count."""
    return _write_chunk_windows(workspace, ChunkBuildOptions(block, overlap, fmt), (False,))


def chunk_transcript_with_silent_windows(workspace: Path, opts: ChunkBuildOptions) -> int:
    """Load transcript, clean, and write all windows including silent gaps."""
    return _write_chunk_windows(workspace, opts, (True,))


def _add_fallback_args(ap: argparse.ArgumentParser) -> None:
    """Register Whisper fallback and stem-separation flags."""
    ap.add_argument("--whisper-fallback", action="store_true", help="Transcribe via Whisper if YouTube lacks captions")
    ap.add_argument("--stem-first", action="store_true", help="Separate vocals/instrumental stems via audio.cpp first")
    ap.add_argument("--whisper-endpoint", default=_DEFAULT_WHISPER_ENDPOINT, help="whisper.cpp inference endpoint")
    ap.add_argument("--audiocpp-url", default=_DEFAULT_AUDIOCPP_URL, help="audio.cpp stem separation endpoint")


def _build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for prepare_video."""
    ap = argparse.ArgumentParser(description="Download and chunk a YouTube transcript for AI timestamping.")
    ap.add_argument("url", help="YouTube video URL or ID")
    ap.add_argument("--format", choices=["json", "txt", "xml"], default="json",
                    help="Output format: json (Gemini), xml (Claude), or txt (local). Default: json")
    ap.add_argument("--block", type=int, default=150, help="Chunk block size in seconds (default: 150 = 2.5 min)")
    ap.add_argument("--overlap", type=int, default=15, help="Chunk overlap in seconds (default: 15)")
    ap.add_argument("--vision", action="store_true", help="Extract and annotate visual frames for ambiguous pronoun cues")
    ap.add_argument("--no-storyboard", action="store_true", help="Skip downloading YouTube storyboard mhtml slides")
    ap.add_argument("--sub-langs", default=DEFAULT_SUB_LANGS, help=f"Subtitle language priority (default: {DEFAULT_SUB_LANGS})")
    ap.add_argument("--live-chat", action="store_true", help="Download, parse, and align YouTube live_chat replay into livechat/ chunks")
    ap.add_argument("--keep-silent-chunks", action="store_true", help="Emit placeholder chunk files for empty-transcript silent windows")
    ap.add_argument("--workspace", "-o", default=None, help="Target workspace directory (default: ~/youtube_<video_id>_workspace)")
    _add_fallback_args(ap)
    return ap


def _find_workspace_audio(workspace: Path) -> Path | None:
    """Locate an existing downloaded audio or video file in workspace."""
    for name in _AUDIO_CANDIDATES:
        cand = workspace / name
        if cand.is_file():
            return cand
    return next((p for p in sorted(workspace.glob("audio.*")) if p.is_file()), None)


def _ensure_fallback_audio(url: str, workspace: Path) -> Path:
    """Return existing workspace audio or download bestaudio via yt-dlp."""
    existing = _find_workspace_audio(workspace)
    if existing:
        return existing
    cmd = [*ytdlp_cmd(), "-f", "bestaudio/best", "-o", str(workspace / "audio.%(ext)s"), url]
    res = subprocess.run(cmd, check=False)
    found = _find_workspace_audio(workspace)
    if res.returncode != 0 or not found:
        raise RuntimeError(f"Failed to download audio for Whisper fallback from {url}")
    return found


def _run_batch_transcribe(audio_path: Path, workspace: Path, args: argparse.Namespace) -> None:
    """Invoke batch_transcribe_slices.py on workspace audio."""
    cmd = [
        sys.executable, str(_SCRIPT_DIR / "batch_transcribe_slices.py"),
        str(audio_path), "--workspace", str(workspace), "--endpoint", args.whisper_endpoint,
    ]
    if args.stem_first:
        cmd.extend(["--stem-first", "--audiocpp-url", args.audiocpp_url])
    subprocess.run(cmd, check=True)


def _run_fix_hallucinations(audio_path: Path, workspace: Path, args: argparse.Namespace) -> None:
    """Invoke fix_hallucinations.py to recover any Whisper repetition loops."""
    raw_json = workspace / "raw_transcript.json"
    script = _SCRIPT_DIR.parent / "skills" / "whisper-corruption-recovery" / "scripts" / "fix_hallucinations.py"
    cmd = [
        sys.executable, str(script), str(raw_json), str(audio_path),
        "--endpoint", args.whisper_endpoint, "-o", str(raw_json),
    ]
    if args.audiocpp_url:
        cmd.extend(["--audiocpp-url", args.audiocpp_url])
    subprocess.run(cmd, check=True)


def _run_whisper_fallback(url: str, workspace: Path, args: argparse.Namespace) -> None:
    """Download audio if needed, transcribe slices, and recover hallucinations."""
    print("[*] No YouTube captions found; running Whisper fallback...", file=sys.stderr)
    audio_path = _ensure_fallback_audio(url, workspace)
    _run_batch_transcribe(audio_path, workspace, args)
    _run_fix_hallucinations(audio_path, workspace, args)


def _prepare_transcript(url: str, workspace: Path, args: argparse.Namespace) -> None:
    """Download YouTube captions or run Whisper fallback when captions are unavailable."""
    try:
        download_transcript(url, workspace, sub_langs=args.sub_langs)
    except SystemExit as exc:
        if not args.whisper_fallback or exc.code in (None, 0):
            raise
    if not (workspace / "raw_transcript.json").is_file():
        if not args.whisper_fallback:
            sys.exit(1)
        _run_whisper_fallback(url, workspace, args)


def _resolve_workspace(url: str, workspace_arg: str | None) -> Path:
    """Resolve and create target workspace directory from URL or CLI flag."""
    vid = url.split("v=")[-1].split("&")[0].split("/")[-1].split("?")[0]
    ws = Path(workspace_arg).expanduser().resolve() if workspace_arg else Path.home() / f"youtube_{vid}_workspace"
    ws.mkdir(parents=True, exist_ok=True)
    print(f"[*] Workspace: {ws}", file=sys.stderr)
    return ws


def main() -> None:
    args = _build_arg_parser().parse_args()
    url = args.url
    workspace = _resolve_workspace(url, args.workspace)
    (workspace / ".video_url").write_text(url.strip(), encoding="utf-8")
    save_metadata(url, workspace)
    _prepare_transcript(url, workspace, args)
    if not args.no_storyboard:
        download_storyboard(url, workspace)
    opts = ChunkBuildOptions(block=args.block, overlap=args.overlap, fmt=args.format)
    n = chunk_transcript_with_silent_windows(workspace, opts) if args.keep_silent_chunks else chunk_transcript(workspace, opts.block, opts.overlap, opts.fmt)
    if args.live_chat:
        prepare_livechat(url, workspace)
    print(f"[*] Done! Wrote {n} chunks ({args.format}) to {workspace}/chunks/")


if __name__ == "__main__":
    main()
