"""Cluster contiguous stem_rms anchors into music blocks with lyrics and livechat."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common.corruption import is_hallucinated as is_word_hallucinated
from common.time import parse_ts
from process.text import is_hallucinated as is_char_hallucinated

_CHAT_TS_RE = re.compile(r"^\[(\d{1,2}:\d{2}(?::\d{2})?)\]")

_Span = tuple[float, float, float, int]
_Cluster = tuple[float, float, float, tuple[int, ...]]
_Segment = tuple[float, float, str]
_ChatItem = tuple[int, str]


@dataclass(frozen=True)
class MusicBlockConfig:
    """Configuration for clustering unresolved stem_rms anchors."""

    min_duration_sec: float = 45.0
    max_gap_sec: float = 35.0
    min_text_chars: int = 12


@dataclass(frozen=True)
class MusicBlock:
    """Contiguous music window paired with clean transcript and chat lines."""

    start_sec: float
    end_sec: float
    max_rms: float
    anchor_indices: tuple[int, ...]
    transcript_lines: tuple[str, ...]
    chat_lines: tuple[str, ...]
    hallucinated_ratio: float = 0.0


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _load_transcript_segments(workspace: Path) -> list[_Segment]:
    raw = _read_json(workspace / "raw_transcript.json")
    items = raw.get("segments") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out: list[_Segment] = []
    for seg in items:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text", "") or "").strip()
        if not text:
            continue
        start = float(seg.get("start", 0.0) or 0.0)
        end = float(seg.get("end", start) or start)
        out.append((start, end, text))
    return out


def _load_chat_lines(workspace: Path) -> list[_ChatItem]:
    lc_dir = workspace / "livechat"
    if not lc_dir.is_dir():
        return []
    items: list[_ChatItem] = []
    for lc_file in sorted(lc_dir.glob("livechat_chunk_*.txt")):
        for line in lc_file.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _CHAT_TS_RE.match(line.strip())
            if m:
                items.append((parse_ts(m.group(1)), line.strip()))
    return items


def _extract_unresolved_spans(anchors: list[Any]) -> list[_Span]:
    spans: list[_Span] = []
    for idx, anchor in enumerate(anchors):
        if not isinstance(anchor, dict):
            continue
        source = str(anchor.get("source", "") or "").strip()
        title = str(anchor.get("title", "") or "").strip()
        if source != "stem_rms" or title:
            continue
        start_ms = float(anchor.get("offset_ms", anchor.get("start_ms", 0.0)) or 0.0)
        dur_sec = max(0.0, float(anchor.get("duration_sec", 0.0) or 0.0))
        rms = float(anchor.get("rms", 0.0) or 0.0)
        start_sec = start_ms / 1000.0
        spans.append((start_sec, start_sec + dur_sec, rms, idx))
    return sorted(spans, key=lambda item: (item[0], item[3]))


def _cluster_spans(spans: list[_Span], max_gap_sec: float) -> list[_Cluster]:
    if not spans:
        return []
    clusters: list[_Cluster] = []
    cur_start, cur_end, cur_rms, first_idx = spans[0]
    cur_indices: list[int] = [first_idx]
    for start_sec, end_sec, rms, idx in spans[1:]:
        if start_sec - cur_end <= max_gap_sec:
            cur_end = max(cur_end, end_sec)
            cur_rms = max(cur_rms, rms)
            cur_indices.append(idx)
            continue
        clusters.append((cur_start, cur_end, cur_rms, tuple(cur_indices)))
        cur_start, cur_end, cur_rms, cur_indices = start_sec, end_sec, rms, [idx]
    clusters.append((cur_start, cur_end, cur_rms, tuple(cur_indices)))
    return clusters


def _is_hallucinated_line(text: str) -> bool:
    if text.lstrip().startswith("[?]"):
        return True
    return is_char_hallucinated(text) or is_word_hallucinated(text)


def _segment_overlaps(seg: _Segment, start_sec: float, end_sec: float) -> bool:
    s_start, s_end, _ = seg
    if s_end > s_start:
        return s_end > start_sec and s_start < end_sec
    return start_sec <= s_start < end_sec


def _collect_block_lyrics(
    segments: list[_Segment], start_sec: float, end_sec: float
) -> tuple[tuple[str, ...], float]:
    clean: list[str] = []
    total = 0
    hallucinated = 0
    for seg in segments:
        if not _segment_overlaps(seg, start_sec, end_sec):
            continue
        total += 1
        if _is_hallucinated_line(seg[2]):
            hallucinated += 1
        else:
            clean.append(seg[2])
    ratio = (hallucinated / total) if total else 0.0
    return tuple(clean), ratio


def _collect_block_chat(
    chat_items: list[_ChatItem], start_sec: float, end_sec: float
) -> tuple[str, ...]:
    return tuple(line for sec, line in chat_items if start_sec <= sec <= end_sec)


def _build_block(
    cluster: _Cluster,
    inputs: tuple[list[_Segment], list[_ChatItem]],
    cfg: MusicBlockConfig,
) -> MusicBlock | None:
    start_sec, end_sec, max_rms, indices = cluster
    if (end_sec - start_sec) < cfg.min_duration_sec:
        return None
    segments, chat_items = inputs
    lines, ratio = _collect_block_lyrics(segments, start_sec, end_sec)
    if sum(len(line) for line in lines) < cfg.min_text_chars:
        return None
    chat = _collect_block_chat(chat_items, start_sec, end_sec)
    return MusicBlock(start_sec, end_sec, max_rms, indices, lines, chat, ratio)


def collect_music_blocks(
    workspace: Path, cfg: MusicBlockConfig | None = None
) -> list[MusicBlock]:
    """Collect and cluster unresolved stem_rms music anchors into MusicBlocks."""
    ws = Path(workspace)
    config = cfg or MusicBlockConfig()
    anchors = _read_json(ws / "music_anchors.json")
    if not isinstance(anchors, list):
        return []
    spans = _extract_unresolved_spans(anchors)
    if not spans:
        return []
    inputs = (_load_transcript_segments(ws), _load_chat_lines(ws))
    blocks: list[MusicBlock] = []
    for cluster in _cluster_spans(spans, config.max_gap_sec):
        block = _build_block(cluster, inputs, config)
        if block is not None:
            blocks.append(block)
    return blocks
