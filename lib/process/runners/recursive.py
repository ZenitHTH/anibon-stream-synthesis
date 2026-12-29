"""
anibon.runners.recursive — Dynamic rolling summary topic state-machine runner.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import time
import urllib.error
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

from process.assembly import finalize_and_assemble_timestamps
from common.config import PRIMARY_HOST, STAMP_COLLISION_SEC, TOKENS_PER_IMAGE
from common.lmstudio import CHUNK_GATE_JSON_SCHEMA, SYSTEM_PROMPT, call_local_messages, is_host_reachable
from common.log import (
    format_duration,
    format_progress,
    log_error,
    log_info,
    log_items,
    log_ok,
    log_stage,
    log_warn,
)
from process.knowledge.exa_resolver import resolve_unknowns_with_exa
from process.knowledge.updater import KnowledgeUpdate, upsert_knowledge_and_triggers
from process.mood_context import load_chunk_mood_context
from process.music.song_context import format_song_prompt_section, load_chunk_songs
from process.prompts import (
    CLOSED_WORLD_GATE_RULE,
    build_recursive_prompt,
    format_resolved_knowledge_followup,
    load_world_identity_context,
)
from process.runners.common import (
    _balance_dynamic_chunk_frames,
    _call_chunk_model,
    _get_runtime_hook,
    _init_multimodal_grounding,
    _init_webcam_source,
    _load_cached_storyboard,
    _sample_chunk_multimodal_frames,
    _sample_chunk_webcam_grounding,
    build_multimodal_content,
)
from chunk.pause import clear_pause, wait_if_paused
from chunk.state import (
    load_chunk_activity,
    load_chunk_enrichment,
    load_chunk_file,
    load_chunk_livechat,
    load_chunk_mood,
    load_state,
    save_state,
)
from common.time import fmt_ts as _fmt_ts, parse_ts as ts_to_sec
from common.timestamps import sanitize_timestamp_line, validate_timestamps
from video.webcam_storyboard import format_webcam_count


def _reset_recursive_state(workspace: Path, output_dir: Path, no_resume: bool) -> Tuple[List[str], str, str]:
    """Initialize or reset rolling state and cached chunk outputs."""
    output_dir.mkdir(exist_ok=True)
    if no_resume:
        for stale in output_dir.glob("chunk_*.json"):
            stale.unlink(missing_ok=True)
        (workspace / "anibon_timestamper_state.json").unlink(missing_ok=True)
        clear_pause(workspace)

    state = load_state(workspace)
    all_timestamps = state.get("all_timestamps", []) if not no_resume else []
    topic_title = state.get("current_topic_title", "") if not no_resume else ""
    summary = state.get("rolling_summary", "") if not no_resume else ""
    return all_timestamps, topic_title, summary


def _load_cached_chunk_output(out_path: Path, all_timestamps: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """Load previously processed chunk results to avoid redundant model inference."""
    try:
        saved_res = json.loads(out_path.read_text(encoding="utf-8"))
        topic = saved_res.get("current_topic_title")
        summary = saved_res.get("rolling_summary")
        stamps = saved_res.get("timestamps") or ([saved_res.get("timestamp")] if saved_res.get("timestamp") else [])
        for st in stamps:
            if st and st not in all_timestamps:
                all_timestamps.append(st)
        return topic, summary
    except Exception:
        return None, None


def _should_skip_cached_chunk(
    out_path: Path,
    no_resume: bool,
    all_timestamps: List[str],
    chunk_idx: str,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Determine whether a chunk has already been processed and can be skipped."""
    if no_resume or not out_path.exists():
        return False, None, None
    c_topic, c_summary = _load_cached_chunk_output(out_path, all_timestamps)
    if c_topic or c_summary:
        log_info("chunk", f"{chunk_idx} | SKIP (cached)")
        return True, c_topic, c_summary
    return False, None, None


def _collect_candidate_stamps(raw_ts: any) -> List[str]:
    """Clean and filter raw timestamp fields from model output."""
    candidates = []
    if isinstance(raw_ts, list):
        for st in raw_ts:
            if st and isinstance(st, str):
                san = sanitize_timestamp_line(st)
                if san:
                    candidates.append(san)
    elif isinstance(raw_ts, str) and raw_ts.strip():
        san = sanitize_timestamp_line(raw_ts)
        if san:
            candidates.append(san)
    return candidates


def _dedup_sorted_stamps(v_ts: List[str]) -> List[str]:
    """Sort timestamps chronologically and filter colliding stamps."""
    v_ts_sorted: List[str] = []
    prev_s = -1
    for s in sorted(v_ts, key=ts_to_sec):
        sec_val = ts_to_sec(s)
        if prev_s == -1 or (sec_val - prev_s) >= STAMP_COLLISION_SEC:
            v_ts_sorted.append(s)
            prev_s = sec_val
    return v_ts_sorted


def _extract_and_sort_chunk_timestamps(
    raw_ts: any,
    chunk: dict,
    new_title: str,
    ch_sum: str,
    is_cont: bool,
) -> List[str]:
    """Validate, deduplicate, and sort timestamp lines within chunk boundaries."""
    candidate_stamps = _collect_candidate_stamps(raw_ts)
    c_start = chunk.get("start_sec", 0)
    c_end = chunk.get("end_sec", 0)
    v_ts = validate_timestamps(candidate_stamps, c_start, c_end)
    v_ts_sorted = _dedup_sorted_stamps(v_ts)

    if not is_cont and not v_ts_sorted:
        fallback_ts = f"{_fmt_ts(c_start)} - [Talk] {new_title or ch_sum}"
        v_ts_sorted = validate_timestamps([fallback_ts], c_start, c_end)

    return v_ts_sorted


def _format_garbled_line(gn: str, chunk_idx: str) -> Optional[str]:
    """Normalize a single garbled note entry into bullet format."""
    if not (isinstance(gn, str) and gn.strip()):
        return None
    val = gn.strip()
    if "[" in val or "]" in val:
        return None
    if "@" in val and not val.startswith('"'):
        tok, rest = val.split("@", 1)
        if "->" in tok:
            src, tgt = tok.split("->", 1)
            val = f'"{src.strip()}" -> {tgt.strip()} @ {rest.strip()}'
        else:
            val = f'"{tok.strip()}" @ {rest.strip()}'
    return f"- {val} ({chunk_idx})"


def _save_chunk_garbled_notes(res: dict, workspace: Path, chunk_idx: str) -> None:
    """Save raw garbled candidate notes for downstream whisper verification."""
    garbled_notes = res.get("garbled_notes", [])
    if not (isinstance(garbled_notes, list) and garbled_notes):
        return

    gn_lines = [line for gn in garbled_notes if (line := _format_garbled_line(gn, chunk_idx))]
    if gn_lines:
        raw_notes_dir = workspace / "garbled_notes_raw"
        raw_notes_dir.mkdir(exist_ok=True)
        (raw_notes_dir / f"{chunk_idx}.txt").write_text(
            "GARBLED_NOTES:\n" + "\n".join(gn_lines) + "\n",
            encoding="utf-8",
        )


