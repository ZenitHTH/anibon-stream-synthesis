"""Bridge mixed-script / Franken-token unknown words to local Whisper before Exa."""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from process.knowledge.gate_filter import is_franken_token
from process.whisper_dispatcher import (
    _resolve_local_audio_source,
    load_cached_offset,
    parse_time_str,
    slice_audio,
)
from process.whisper_phonetic import normalize_phonetic_thai, sliding_phonetic_match
from process.whisper_server import build_whisper_initial_prompt, query_whisper_server_http

_TS_RE = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")


def _find_unknown_timestamp_sec(item: Dict[str, Any], chunk: dict) -> Optional[int]:
    """Extract timestamp seconds for an unknown item from its quote or matching chunk item."""
    m = _TS_RE.search(str(item.get("quote") or ""))
    if m:
        return parse_time_str(m.group(1))
    word = str(item.get("word") or "").strip().lower()
    for it in (chunk.get("items") or []):
        if word and word in str(it.get("text") or "").lower():
            ts = str(it.get("timestamp") or it.get("ts") or "").strip()
            if ts:
                return parse_time_str(ts)
    start_sec = chunk.get("start_sec")
    return int(float(start_sec)) if start_sec is not None else None


def _transcribe_audio_window(workspace: Path, sec: int, server_endpoint: str) -> str:
    """Slice [sec-4, sec+4] (offset-aligned) from local audio and query whisper-server."""
    audio_path = _resolve_local_audio_source(str(workspace))
    if not audio_path:
        return ""
    aligned_sec = int(sec + (load_cached_offset(workspace) or 0.0))
    start_sec = max(0, aligned_sec - 4)
    duration = max(1, aligned_sec + 4 - start_sec)
    fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        if not slice_audio(audio_path, start_sec, duration, tmp_wav):
            return ""
        prompt_bias = build_whisper_initial_prompt(workspace)
        text, _ = query_whisper_server_http(server_endpoint, tmp_wav, prompt_bias=prompt_bias)
        return text
    finally:
        if os.path.exists(tmp_wav):
            os.unlink(tmp_wav)


def _iter_glossary_candidates(glossary: dict) -> Iterable[Tuple[str, str]]:
    """Yield (candidate_phrase, formatted_meaning) pairs from glossary entries."""
    for key, val in glossary.items():
        if isinstance(val, dict):
            en = str(val.get("en") or key).strip()
            th = str(val.get("th") or "").strip()
            meaning = f"{en} ({th})" if en and th and en.lower() != th.lower() else (en or th)
            for cand in (th, val.get("alias_th"), en, key):
                s = str(cand or "").strip()
                if s:
                    yield s, meaning
        elif isinstance(val, str) and str(key).strip():
            yield str(key).strip(), val.strip() or str(key).strip()


def _match_whisper_to_glossary(whisper_text: str, glossary: dict) -> Optional[str]:
    """Match Whisper transcript phonetically against glossary entries."""
    norm_whisper = normalize_phonetic_thai(whisper_text)
    if not norm_whisper:
        return None
    best_score, best_meaning = (0.0, 0), None
    for cand, meaning in _iter_glossary_candidates(glossary):
        norm_cand = normalize_phonetic_thai(cand)
        if len(norm_cand) < 4:
            continue
        if norm_cand in norm_whisper:
            return meaning
        match_len, _ = sliding_phonetic_match(norm_cand, norm_whisper)
        ratio = match_len / len(norm_cand)
        if match_len >= 4 and ratio >= 0.75 and (ratio, match_len) > best_score:
            best_score, best_meaning = (ratio, match_len), meaning
    return best_meaning


def _resolve_single_item(
    item: Dict[str, Any], chunk: dict, workspace: Path, glossary: dict,
    eff_ep: Optional[str], runner: Callable, sec_cache: Dict[int, str],
) -> Optional[Dict[str, str]]:
    """Resolve one Franken-token item via cached or fresh Whisper slice transcription."""
    word = str(item.get("word") or "").strip()
    sec = _find_unknown_timestamp_sec(item, chunk) if is_franken_token(word) else None
    if sec is None:
        return None
    if sec not in sec_cache:
        sec_cache[sec] = runner(workspace, sec, eff_ep) or ""
    meaning = _match_whisper_to_glossary(sec_cache[sec], glossary)
    return {"word": word, "meaning": meaning} if meaning else None


def try_resolve_unknowns_via_whisper(
    unknowns: List[Dict[str, Any]],
    chunk: dict,
    workspace: Path,
    glossary: dict,
    server_endpoint: Optional[str] = None,
    transcribe_fn: Optional[Callable[[Path, int, Optional[str]], str]] = None,
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]]]:
    """Resolve mixed-script Franken-tokens via local Whisper slice before Exa."""
    eff_ep = server_endpoint or os.environ.get("WHISPER_ENDPOINT")
    if (not eff_ep and transcribe_fn is None) or not glossary or not _resolve_local_audio_source(str(workspace)):
        return [], list(unknowns)
    runner = transcribe_fn or _transcribe_audio_window
    resolved, remaining, sec_cache = [], [], {}
    for item in unknowns:
        hit = _resolve_single_item(item, chunk, workspace, glossary, eff_ep, runner, sec_cache)
        (resolved if hit else remaining).append(hit or item)
    return resolved, remaining
