"""Front-tier parity gates for local runs.

Mirrors anibon-timestamper deterministic steps that need no LLM:
  3.7  analyze_555.py   -> mood_555.json (consumed by state.load_chunk_mood)
  8.5  audit_gaps.py    -> NO GAPS rule
  10   check_sections.py -> byte cap + ASR garble scan
Report-only: gates print findings and never abort the run.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from common.log import log_block, log_info, log_warn

_PLUGIN_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _run(script: str, *args) -> int | None:
    path = _PLUGIN_SCRIPTS / script
    if not path.is_file():
        log_info("gate", f"skip {script}: not found in {_PLUGIN_SCRIPTS}")
        return None
    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(path), *map(str, args)],
        capture_output=True, text=True,
    )
    out = (r.stdout + r.stderr).strip()
    if out:
        lvl = "OK" if r.returncode == 0 else "WARN"
        log_block("gate", lvl, f"[{script}]\n{out}")
    return r.returncode


def _is_valid_mood_cache(out: Path) -> bool:
    """Return True if mood_555.json exists, parses cleanly, and matches current schema."""
    if not out.is_file():
        return False
    try:
        data = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data:
        return False
    sample = next(iter(data.values()))
    return isinstance(sample, dict) and "verdict" in sample and "top_emotes" in sample


def ensure_mood_555(workspace: Path) -> None:
    """Pre-flight mood gate: validate/rebuild mood_555.json before timestamping."""
    livechat = workspace / "livechat"
    chunks = workspace / "chunks"
    out = workspace / "mood_555.json"
    if _is_valid_mood_cache(out) or not (livechat.is_dir() or chunks.is_dir()):
        return
    args = ["--out", out]
    if livechat.is_dir():
        args += ["--livechat", livechat]
        index = livechat / "livechat_index.json"
        if index.exists():
            args += ["--index", index]
    if chunks.is_dir():
        args += ["--chunks", chunks]
    _run("analyze_555.py", *args)


def run_mood_validation(workspace: Path, target_file: Path | None = None) -> None:
    """Front-tier Step 11.5 / post-chunk: label timestamps with chunk mood/tone guidance."""
    mood_file = workspace / "mood_555.json"
    livechat = workspace / "livechat"
    chunks = workspace / "chunks"
    target = target_file or (workspace / "all_timestamps.txt")
    if not (mood_file.exists() and (livechat.is_dir() or chunks.is_dir()) and target.exists()):
        return
    args = ["--timestamps", target, "--mood", mood_file]
    if livechat.is_dir():
        args += ["--livechat", livechat]
        idx = livechat / "livechat_index.json"
        if idx.exists():
            args += ["--index", idx]
    if chunks.is_dir():
        args += ["--chunks", chunks]
    _run("validate_mood.py", *args)


def run_parity_gates(workspace: Path, out_md: Path) -> None:
    """Front-tier Steps 8.5 and 10 on the finished run."""
    target_gap_file = out_md if (out_md and out_md.exists()) else (workspace / "all_timestamps.txt")
    if target_gap_file.exists():
        _run("audit_gaps.py", target_gap_file, "--chunks-dir", workspace / "chunks")
    if out_md.exists():
        _run("check_sections.py", out_md)