def _load_chunk_context(
    chunk_path: Path,
    ch_num: int,
    mappings: Optional[list],
    signals_map: dict,
    workspace: Path,
    world_identity_dir: Optional[Path],
) -> Tuple[Optional[dict], Optional[dict], any, any, any, any]:
    """Load transcript chunk and supplementary contextual feeds."""
    chunk_idx = f"chunk_{ch_num:02d}"
    try:
        chunk = load_chunk_file(chunk_path, mappings=mappings)
    except Exception as e:
        log_warn("chunk", f"failed to load {chunk_path.name}: {e}")
        return None, None, None, None, None, None

    chunk["_idx"] = ch_num
    sig = signals_map.get(chunk_idx)
    lc = load_chunk_livechat(workspace, chunk_idx)
    act = load_chunk_activity(workspace, chunk_idx)
    mood = load_chunk_mood(workspace, chunk_idx)
    wi_ref = load_world_identity_context(sig, world_identity_dir)
    return chunk, sig, lc, act, mood, wi_ref


def _parse_model_chunk_json(raw_text: str) -> Optional[dict]:
    """Extract and parse JSON object from model completion text."""
    jm = re.search(r'(\{[^{}]*"is_continuation"[^{}]*\})', raw_text, re.DOTALL) or re.search(r"(\{.*\})", raw_text, re.DOTALL)
    if not jm:
        log_warn("chunk", f"JSON parse failed: {raw_text[:100]}")
        return None
    try:
        return json.loads(jm.group(1))
    except Exception as e:
        log_warn("chunk", f"JSON decode error: {e}")
        return None


def _clean_topic_candidate(raw_title: Any) -> str:
    """Return stripped topic title or empty string if null/none placeholder."""
    if not isinstance(raw_title, str):
        return ""
    cleaned = raw_title.strip()
    return "" if cleaned.lower() in ("null", "none", "n/a", "-") else cleaned


def _resolve_next_topic_title(
    res: dict, current_topic_title: str, pivoted: bool = False
) -> str:
    """Update topic title on non-continuation shifts or signal/screen pivots."""
    if not pivoted and res.get("is_continuation", False) and current_topic_title:
        return current_topic_title
    new_title = _clean_topic_candidate(res.get("new_topic_title"))
    if new_title:
        return new_title
    ch_sum = _clean_topic_candidate(res.get("chunk_summary"))
    return ch_sum or current_topic_title


_NON_GAME_SIGNAL_FILES = frozenset({
    "talk-stream.md",
    "phuboat-anime-talking-style.md",
    "donation-classifier.md",
    "story-enrichment.md",
})


def _extract_signal_best_file(signal: Optional[dict]) -> str:
    """Return normalized signal best_file name, or empty string when absent."""
    if not isinstance(signal, dict):
        return ""
    raw = (signal.get("best_file") or "").strip()
    return Path(raw).name.lower() if raw else ""


def _find_recent_best_file(
    signals_map: Optional[dict],
    ch_num: int,
    prev_signal: Optional[dict] = None,
    lookback: int = 3,
) -> str:
    """Find most recent non-empty best_file from prev_signal or recent chunks."""
    if prev_signal is not None:
        return _extract_signal_best_file(prev_signal)
    if not isinstance(signals_map, dict) or ch_num <= 0:
        return ""
    for prev_idx in range(ch_num - 1, max(-1, ch_num - 1 - lookback), -1):
        bf = _extract_signal_best_file(signals_map.get(f"chunk_{prev_idx:02d}"))
        if bf:
            return bf
    return ""


def _is_clear_non_game_signal_pivot(signal: Optional[dict]) -> bool:
    """Return True when cleared-best_file signal has only non-gaming talk/anime files."""
    if not isinstance(signal, dict) or _extract_signal_best_file(signal):
        return False
    wf = signal.get("weighted_files") or []
    files = {Path(str(item.get("file") or "")).name.lower() for item in wf if isinstance(item, dict)}
    files.discard("")
    return bool(files) and files.issubset(_NON_GAME_SIGNAL_FILES)


def _should_reset_rolling_summary_pre(
    signal: Optional[dict],
    signals_map: Optional[dict],
    ch_num: int,
    prev_signal: Optional[dict] = None,
) -> bool:
    """Reset stale rolling summary before inference on game shift or clear non-game pivot."""
    curr_best = _extract_signal_best_file(signal)
    if curr_best:
        prev_best = _find_recent_best_file(signals_map, ch_num, prev_signal=prev_signal)
        return bool(prev_best and prev_best != curr_best)
    imm_prev = prev_signal if prev_signal is not None else (
        signals_map.get(f"chunk_{ch_num - 1:02d}") if isinstance(signals_map, dict) and ch_num > 0 else None
    )
    return bool(_extract_signal_best_file(imm_prev)) and _is_clear_non_game_signal_pivot(signal)


def _extract_summary_screen(summary: str) -> str:
    """Extract normalized Screen label from 'Screen: X | Topic: Y' summary text."""
    m = re.match(r"^\s*Screen:\s*([^|]+)", summary or "", re.IGNORECASE)
    return m.group(1).strip().lower() if m else ""


_SCREEN_ALIASES = {
    "zzz": "zenless zone zero",
    "hsr": "honkai star rail",
    "honkai: star rail": "honkai star rail",
    "wuwa": "wuthering waves",
    "czn": "chaos zero nightmare",
    "talk": "browser/talk",
    "browser": "browser/talk",
    "nikke": "goddess of victory: nikke",
}
_GENERIC_SCREENS = frozenset({"", "gameplay", "game", "unknown"})


def _normalize_screen_name(screen: str) -> str:
    """Normalize screen labels and collapse generic placeholders to empty."""
    norm = re.sub(r"\s+", " ", (screen or "").strip().lower())
    if norm in _GENERIC_SCREENS:
        return ""
    return _SCREEN_ALIASES.get(norm, norm)


def _is_clear_response_pivot(
    rolling_summary: str,
    res: dict,
    next_entry: str,
    signal: Optional[dict] = None,
    prev_signal: Optional[dict] = None,
) -> bool:
    """Detect topic/game pivot from non-continuation break, shifted signal, or screen change."""
    if not res.get("is_continuation", False):
        return True
    prev_best = _extract_signal_best_file(prev_signal)
    curr_best = _extract_signal_best_file(signal)
    if prev_best and curr_best and prev_best != curr_best:
        return True
    if prev_best and not curr_best and _is_clear_non_game_signal_pivot(signal):
        return True
    prev_tail = rolling_summary.split(" -> ")[-1] if rolling_summary else ""
    prev_scr = _normalize_screen_name(_extract_summary_screen(prev_tail))
    next_scr = _normalize_screen_name(_extract_summary_screen(next_entry))
    return bool(prev_scr and next_scr and prev_scr != next_scr)


def _chain_rolling_summary(
    rolling_summary: str,
    res: dict,
    reset: bool = False,
    signal: Optional[dict] = None,
    prev_signal: Optional[dict] = None,
) -> str:
    """Maintain a 3-chunk sliding window summary chain; reset on breaks or signal pivots."""
    updated = (res.get("updated_summary") or "").strip()
    chunk_sum = (res.get("chunk_summary") or "").strip()
    next_entry = updated or chunk_sum
    if not next_entry:
        return "" if reset else rolling_summary
    if reset or not rolling_summary or _is_clear_response_pivot(
        rolling_summary, res, next_entry, signal, prev_signal
    ):
        return next_entry
    parts = [p.strip() for p in rolling_summary.split(" -> ") if p.strip()]
    if parts and parts[-1] == next_entry and chunk_sum and chunk_sum != parts[-1]:
        next_entry = chunk_sum
    if not parts or parts[-1] != next_entry:
        parts.append(next_entry)
    return " -> ".join(parts[-3:])


