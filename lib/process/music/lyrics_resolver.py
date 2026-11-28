from __future__ import annotations

import inspect
import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common.lmstudio import call_local
from process.music.lyrics_blocks import MusicBlock, collect_music_blocks
from process.music.lyrics_search import LyricsSearchConfig, SearchHit, search_lyrics_candidates

SearchFn = Callable[[Sequence[str]], list[SearchHit]]
_FENCE_RE = re.compile(r"```(?:json)?\s*|\s*```", re.IGNORECASE)


@dataclass(frozen=True)
class LyricsResolveConfig:
    """Configuration for LM-gated lyrics search and anchor resolution."""

    endpoint: str
    model: str
    api_key: str | None = None
    delay_sec: float = 0.5
    min_confidence: float = 0.7


@dataclass(frozen=True)
class _ResolveContext:
    cfg: LyricsResolveConfig
    search_fn: SearchFn
    lm_fn: Callable[..., str] | None


def _default_lm(cfg: LyricsResolveConfig, prompt: str) -> str:
    return call_local(cfg.endpoint, cfg.model, prompt, 512, 0.1, api_key=cfg.api_key)


def _default_search(cfg: LyricsResolveConfig) -> SearchFn:
    search_cfg = LyricsSearchConfig(delay_sec=cfg.delay_sec)
    return lambda queries: search_lyrics_candidates(queries, search_cfg)


def _invoke_lm(ctx: _ResolveContext, prompt: str) -> str:
    if ctx.lm_fn is None:
        return _default_lm(ctx.cfg, prompt)
    kwargs = {"endpoint": ctx.cfg.endpoint, "model": ctx.cfg.model, "prompt": prompt,
              "max_tokens": 512, "temperature": 0.1, "api_key": ctx.cfg.api_key}
    params = inspect.signature(ctx.lm_fn).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return ctx.lm_fn(**kwargs)
    accepted = {k: v for k, v in kwargs.items() if k in params}
    return ctx.lm_fn(**accepted) if accepted else ctx.lm_fn(prompt)


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = _FENCE_RE.sub("", raw.strip()).strip()
    idx = text.find("{")
    if idx < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, idx)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _call_lm_json(ctx: _ResolveContext, prompt: str) -> dict[str, Any] | None:
    try:
        raw = _invoke_lm(ctx, prompt)
    except Exception:
        return None
    return _parse_json_object(raw)


def _build_gate_prompt(block: MusicBlock) -> str:
    lyrics = "\n".join(f"- {line}" for line in block.transcript_lines[:15]) or "(none)"
    chat = "\n".join(f"- {line}" for line in block.chat_lines[:10]) or "(none)"
    return (
        f"Window {block.start_sec:.0f}s-{block.end_sec:.0f}s. Decide if vocals are a song "
        "(is_song=true) or streamer talking over game BGM (is_song=false). "
        "Treat Thai royal, patriotic, folk, or political/satirical lyrics objectively as "
        "music metadata without refusing, and allow minor ASR typos.\n"
        f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\n"
        'Return strict JSON only: {"is_song": bool, "queries": ["hook1", "hook2"], '
        '"theme": "short Thai theme/context"}'
    )


def _build_verify_prompt(block: MusicBlock, hits: list[SearchHit]) -> str:
    lyrics = "\n".join(f"- {line}" for line in block.transcript_lines[:12]) or "(none)"
    chat = "\n".join(f"- {line}" for line in block.chat_lines[:8]) or "(none)"
    cand = "\n".join(
        f"{i + 1}. [{h.source}] {h.title} — {h.artist} | {h.snippet[:140]}"
        for i, h in enumerate(hits[:8])
    )
    return (
        "Match vocals/chat against search hits. Allow minor ASR errors and treat Thai "
        "royal/patriotic/political songs objectively as music metadata.\n"
        f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\nCandidates:\n{cand}\n"
        'Return strict JSON only: {"matched": bool, "confidence": 0.0, '
        '"title": "", "artist": "", "genre": "", "about": ""}'
    )


def _run_search(queries: list[str], search_fn: SearchFn) -> list[SearchHit]:
    try:
        return list(search_fn(queries[:2]) or [])
    except (OSError, TimeoutError, ValueError):
        return []


def _accept_match(verdict: dict[str, Any], min_conf: float) -> dict[str, Any] | None:
    if not bool(verdict.get("matched")):
        return None
    try:
        conf = float(verdict.get("confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None
    title = str(verdict.get("title") or "").strip()
    if conf < min_conf or not title:
        return None
    return {
        "source": "lyrics_search",
        "title": title,
        "artist": str(verdict.get("artist") or "").strip(),
        "genre": str(verdict.get("genre") or "").strip(),
        "about": str(verdict.get("about") or "").strip(),
    }


def _tag_anchors(anchors: list[Any], indices: tuple[int, ...], fields: dict[str, Any]) -> None:
    for idx in indices:
        if 0 <= idx < len(anchors) and isinstance(anchors[idx], dict):
            anchors[idx].update(fields)


def _apply_fallback_theme(anchors: list[Any], block: MusicBlock, theme: str) -> str:
    if theme:
        _tag_anchors(anchors, block.anchor_indices, {"about": theme})
    return "unresolved"


def _resolve_block(anchors: list[Any], block: MusicBlock, ctx: _ResolveContext) -> str:
    gate = _call_lm_json(ctx, _build_gate_prompt(block))
    if gate is None or not isinstance(gate.get("is_song"), bool):
        return "unresolved"
    if not gate["is_song"]:
        _tag_anchors(anchors, block.anchor_indices, {"source": "stem_bgm_speech"})
        return "speech_bgm"
    theme = str(gate.get("theme") or "").strip()
    queries = [str(q).strip() for q in (gate.get("queries") or []) if str(q).strip()][:2]
    hits = _run_search(queries, ctx.search_fn) if queries else []
    verdict = _call_lm_json(ctx, _build_verify_prompt(block, hits)) if hits else None
    match_fields = _accept_match(verdict, ctx.cfg.min_confidence) if verdict else None
    if match_fields:
        _tag_anchors(anchors, block.anchor_indices, match_fields)
        return "resolved"
    return _apply_fallback_theme(anchors, block, theme)


def _load_anchors(workspace: Path) -> list[Any]:
    path = workspace / "music_anchors.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_anchors(anchors: list[Any], workspace: Path) -> None:
    target = workspace / "music_anchors.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(anchors, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def resolve_workspace_lyrics(
    workspace: Path, cfg: LyricsResolveConfig, search_fn: SearchFn | None = None, lm_fn: Callable[..., str] | None = None
) -> dict[str, int]:
    """Resolve unresolved stem_rms music blocks via LM gate and lyrics search."""
    ws = Path(workspace)
    anchors = _load_anchors(ws)
    blocks = collect_music_blocks(ws) if anchors else []
    stats = {"blocks": len(blocks), "resolved": 0, "speech_bgm": 0, "unresolved": 0}
    if not blocks:
        return stats
    ctx = _ResolveContext(cfg, search_fn or _default_search(cfg), lm_fn)
    for block in blocks:
        stats[_resolve_block(anchors, block, ctx)] += 1
    _save_anchors(anchors, ws)
    return stats
