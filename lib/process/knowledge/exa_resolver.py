"""4-part batched Exa deep-search resolver for unknown ASR terms."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from process.knowledge.updater import KnowledgeUpdate

EXA_SEARCH_URL = "https://api.exa.ai/search"

BATCH_EXA_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["resolutions"],
    "properties": {
        "resolutions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["words", "title", "slug", "summary", "confidence", "trigger_words"],
                "properties": {
                    "words": {"type": "array", "items": {"type": "string"}},
                    "title": {"type": "string"},
                    "slug": {"type": "string"},
                    "summary": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "trigger_words": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}


def load_exa_api_key(zshrc_path: Optional[Path] = None) -> str:
    """Read EXA_API_KEY from environment or fall back to ~/.zshrc."""
    env_key = os.environ.get("EXA_API_KEY", "").strip()
    if env_key:
        return env_key
    target = zshrc_path or (Path.home() / ".zshrc")
    if target.is_file():
        for line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r'^\s*(?:export\s+)?EXA_API_KEY\s*=\s*["\']?([^"\'\s#]+)["\']?', line)
            if m:
                return m.group(1)
    raise RuntimeError("EXA_API_KEY not found in environment or ~/.zshrc")


def build_batched_exa_query(
    words: List[str],
    visual_context: str = "",
    situation: str = "",
    transcript_excerpt: str = "",
) -> str:
    """Build 4-part coherent Exa query combining storyboard UI, situation, words, and excerpt."""
    return (
        f"Storyboard visual context: {visual_context.strip() or 'N/A'}\n"
        f"Situation (what Phuboat is talking about): {situation.strip() or 'N/A'}\n"
        f"Unknown Thai ASR words to resolve together as ONE coherent topic: {words}\n"
        f"Transcript excerpt:\n{transcript_excerpt.strip()}\n\n"
        "Group phonetic variants of the same entity together. Identify ONLY real entities fitting this game/topic. "
        "Do NOT invent fake romanizations or pull unrelated games into the active game; if unsure, set confidence='low'."
    )


def _post_exa_search(query: str, api_key: str, timeout: int = 90) -> Dict[str, Any]:
    """Execute Exa deep search via HTTPS POST and return parsed JSON response."""
    body = json.dumps({"query": query, "type": "deep", "outputSchema": BATCH_EXA_SCHEMA}).encode("utf-8")
    req = urllib.request.Request(
        EXA_SEARCH_URL,
        data=body,
        headers={"Content-Type": "application/json", "x-api-key": api_key, "User-Agent": "anibon-timestamper/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (TimeoutError, urllib.error.URLError, OSError) as exc:
        print(f"WARN | exa | search failed ({type(exc).__name__}: {exc}); continuing", flush=True)
        return {}


def _extract_resolutions(raw_resp: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract resolutions list from Exa output payload."""
    content = (raw_resp.get("output") or {}).get("content")
    if isinstance(content, str):
        content = json.loads(content)
    if isinstance(content, dict):
        return list(content.get("resolutions") or [])
    return []


def _partition_resolutions(
    resolutions: List[Dict[str, Any]],
) -> Tuple[List[KnowledgeUpdate], List[Dict[str, Any]]]:
    """Split Exa resolutions into high-confidence KnowledgeUpdates and tentative/pending items."""
    updates: List[KnowledgeUpdate] = []
    pending: List[Dict[str, Any]] = []
    for entry in resolutions:
        words = [w.strip() for w in (entry.get("words") or []) if isinstance(w, str) and w.strip()]
        if not words:
            continue
        if entry.get("confidence") == "high":
            slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(entry.get("slug", ""))).strip("_") or "Resolved"
            updates.append(KnowledgeUpdate(
                title=str(entry.get("title") or words[0]),
                slug=slug,
                summary=str(entry.get("summary") or ""),
                trigger_words=list(entry.get("trigger_words") or words),
                unknown_word=", ".join(words),
            ))
        else:
            pending.append(entry)
    return updates, pending


def resolve_unknowns_with_exa(
    unknowns: List[Dict[str, Any]],
    *,
    visual_context: str = "",
    situation: str = "",
    transcript_excerpt: str = "",
    search_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run one batched Exa deep query for all chunk unknowns and partition by confidence."""
    words = list(dict.fromkeys(
        str(item.get("word", "")).strip() for item in unknowns if item.get("word")
    ))
    if not words:
        return {"updates": [], "pending": [], "raw_resolutions": [], "query": ""}
    query = build_batched_exa_query(words, visual_context, situation, transcript_excerpt)
    raw_resp = search_fn(query) if search_fn else _post_exa_search(query, load_exa_api_key())
    resolutions = _extract_resolutions(raw_resp)
    updates, pending = _partition_resolutions(resolutions)
    return {"updates": updates, "pending": pending, "raw_resolutions": resolutions, "query": query}