def _log_chunk_outcome(
    header: str,
    is_cont: bool,
    v_ts_sorted: List[str],
    topic_label: str,
) -> None:
    """Log aligned recursive chunk outcome and emitted timestamps."""
    kind = "SUB-TOPIC" if is_cont else f"SHIFT ({topic_label})"
    if v_ts_sorted:
        log_items("chunk", f"{header} | +{len(v_ts_sorted)} {kind}", v_ts_sorted)
    elif is_cont:
        log_ok("chunk", f"{header} | CONTINUATION (0 stamps)")
    else:
        log_ok("chunk", f"{header} | SHIFT ({topic_label}, 0 stamps)")


_DUP_TITLE_WINDOW_SEC = 1800


def _stamp_headline_key(line: str) -> str:
    """Normalize headline description after [Tag] for duplicate-title checks."""
    body = line.split("]", 1)[-1] if "]" in line else line
    return re.sub(r"\s+", " ", body).strip().lower()


def _drop_recent_duplicate_titles(v_ts_sorted: List[str], all_timestamps: List[str]) -> List[str]:
    """Suppress verbatim duplicate headlines repeated within the recent stream window."""
    if not v_ts_sorted or not all_timestamps:
        return v_ts_sorted
    kept: List[str] = []
    recent = all_timestamps[-20:]
    for cand in v_ts_sorted:
        c_key = _stamp_headline_key(cand)
        c_sec = ts_to_sec(cand)
        is_dup = any(
            c_key and c_key == _stamp_headline_key(prev)
            and abs(c_sec - ts_to_sec(prev)) <= _DUP_TITLE_WINDOW_SEC
            for prev in recent + kept
        )
        if not is_dup:
            kept.append(cand)
    return kept


def _update_topic_flow(
    res: dict,
    chunk: dict,
    all_timestamps: List[str],
    current_topic_title: str,
    rolling_summary: str,
    signal: Optional[dict] = None,
    prev_signal: Optional[dict] = None,
    reset_summary: bool = False,
) -> Tuple[List[str], bool, str, str]:
    """Update topic state-machine and append sorted timestamps."""
    is_cont = res.get("is_continuation", False)
    ch_sum = _clean_topic_candidate(res.get("chunk_summary"))
    raw_ts = res.get("timestamps") or res.get("timestamp") or res.get("new_timestamp")
    new_title = _clean_topic_candidate(res.get("new_topic_title"))

    v_ts_sorted = _extract_and_sort_chunk_timestamps(raw_ts, chunk, new_title, ch_sum, is_cont)
    v_ts_sorted = _drop_recent_duplicate_titles(v_ts_sorted, all_timestamps)
    all_timestamps.extend(v_ts_sorted)

    chunk_label = chunk.get("_log_header") or f"chunk_{int(chunk.get('_idx', 0)):02d}"
    _log_chunk_outcome(chunk_label, is_cont, v_ts_sorted, new_title or ch_sum)

    next_entry = (res.get("updated_summary") or res.get("chunk_summary") or "").strip()
    pivoted = reset_summary or _is_clear_response_pivot(
        rolling_summary, res, next_entry, signal=signal, prev_signal=prev_signal,
    )
    next_title = _resolve_next_topic_title(res, current_topic_title, pivoted=pivoted)
    next_summary = _chain_rolling_summary(
        rolling_summary, res, reset=reset_summary, signal=signal, prev_signal=prev_signal,
    )
    return v_ts_sorted, is_cont, next_title, next_summary


def _persist_chunk_output(
    out_path: Path,
    chunk_idx: str,
    is_cont: bool,
    v_ts_sorted: List[str],
    res: dict,
    rolling_summary: str,
    current_topic_title: str,
    keyframes: list,
) -> None:
    """Save chunk execution output metadata to json file."""
    out_path.write_text(json.dumps({
        "chunk": chunk_idx,
        "is_continuation": is_cont,
        "timestamps": v_ts_sorted,
        "timestamp": (v_ts_sorted[0] if v_ts_sorted else None),
        "garbled_notes": res.get("garbled_notes", []),
        "chunk_summary": res.get("chunk_summary", ""),
        "rolling_summary": rolling_summary,
        "current_topic_title": current_topic_title,
        "keyframe_count": len(keyframes),
        "keyframe_timestamps": [kf[0] for kf in keyframes],
    }, ensure_ascii=False, indent=2), encoding="utf-8")


MAX_CHUNK_RETRIES: int = 3
NETWORK_POLL_INTERVAL_SEC: float = 5.0
RECOVERY_STABILIZE_SEC: float = 2.0


def _is_network_failure(err: Exception) -> bool:
    """Check if exception represents a network, socket, or timeout failure."""
    if isinstance(err, (urllib.error.URLError, TimeoutError, ConnectionError, OSError)):
        return True
    msg = str(err).lower()
    network_markers = ("timed out", "timeout", "errno 60", "errno 61", "connection", "temporary failure")
    return any(marker in msg for marker in network_markers)


def _wait_for_network_recovery(
    endpoint: str,
    poll_interval: float = NETWORK_POLL_INTERVAL_SEC,
    workspace: Optional[Path] = None,
) -> None:
    """Pause execution and poll until unreachable host/endpoint recovers."""
    parsed = urlparse(endpoint)
    host = parsed.hostname or PRIMARY_HOST
    port = parsed.port or (443 if parsed.scheme == "https" else (80 if parsed.scheme == "http" else 1234))
    log_warn("network", f"endpoint {host}:{port} unreachable; waiting for recovery")
    while not is_host_reachable(host, port, timeout=2.0):
        if workspace and wait_if_paused(workspace, active_phase="recursive_loop", label="network wait"):
            continue
        time.sleep(poll_interval)
    log_ok("network", f"connection to {host}:{port} restored; resuming")
    time.sleep(RECOVERY_STABILIZE_SEC)


def _handle_inference_error(
    e: Exception,
    chunk_idx: str,
    endpoint: str,
    attempt: int,
    max_retries: int,
    workspace: Optional[Path] = None,
) -> bool:
    """Handle error and decide whether network pause or normal retry delay is needed."""
    if _is_network_failure(e):
        _wait_for_network_recovery(endpoint, workspace=workspace)
        log_info("redo", f"{chunk_idx} retrying after network recovery")
        return False
    log_warn("redo", f"{chunk_idx} error: {e} (attempt {attempt + 1}/{max_retries})")
    time.sleep(2.0)
    return True


def _build_gate_messages(prompt: str, keyframes: list) -> List[Dict[str, Any]]:
    """Build system + multimodal user messages for closed-world knowledge-gate calls."""
    sys_msg = (
        f"{SYSTEM_PROMPT}\n\n{CLOSED_WORLD_GATE_RULE}\n"
        "In visual_context, state the game/app name AND copy any exact character/UI/banner text visible on the storyboard."
    )
    user_content: Any = build_multimodal_content(prompt, keyframes) if keyframes else prompt
    return [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_content}]


