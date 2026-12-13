from __future__ import annotations

"""State persistence, chunk file loading, and multimodal context utilities.

Handles:
- Session checkpoint saving and resuming (anibon_timestamper_state.json)
- Discovery and loading of transcript chunk files (.txt, .json)
- Loading LiveChat highlights, visual activity, and 555 meme pulse metrics
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from common.time import parse_ts


def load_state(workspace: Path) -> dict:
    """Load session state from workspace/anibon_timestamper_state.json."""
    state_path = workspace / "anibon_timestamper_state.json"
    if state_path.exists():
        try:
            with open(state_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _preserve_cached_offset(workspace: Path, state: dict) -> None:
    """Preserve existing audio_offset_sec from disk when omitted from state."""
    if state.get("audio_offset_sec") is not None:
        return
    existing = load_state(workspace)
    if isinstance(existing, dict) and existing.get("audio_offset_sec") is not None:
        state["audio_offset_sec"] = existing["audio_offset_sec"]


def save_state(workspace: Path, state: dict) -> None:
    """Save session state to workspace/anibon_timestamper_state.json with timestamp."""
    state_path = workspace / "anibon_timestamper_state.json"
    _preserve_cached_offset(workspace, state)
    state["last_updated"] = datetime.now(timezone.utc).isoformat()
    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[warn] Failed to save state: {e}")


def load_chunk_livechat(workspace: Path, chunk_idx: str, max_lines: Optional[int] = None) -> str:
    """Return chat for this chunk; when capped, prioritize donations and key viewer questions."""
    from common import config as _cfg
    max_lines = _cfg.LIVECHAT_MAX_LINES if max_lines is None else max_lines
    lc_file = workspace / "livechat" / f"livechat_{chunk_idx}.txt"
    if not lc_file.exists():
        return ""
    try:
        lines = [l.strip() for l in lc_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        if not lines:
            return ""
        if max_lines <= 0 or len(lines) <= max_lines:
            return "\n".join(lines)

        # Prioritize high-value lines: SuperChats, direct questions to Pu Boat, and reaction peaks
        high_val = []
        regular = []
        for l in lines:
            if any(k in l for k in ("SUPERCHAT", "ปู่", "?", "มั้ย", "ไหม", "ทำไม", "เกมอะไร")):
                high_val.append(l)
            else:
                regular.append(l)

        picked = high_val[:max_lines]
        if len(picked) < max_lines:
            picked += regular[:max_lines - len(picked)]
        return "\n".join(picked)
    except Exception:
        return ""


def load_chunk_activity(workspace: Path, chunk_idx: str) -> str:
    """Return visual activity summary (game on screen, webcam state) if available."""
    act_file = workspace / "activity" / f"activity_{chunk_idx}.txt"
    if act_file.exists():
        try:
            return act_file.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return ""


def load_chunk_enrichment(workspace: Path, chunk_idx: str) -> dict:
    """Load cached pre-chunk audio/webcam/Shazam enrichment JSON if available."""
    enr_file = workspace / "enrichment" / f"{chunk_idx}.json"
    if not enr_file.is_file():
        return {}
    try:
        data = json.loads(enr_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_chunk_mood(workspace: Path, chunk_idx: str) -> str:
    """Return dual-side (speaker + chat) mood verdict and cues if available."""
    mood_file = workspace / "mood_555.json"
    if mood_file.exists():
        try:
            with open(mood_file, encoding="utf-8") as f:
                data = json.load(f)
                info = data.get(chunk_idx)
                verdict = info.get("verdict") if isinstance(info, dict) else ""
                if verdict and verdict != "QUIET":
                    tone_obj = info.get("tone") if isinstance(info.get("tone"), dict) else {}
                    tone_desc = tone_obj.get("tone", "").strip()
                    verbs = tone_obj.get("verbs", [])
                    cues = info.get("speaker_cues", [])
                    suffix = f" ({tone_desc})" if tone_desc else ""
                    verb_str = f" | กริยาแนะนำ: {'/'.join(verbs[:5])}" if verbs else ""
                    cue_str = f" | คำผู้พูด: {', '.join(cues[:5])}" if cues else ""
                    return f"Chat Mood: {verdict}{suffix}{verb_str}{cue_str} — ยึดอารมณ์ผู้พูดในซับไตเติลเป็นหลัก"
        except Exception:
            pass
    return ""


def discover_chunks(workspace: Path) -> List[Path]:
    """Find and sort all chunk transcript files in workspace/chunks/.

    Prioritizes .txt files (formatted chunks with explicit time ranges).
    Falls back to .json files only if no .txt files exist. Never mixes both.
    """
    chunks_dir = workspace / "chunks"
    if not chunks_dir.exists():
        raise FileNotFoundError(f"No chunks dir: {chunks_dir}")

    txt_files = list(chunks_dir.glob("chunk_*.txt"))
    if txt_files:
        files = sorted(
            txt_files,
            key=lambda f: int(re.search(r"chunk_(\d+)", f.stem).group(1)),
        )
    else:
        json_files = list(chunks_dir.glob("chunk_*.json"))
        files = sorted(
            json_files,
            key=lambda f: int(re.search(r"chunk_(\d+)", f.stem).group(1)),
        )

    if not files:
        raise FileNotFoundError(f"No chunk files in: {chunks_dir}")
    return files


def scrub_speaker_identity(text: str) -> str:
    """Deterministically normalize speaker identity aliases to 'ปู่โบ๊ต'."""
    if not text:
        return ""
    return re.sub(r"(?:ปู่บอท|ลุงบอท|ปู่โบต)", "ปู่โบ๊ต", text)


def _load_json_chunk(path: Path, mappings: Optional[list]) -> dict:
    from process.signals import normalize_transcript
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for it in data.get("items", []):
        if it.get("text"):
            if "raw_text" not in it:
                it["raw_text"] = it["text"]
            txt = scrub_speaker_identity(it["text"])
            it["text"] = normalize_transcript(txt, mappings or [])
    return data


def _parse_chunk_header(header: str) -> tuple[int, int, int]:
    start_sec = end_sec = cutoff = 0
    m = re.search(r"(\d{2}:\d{2}:\d{2})[–-](\d{2}:\d{2}:\d{2})", header)
    if m:
        start_sec, end_sec = parse_ts(m.group(1)), parse_ts(m.group(2))
    mc = re.search(r"cutoff=(\d{2}:\d{2}:\d{2})", header)
    cutoff = parse_ts(mc.group(1)) if mc else end_sec
    return start_sec, end_sec, cutoff


def _parse_chunk_items(lines: list[str], cutoff: int, mappings: Optional[list]) -> list[dict]:
    from process.signals import normalize_transcript
    items = []
    for line in lines:
        lm = re.match(r"\((\d{2}:\d{2}:\d{2})\)\s+(.*)", line)
        if not lm:
            continue
        ts, raw_text = lm.group(1), lm.group(2)
        sec = parse_ts(ts)
        if cutoff and sec > cutoff:
            continue
        txt = scrub_speaker_identity(raw_text)
        clean = normalize_transcript(txt, mappings or [])
        items.append({"start": float(sec), "timestamp": ts, "text": clean, "raw_text": raw_text})
    return items


def load_chunk_file(path: Path, mappings: Optional[list] = None) -> dict:
    """Load and normalize transcript items from a single chunk file."""
    if path.suffix == ".json":
        return _load_json_chunk(path, mappings)
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines:
        return {"start_sec": 0, "end_sec": 0, "items": []}
    start_sec, end_sec, cutoff = _parse_chunk_header(lines[0])
    items = _parse_chunk_items(lines[1:], cutoff, mappings)
    return {"start_sec": start_sec, "end_sec": end_sec, "items": items}


