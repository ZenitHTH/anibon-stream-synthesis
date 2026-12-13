from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

_LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from common.config import DEFAULT_PORT, PRIMARY_HOST
from common.lmstudio import DEFAULT_CHAT_PATH, resolve_endpoint, resolve_model
from process.music.lyrics_blocks import collect_music_blocks
from process.music.lyrics_resolver import LyricsResolveConfig, resolve_workspace_lyrics


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser for standalone lyrics anchor resolution."""
    default_ep = f"http://{PRIMARY_HOST}:{DEFAULT_PORT}{DEFAULT_CHAT_PATH}"
    ap = argparse.ArgumentParser(description="Resolve unresolved stem_rms music anchors via LM + lyrics search.")
    ap.add_argument("workspace", type=Path, help="Workspace directory")
    ap.add_argument("--endpoint", default=default_ep, help="LM Studio chat completions URL")
    ap.add_argument("--model", default="auto", help="Model name or 'auto'")
    ap.add_argument("--delay", type=float, default=0.5, help="Delay in seconds between search requests")
    ap.add_argument("--dry-run", action="store_true", help="List candidate music blocks without calling LM/search")
    return ap


def _print_dry_run(ws: Path) -> None:
    """Print candidate unresolved music blocks without modifying music_anchors.json."""
    blocks = collect_music_blocks(ws)
    print(f"[dry-run] {len(blocks)} candidate music block(s) in {ws}")
    for b in blocks:
        sample = b.transcript_lines[0][:60] if b.transcript_lines else ""
        print(f"  - {b.start_sec:.0f}s..{b.end_sec:.0f}s (lines={len(b.transcript_lines)}, chat={len(b.chat_lines)}) {sample}")


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entry point for resolving music_anchors.json in a workspace."""
    args = build_parser().parse_args(argv)
    ws = args.workspace.expanduser().resolve()
    if args.dry_run:
        _print_dry_run(ws)
        return
    endpoint = resolve_endpoint(args.endpoint) if args.endpoint.startswith(f"http://{PRIMARY_HOST}:") else args.endpoint
    model = resolve_model(args.model, endpoint) if args.model == "auto" else args.model
    api_key = os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY")
    cfg = LyricsResolveConfig(endpoint=endpoint, model=model, api_key=api_key, delay_sec=args.delay)
    stats = resolve_workspace_lyrics(ws, cfg)
    print(f"[done] blocks={stats['blocks']} resolved={stats['resolved']} speech_bgm={stats['speech_bgm']} unresolved={stats['unresolved']}")


if __name__ == "__main__":
    main()