def _call_chunk_model_with_retry(
    endpoint: str,
    model: str,
    prompt: str,
    keyframes: list,
    max_tokens: int,
    temperature: float,
    chunk_idx: str,
    args: Optional[argparse.Namespace],
    max_retries: int = MAX_CHUNK_RETRIES,
    workspace: Optional[Path] = None,
) -> Optional[dict]:
    """Execute model inference with automatic network recovery and redo on failure."""
    attempt = 0
    gate_on = bool(getattr(args, "strict_unknown_gate", False) or getattr(args, "knowledge_gate", False))
    while attempt < max_retries:
        try:
            if gate_on:
                raw_text = call_local_messages(
                    endpoint, model, _build_gate_messages(prompt, keyframes),
                    max_tokens=max(8192, max_tokens), temperature=temperature, response_format=CHUNK_GATE_JSON_SCHEMA,
                )
            else:
                call_fn = _get_runtime_hook("_call_chunk_model", _call_chunk_model)
                raw_text = call_fn(endpoint, model, prompt, keyframes, max_tokens, temperature, chunk_idx, args)
            res = _parse_model_chunk_json(raw_text)
            if res:
                return res
            log_warn("redo", f"{chunk_idx} unparseable JSON (attempt {attempt + 1}/{max_retries})")
            time.sleep(2.0)
            attempt += 1
        except Exception as e:
            if _handle_inference_error(e, chunk_idx, endpoint, attempt, max_retries, workspace=workspace):
                attempt += 1
    return None


def _record_pending_unknowns(workspace: Path, chunk_idx: str, unknowns: list) -> None:
    """Persist unresolved unknown terms for offline review when no resolver is configured."""
    pending_path = workspace / "pending_unknowns.json"
    data: Dict[str, Any] = {}
    if pending_path.exists():
        raw = pending_path.read_text(encoding="utf-8").strip()
        if raw:
            data = json.loads(raw)
    data[chunk_idx] = unknowns
    pending_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_knowledge_gate_log(workspace: Path, entry: dict) -> None:
    """Append local LM rejection and resolution trace to knowledge_gate_log.jsonl and pretty JSON."""
    log_path = workspace / "knowledge_gate_log.jsonl"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    rows = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    (workspace / "knowledge_gate_log.pretty.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _apply_knowledge_updates(
    updates: List[KnowledgeUpdate], refs_dir: Path, workspace: Path
) -> Tuple[List[Dict[str, str]], List[str]]:
    """Upsert resolved knowledge entries and format Turn-2 prompt items."""
    resolved_items: List[Dict[str, str]] = []
    snippets: List[str] = []
    for update in updates:
        upsert_knowledge_and_triggers(update, refs_dir, workspace=workspace)
        resolved_items.append({"word": update.unknown_word, "meaning": update.summary})
        snippets.append(f"- {update.title}: {update.summary}")
    return resolved_items, snippets


def _format_chunk_excerpt(chunk: dict) -> str:
    """Format chunk transcript lines for Exa context fallback."""
    if chunk.get("raw_text") or chunk.get("text"):
        return str(chunk.get("raw_text") or chunk.get("text"))
    items = chunk.get("items") or []
    return "\n".join(
        f"({it.get('timestamp') or it.get('ts') or ''}) {it.get('text', '')}"
        for it in items if it.get("text")
    )


def _log_exa_gate_event(
    chunk_idx: str, unknowns: list, exa_out: Optional[dict] = None, visual_ctx: str = "",
) -> None:
    """Print visual context, search words, Exa prompt, and Exa answer to console."""
    if exa_out is None:
        if visual_ctx:
            log_info("visual", f"{chunk_idx} | {visual_ctx}")
        words = ", ".join(str(u.get("word", "")).strip() for u in unknowns if u.get("word"))
        log_info("exa", f"{chunk_idx} | search_words=[{words}]")
        return
    if exa_out.get("query"):
        log_info("exa", f"{chunk_idx} | prompt: {exa_out['query']}")
    res = exa_out.get("raw_resolutions") or []
    if not res:
        log_warn("exa", f"{chunk_idx} | answer: 0 resolutions returned")
        return
    for r in res:
        w = ", ".join(r.get("words") or [])
        log_ok("exa", f"{chunk_idx} | answer [{r.get('confidence', '?')}]: {r.get('title', '?')} ({w}) -> {r.get('summary', '')}")


def _partition_cached_unknowns(
    unknowns: list, exa_cache: Optional[Dict[str, Any]]
) -> Tuple[list, List[Dict[str, str]], List[str]]:
    """Split unknowns into uncached terms and already-cached Turn-2 items."""
    from process.knowledge.gate_filter import find_fuzzy_cached_entry

    if exa_cache is None:
        return unknowns, [], []
    uncached, items, snippets = [], [], []
    for u in unknowns:
        word = str(u.get("word") or "").strip()
        cached = find_fuzzy_cached_entry(word, exa_cache)
        if cached:
            items.append(cached["item"])
            snippets.append(cached["snippet"])
        else:
            uncached.append(u)
    return uncached, items, snippets


def _cache_exa_results(exa_cache: Optional[Dict[str, Any]], exa_out: dict) -> None:
    """Cache high-confidence updates and medium tentative answers by normalized term."""
    if exa_cache is None:
        return
    for upd in exa_out.get("updates") or []:
        entry = {"item": {"word": upd.unknown_word, "meaning": upd.summary}, "snippet": f"- {upd.title}: {upd.summary}"}
        for key in [upd.unknown_word, *(upd.trigger_words or [])]:
            norm = str(key).strip().lower()
            if norm:
                exa_cache[norm] = entry
    for item in exa_out.get("pending") or []:
        if item.get("confidence") == "medium":
            w = ", ".join(item.get("words") or [])
            entry = {"item": {"word": w, "meaning": f"[TENTATIVE] {item.get('summary', '')}"}, "snippet": f"- [TENTATIVE] {item.get('title', w)}: {item.get('summary', '')}"}
            for key in item.get("words") or []:
                norm = str(key).strip().lower()
                if norm and norm not in exa_cache:
                    exa_cache[norm] = entry


def _merge_live_glossary(glossary: Optional[dict], updates: List[KnowledgeUpdate]) -> None:
    """Merge newly resolved high-confidence terms into in-memory glossary."""
    if glossary is None:
        return
    for upd in updates:
        for key in (upd.title, upd.unknown_word):
            k = str(key).strip()
            if k and k not in glossary:
                glossary[k] = upd.summary


def _resolve_with_exa_cache(
    unknowns: list, t1_res: dict, workspace: Path, chunk_idx: str,
    transcript_excerpt: str, exa_cache: Optional[Dict[str, Any]],
) -> Tuple[List[KnowledgeUpdate], Dict[str, Any], List[Dict[str, str]], List[str]]:
    """Resolve uncached unknowns via Exa and reuse cached hits across chunks."""
    uncached, cached_items, cached_snippets = _partition_cached_unknowns(unknowns, exa_cache)
    vis_ctx = str(t1_res.get("visual_context") or "")
    if not uncached:
        if vis_ctx:
            log_info("visual", f"{chunk_idx} | {vis_ctx}")
        log_ok("exa", f"{chunk_idx} | cache hit ({len(cached_items)} terms) — skipped Exa call")
        return [], {"exa_cache_hit": True}, cached_items, cached_snippets
    _log_exa_gate_event(chunk_idx, uncached, visual_ctx=vis_ctx)
    exa_out = resolve_unknowns_with_exa(
        uncached, visual_context=vis_ctx,
        situation=" | ".join(t1_res.get("timestamps", [])[:4]),
        transcript_excerpt=transcript_excerpt,
    )
    _log_exa_gate_event(chunk_idx, uncached, exa_out)
    _cache_exa_results(exa_cache, exa_out)
    if exa_out["pending"]:
        _record_pending_unknowns(workspace, chunk_idx, exa_out["pending"])
    meta = {"exa_query": exa_out["query"], "exa_resolutions": exa_out["raw_resolutions"], "pending": exa_out["pending"]}
    return exa_out["updates"], meta, cached_items, cached_snippets


