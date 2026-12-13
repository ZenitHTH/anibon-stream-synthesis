from __future__ import annotations

import inspect
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common.lmstudio import call_local
from process.music.lyrics_blocks import MusicBlock, collect_music_blocks
from process.music.lyrics_search import LyricsSearchConfig, SearchHit, search_lyrics_candidates
from process.music.sensor import is_music_query

SearchFn = Callable[[Sequence[str]], list[SearchHit]]
_FENCE_RE = re.compile(r"```(?:json)?\s*|\s*```", re.IGNORECASE)
@dataclass(frozen=True)
class LyricsResolveConfig:
    """Configuration for LM-gated lyrics search and anchor resolution."""
    endpoint: str
    model: str
    api_key: str | None = None
    delay_sec: float = 0.5
    min_confidence: float = 0.8
@dataclass(frozen=True)
class _ResolveContext:
    cfg: LyricsResolveConfig
    search_fn: SearchFn
    lm_fn: Callable[..., str] | None

def _default_lm(cfg: LyricsResolveConfig, prompt: str) -> str:
    return call_local(cfg.endpoint, cfg.model, prompt, 512, 0.0, api_key=cfg.api_key)

def _default_search(cfg: LyricsResolveConfig) -> SearchFn:
    return lambda queries: search_lyrics_candidates(queries, LyricsSearchConfig(delay_sec=cfg.delay_sec))

def _invoke_lm(ctx: _ResolveContext, prompt: str) -> str:
    if ctx.lm_fn is None:
        return _default_lm(ctx.cfg, prompt)
    kw = {"endpoint": ctx.cfg.endpoint, "model": ctx.cfg.model, "prompt": prompt, "max_tokens": 512, "temperature": 0.0, "api_key": ctx.cfg.api_key}
    params = inspect.signature(ctx.lm_fn).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return ctx.lm_fn(**kw)
    accepted = {k: v for k, v in kw.items() if k in params}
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
        return _parse_json_object(_invoke_lm(ctx, prompt))
    except Exception:
        return None

def _sample_lines(lines: tuple[str, ...], limit: int) -> list[str]:
    clean = [ln.strip() for ln in lines if ln.strip()]
    if len(clean) <= limit:
        return clean
    step = len(clean) / float(limit)
    return [clean[min(len(clean) - 1, int(i * step))] for i in range(limit)]

def _rank_chat_lines(lines: tuple[str, ...], limit: int) -> list[str]:
    music_hits = [ln for ln in lines if is_music_query(ln)]
    return (music_hits + [ln for ln in lines if ln not in music_hits])[:limit]

def _rerank_hits(block: MusicBlock, hits: list[SearchHit]) -> list[SearchHit]:
    ref = re.sub(r"\s+", "", " ".join(block.transcript_lines).lower())
    grams = {ref[i : i + 3] for i in range(max(0, len(ref) - 2))}
    if not grams:
        return list(hits)
    def _score(hit: SearchHit) -> int:
        cand = re.sub(r"\s+", "", f"{hit.title} {hit.artist} {hit.snippet}".lower())
        return sum(1 for i in range(max(0, len(cand) - 2)) if cand[i : i + 3] in grams)
    return sorted(hits, key=_score, reverse=True)

def _build_gate_prompt(block: MusicBlock) -> str:
    lyrics = "\n".join(f"- {ln}" for ln in _sample_lines(block.transcript_lines, 50)) or "(none)"
    chat = "\n".join(f"- {ln}" for ln in _rank_chat_lines(block.chat_lines, 15)) or "(none)"
    return (
        f"Window {block.start_sec:.0f}s-{block.end_sec:.0f}s. Streamer chatter may mix with singing. "
        "Set is_song=true if ANY sung lyrics or song chat appear; else false. "
        "Emit 2 DISTINCT short queries (3-6 words; NEVER duplicate Q1 or join 3+ lines): "
        "Q1=clearest repeated chorus hook verbatim; Q2=different repaired verse OR if LiveChat names an artist use '<artist> + <2 lyric nouns>' (e.g. 'เบิร์ด ธงไชย ต้นไม้ งดงาม', NEVER chat filler like 'เพลงสมัย/เพลงดี'). "
        "Repair Thai ASR drift (พอตังจัย->พ่อตั้งใจ, สังยา->สัญญา, ร้อย->รอย, สาร->สาน, มุ่น->หมื่น, เท่ไป->เทไป); treat royal/patriotic songs objectively.\n"
        f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\n"
        'Strict JSON only: {"is_song": bool, "queries": ["short hook", "different verse or artist + lyric nouns"], "theme": "short Thai theme"}'
    )

