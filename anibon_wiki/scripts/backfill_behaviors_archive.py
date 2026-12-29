#!/usr/bin/env python3
"""Resumable archive backfill scanner using lib.video.chunk_webcam + HLS 480p."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_LIB_DIR = str(Path(__file__).resolve().parents[2] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from process.behavior_hook import BehaviorJob, run_behavior_job
from process.behavior_scanner import (
    DEFAULT_WIKI_ROOT,
    BehaviorScanConfig,
    BehaviorTarget,
    extract_video_id,
    is_complete_behavior_json,
    scan_workspace_behaviors,
)
from video.hls_source import WebcamSampleConfig, resolve_hls_stream, sample_stream_webcam_crops

WIKI_ROOT = Path(__file__).resolve().parents[1]
SOURCES_DIR = WIKI_ROOT / "wiki" / "sources"
RAW_BEHAVIORS_DIR = WIKI_ROOT / "raw" / "behaviors"
DEFAULT_ENDPOINT = "http://100.115.25.30:1234/v1/chat/completions"
DEFAULT_MODEL = "google/gemma-4-26b-a4b-qat"
_FM_RE = re.compile(r"^---\s*\n(.*?)\n---", re.S)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEGACY_SOURCES = frozenset({"storyboard_tiles", "hls_480p"})


def _grab_scalar(fm: str, key: str) -> str:
    m = re.search(rf'^{key}:\s*"?([^"\n]+?)"?\s*$', fm, re.M)
    return m.group(1).strip() if m else ""


def load_archive_streams(sources_dir: Path) -> List[Dict[str, object]]:
    """Load wiki/sources/stream-*.md metadata sorted newest-first (ISO-guarded)."""
    rows: List[Dict[str, object]] = []
    for p in sorted(sources_dir.glob("stream-*.md")):
        head = p.read_text(encoding="utf-8", errors="replace")[:1200]
        m = _FM_RE.match(head)
        fm = m.group(1) if m else ""
        vid = _grab_scalar(fm, "video_id") or p.stem.replace("stream-", "", 1)
        dt = _grab_scalar(fm, "upload_date") or _grab_scalar(fm, "date")
        dur_raw = _grab_scalar(fm, "duration_sec") or _grab_scalar(fm, "duration")
        try:
            duration = float(dur_raw) if dur_raw else 0.0
        except ValueError:
            duration = 0.0
        rows.append({"slug": p.stem, "video_id": vid, "upload_date": dt, "duration": duration})
    rows.sort(
        key=lambda r: (str(r["upload_date"]) if _ISO_DATE_RE.match(str(r["upload_date"])) else "", str(r["video_id"])),
        reverse=True,
    )
    return rows


def index_local_workspaces(home: Path) -> Dict[str, Path]:
    """Map lowercase video_id -> workspace path containing frames/webcam_chunk/."""
    found: Dict[str, Path] = {}
    for root in (home, home / "youtube_workspaces" / "backed_up"):
        if not root.is_dir():
            continue
        for d in sorted(root.glob("youtube_*_workspace*")):
            wc = d / "frames" / "webcam_chunk"
            if d.is_dir() and wc.is_dir() and any(wc.glob("wc_*.jpg")):
                found.setdefault(extract_video_id(d).lower(), d)
    return found


def _json_source(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("source") or "")
    except (OSError, ValueError):
        return ""


def _verify_log_clean(out_json: Path) -> Tuple[bool, str]:
    """Strict verify-before-next gate: err=0, paused=False, valid no_webcam fields."""
    if not out_json.is_file():
        return False, "missing_json"
    data = json.loads(out_json.read_text(encoding="utf-8"))
    if data.get("paused"):
        return False, "paused"
    ev = data.get("events", [])
    errs = sum(1 for e in ev if "error" in e)
    bad_nw = sum(
        1 for e in ev
        if e.get("presence") == "no_webcam" and (e.get("wardrobe") != "unknown" or e.get("emotion") != "unknown")
    )
    if errs > 0 or bad_nw > 0 or not ev:
        return False, f"err={errs} bad_no_webcam={bad_nw} total={len(ev)}"
    return True, f"ok={len(ev)}"


def _is_yt_auth_or_rate_error(text: str) -> bool:
    """Return True when YouTube output indicates bot-check, cookie rotation, or rate-limit."""
    low = (text or "").lower()
    return any(
        needle in low
        for needle in (
            "not a bot",
            "rate-limited",
            "cookies are no longer valid",
            "try again later",
        )
    )


def _download_fallback_mp4(
    vid: str, work_dir: Path, cookies_from_browser: str = "", cookies_file: str = ""
) -> Tuple[Path, float]:
    """Download <=480p video fallback when HLS m3u8 is unavailable."""
    tmp_mp4 = work_dir / "temp.mp4"
    work_dir.mkdir(parents=True, exist_ok=True)
    if not tmp_mp4.is_file():
        cmd = ["yt-dlp", "-f", "bestvideo[height<=480][ext=mp4]/18/best[height<=480]", "--no-playlist", "--write-info-json"]
        if cookies_file:
            cmd.extend(["--cookies", cookies_file])
        elif cookies_from_browser:
            cmd.extend(["--cookies-from-browser", cookies_from_browser])
        cmd.extend(["-o", str(tmp_mp4), f"https://www.youtube.com/watch?v={vid}"])
        res = subprocess.run(cmd, text=True, stderr=subprocess.PIPE)
        if res.stderr:
            print(res.stderr, end="", file=sys.stderr)
        if res.returncode != 0:
            raise RuntimeError(f"yt-dlp failed ({res.returncode}): {(res.stderr or '').strip()[-300:]}")
    duration = 0.0
    for info_p in work_dir.glob("*.info.json"):
        try:
            duration = float(json.loads(info_p.read_text(encoding="utf-8", errors="replace")).get("duration") or 0.0)
            break
        except (OSError, ValueError, TypeError):
            pass
    return tmp_mp4, duration


def _scan_one_stream(row: Dict[str, object], local_ws: Optional[Path], args: argparse.Namespace) -> str:
    vid = str(row["video_id"])
    dur = float(row["duration"] or 0.0)
    pause_path = Path(args.pause_file) if args.pause_file else None
    wiki_root = Path(args.behaviors_dir).parents[1] if Path(args.behaviors_dir).name == "behaviors" else DEFAULT_WIKI_ROOT
    if local_ws:
        return run_behavior_job(BehaviorJob(
            workspace=local_ws, video_id=vid, endpoint=args.endpoint, model=args.model,
            step_sec=args.step_sec, workers=args.workers, duration_sec=dur,
            pause_file=pause_path, resume=not args.force and not args.upgrade_legacy and not args.upgrade_storyboard, dry_run=args.dry_run,
            write_wiki=args.write_wiki, wiki_root=wiki_root,
        ))
    work_dir = Path(args.cache_dir) / vid
    hls = resolve_hls_stream(
        vid,
        cookies_from_browser=args.cookies_from_browser,
        cookies_file=args.cookies,
    )
    src: Optional[Path | str] = hls.url if hls else None
    if hls:
        dur = hls.duration_sec or dur
        print(f"[HLS] {row['upload_date']} {vid}: fmt={hls.format_id} dur={int(dur)}s (chunk_webcam)")
    elif args.fallback_video:
        print(f"[FALLBACK] {row['upload_date']} {vid}: HLS unavailable; downloading <=480p MP4")
        src, fb_dur = _download_fallback_mp4(
            vid, work_dir, cookies_from_browser=args.cookies_from_browser, cookies_file=args.cookies
        )
        dur = fb_dur or dur
    if not src or dur <= 0:
        return "empty"
    if args.dry_run:
        return "dry_run"
    crops = sample_stream_webcam_crops(WebcamSampleConfig(
        workspace=work_dir, source=src, duration_sec=dur, step_sec=args.step_sec, pause_file=pause_path,
    ))
    if isinstance(src, Path) and not args.keep_video:
        src.unlink(missing_ok=True)
    if crops.paused:
        return "paused"
    cfg = BehaviorScanConfig(
        endpoint=args.endpoint, model=args.model, step_sec=args.step_sec, workers=args.workers,
        pause_file=pause_path, resume=not args.force and not args.upgrade_legacy and not args.upgrade_storyboard,
        write_wiki=args.write_wiki, wiki_root=wiki_root,
    )
    target = BehaviorTarget(
        workspace=work_dir, video_id=vid, source_kind="hls_webcam_480p",
        explicit_samples=crops.kept, no_webcam_secs=crops.no_webcam_secs,
    )
    return scan_workspace_behaviors(target, cfg)


def _needs_scan(row: Dict[str, object], args: argparse.Namespace, behaviors_dir: Path) -> bool:
    out_json = behaviors_dir / f"stream-{str(row['video_id']).lower()}.json"
    if args.force:
        return True
    src = _json_source(out_json)
    if args.upgrade_legacy and src in _LEGACY_SOURCES:
        return True
    if args.upgrade_storyboard and src == "storyboard_tiles":
        return True
    return not is_complete_behavior_json(out_json)


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill ANIBON stream behaviors via chunk_webcam + HLS 480p")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--sources-dir", default=str(SOURCES_DIR))
    ap.add_argument("--behaviors-dir", default=str(RAW_BEHAVIORS_DIR))
    ap.add_argument("--cache-dir", default="/tmp/anibon_hls_cache")
    ap.add_argument("--upgrade-storyboard", action="store_true", help="Re-scan storyboard_tiles logs with chunk_webcam")
    ap.add_argument("--upgrade-legacy", action="store_true", help="Re-scan storyboard_tiles and uncropped hls_480p logs")
    ap.add_argument("--only-local", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only-ids", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--step-sec", type=int, default=300)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--pause-file", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fallback-video", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--keep-video", action="store_true")
    ap.add_argument("--write-wiki", action="store_true")
    ap.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--cookies-from-browser", default="", help="Optional browser name for yt-dlp cookies (e.g. chrome)")
    ap.add_argument("--cookies", default="", help="Optional path to Netscape cookies.txt file for yt-dlp")
    args = ap.parse_args()

    behaviors_dir = Path(args.behaviors_dir)
    pause_path = Path(args.pause_file) if args.pause_file else None
    streams = load_archive_streams(Path(args.sources_dir))
    local_map = index_local_workspaces(Path(args.home))
    only_ids = {x.strip().lower() for x in args.only_ids.split(",") if x.strip()}
    if args.upgrade_storyboard or args.upgrade_legacy:
        streams.sort(key=lambda r: 0 if _json_source(behaviors_dir / f"stream-{str(r['video_id']).lower()}.json") in _LEGACY_SOURCES else 1)

    counts: Dict[str, int] = {"done": 0, "dry_run": 0, "skipped_complete": 0, "skipped_no_local": 0, "empty": 0, "error": 0, "paused": 0}
    considered = 0
    for row in streams:
        if pause_path and pause_path.exists():
            counts["paused"] += 1
            break
        if args.limit > 0 and considered >= args.limit:
            break
        vid = str(row["video_id"])
        if only_ids and vid.lower() not in only_ids:
            continue
        if not _needs_scan(row, args, behaviors_dir):
            counts["skipped_complete"] += 1
            continue
        ws = local_map.get(vid.lower())
        if not ws and args.only_local:
            counts["skipped_no_local"] += 1
            continue
        considered += 1
        try:
            status = _scan_one_stream(row, ws, args)
            out_json = behaviors_dir / f"stream-{vid.lower()}.json"
            if status == "done":
                clean, msg = _verify_log_clean(out_json)
                if not clean:
                    print(f"[STOP-VERIFY] {row['upload_date']} {vid}: {msg}", file=sys.stderr)
                    counts["error"] += 1
                    break
                print(f"[VERIFIED] {row['upload_date']} {vid}: {msg}")
            counts[status] = counts.get(status, 0) + 1
            if status == "paused":
                break
        except Exception as exc:
            print(f"[ERR] {row['upload_date']} {vid}: {exc}", file=sys.stderr)
            counts["error"] += 1
            if _is_yt_auth_or_rate_error(str(exc)):
                print("[STOP-YT] Stopping immediately due to YouTube bot-check / cookie rotation / rate limit.", file=sys.stderr)
                break

    print(f"Summary: total={len(streams)} local={len(local_map)} considered={considered} " + " ".join(f"{k}={v}" for k, v in counts.items() if v > 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