def _resolve_franken_via_whisper(
    franken_items: List[Dict[str, Any]], chunk: Optional[dict], workspace: Path,
    glossary: Optional[dict], whisper_endpoint: Optional[Union[str, "_LazyWhisperEndpoint"]],
    whisper_transcribe_fn: Optional[Callable],
) -> List[Dict[str, str]]:
    """Attempt local Whisper resolution for mixed-script Franken-tokens when audio/server exist."""
    if not franken_items or chunk is None:
        return []
    if not (whisper_endpoint or os.environ.get("WHISPER_ENDPOINT") or whisper_transcribe_fn):
        return []
    endpoint = whisper_endpoint.get() if (whisper_transcribe_fn is None and hasattr(whisper_endpoint, "get")) else whisper_endpoint
    if not (endpoint or os.environ.get("WHISPER_ENDPOINT") or whisper_transcribe_fn):
        return []
    from process.knowledge.whisper_bridge import try_resolve_unknowns_via_whisper

    resolved, _ = try_resolve_unknowns_via_whisper(
        franken_items, chunk, workspace, glossary or {},
        server_endpoint=endpoint, transcribe_fn=whisper_transcribe_fn,
    )
    return resolved


def _run_gate_turn2_retry(
    endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict,
    resolved_items: List[Dict[str, str]], snippets: List[str],
    max_tokens: int, temperature: float,
) -> dict:
    """Invoke Turn-2 structured gate completion with resolved knowledge items."""
    followup = format_resolved_knowledge_followup(resolved_items, snippets)
    turn2_msgs = [*messages, {"role": "assistant", "content": json.dumps(t1_res, ensure_ascii=False)}, {"role": "user", "content": followup}]
    raw = call_local_messages(
        endpoint, model, turn2_msgs,
        max_tokens=max(8192, max_tokens), temperature=temperature, response_format=CHUNK_GATE_JSON_SCHEMA,
    )
    return _parse_model_chunk_json(raw) or t1_res


def _bypass_filtered_unknowns(
    endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict,
    workspace: Path, chunk_idx: str, dropped: List[str], max_tokens: int, temperature: float,
) -> dict:
    """Bypass Turn-2 Exa when all flagged tokens are non-essential or filtered."""
    _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "filtered_unknown_bypass", "t1": t1_res, "dropped": dropped})
    if t1_res.get("timestamps") or t1_res.get("is_continuation"):
        return {**t1_res, "status": "ok"}
    turn2_msgs = [
        *messages,
        {"role": "assistant", "content": json.dumps(t1_res, ensure_ascii=False)},
        {"role": "user", "content": "All flagged tokens are common or non-essential words. Output status='ok' with the final timestamps using WORLD_IDENTITY and GLOSSARY."},
    ]
    raw = call_local_messages(endpoint, model, turn2_msgs, max_tokens=max(8192, max_tokens), temperature=temperature, response_format=CHUNK_GATE_JSON_SCHEMA)
    return _parse_model_chunk_json(raw) or {**t1_res, "status": "ok"}


def _collect_resolved_items(
    updates: List[KnowledgeUpdate], refs_dir: Path, workspace: Path, glossary: Optional[dict],
    whisper_resolved: List[Dict[str, str]], cached_items: List[Dict[str, str]],
    cached_snippets: List[str], exa_meta: Dict[str, Any],
) -> Tuple[List[Dict[str, str]], List[str]]:
    """Apply knowledge updates and merge Whisper, cached, Exa, and tentative snippets."""
    resolved_items, snippets = _apply_knowledge_updates(updates, refs_dir, workspace)
    _merge_live_glossary(glossary, updates)
    w_snippets = [f"- {it['word']}: {it['meaning']}" for it in whisper_resolved]
    items = [*whisper_resolved, *cached_items, *resolved_items]
    all_snippets = [*w_snippets, *cached_snippets, *snippets]
    for item in exa_meta.get("pending") or []:
        if item.get("confidence") == "medium":
            w = ", ".join(item.get("words") or [])
            items.append({"word": w, "meaning": f"[TENTATIVE] {item.get('summary', '')}"})
            all_snippets.append(f"- [TENTATIVE] {item.get('title', w)}: {item.get('summary', '')}")
    return items, all_snippets


def _resolve_essential_unknowns(
    unknowns: List[Dict[str, Any]], t1_res: dict, workspace: Path, chunk_idx: str,
    transcript_excerpt: str, exa_cache: Optional[Dict[str, Any]],
    resolver_fn: Optional[Callable], exa_enabled: bool, has_whisper_hits: bool,
) -> Tuple[Optional[List[KnowledgeUpdate]], Dict[str, Any], List[Dict[str, str]], List[str]]:
    """Resolve remaining essential unknowns via resolver_fn or Exa, or record pending."""
    if not unknowns:
        return [], {}, [], []
    if resolver_fn is not None:
        return (resolver_fn(unknowns, chunk_idx) or []), {}, [], []
    if exa_enabled:
        return _resolve_with_exa_cache(unknowns, t1_res, workspace, chunk_idx, transcript_excerpt, exa_cache)
    _record_pending_unknowns(workspace, chunk_idx, unknowns)
    _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "pending", "t1": t1_res})
    if not has_whisper_hits:
        return None, {}, [], []
    return [], {}, [], []


def _prepare_gate_unknowns(
    endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict,
    workspace: Path, chunk_idx: str, glossary: Optional[dict], chunk: Optional[dict],
    whisper_endpoint: Optional[str], whisper_transcribe_fn: Optional[Callable],
    max_tokens: int, temperature: float,
) -> Tuple[Optional[dict], List[Dict[str, Any]], List[Dict[str, str]]]:
    """Filter non-essential/grounded unknowns and attempt Whisper bridge for Franken-tokens."""
    raw_unknowns = [u for u in (t1_res.get("unknown_words") or []) if isinstance(u, dict) and str(u.get("word") or "").strip()]
    if not raw_unknowns:
        _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "empty_unknown_bypass", "t1": t1_res})
        return {**t1_res, "status": "ok"}, [], []
    from process.knowledge.gate_filter import has_grounded_headline_bypass, partition_gate_unknowns
    unknowns, dropped, franken_items = partition_gate_unknowns(raw_unknowns, glossary=glossary)
    whisper_resolved = _resolve_franken_via_whisper(franken_items, chunk, workspace, glossary, whisper_endpoint, whisper_transcribe_fn)
    if not unknowns and not whisper_resolved:
        return _bypass_filtered_unknowns(endpoint, model, messages, t1_res, workspace, chunk_idx, dropped, max_tokens, temperature), [], []
    if not whisper_resolved and has_grounded_headline_bypass(t1_res, unknowns, glossary):
        _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "grounded_headline_bypass", "t1": t1_res, "unknowns": unknowns})
        return {**t1_res, "status": "ok"}, [], []
    return None, unknowns, whisper_resolved


def _finalize_gate_turn2(
    endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict,
    workspace: Path, chunk_idx: str, resolved_items: List[Dict[str, str]],
    snippets: List[str], exa_meta: Dict[str, Any], max_tokens: int, temperature: float,
) -> dict:
    """Run Turn-2 gate retry if any resolutions exist, otherwise log unresolved and return t1_res."""
    if not resolved_items:
        _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "unresolved", "t1": t1_res, **exa_meta})
        return t1_res
    t2_res = _run_gate_turn2_retry(endpoint, model, messages, t1_res, resolved_items, snippets, max_tokens, temperature)
    _append_knowledge_gate_log(workspace, {"chunk": chunk_idx, "stage": "retried", "t1": t1_res, "resolved": resolved_items, "t2": t2_res, **exa_meta})
    return t2_res