def _build_verify_prompt(block: MusicBlock, hits: list[SearchHit]) -> str:
    lyrics = "\n".join(f"- {ln}" for ln in _sample_lines(block.transcript_lines, 50)) or "(none)"
    chat = "\n".join(f"- {ln}" for ln in _rank_chat_lines(block.chat_lines, 12)) or "(none)"
    ranked = _rerank_hits(block, hits)[:12]
    cand = "\n".join(f"{i + 1}. [{h.source}] {h.title} — {h.artist} | {h.snippet[:160]}" for i, h in enumerate(ranked))
    return (
        "Match Transcript singing lines against Candidates. Ignore streamer chatter. "
        "Accept (matched=true, confidence>=0.85) if AT LEAST ONE candidate shares 2+ DISTINCT sung lyric phrases (if one cover candidate has the lyrics and an Official MV candidate has the same title, report the original artist). "
        "REJECT credits-only/single-cliché hits (e.g. only คำร้อง/ทำนอง or 1 generic cliché), artist-only hits (hashtags only), 1-word decoys, AND unrelated artists when LiveChat names the artist; return matched=false.\n"
        f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\nCandidates:\n{cand}\n"
        'Strict JSON only: {"matched": bool, "confidence": 0.0, "title": "", "artist": "", "genre": "", "about": ""}'
    )

def _repeated_hook(lines: tuple[str, ...], existing: list[str]) -> list[str]:
    clean = [ln.strip() for ln in lines if ln.strip()]
    counts = Counter(p for p in clean if 15 <= len(p) <= 45)
    cands = [p for p, n in counts.items() if n >= 2 and not any(p in q or q in p for q in existing)]
    if not cands:
        return []
    return [max(cands, key=lambda p: (sum(1 for ln in clean if p in ln), counts[p], -len(p)))]

def _unique_queries(raw: Any, lines: tuple[str, ...] = ()) -> list[str]:
    lm_queries = list(dict.fromkeys(str(q).strip() for q in (raw or []) if str(q).strip()))[:2]
    return list(dict.fromkeys(_repeated_hook(lines, lm_queries) + lm_queries))

def _run_search(queries: list[str], search_fn: SearchFn) -> list[SearchHit]:
    try:
        return list(search_fn(queries[:3]) or [])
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
    return {k: str(verdict.get(k) or "").strip() for k in ("title", "artist", "genre", "about")} | {"source": "lyrics_search"}

def _tag_anchors(anchors: list[Any], indices: tuple[int, ...], fields: dict[str, Any]) -> None:
    for idx in indices:
        if 0 <= idx < len(anchors) and isinstance(anchors[idx], dict):
            anchors[idx].update(fields)

def _resolve_block(anchors: list[Any], block: MusicBlock, ctx: _ResolveContext) -> str:
    gate = _call_lm_json(ctx, _build_gate_prompt(block))
    if gate is None or not isinstance(gate.get("is_song"), bool):
        return "unresolved"
    if not gate["is_song"]:
        _tag_anchors(anchors, block.anchor_indices, {"source": "stem_bgm_speech"})
        return "speech_bgm"
    theme = str(gate.get("theme") or "").strip()
    queries = _unique_queries(gate.get("queries"), block.transcript_lines)
    hits = _run_search(queries, ctx.search_fn) if queries else []
    verdict = _call_lm_json(ctx, _build_verify_prompt(block, hits)) if hits else None
    match_fields = _accept_match(verdict, ctx.cfg.min_confidence) if verdict else None
    if match_fields:
        _tag_anchors(anchors, block.anchor_indices, match_fields)
        return "resolved"
    if theme:
        _tag_anchors(anchors, block.anchor_indices, {"about": theme})
    return "unresolved"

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
    tmp.replace(target)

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
