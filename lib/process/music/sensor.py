from __future__ import annotations

import inspect
import re
from dataclasses import dataclass
from typing import Sequence

from common.log import log_warn

MUSIC_KEYWORDS = ("เพลง", "ร้องเพลง", "bgm", "cover", "ชื่อเพลง", "นักร้อง", "ดักเจ้า")
EXCLUDE_CRY_KEYWORDS = ("ร้องไห้", "ร้องกรี๊ด", "ร้องเลย", "เรียกร้อง", "ร้องแง")
_SHAZAM_IMPORT_WARNED = False


@dataclass(frozen=True)
class TrackMetadata:
    title: str
    artist: str
    confidence: float = 1.0
    genre: str = ""
    about: str = ""


def _extract_message_text(item: str | dict) -> str:
    if isinstance(item, dict):
        return str(item.get("text", item.get("message", "")))
    return str(item)


def is_music_query(text: str) -> bool:
    t = text.lower()
    if any(cry in t for cry in EXCLUDE_CRY_KEYWORDS):
        return any(core in t for core in ("เพลง", "ดักเจ้า", "cover", "bgm"))
    return any(kw in t for kw in MUSIC_KEYWORDS)


def scan_chat_music_density(messages: Sequence[str | dict]) -> float:
    if not messages:
        return 0.0
    music_count = 0
    for item in messages:
        text = _extract_message_text(item)
        if is_music_query(text):
            music_count += 1
    return float(music_count / len(messages))


def has_music_chat_surge(messages: Sequence[str | dict], threshold: float = 0.15) -> bool:
    return scan_chat_music_density(messages) >= threshold


def _extract_about(sections: object, max_len: int = 160) -> str:
    if not isinstance(sections, list):
        return ""
    parts: list[str] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sec_type = str(sec.get("type", "")).upper()
        if sec_type == "SONG":
            for meta in sec.get("metadata") or []:
                if isinstance(meta, dict) and meta.get("title") in ("Album", "Released"):
                    val = str(meta.get("text", "")).strip()
                    if val:
                        parts.append(f"{meta['title']}: {val}")
        elif sec_type == "LYRICS":
            lines = [str(x).strip() for x in (sec.get("text") or []) if str(x).strip()]
            if lines:
                parts.append(" / ".join(lines[:2]))
    about = " | ".join(parts).strip()
    if len(about) > max_len:
        return about[: max_len - 3].rstrip() + "..."
    return about


def _build_shazam_instance(shazam_cls: type) -> object:
    """Build Shazam client with single-attempt retry when real shazamio is loaded."""
    try:
        from aiohttp_retry import ExponentialRetry
        from shazamio.client import HTTPClient
        if isinstance(HTTPClient, type):
            return shazam_cls(http_client=HTTPClient(retry_options=ExponentialRetry(attempts=1)))
    except Exception:
        pass
    return shazam_cls()


async def _close_shazam_client(shazam: object) -> None:
    """Close underlying aiohttp client session when awaitable close() exists."""
    close = getattr(getattr(shazam, "http_client", None), "close", None)
    if callable(close):
        res = close()
        if inspect.isawaitable(res):
            await res


def _parse_shazam_track(out: object) -> TrackMetadata | None:
    """Extract normalized TrackMetadata from raw shazamio response payload."""
    track = out.get("track", {}) if isinstance(out, dict) else {}
    if "title" not in track or "subtitle" not in track:
        return None
    genres = track.get("genres")
    genre = str(genres.get("primary", "") or "").strip() if isinstance(genres, dict) else ""
    about = _extract_about(track.get("sections", []))
    return TrackMetadata(title=track["title"], artist=track["subtitle"], genre=genre, about=about)


async def recognize_shazam_slice(audio_path: str) -> TrackMetadata | None:
    """Offline-safe Shazam recognition fallback using shazamio."""
    global _SHAZAM_IMPORT_WARNED
    try:
        from shazamio import Shazam
    except ImportError:
        if not _SHAZAM_IMPORT_WARNED:
            _SHAZAM_IMPORT_WARNED = True
            log_warn("shazam", "shazamio not installed; skipping Shazam recognition")
        return None
    shazam = _build_shazam_instance(Shazam)
    try:
        out = await shazam.recognize(audio_path)
        return _parse_shazam_track(out)
    except Exception:
        return None
    finally:
        await _close_shazam_client(shazam)