def resolve_and_retry_unknowns(
    endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict, workspace: Path, chunk_idx: str,
    resolver_fn: Optional[Callable] = None, refs_dir: Optional[Path] = None, max_tokens: int = 8192,
    temperature: float = 0.1, exa_enabled: bool = False, transcript_excerpt: str = "", exa_cache: Optional[Dict[str, Any]] = None,
    glossary: Optional[dict] = None, chunk: Optional[dict] = None, whisper_endpoint: Optional[str] = None, whisper_transcribe_fn: Optional[Callable] = None,
) -> dict:
    """Resolve unknown terms via Whisper/resolver_fn/cached Exa and run a single Turn-2 retry."""
    if t1_res.get("status") != "rejected_unknown":
        return t1_res
    short_res, unknowns, whisper_resolved = _prepare_gate_unknowns(endpoint, model, messages, t1_res, workspace, chunk_idx, glossary, chunk, whisper_endpoint, whisper_transcribe_fn, max_tokens, temperature)
    if short_res is not None:
        return short_res
    updates, exa_meta, cached_items, cached_snippets = _resolve_essential_unknowns(unknowns, t1_res, workspace, chunk_idx, transcript_excerpt, exa_cache, resolver_fn, exa_enabled, bool(whisper_resolved))
    if updates is None:
        return t1_res
    resolved_items, snippets = _collect_resolved_items(updates, refs_dir or (workspace / "references"), workspace, glossary, whisper_resolved, cached_items, cached_snippets, exa_meta)
    return _finalize_gate_turn2(endpoint, model, messages, t1_res, workspace, chunk_idx, resolved_items, snippets, exa_meta, max_tokens, temperature)


def _execute_and_persist_chunk(
    endpoint: str,
    model: str,
    prompt: str,
    keyframes: list,
    max_tokens: int,
    temperature: float,
    chunk_idx: str,
    args: Optional[argparse.Namespace],
    chunk: dict,
    all_timestamps: List[str],
    current_topic_title: str,
    rolling_summary: str,
    workspace: Path,
    out_path: Path,
    signal: Optional[dict] = None,
    prev_signal: Optional[dict] = None,
    reset_summary: bool = False,
    exa_cache: Optional[Dict[str, Any]] = None,
    glossary: Optional[dict] = None,
    whisper_endpoint: Optional[str] = None,
) -> Tuple[str, str]:
    """Run model inference with redo retries and persist valid topic updates."""
    t0 = time.monotonic()
    res = _call_chunk_model_with_retry(
        endpoint=endpoint, model=model, prompt=prompt, keyframes=keyframes,
        max_tokens=max_tokens, temperature=temperature, chunk_idx=chunk_idx, args=args, workspace=workspace,
    )
    gate_on = bool(getattr(args, "strict_unknown_gate", False) or getattr(args, "knowledge_gate", False))
    if res and gate_on:
        res = resolve_and_retry_unknowns(
            endpoint, model, _build_gate_messages(prompt, keyframes),
            res, workspace, chunk_idx,
            resolver_fn=getattr(args, "unknown_resolver", None),
            refs_dir=getattr(args, "refs_dir", None),
            max_tokens=max_tokens, temperature=temperature,
            exa_enabled=bool(getattr(args, "knowledge_gate", False)),
            transcript_excerpt=_format_chunk_excerpt(chunk),
            exa_cache=exa_cache, glossary=glossary,
            chunk=chunk, whisper_endpoint=whisper_endpoint,
        )
    if res and "status" in res:
        vis = str(res.get("visual_context") or "").strip()
        if vis and res.get("status") == "ok":
            log_info("visual", f"{chunk_idx} | {vis}")
        first_ts = (res.get("timestamps") or [""])[0]
        topic_hint = first_ts.split("]", 1)[-1].strip() if "]" in str(first_ts) else ""
        res.setdefault("is_continuation", not bool(res.get("timestamps")))
        res.setdefault("chunk_summary", topic_hint or vis)
    elapsed = format_duration(time.monotonic() - t0)
    if not res:
        log_error("chunk", f"{chunk_idx} failed after all retries ({elapsed})")
        return current_topic_title, "" if reset_summary else rolling_summary

    chunk["_elapsed"] = elapsed
    if chunk.get("_log_header"):
        chunk["_log_header"] = f"{chunk['_log_header']} | {elapsed}"
    v_ts_sorted, is_cont, current_topic_title, rolling_summary = _update_topic_flow(
        res, chunk, all_timestamps, current_topic_title, rolling_summary,
        signal=signal, prev_signal=prev_signal, reset_summary=reset_summary,
    )
    _save_chunk_garbled_notes(res, workspace, chunk_idx)
    _persist_chunk_output(
        out_path, chunk_idx, is_cont, v_ts_sorted, res,
        rolling_summary, current_topic_title, keyframes
    )
    return current_topic_title, rolling_summary


_THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
_THAI_WORD_RE = re.compile(r"[\u0E00-\u0E7F]{3,}")


def _is_non_thai_bgm_chunk(chunk: dict, enrichment: Optional[dict]) -> bool:
    """Return True when a song/foreign/noise chunk lacks coherent Thai speech."""
    items = chunk.get("items", [])
    text = " ".join(str(it.get("text") or it.get("raw_text") or "") for it in items)
    rec = (enrichment or {}).get("recovered_items") or []
    rec_text = " ".join(str(it.get("text") or "") for it in rec if isinstance(it, dict))
    combined = (text + " " + rec_text).strip()
    has_song = bool((enrichment or {}).get("song"))
    if not has_song and len(combined) < 8:
        return False
    if len(_THAI_CHAR_RE.findall(combined)) < 5:
        return True
    thai_runs = _THAI_WORD_RE.findall(combined)
    return len(thai_runs) < 2 and sum(len(w) for w in thai_runs) < 8


def _short_circuit_bgm_chunk(
    ch_num: int,
    chunk_idx: str,
    prog: str,
    out_path: Path,
    all_timestamps: List[str],
    current_topic_title: str,
    rolling_summary: str,
) -> Tuple[str, str]:
    """Bypass LLM inference on pure non-Thai BGM/AFK chunks to prevent hallucinated topics."""
    if ch_num == 0 and not all_timestamps:
        intro_ts = "00:00:00 - [Intro] เปิดไลฟ์รอผู้ชมพร้อมเพลงประกอบช่วง Pre-Roll"
        all_timestamps.append(intro_ts)
        topic = "ช่วงเปิดเพลงรอผู้ชม (Pre-Roll)"
        summary = "เปิดไลฟ์รอผู้ชมพร้อมเพลงประกอบช่วง Pre-Roll"
        _persist_chunk_output(out_path, chunk_idx, False, [intro_ts], {"chunk_summary": summary}, summary, topic, [])
        log_ok("chunk", f"{prog} {chunk_idx} | BGM/Pre-Roll -> {intro_ts}")
        return topic, summary
    _persist_chunk_output(
        out_path, chunk_idx, True, [], {"chunk_summary": "ช่วงพักเบรกเปิดเพลงคั่น"},
        rolling_summary, current_topic_title, [],
    )
    log_ok("chunk", f"{prog} {chunk_idx} | BGM/AFK (no Thai speech) | CONTINUATION (0 stamps)")
    return current_topic_title, rolling_summary


