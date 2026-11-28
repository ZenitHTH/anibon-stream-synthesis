"""Load overlapping song metadata for a chunk and format it for LLM prompts."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _read_json_safe(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _overlaps(anchor: dict, start_sec: float, end_sec: float) -> bool:
    try:
        offset_ms = float(anchor.get("offset_ms", anchor.get("start_ms", 0.0)))
        dur_sec = float(anchor.get("duration_sec", 0.0))
    except (TypeError, ValueError):
        return False
    a_start = offset_ms / 1000.0
    if dur_sec > 0:
        return a_start < end_sec and (a_start + dur_sec) > start_sec
    return start_sec <= a_start < end_sec


def _normalize_song(item: dict) -> dict | None:
    source = str(item.get("source", "") or "").strip()
    title = str(item.get("title", "") or "").strip()
    if not title and source != "stem_rms":
        return None
    return {
        "source": source,
        "title": title,
        "artist": str(item.get("artist", "") or "").strip(),
        "genre": str(item.get("genre", "") or "").strip(),
        "about": str(item.get("about", "") or "").strip(),
        "rms": float(item.get("rms", 0.0) or 0.0),
    }


def _merge_song(seen: dict[tuple[str, str], dict], raw: dict) -> None:
    song = _normalize_song(raw)
    if not song:
        return
    key = ("__stem_rms__", "") if (not song["title"] and song["source"] == "stem_rms") else (song["title"].lower(), song["artist"].lower())
    if key not in seen:
        seen[key] = song
        return
    existing = seen[key]
    existing["rms"] = max(existing.get("rms", 0.0), song.get("rms", 0.0))
    if not existing["genre"] and song["genre"]:
        existing["genre"] = song["genre"]
    if not existing["about"] and song["about"]:
        existing["about"] = song["about"]


def load_chunk_songs(
    workspace: Path, start_sec: float, end_sec: float, cid: str = ""
) -> list[dict]:
    """Return deduplicated songs overlapping [start_sec, end_sec] for a chunk."""
    ws = Path(workspace)
    seen: dict[tuple[str, str], dict] = {}
    anchors = _read_json_safe(ws / "music_anchors.json")
    if isinstance(anchors, list):
        for item in anchors:
            if isinstance(item, dict) and _overlaps(item, start_sec, end_sec):
                _merge_song(seen, item)
    if cid:
        enrich = _read_json_safe(ws / "enrichment" / f"{cid}.json")
        if isinstance(enrich, dict) and isinstance(enrich.get("song"), dict):
            _merge_song(seen, enrich["song"])
    return list(seen.values())


def _format_song_entry(s: dict) -> str:
    title = str(s.get("title", "") or "").strip()
    about = str(s.get("about", "") or "").strip()
    if s.get("source") == "stem_rms" and not title:
        rms = float(s.get("rms", 0.0) or 0.0)
        line = (
            f"- ตรวจพบเสียงดนตรี/เพลงประกอบ (instrumental RMS={rms:.4f}) — "
            "ใช้เนื้อร้องใน transcript, แชท, และภาพหน้าจอระบุแนวเพลง/เนื้อหาเพลงแทน "
            "(ห้ามเดาชื่อศิลปินเองถ้าไม่มีหลักฐาน)"
        )
        return f"{line} | ธีม/บริบท: {about}" if about else line
    artist = str(s.get("artist", "") or "").strip()
    genre = str(s.get("genre", "") or "").strip() or "ไม่ทราบแนว"
    entry = f"- {title} — {artist} (แนว: {genre})" if artist else f"- {title} (แนว: {genre})"
    return f"{entry} | {about}" if about else entry


def format_song_prompt_section(songs: list[dict]) -> str:
    """Format overlapping songs into a concise Thai/English prompt block."""
    if not songs:
        return ""
    has_titled = any(str(s.get("title", "") or "").strip() for s in songs)
    lines = ["## เพลงที่ตรวจพบในช่วงนี้ (Detected Songs / BGM)"]
    lines.extend(_format_song_entry(s) for s in songs)
    guidance = (
        "คำแนะนำ: เมื่อมีเพลงที่ระบุชื่อได้ในช่วงนี้ ให้ออก 1 timestamp แท็ก [Music] ที่จังหวะเริ่มเปิดหรือพูดถึงเพลง "
        "(เช่น เปิดเพลง <ชื่อเพลง> ของ <ศิลปิน>) และอย่าสับสนเนื้อร้องกับคำพูดของสตรีมเมอร์หรือเกม (do not confuse lyrics with streamer speech)."
        if has_titled
        else "คำแนะนำ: หากเพลงเกี่ยวข้องกับบรรยากาศช่วงนี้ให้ระบุแนวเพลง/ธีมสั้นๆ และอย่าสับสนเนื้อร้องกับคำพูดของสตรีมเมอร์ (do not confuse lyrics with streamer speech)."
    )
    lines.append(guidance)
    return "\n".join(lines)


__all__ = ["format_song_prompt_section", "load_chunk_songs"]