def _estimate_prompt_tokens(prompt: str, keyframes: list) -> int:
    """Estimate multimodal prompt tokens accounting for Thai UTF-8 density and image frames."""
    thai_chars = len(_THAI_CHAR_RE.findall(prompt))
    other_chars = len(prompt) - thai_chars
    return (thai_chars // 2) + (other_chars // 4) + (len(keyframes) * TOKENS_PER_IMAGE)


def _gather_chunk_keyframes(
    workspace: Path,
    chunk: dict,
    ch_num: int,
    slides_dir: Optional[Path],
    tiles_dir: Path,
    is_multimodal: bool,
    webcam_source: Optional[Path | str],
    rolling_summary: str,
    args: Optional[argparse.Namespace],
) -> Tuple[list, str, int, str]:
    """Collect and balance storyboard and webcam keyframes for a single chunk."""
    sb_raw = _load_cached_storyboard(workspace, chunk) if is_multimodal else []
    if not sb_raw:
        sb_raw = _sample_chunk_multimodal_frames(
            chunk, ch_num, slides_dir if is_multimodal else None, tiles_dir, rolling_summary, args
        )
    sb_frames, wc_frames, tier = _balance_dynamic_chunk_frames(workspace, chunk, sb_raw, webcam_source, args)
    return sb_frames + wc_frames, tier, len(sb_frames), format_webcam_count(wc_frames)


def _prepare_chunk_prompt_and_frames(
    chunk: dict, ch_num: int, chunk_idx: str, prog: str, workspace: Path,
    slides_dir: Optional[Path], tiles_dir: Path, is_multimodal: bool,
    webcam_source: Optional[Path | str], args: Optional[argparse.Namespace], lang: str,
    sig: Optional[dict], lc: any, act: any, mood: any, wi_ref: any, glossary: Optional[dict],
    enrichment: Optional[dict], all_timestamps: List[str], current_topic_title: str, rolling_summary: str,
    total_chunks: Optional[int] = None,
) -> Tuple[str, list]:
    """Sample chunk keyframes, build recursive prompt, and log token budget."""
    keyframes, tier, sb_cnt, wc_cnt = _gather_chunk_keyframes(
        workspace, chunk, ch_num, slides_dir, tiles_dir, is_multimodal, webcam_source, rolling_summary, args
    )
    s_sec, e_sec = float(chunk.get("start_sec", 0) or 0), float(chunk.get("end_sec", 0) or 0)
    song_ctx = format_song_prompt_section(load_chunk_songs(workspace, s_sec, e_sec, chunk_idx))
    prompt = build_recursive_prompt(
        chunk=chunk, current_topic=current_topic_title, rolling_summary=rolling_summary,
        lang=lang, signal=sig, livechat=lc, activity=act, mood=mood, world_identity_ref=wi_ref,
        glossary=glossary, keyframes=keyframes or None, recent_timestamps=all_timestamps[-5:],
        enrichment=enrichment, song_context=song_ctx, mood_context=load_chunk_mood_context(workspace, chunk_idx),
        total_chunks=total_chunks,
    )
    chunk["_log_header"] = f"{prog} {chunk_idx}"
    tier_pfx = f"{tier} | " if tier != "static" else ""
    log_info("chunk", f"{chunk['_log_header']} | ~{_estimate_prompt_tokens(prompt, keyframes)} tok | {tier_pfx}storyboard={sb_cnt} webcam={wc_cnt} -> running")
    return prompt, keyframes


_NON_GAME_SCREENS = frozenset({"watchparty", "watch party", "anime", "movie", "trailer"})


def _is_watchparty_latch_conflict(rolling_summary: str, signal: Optional[dict]) -> bool:
    """Return True when rolling summary latched onto WatchParty while signal confirms an active game."""
    if not rolling_summary or not isinstance(signal, dict):
        return False
    best_file = _extract_signal_best_file(signal)
    if not best_file or best_file in _NON_GAME_SIGNAL_FILES:
        return False
    if float(signal.get("confidence") or 0.0) < 0.6 or not (signal.get("special_keywords") or []):
        return False
    tail = rolling_summary.split(" -> ")[-1]
    return _normalize_screen_name(_extract_summary_screen(tail)) in _NON_GAME_SCREENS


def _resolve_signal_reset_and_prev(
    sig: Optional[dict], signals_map: dict, ch_num: int, prev_signal: Optional[dict],
    prog: str, chunk_idx: str, rolling_summary: str,
) -> Tuple[bool, str, Optional[dict]]:
    """Determine pre-inference summary reset and effective previous chunk signal."""
    reset = _should_reset_rolling_summary_pre(sig, signals_map, ch_num, prev_signal=prev_signal)
    if not reset and _is_watchparty_latch_conflict(rolling_summary, sig):
        log_info("chunk", f"{prog} {chunk_idx} | reset stale WatchParty latch against active game signal")
        reset = True
    elif reset:
        log_info("chunk", f"{prog} {chunk_idx} | reset stale rolling_summary on signal pivot")
    if reset:
        rolling_summary = ""
    eff_prev = prev_signal if prev_signal is not None else (
        signals_map.get(f"chunk_{ch_num - 1:02d}") if isinstance(signals_map, dict) and ch_num > 0 else None
    )
    return reset, rolling_summary, eff_prev


def _process_single_recursive_chunk(
    chunk_path: Path, ch_num: int, workspace: Path, output_dir: Path, endpoint: str, model: str,
    lang: str, max_tokens: int, temperature: float, signals_map: dict, mappings: Optional[list],
    slides_dir: Optional[Path], tiles_dir: Path, is_multimodal: bool, world_identity_dir: Optional[Path],
    glossary: Optional[dict], args: Optional[argparse.Namespace], all_timestamps: List[str],
    current_topic_title: str, rolling_summary: str, total_chunks: int,
    webcam_source: Optional[Path | str] = None, prev_signal: Optional[dict] = None,
    exa_cache: Optional[Dict[str, Any]] = None, whisper_endpoint: Optional[str] = None,
) -> Tuple[str, str]:
    """Execute inference and topic state-machine update for a single chunk."""
    chunk_idx, out_path = f"chunk_{ch_num:02d}", output_dir / f"chunk_{ch_num:02d}.json"
    chunk, sig, lc, act, mood, wi_ref = _load_chunk_context(
        chunk_path, ch_num, mappings, signals_map, workspace, world_identity_dir
    )
    if not chunk:
        return current_topic_title, rolling_summary
    prog, enrichment = format_progress(ch_num + 1, total_chunks), load_chunk_enrichment(workspace, chunk_idx)
    if lang == "th" and _is_non_thai_bgm_chunk(chunk, enrichment):
        return _short_circuit_bgm_chunk(ch_num, chunk_idx, prog, out_path, all_timestamps, current_topic_title, rolling_summary)
    reset_summary, rolling_summary, eff_prev = _resolve_signal_reset_and_prev(
        sig, signals_map, ch_num, prev_signal, prog, chunk_idx, rolling_summary
    )
    if reset_summary:
        current_topic_title = ""
    prompt, keyframes = _prepare_chunk_prompt_and_frames(
        chunk, ch_num, chunk_idx, prog, workspace, slides_dir, tiles_dir, is_multimodal, webcam_source,
        args, lang, sig, lc, act, mood, wi_ref, glossary, enrichment, all_timestamps, current_topic_title, rolling_summary,
        total_chunks=total_chunks,
    )
    return _execute_and_persist_chunk(
        endpoint=endpoint, model=model, prompt=prompt, keyframes=keyframes, max_tokens=max_tokens,
        temperature=temperature, chunk_idx=chunk_idx, args=args, chunk=chunk, all_timestamps=all_timestamps,
        current_topic_title=current_topic_title, rolling_summary=rolling_summary, workspace=workspace,
        out_path=out_path, signal=sig, prev_signal=eff_prev, reset_summary=reset_summary,
        exa_cache=exa_cache, glossary=glossary, whisper_endpoint=whisper_endpoint,
    )


def _save_recursive_loop_state(
    workspace: Path,
    chunk_num: int,
    total: int,
    all_timestamps: List[str],
    current_topic_title: str,
    rolling_summary: str,
) -> None:
    """Save progress state after processing a single chunk in recursive loop."""
    save_state(workspace, {
        "current_chunk": chunk_num, "total_chunks": total, "all_timestamps": all_timestamps,
        "current_topic_title": current_topic_title, "rolling_summary": rolling_summary,
        "phase": "recursive_loop",
    })


def _save_recursive_completion_state(
    workspace: Path,
    total: int,
    processed_count: int,
    all_timestamps: List[str],
    current_topic_title: str,
    rolling_summary: str,
    max_chunks: Optional[int],
) -> None:
    """Save final state upon completing or pausing recursive execution."""
    is_finished = (not max_chunks or processed_count >= total)
    save_state(workspace, {
        "current_chunk": total if is_finished else processed_count,
        "total_chunks": total, "all_timestamps": all_timestamps,
        "current_topic_title": current_topic_title, "rolling_summary": rolling_summary,
        "phase": "complete" if is_finished else "paused",
    })


class _LazyWhisperEndpoint:
    """Lazy WhisperServerSession provider booted on first Franken-token resolution."""

    def __init__(self, stack: contextlib.ExitStack, workspace: Path, model_bin: str) -> None:
        self._stack = stack
        self._workspace = workspace
        self._model_bin = model_bin
        self._resolved = False
        self._endpoint: Optional[str] = None

    def get(self) -> Optional[str]:
        """Boot and cache WhisperServerSession inside stack on first lookup."""
        if self._resolved:
            return self._endpoint
        from process.whisper_dispatcher import HardwareProfile
        from process.whisper_server import WhisperServerSession, build_whisper_initial_prompt

        self._resolved = True
        self._endpoint = self._stack.enter_context(
            WhisperServerSession(
                self._model_bin,
                hardware=HardwareProfile(),
                prompt_bias=build_whisper_initial_prompt(self._workspace),
            )
        )
        return self._endpoint


def _init_gate_whisper_endpoint(
    stack: contextlib.ExitStack, workspace: Path, args: Optional[argparse.Namespace]
) -> Optional[Union[str, _LazyWhisperEndpoint]]:
    """Return env endpoint or lazy WhisperServerSession provider when local audio & model exist."""
    if env_ep := os.environ.get("WHISPER_ENDPOINT"):
        return env_ep
    if not (getattr(args, "strict_unknown_gate", False) or getattr(args, "knowledge_gate", False)):
        return None
    from process.whisper_dispatcher import _resolve_local_audio_source, find_whisper_model

    model_bin = find_whisper_model() if _resolve_local_audio_source(str(workspace)) else None
    return _LazyWhisperEndpoint(stack, workspace, model_bin) if model_bin else None


def run_recursive_mode(
    workspace: Path,
    chunk_files: List[Path],
    endpoint: str,
    model: str,
    lang: str,
    max_tokens: int,
    temperature: float,
    signals_map: dict,
    mappings: Optional[list],
    no_resume: bool,
    max_chunks: Optional[int],
    no_summarizer_pass: bool,
    block_size: int,
    world_identity_dir: Optional[Path] = None,
    args: Optional[argparse.Namespace] = None,
    glossary: Optional[dict] = None,
) -> None:
    """Dynamic rolling summary state-machine execution."""
    output_dir = workspace / "recursive_outputs"
    all_timestamps, current_topic_title, rolling_summary = _reset_recursive_state(
        workspace, output_dir, no_resume
    )

    total = len(chunk_files)
    log_stage(f"PASS 1 :: RECURSIVE SEGMENTATION ({total} chunks)")
    if not no_resume and all_timestamps:
        log_info("resume", f"loaded {len(all_timestamps)} timestamps (topic: '{current_topic_title}')")

    from process.knowledge.gate_filter import seed_active_title_cache

    is_multimodal, slides_dir, tiles_dir = _init_multimodal_grounding(workspace, args)
    webcam_source = _init_webcam_source(workspace, args)
    glossary = dict(glossary) if glossary is not None else {}
    exa_cache: Dict[str, Any] = {}
    seed_active_title_cache(exa_cache, signals_map, glossary)
    processed_count = 0

    with contextlib.ExitStack() as stack:
        whisper_ep = _init_gate_whisper_endpoint(stack, workspace, args)
        for i, chunk_path in enumerate(chunk_files):
            m = re.search(r"chunk_(\d+)", chunk_path.stem)
            ch_num = int(m.group(1)) if m else i
            chunk_idx = f"chunk_{ch_num:02d}"
            out_path = output_dir / f"{chunk_idx}.json"

            skip, c_topic, c_summary = _should_skip_cached_chunk(out_path, no_resume, all_timestamps, chunk_idx)
            if skip:
                current_topic_title = c_topic or current_topic_title
                rolling_summary = c_summary or rolling_summary
                continue

            wait_if_paused(workspace, active_phase="recursive_loop", label=f"{chunk_idx} ({i + 1}/{total})")

            current_topic_title, rolling_summary = _process_single_recursive_chunk(
                chunk_path=chunk_path, ch_num=ch_num, workspace=workspace, output_dir=output_dir,
                endpoint=endpoint, model=model, lang=lang, max_tokens=max_tokens, temperature=temperature,
                signals_map=signals_map, mappings=mappings, slides_dir=slides_dir, tiles_dir=tiles_dir,
                is_multimodal=is_multimodal, world_identity_dir=world_identity_dir, glossary=glossary,
                args=args, all_timestamps=all_timestamps, current_topic_title=current_topic_title,
                rolling_summary=rolling_summary, total_chunks=total, webcam_source=webcam_source,
                exa_cache=exa_cache, whisper_endpoint=whisper_ep,
            )

            _save_recursive_loop_state(workspace, i + 1, total, all_timestamps, current_topic_title, rolling_summary)
            processed_count += 1
            if max_chunks and processed_count >= max_chunks:
                log_info("pause", f"reached --max-chunks {max_chunks}")
                break

    wait_if_paused(workspace, active_phase="assemble", label="before assembly")
    log_stage(f"PASS 2 :: ASSEMBLY & QUALITY GATES ({len(all_timestamps)} raw stamps)")
    finalize_fn = _get_runtime_hook("finalize_and_assemble_timestamps", finalize_and_assemble_timestamps)
    out_md, deduped = finalize_fn(
        workspace=workspace, all_timestamps=all_timestamps, endpoint=endpoint, model=model,
        temperature=temperature, block_size=block_size, no_summarizer_pass=no_summarizer_pass,
        args=args, glossary=glossary,
    )

    _save_recursive_completion_state(
        workspace, total, processed_count, deduped, current_topic_title, rolling_summary, max_chunks
    )
    log_ok("done", f"recursive run complete -> {out_md}")
