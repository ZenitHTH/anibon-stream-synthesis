"""Prompt building for local LLM timestamping.

Supports:
- Recursive rolling summary prompts with 1-3 timestamps array and continuity flags
- Group batching prompts (~16-20 min windows)
- World Identity markdown lore injection
- Multi-modal context (LiveChat, 555 mood, visual activity) & Web search snippets
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set

from common.time import fmt_ts, parse_ts
from common.timestamps import TAGS
from common import config as _cfg
from common.resources import plugin_root
from process.enrichment_prompt import format_enrichment_context
from process.signals import get_domain_guidance

_ROOT = plugin_root()
_WI_CANDIDATES = [
    _ROOT / "skills" / "anibon-world-identity" / "references",
    _ROOT / "references",
]
WORLD_IDENTITY_DIR: Optional[Path] = next((p for p in _WI_CANDIDATES if p.is_dir()), None)


def _chunk_range(items: list, chunk: Optional[dict] = None) -> Tuple[str, str]:
    if not items:
        if chunk and int(chunk.get("end_sec", 0) or 0) > int(chunk.get("start_sec", 0) or 0):
            return fmt_ts(int(chunk["start_sec"])), fmt_ts(int(chunk["end_sec"]))
        return "00:00:00", "00:00:00"
    start = items[0].get("start", 0)
    last = items[-1]
    end = last.get("start", 0) + last.get("duration", 5)
    return fmt_ts(start), fmt_ts(end)


def _resolve_search_dirs(world_identity_dir: Optional[Path]) -> list[Path]:
    """Build ordered search directories for World Identity references."""
    dirs = [world_identity_dir] if (world_identity_dir and Path(world_identity_dir).is_dir()) else []
    if WORLD_IDENTITY_DIR and WORLD_IDENTITY_DIR.is_dir() and WORLD_IDENTITY_DIR not in dirs:
        dirs.append(WORLD_IDENTITY_DIR)
    return dirs


def _format_reference_snippet(candidate: Path, ref_dir: Path, char_limit: int) -> str:
    """Read, clip, and format a World Identity reference snippet."""
    try:
        text = candidate.read_text(encoding="utf-8")
    except Exception:
        return ""
    if text.startswith("---"):
        text = re.sub(r"^---\r?\n.*?\r?\n---(?:\r?\n)*", "", text, count=1, flags=re.DOTALL)
    snippet = text[:char_limit] if char_limit > 0 else text
    if len(snippet) < len(text):
        snippet += "\n... (truncated)"
    if "pokemon" not in candidate.stem.lower():
        return snippet
    pokemon_db = ref_dir / "Pokemon DATA" / "pokemon.db"
    if not pokemon_db.exists():
        return snippet
    return (
        f"{snippet}\n> **Pokémon DB**: `{pokemon_db}` — cross-check Thai/EN names before writing.\n"
        "> Thai name MUST come first: แบกซ์แคลิเบอร์ (Baxcalibur), not bare English.\n"
    )


def _pick_secondary_target(signal: dict, primary_target: str) -> Optional[str]:
    """Return a strong secondary candidate (>=15% with direct chunk hit) for multi-topic chunks."""
    direct_files = {
        wf.get("file") if isinstance(wf, dict) else wf
        for wf in signal.get("weighted_files", [])
    }
    for cand in signal.get("candidates", []):
        if not isinstance(cand, dict):
            continue
        f_ref = cand.get("file")
        if not f_ref or f_ref == primary_target:
            continue
        if cand.get("prob", 0.0) >= 0.15 and f_ref in direct_files:
            return f_ref
    return None


_DB_TO_WI_MARKDOWN: Dict[str, str] = {
    "ygo_cards.db": "Yu_Gi_Oh.md",
    "atlas_fgo.db": "Fate_Grand_Order.md",
    "pokemon.db": "Pokemon_Names.md",
}


def _resolve_wi_reference(target: Optional[str], search_dirs: list[Path]) -> Optional[Path]:
    """Resolve World Identity markdown file, mapping SQLite DB targets to companion markdown."""
    from process.knowledge.reader import resolve_reference_file

    if not target:
        return None
    mapped = _DB_TO_WI_MARKDOWN.get(Path(str(target).replace("\\", "/")).name.lower())
    if mapped:
        resolved = resolve_reference_file(mapped, search_dirs)
        if resolved and resolved.is_file():
            return resolved
    resolved = resolve_reference_file(target, search_dirs)
    if resolved and resolved.is_file() and resolved.suffix.lower() in (".md", ".txt"):
        return resolved
    return None


def load_world_identity_context(
    signal: Optional[dict],
    world_identity_dir: Optional[Path] = None,
) -> str:
    """Return World Identity reference snippet(s) for active detected game domains."""
    ref_dir = world_identity_dir or WORLD_IDENTITY_DIR
    if not ref_dir or not signal:
        return ""
    candidate_files = [f for f in [signal.get("best_file")] if f]
    for wf in signal.get("weighted_files", []):
        f = wf.get("file") if isinstance(wf, dict) else wf
        if f and f not in candidate_files:
            candidate_files.append(f)
    if not candidate_files:
        return ""

    search_dirs = _resolve_search_dirs(world_identity_dir)
    primary = next((c for t in candidate_files if (c := _resolve_wi_reference(t, search_dirs)) and c.is_file()), None)
    if not primary:
        return ""

    cands = signal.get("candidates") or []
    top_prob = max((float(c.get("prob", 0.0) or 0.0) for c in cands if isinstance(c, dict)), default=0.0)
    has_conf = ("confidence" in signal) or bool(cands)
    conf = max(float(signal.get("confidence", 0.0) or 0.0), top_prob)
    if has_conf and conf < 0.28 and not signal.get("special_keywords") and not signal.get("weighted_files"):
        return ""

    limit = _cfg.WI_SNIPPET_LIMIT
    if limit <= 0 and 0.0 < conf < 0.65:
        limit = 4000
    snippet = _format_reference_snippet(primary, ref_dir, limit)
    if not snippet:
        return ""

    out = f"## WORLD IDENTITY REFERENCE: {primary.stem}\n{snippet}"
    sec_target = _pick_secondary_target(signal, signal.get("best_file") or str(primary))
    if not sec_target and "tokusatsu" in primary.stem.lower():
        sec_target = "tokusatsu-stream.md"
    sec_file = _resolve_wi_reference(sec_target, search_dirs) if sec_target else None
    if sec_file and sec_file.is_file() and sec_file.resolve() != primary.resolve():
        sec_snippet = _format_reference_snippet(sec_file, ref_dir, min(limit or 1500, 1500))
        if sec_snippet:
            out += f"\n\n## SECONDARY WORLD IDENTITY REFERENCE: {sec_file.stem}\n{sec_snippet}"
    return out


def build_candidate_weights_block(signal: Optional[dict]) -> str:
    """Format Stage-1 candidate game weights, matched special words, and standing-word guards."""
    if not signal:
        return ""

    candidates = signal.get("candidates", [])
    special_kws = signal.get("special_keywords", [])
    standing_kws = signal.get("standing_keywords", [])

    lines = ["## CANDIDATE DOMAIN WEIGHTS (STAGE 1 SIGNAL DETECTION)"]

    if candidates:
        lines.append("Active candidate games ranked by temporal chaining weight:")
        significant = [c for c in candidates if float(c.get("prob", 0.0) or 0.0) >= 0.15][:3]
        if not significant:
            significant = candidates[:1]
        has_per_cand_kws = any("keywords" in c for c in significant)
        for cand in significant:
            file_name = cand.get("file", "")
            topic = cand.get("topic")
            if not topic:
                stem = Path(file_name).stem if file_name else "Unknown"
                topic = stem.replace("-", " ").replace("_", " ").title()
            w = cand.get("weight", 0.0)
            prob_pct = int(round(cand.get("prob", 0.0) * 100))
            kws = cand["keywords"] if "keywords" in cand else ([] if len(significant) > 1 else special_kws)
            kw_str = f" [matched special words: {', '.join(kws)}]" if kws else ""
            lines.append(f"- {topic}: weight={w} ({prob_pct}%){kw_str}")
    elif signal.get("primary_topic"):
        lines.append(f"- {signal['primary_topic']}: confidence={int(round(signal.get('confidence', 0.0)*100))}%")
        has_per_cand_kws = False
    else:
        has_per_cand_kws = False

    if special_kws and not has_per_cand_kws and not any("matched special words" in l for l in lines):
        lines.append(f"- Detected Special Words: {', '.join(special_kws)}")

    lines.append("")
    lines.append("### GENERIC GAMING STANDING WORDS & COMMON NAMES GUARD")
    lines.append(
        "1. Standing Dupe Codes & Generic Terms:\n"
        "   - Terms like E0-E6, C0-C6, S0-S6, R1-R5, M0-M6, 'กาชา', 'ตู้', 'หลุดเรท', 'เกลือ', 'บอส', 'ดาเมจ', 'parry', 'solo'\n"
        "     are universal gamer vocabulary. NEVER infer a game (e.g. Zenless Zone Zero, Wuthering Waves) based solely on these codes!\n"
        "2. Common Character Given Names:\n"
        "   - Shared names (e.g. Yuki, Rin, Mika, Yvonne, Lucy, Alice, Kuro, Emma) belong to multiple anime/games.\n"
        "     Strictly adhere to the dominant candidate game above and the VERIFIED DOMAIN ENTITIES table below."
    )
    if standing_kws:
        lines.append(f"   - (Detected in this chunk: {', '.join(standing_kws)})")

    return "\n".join(lines)


_SOURCE_STEM_TO_DOMAINS: Dict[str, Set[str]] = {
    "fate_grand_order": {"fgo", "typemoon"},
    "fate_extra_record": {"typemoon"},
    "fgo-knowledge": {"fgo", "typemoon"},
    "yu_gi_oh": {"yugioh"},
    "ygo_cards": {"yugioh"},
    "pokemon_names": {"pokemon"},
    "pokemon_pokopia": {"pokemon"},
    "pokemon_pvp": {"pokemon"},
    "pokemon_radical_red": {"pokemon"},
}

_DB_SOURCE_TO_DOMAINS: Dict[str, Set[str]] = {
    "pokemon.db": {"pokemon"},
    "pokemon_names.md": {"pokemon"},
    "atlas_fgo.db": {"fgo", "typemoon"},
    "ygo_cards.db": {"yugioh"},
    "yu_gi_oh.md": {"yugioh"},
}


def _sources_to_domains(allowed_sources: Optional[Set[str]]) -> Optional[Set[str]]:
    """Map allowed reference filenames to phonetic_bridge domain identifiers."""
    if allowed_sources is None:
        return None
    domains: Set[str] = {"game", "channel", "news", "stream"}
    for src in allowed_sources:
        stem = Path(src).stem.lower()
        domains.add(stem)
        domains.update(_SOURCE_STEM_TO_DOMAINS.get(stem, ()))
    return domains


_BUNDLE_STORE_CACHE: dict[tuple[str, int], Any] = {}


def _get_cached_bundle_store():
    """Return a cached WorldIdentityStore keyed by (resolved_db_path, mtime_ns)."""
    from process.knowledge import identity_store as _id_store_mod

    db_path = Path(_id_store_mod.DEFAULT_BUNDLE_DB)
    mtime_ns = db_path.stat().st_mtime_ns if db_path.is_file() else -1
    cache_key = (str(db_path.resolve()), mtime_ns)
    store = _BUNDLE_STORE_CACHE.get(cache_key)
    if store is None:
        store = _id_store_mod.WorldIdentityStore(db_path)
        _BUNDLE_STORE_CACHE.clear()
        _BUNDLE_STORE_CACHE[cache_key] = store
    return store


def build_chunk_entity_context(
    chunk_text: str,
    glossary: Optional[dict] = None,
    max_tokens: int = 0,
    allowed_sources: Optional[Set[str]] = None,
) -> str:
    """Filter entity glossary to entities relevant to the current chunk text.

    Scans for English and Thai names/aliases in chunk_text and outputs a
    compact Markdown block under ## VERIFIED DOMAIN ENTITIES (WORLD IDENTITY).
    Capped to avoid prompt token explosion on local 16GB GPUs.
    """
    if not chunk_text:
        return ""
    glossary = glossary or {}
    max_tokens = max_tokens or _cfg.ENTITY_CONTEXT_MAX_TOKENS
    max_count = _cfg.ENTITY_MAX_COUNT or 10**9

    text_lower = chunk_text.lower()
    allowed_domains = _sources_to_domains(allowed_sources)
    matched_lines = []
    seen = set()

    for name, meta in glossary.items():
        if not isinstance(meta, dict):
            continue

        matching_source = None
        source_candidates: list[str] = []
        if allowed_sources is not None:
            raw_sources = meta.get("sources")
            if not raw_sources:
                single = meta.get("source_file") or meta.get("file") or meta.get("source")
                raw_sources = [single] if single else []
            source_candidates = [Path(s).name for s in raw_sources if s]
            direct_hit = next((s for s in source_candidates if s in allowed_sources), None)
            db_hit = next(
                (s for s in source_candidates if allowed_domains and (_DB_SOURCE_TO_DOMAINS.get(s.lower(), set()) & allowed_domains)),
                None,
            )
            if not direct_hit and not db_hit:
                continue
            matching_source = direct_hit or db_hit

        active_meta = meta
        if matching_source and "variants" in meta and matching_source in meta["variants"]:
            active_meta = meta["variants"][matching_source]

        en = str(active_meta.get("en") or (name if not re.search(r"[\u0E00-\u0E7F]", name) else "")).strip()
        th = str(active_meta.get("th") or (name if re.search(r"[\u0E00-\u0E7F]", name) else "")).strip()
        alias_th = str(active_meta.get("alias_th", "")).strip()
        asr_traps = active_meta.get("asr_traps") or ()

        hit = (
            (en and len(en) >= 3 and en.lower() in text_lower)
            or (th and len(th) >= 3 and th.lower() in text_lower)
            or (alias_th and len(alias_th) >= 3 and alias_th.lower() in text_lower)
            or (name and len(name) >= 3 and name.lower() in text_lower)
            or any(len(t) >= 4 and t.lower() in text_lower for t in asr_traps if isinstance(t, str))
        )

        if hit:
            key_id = en or th or name
            if key_id in seen:
                continue
            seen.add(key_id)

            is_pokemon = (
                "pokemon" in str(active_meta.get("source", "")).lower()
                or any("pokemon" in s.lower() for s in source_candidates)
                or "pokemon" in str(active_meta.get("source_file", "")).lower()
            )
            label = (f"{th} ({en})" if is_pokemon else f"{en} ({th})") if (en and th) else (en or th or name)
            role = active_meta.get("role") or active_meta.get("class")
            desc = active_meta.get("description", "")
            extra = f" [{role}]" if role else (f" - {desc}" if desc else "")
            matched_lines.append(f"- {label}{extra}")

            if len(matched_lines) >= max_count:
                break

    # Always resolve JIT domain entities (phonetic bridge + SQLite) scoped to allowed_sources
    try:
        from process.knowledge.domain_db import resolve_entities_for_chunk
        allowed_domains = _sources_to_domains(allowed_sources)
        jit_entities = resolve_entities_for_chunk(
            chunk_text, max_entities=15, allowed_domains=allowed_domains
        )
        for entity_label in jit_entities:
            if entity_label not in seen:
                seen.add(entity_label)
                matched_lines.append(f"- {entity_label}")
                if len(matched_lines) >= max_count:
                    break
    except Exception:
        pass

    if len(matched_lines) < max_count:
        try:
            store = _get_cached_bundle_store()
            for rec in store.search(
                chunk_text,
                allowed_sources=allowed_sources,
                limit=10,
                max_chars=max_tokens * 4,
            ):
                key_id = rec["entity"]
                if key_id not in seen:
                    seen.add(key_id)
                    matched_lines.append(
                        f"- **{rec['entity']}** ({rec['franchise']}) [{rec['entity_type']}]: {rec['body']}"
                    )
                    if len(matched_lines) >= max_count:
                        break
        except Exception:
            pass

    if not matched_lines:
        return ""

    char_limit = max_tokens * 4
    selected_lines = []
    curr_len = 0
    for line in matched_lines:
        if curr_len + len(line) + 1 > char_limit and selected_lines:
            break
        selected_lines.append(line)
        curr_len += len(line) + 1

    return "## VERIFIED DOMAIN ENTITIES (WORLD IDENTITY):\n" + "\n".join(selected_lines)


_KNOWN_OPENING_PREFIXES = (
    "วิเคราะห์", "วิพากษ์", "อึ้ง!", "อึ้ง", "พูดถึง", "ส่อง", "ชำแหละ", "เม้าท์มอย",
    "เจาะลึก", "กางทฤษฎี", "ถกประเด็น", "เทียบ", "แซว", "เหวอ!", "เหวอ",
    "ฮาลั่น!", "จวกยับ", "สับเละ", "สรุป", "รีวิว", "เปิดประเด็น",
)


def _extract_recent_opening_verbs(recent_timestamps: List[str]) -> List[str]:
    """Extract opening verb prefixes from recent timestamp lines."""
    used: List[str] = []
    for ts in recent_timestamps[-4:]:
        m = re.match(r"^\d{2}:\d{2}:\d{2}\s*-\s*(?:\[[^\]]+\])+\s*(.+)$", ts.strip())
        if not m:
            continue
        desc = m.group(1).strip()
        for prefix in _KNOWN_OPENING_PREFIXES:
            if desc.startswith(prefix) and prefix not in used:
                used.append(prefix)
                break
    return used


def _compute_gap_predicate(
    recent_timestamps: Optional[List[str]],
    chunk_start_ts: str = "00:00:00",
    threshold_min: int = 8,
) -> str:
    """Compute observable gap predicate when elapsed time since last timestamp >= threshold_min."""
    if not recent_timestamps or not chunk_start_ts:
        return ""
    last_line = next((ts.strip() for ts in reversed(recent_timestamps) if ts and ts.strip()), "")
    if len(last_line) < 8:
        return ""
    last_ts = last_line[:8]
    last_sec = parse_ts(last_ts)
    start_sec = parse_ts(chunk_start_ts)
    if last_sec is None or start_sec is None or start_sec <= last_sec:
        return ""
    elapsed_min = (start_sec - last_sec) // 60
    if elapsed_min < threshold_min:
        return ""
    return (
        f"\nGAP PREDICATE: {elapsed_min} minutes elapsed since last timestamp ({last_ts}) >= {threshold_min} min threshold "
        "-> REQUIRED: Emit 1 timestamp in this chunk marking the current tactical adjustment, boss phase, exploration progress, or sub-topic so the timeline never has a >10 min gap."
    )


def _format_recent_timestamps(
    recent_timestamps: Optional[List[str]],
    chunk_start_ts: str = "00:00:00",
) -> str:
    """Format recent emitted timestamps block to avoid duplicate stamps and repeated verbs."""
    if not recent_timestamps:
        return ""
    stamps = "\n".join(f"- {ts}" for ts in recent_timestamps if ts)
    if not stamps:
        return ""
    used_verbs = _extract_recent_opening_verbs(recent_timestamps)
    ban_note = (
        f"\nBANNED OPENING WORDS FOR THIS CHUNK (already used recently): {', '.join(used_verbs)} — You MUST start with a different verb or lead directly with the noun/topic!"
        if used_verbs else ""
    )
    gap_note = _compute_gap_predicate(recent_timestamps, chunk_start_ts)
    return f"Recent Emitted Timestamps (DO NOT re-stamp the same ongoing topic, and NEVER copy or recycle phrasing/entities from these lines onto a new chunk event unless they literally occur in this chunk):\n{stamps}{ban_note}{gap_note}\n"


def _outro_chunk_rule(chunk_idx: int, total_chunks: Optional[int]) -> Optional[str]:
    """Return final-chunks outro rule for the last two chunks of a stream."""
    if total_chunks is not None and total_chunks > 0 and chunk_idx >= total_chunks - 2:
        return (
            "OUTRO / FINAL CHUNKS RULE: Whenever Pu Boat reads closing donor/SuperChat lists "
            "(ขอบคุณ... donate... คุณ...) or says closing goodbyes (ขอบคุณทุกคน, ฝันดี, ราตรีสวัสดิ์, เจอกัน), "
            "MUST set is_continuation=false (NEVER suppress under is_continuation=true) and "
            "emit [Donation] for the donor list and [Ending] for the farewell."
        )
    return None


def _format_previous_topic_section(
    chunk_idx: int,
    current_topic: str,
    rolling_summary: str,
    recent_timestamps: Optional[List[str]] = None,
    chunk_start_ts: str = "00:00:00",
    total_chunks: Optional[int] = None,
) -> str:
    """Format previous topic state, rolling summary chain, and recent timestamps."""
    outro_rule = _outro_chunk_rule(chunk_idx, total_chunks)
    if not current_topic:
        preroll = (
            "PRE-ROLL STANDBY / OPENING RULE (CHUNK 00 - CRITICAL):\n"
            "- If the opening minutes before Pu Boat's first coherent Thai greeting contain only waiting-screen BGM, lyrics, or isolated noise tokens (e.g. 'เฮ', 'ป', 'อา'), emit `00:00:00 - [Intro] เปิดไลฟ์เตรียมความพร้อมและสแตนด์บายก่อนเข้าสู่ช่วงเนื้อหาหลัก`.\n"
            "- NEVER hallucinate 'เปิดคลิปอนิเมะสั้น' or spoken topics from pre-roll waiting music; stamp `[Greeting]` at the exact timestamp where coherent spoken Thai mic-entry begins (even an opening 'โอเคฮะ...' right after BGM/lyrics, not waiting for a later formal greeting).\n"
        )
        suffix = f"{outro_rule}\n" if outro_rule else ""
        return f"## PREVIOUS TOPIC STATE\n(No previous topic — livestream is starting)\n{preroll}{suffix}"
    prev_idx = max(0, chunk_idx - 1)
    lines = [
        f"## PREVIOUS TOPIC STATE (Chunk {prev_idx:02d})",
        f"Prior Anchor Topic (override if current chunk starts a new topic/game): {current_topic}",
        f"Rolling Context Chain (last 15m): {rolling_summary}",
        "PRIORITY OVERRIDE: Rolling Context Chain and Prior Anchor Topic are prior-chunk memory ONLY — if the current-chunk transcript or on-screen frames explicitly show a different spelling, title, character, or topic state, trust the current chunk and override/correct the chain. NEVER copy an earlier trailer/title from Rolling Context Chain onto a new clip when current-chunk transcript/chat names a different title.",
    ]
    if chunk_idx <= 4:
        lines.append(
            "CRITICAL PRE-ROLL CHECK: If the transcript has ONLY [ASR_LOOP]/music/noise and NO coherent Thai greeting "
            "from Pu Boat yet, output is_continuation=true and timestamps=[] — even if STORYBOARD SCREEN shows game trailer footage (no live webcam). "
            "When transitioning out of Pre-Roll standby into live mic speech, stamp `[Greeting]` on the exact first coherent spoken Thai mic-entry right after waiting music/lyrics end."
        )
    if outro_rule:
        lines.append(outro_rule)
    ts_block = _format_recent_timestamps(recent_timestamps, chunk_start_ts=chunk_start_ts)
    if ts_block:
        lines.append(ts_block.strip())
    return "\n".join(lines) + "\n"



_DONOR_MENTION_RE = re.compile(
    r"(?:ขอบคุณ|แต๊งกิ้ว|thank\s*you|donate|โดเนท|ซุปเปอร์แชท|ซุป)[^()\n]{0,90}?คุณ\s*([A-Za-z][A-Za-z0-9_\- ]{1,25})",
    re.IGNORECASE,
)


def _extract_donor_mentions(transcript_block: str) -> str:
    """Detect English donor/viewer handles after thank-you/donate cues to prevent lore confusion."""
    names = []
    for m in _DONOR_MENTION_RE.finditer(transcript_block):
        cand = " ".join(m.group(1).strip().split()[:3])
        if len(cand) >= 3 and cand not in names:
            names.append(cand)
    if not names:
        return ""
    return (
        "Detected Viewer/Donor Names (DO NOT treat as game characters, bosses, or lore factions): "
        + ", ".join(names)
    )


def _build_game_switch_hint(signal: Optional[dict], current_topic: str, rolling_summary: str) -> str:
    """Emit a domain-switch warning when high-confidence chunk signal differs from previous topic."""
    if not signal or not current_topic:
        return ""
    primary = (signal.get("primary_topic") or "").strip()
    conf = float(signal.get("confidence", 0.0) or 0.0)
    if not primary or conf < 0.65:
        return ""
    prev_text = f"{current_topic} {rolling_summary}".lower()
    if primary.lower() in prev_text:
        return ""
    return (
        f"⚠️ DOMAIN SWITCH CHECK: Current chunk signals point strongly to '{primary}'. "
        f"If the streamer switched games/topics from '{current_topic}', set is_continuation=false "
        f"and use '{primary}' (do NOT carry over the previous game title)."
    )


def _build_chunk_media_block(chunk: dict, livechat: str = "") -> str:
    """Build automated media separation ground-truth block for a chunk."""
    from process.media.separator import build_media_separation_prompt_block
    from process.media.types import ChunkMediaInput
    items = chunk.get("items", [])
    raw_lines = tuple(
        f"({it.get('timestamp', '')}) {it.get('raw_text') or it.get('text', '')}"
        for it in items
        if (it.get("raw_text") or it.get("text"))
    )
    if not raw_lines:
        return ""
    chat_lines = tuple(livechat.splitlines()) if livechat else ()
    return build_media_separation_prompt_block(
        ChunkMediaInput(raw_lines=raw_lines, livechat_lines=chat_lines)
    )


_STUTTER_RE = re.compile(r"(.{2,10}?)\1{3,}")


def _normalize_loop_key(txt: str) -> str:
    """Normalize ASR text to detect identical lines and repeated syllable stutters."""
    compact = re.sub(r"\s+", "", txt)
    if _STUTTER_RE.search(compact):
        m = _STUTTER_RE.search(compact)
        if m and len(m.group(0)) >= len(compact) * 0.6:
            return f"__STUTTER__:{m.group(1)}"
    return txt


def _collapse_asr_loops(clean: List[Tuple[str, str]], min_run: int = 3) -> List[Tuple[str, str]]:
    """Collapse >= min_run consecutive Whisper loop/stutter lines into one summary cue."""
    if not clean:
        return []
    collapsed: List[Tuple[str, str]] = []
    i = 0
    while i < len(clean):
        key_i = _normalize_loop_key(clean[i][1])
        j = i + 1
        while j < len(clean) and _normalize_loop_key(clean[j][1]) == key_i:
            j += 1
        run_len = j - i
        if run_len >= min_run or key_i.startswith("__STUTTER__:"):
            first_ts, last_ts = clean[i][0], clean[j - 1][0]
            label = key_i.split(":", 1)[1] if key_i.startswith("__STUTTER__:") else clean[i][1][:20]
            collapsed.append((first_ts, f"[ASR_LOOP x{run_len} ({first_ts}-{last_ts}): {label}]"))
        else:
            collapsed.extend(clean[i:j])
        i = j
    return collapsed


def coalesce_chunk_items(items: list, max_lines: Optional[int] = None) -> List[str]:
    """Merge adjacent ASR fragments to reduce line count without dropping spoken words."""
    raw_clean = [
        (it.get("timestamp", fmt_ts(it.get("start", 0))), it.get("text", "").strip())
        for it in items if it.get("text", "").strip()
    ]
    clean = _collapse_asr_loops(raw_clean)
    max_lines = _cfg.COMPACT_CHUNK_MAX_LINES if max_lines is None else max_lines
    if not clean or max_lines <= 0 or len(clean) <= max_lines:
        return [f"({ts}) {txt}" for ts, txt in clean]
    per_line = max(2, (len(clean) + max_lines - 1) // max_lines)
    return [
        f"({clean[i][0]}) " + " ".join(txt for _, txt in clean[i : i + per_line])
        for i in range(0, len(clean), per_line)
    ]


def _format_keyframe_section(keyframes: list) -> str:
    """Format keyframe list and multimodal IMAGE RULES, adding webcam grid guidance when present."""
    kf_lines = [
        f"- {item[3] if len(item) > 3 and item[3] else 'STORYBOARD SCREEN'} Frame {i+1} at timestamp [{item[0]}]"
        for i, item in enumerate(keyframes)
    ]
    has_wc = any("WEBCAM" in str(item[3]).upper() for item in keyframes if len(item) > 3)
    wc_rule = (
        "\n- WEBCAM STORYBOARD (panels read left-to-right top-to-bottom): inspect Pu Boat's facial expression, "
        "hand gestures, camera play, or bed/desk posture alongside STORYBOARD SCREEN to name physical actions/emotions truthfully "
        "and anchor [Reaction] to the exact panel timestamp where the reaction begins."
        if has_wc else ""
    )
    return (
        "KEYFRAMES (each image is labeled with its timestamp):\n"
        + "\n".join(kf_lines)
        + "\nIMAGE RULES:\n"
        + "- Deictic speech ('อันนี้', 'ตัวนี้', 'ดูนี่', 'ในจอ'): name the on-screen subject from the matching frame; use that frame's timestamp.\n"
        + "- Pure visual event -> frame timestamp. Spoken topic shift -> first spoken sentence.\n"
        + "- BROWSER/DESKTOP VS GAMEPLAY: If STORYBOARD SCREEN shows a browser, X/Twitter, Facebook, video player, Steam store, official game website, download/pre-register page (PC/Console/Mobile buttons), system-spec/file-size page, or news/trailer page (even showing gameplay clips when streamer is only watching), tag [Talk] — NEVER [Gameplay] (if watching a full Watch Party episode/movie, tag [WatchParty]). A sarcastic/metaphorical game joke while watching a video (e.g. 'เล่น <Game> กด 1 กับ 0' or 'เหมือนเล่น <Game>') is NEVER [Gameplay] and NEVER 'สลับไปเล่น <Game>' unless live game HUD is on screen.\n"
        + "- NO HALLUCINATED MENUS: NEVER claim 'เมนูหลัก', 'เลือกโหมด', or 'เข้าสู่หน้าจอ Episode N' unless actual menu buttons (New Game, Continue, Options, Episode) are visibly legible on screen; in-game HUD = active [Gameplay].\n"
        + "- Showcase/livestream chapter or season titles belong to the showcased game. Confirm game via player title/channel badge.\n"
        + "- STRICT VISUAL HUD & BOSS NAME GROUNDING: copy legible on-screen text exactly (weapon cards, banners, boss HP bars, e.g. Rapier, Lothaire, Slaughtermill). Never invent names."
        + wc_rule
    )


def build_recursive_prompt(
    chunk: dict,
    current_topic: str,
    rolling_summary: str,
    lang: str = "th",
    signal: Optional[dict] = None,
    livechat: str = "",
    activity: str = "",
    mood: str = "",
    world_identity_ref: str = "",
    web_context: str = "",
    vision_context: str = "",
    entity_context: str = "",
    glossary: Optional[dict] = None,
    keyframes: Optional[list] = None,
    recent_timestamps: Optional[List[str]] = None,
    enrichment: Optional[dict] = None,
    song_context: str = "",
    mood_context: str = "",
    total_chunks: Optional[int] = None,
) -> str:
    """Build prompt for recursive rolling summary state-machine."""
    items = chunk.get("items", [])
    start_ts, end_ts = _chunk_range(items, chunk)
    lang_note = "Thai (ภาษาไทย)" if lang == "th" else "English"

    lines = coalesce_chunk_items(items)
    transcript_block = "\n".join(lines) if lines else "(no transcript data)"

    extra_tags, domain_block = get_domain_guidance(signal)
    all_tags = list(TAGS)
    for t in extra_tags:
        if t not in all_tags:
            all_tags.append(t)
    tags_list = "  ".join(all_tags)

    domain_section = f"{domain_block}\n" if domain_block else ""
    candidate_weights_block = build_candidate_weights_block(signal)
    candidate_weights_section = f"{candidate_weights_block}\n\n" if candidate_weights_block else ""
    world_identity_section = f"{world_identity_ref}\n" if world_identity_ref else ""

    allowed_sources = None
    if signal:
        allowed = set()
        for cand in signal.get("candidates", []):
            if cand.get("prob", 0.0) >= 0.15:
                f = cand.get("file")
                if f:
                    allowed.add(Path(f).name)
        if signal.get("best_file"):
            allowed.add(Path(signal["best_file"]).name)
        if allowed:
            allowed_sources = allowed

    if not entity_context and glossary:
        entity_context = build_chunk_entity_context(transcript_block, glossary, allowed_sources=allowed_sources)
    entity_section = f"{entity_context}\n" if entity_context else ""

    context_extras = []
    if keyframes:
        context_extras.append(_format_keyframe_section(keyframes))
    if mood_context:
        context_extras.append(mood_context)
    elif mood:
        context_extras.append(f"Viewer Reaction: {mood}")
    if song_context:
        context_extras.append(song_context)
    if activity:
        context_extras.append(f"Screen/Webcam State: {activity}")
    if vision_context:
        context_extras.append(f"On-Screen Vision Analysis: {vision_context}")
    if livechat:
        context_extras.append(f"LiveChat Highlights:\n{livechat}")
    if web_context:
        context_extras.append(f"VERIFIED EXTERNAL CONTEXT:\n{web_context}")
    media_block = _build_chunk_media_block(chunk, livechat)
    if media_block:
        context_extras.append(media_block)
    enr_block = format_enrichment_context(enrichment)
    if enr_block:
        context_extras.append(enr_block)
    donor_block = _extract_donor_mentions(transcript_block)
    if donor_block:
        context_extras.append(donor_block)
    switch_hint = _build_game_switch_hint(signal, current_topic, rolling_summary)
    if switch_hint:
        context_extras.append(switch_hint)

    context_block = ("\n## CONTEXT METRICS\n" + "\n".join(context_extras) + "\n") if context_extras else ""

    topic_section = _format_previous_topic_section(
        chunk.get("_idx", 0),
        current_topic,
        rolling_summary,
        recent_timestamps,
        chunk_start_ts=start_ts,
        total_chunks=total_chunks,
    )
    outro_task_note = (
        " FINAL-CHUNK OVERRIDE: MUST set is_continuation=false whenever Pu Boat reads closing donor/SuperChat lists "
        "(ขอบคุณ... donate... คุณ...) or says closing goodbyes, and emit [Donation] / [Ending] (never suppress under is_continuation=true)."
        if _outro_chunk_rule(chunk.get("_idx", 0), total_chunks)
        else ""
    )

    prompt = f"""\
You are an expert livestream editor analyzing Chunk {chunk.get('_idx', 0):02d} ({start_ts} - {end_ts}) of a Thai livestream by Pu Boat (Anibon Official).

{topic_section}{context_block}{domain_section}{candidate_weights_section}{world_identity_section}{entity_section}
## YOUR TASK
Analyze Chunk {chunk.get('_idx', 0):02d} ({start_ts} - {end_ts}) against the Previous Topic State.

1. is_continuation: true = same subject/game/activity thread. false = new subject, game, or major pivot (even mid-chunk). If opening overlap lines wrap up Topic A and the chunk pivots mid-chunk (>45s or substantive review/news, e.g. 'ว่าแต่...') to Topic B, set is_continuation=false and NEVER suppress Topic B or bleed Topic A's game/subject/concepts into Topic B's headline. Explicit Q&A frames ("เดี๋ยวตอบคำถามนี้", "คำถามสุดท้าย") = shift. Refusal/Dismissal: when Pu Boat refuses or skips a viewer topic ("ขี้เกียจพูดต่อ", "ไม่ขอพูดซ้ำ", "ขอข้าม"), skip if brief (<30s) or frame as "ปฏิเสธพูดซ้ำ..." / "ข้ามประเด็น..." — NEVER "ถกประเด็น..." or "วิเคราะห์...".{outro_task_note}

2. timestamps:
   - TOPIC START ANCHOR (LEAD-IN RULE - CRITICAL): HH:MM:SS = the first sentence where Pu Boat starts the new topic ("เดี๋ยวพูดเรื่อง...", "มาดู...", "อีกเรื่องนึง..."). Scan backward from the keyword; never stamp mid-discussion, never let leftover opening overlap lines hijack a mid-chunk pivot, and never anchor a spoken story on an unrelated brief background-gameplay exclamation.
   - BUDGET: 0 stamps on ongoing continuation (unless GAP PREDICATE is shown above -> emit 1 stamp); 1 stamp on a real topic shift (2 max only for two distinct shifts).
   - GAP RULE: if GAP PREDICATE is shown above -> emit exactly 1 stamp (tactical shift, boss phase, progress, or new sub-angle). Otherwise, if this is an ongoing continuation -> [].
   - WORTH A STAMP only if: (a) Pu Boat dwells on it > 1-2 min, or (b) a milestone happens (boss start, victory/defeat, gacha, donation). Passing remarks (< 30s, chat reads, 1-3 sentence mentions) -> skip. Refusals/dismissals ("ขี้เกียจพูดต่อ", "ไม่ขอพูดซ้ำ", "ขอข้าม") -> skip if brief (<30s) or frame as "ปฏิเสธพูดซ้ำ..." / "ข้ามประเด็น..." (NEVER "ถกประเด็น..." / "วิเคราะห์..."). Same-thread points -> wrap into one stamp.
   - REACTION VISUAL ONSET: keep separate `[Reaction]` lines when distinct reveals, crashes, physical camera gags (leaning into camera, slumping on desk, showing items, or getting up to lie on the bed behind the chair), or emotional swings occur even 45–120s apart. When a webcam frame captures acute jaw-drop/startle matching a sudden vocal exclamation or audio peak, anchor `HH:MM:SS` directly on that shock onset rather than the follow-up explanation 20–30s later; always name the specific game/subject triggering the reaction whenever spoken or visible at that timestamp (never omit it for a generic `"ขนาดไฟล์อัปเดต..."`); match genuine anger (`หัวร้อน`/`เดือดจัด`/`สับแหลก`) vs stunned silence (`ชะงักนิ่ง`) vs playful camera/bed acting (`แซว`/`ขำ`/`เล่นกล้อง`/`ลงไปนอนเตียง`). Always open with a Thai verb (e.g. 'ชะงักนิ่งเมื่อ...', 'โวยลั่นเมื่อ...') — never 'ปู่โบ๊ตแสดงอาการอ้าปากค้าง...'. NEVER invent 'ชะงักนิ่งเมื่อเกิดความเงียบกริบ' or 'เห็นเหตุการณ์บางอย่าง' from `[ASR_LOOP]` or silent ASR; during quiet building/grinding with GAP PREDICATE, emit `[Gameplay]` grounded in visible HUD counters and LiveChat Highlights. CONTINUOUS-SPEECH & OPEN-MOUTH GUARD: NEVER emit 'ชะงักนิ่ง...', 'อ้าปากค้าง...', 'ตกตะลึง...', or 'อึ้ง...' from a single still webcam frame where the speaker merely opens their mouth wide while speaking continuously — confirm genuine emotion across a moving sequence (recoil, sustained freeze >=4s, or explicit gasp/exclamation/audio spike); otherwise use `[Talk]` + neutral verb. Never invent unmentioned browser/search actions (e.g. 'ใน Google Search').
   - BOSS FIGHTS / VICTORY GUARD (STRICT): stamp boss start ([Boss] ปะทะบอส <Name>), major weapon/phase change, and final outcome only. No stamps for repeated deaths/retries. '[Victory]', 'จนจบการต่อสู้', 'เอาชนะสำเร็จ' require explicit proof (victory banner, reward drop, leaving arena); until then use [Boss]/[Gameplay].
   - Tags: {tags_list} (allowed tags only). TAG ROUTING: use [WatchParty] when starting a Watch Party episode/movie (Tokusatsu, anime, Netflix, YouTube full episode) — NEVER tag in-game anime-style cutscenes, visual-novel school dialogues, or FMVs during an active game session as [WatchParty] or describe them as 'อนิเมะสั้น'/'อนิเมชั่น' (use [Story] or [Gameplay] instead); use [Donation] when a timestamp covers a SuperChat/donation shoutout, closing donor list (ขอบคุณ... donate... คุณ...), or viewer donation Q&A; use [Ending] ONLY for a true final end-of-stream sign-off (NEVER for a fake-out goodbye if the speaker immediately stays live or says "แป๊บนึง เดี๋ยวแวะดู..."); use [Gameplay] whenever active play, gacha pulls, team building, dungeon/endgame runs, or PvP combat drives the chunk; use [Talk] for commentary/chat/news, official game websites/download/spec pages, or watching YouTube trailers/clips.{outro_task_note}
   - HEADLINE RECIPE (3 REQUIRED SLOTS IN ORDER — 8-16 words (50-95 Thai characters)):
     `HH:MM:SS - [Tag] <Verb> <Specific entity> <Concrete takeaway>` (Slot 1 MUST be a Thai verb; NEVER start with 'แสดงอาการ'.)
     * Verb: rotate. STRICT VERB DIVERSITY: never reuse any opening verb from the last 3 stamps in Recent Timestamps (NEVER overuse ส่อง, เล่า, วิพากษ์, or บ่นยับ — keep every verb < 15% of total stamps and never repeat the same opening verb twice in a row).
       - Neutral/playful: เจาะลึก, ชำแหละ, เม้าท์มอย, ถกประเด็น, สำรวจ, เทียบ, แซว, ทดสอบ, ปะทะ, ส่อง, เล่า
       - EMOTIONAL TONE MATCHING (CRITICAL): match genuine excitement, luck, or hype with positive verbs (เฮลั่น, ร้องเฮลั่น, ดีใจลั่น, ฮือฮา — NEVER angry verbs like โวยลั่น); if Pu Boat is genuinely angry, swearing, tilted, or rage-quitting, use หัวร้อน, เดือดจัด, สับแหลก, โวย, บ่นยับ, จวก, หัวเสีย, อารมณ์เสีย, ฟิวส์ขาด, เทเกม — never แซว/เม้าท์มอย/ถกประเด็น/เจาะลึก.
     * Entity: the exact weapon/item/boss/location/character/topic (e.g. พัดขนนกยูง, หุ่น 21). Character + power together; both titles when comparing two works. No pronouns or vague placeholders ("ในเกม", "เกมนี้", "ค่ายนี้") — when discussing a game's mechanics, buffs, or characters, name the active game in the line.
     * Takeaway: the outcome or critique (e.g. 'ปะทะบอส Red Archer พร้อมจับจังหวะแพร์รี่และหลบธนูไฟ').
     * Plain line: no 'ใน <ActiveGame>' suffix, NEVER prepend 'เฝ้า <Game/Action> พร้อม...', no filler ('เรื่องการ...', 'พร้อมกับ...'), no inner brackets.
   - FULL LIST REVEAL: describe multi-item reveals accurately across chunks; don't truncate counts.
   - ACTIVE GAME & WATCHPARTY GROUND TRUTH (CRITICAL): the active game/show comes from CANDIDATE DOMAIN WEIGHTS and WORLD IDENTITY REFERENCE (use Prior Anchor Topic only when the current chunk hasn't pivoted). An off-hand 1-line comparison joke or passing franchise analogy (e.g. "มาเป็น <OtherShow> เลย", "เหมือน <OtherTitle>") is NOT a switch and NEVER becomes the headline subject — keep the active WatchParty show/game as the subject. NEVER substitute a more familiar sibling title from the same franchise when the active session/stream title is a different entry.
   - WATCH PARTY PACING & TOKUSATSU GUARD: While the SAME Watch Party episode keeps playing across consecutive chunks, set is_continuation=true and timestamps=[] even when Pu Boat reacts to fights or character dialogue. Only emit a new stamp (is_continuation=false) when: (a) a NEW episode or show starts (`[WatchParty] ดู <Title> EP <N>`), (b) Pu Boat pauses >=30s for deep lore/review/news (`[Talk]`/`[Review]`), (c) a major hype/shock `[Reaction]` burst (1 stamp max per burst; skip routine fight cheers/banter), or (d) `GAP PREDICATE`. Never label live-action Tokusatsu (*Kamen Rider*, *Super Sentai*, *Ultraman*, *Project R.E.D.*) as Anime or *Demon Slayer* (*ดาบพิฆาตอสูร*).
   - VISUAL SIGNATURE CHECK: verify `Visual Signature` (`Art`, `HUD`, `Trap`) in WORLD IDENTITY REFERENCE against storyboard frames before naming a game.
   - BROADCAST HIATUS VS. STREAMER SCHEDULE GUARD: 'งดฉาย'/'งดออกอากาศ' = show broadcast break -> 'แจ้งข่าวการงดฉาย...'. Only 'งดไลฟ์'/'งดสตรีม' = Pu Boat's schedule.
   - GROUNDING: every name, chapter/Canto number, and entity must appear in the transcript, LiveChat Highlights, or WORLD IDENTITY REFERENCE. LIVECHAT SPELLING PRIORITY: when LiveChat Highlights provide a clear title, form, or proper-noun spelling matching a phonetic ASR garble, ALWAYS prefer the LiveChat spelling over guessing from unrelated reference aliases. NEVER invent, guess, or abbreviate unverified acronyms or unrelated English words from mangled/unfamiliar ASR fragments (e.g. guessing an unrelated English word from 'เฟส'/'เกมเฟส', or copying a mangled 1–2 syllable ASR person/channel fragment verbatim into a headline), NEVER guess a high-frequency franchise purely from a partial number+word clue (e.g. '4 รีเมค' without verifying co-occurring studio/year/event clues like Bethesda/Xbox/Expedition 33 -> Oblivion Remastered, NOT Resident Evil 4 Remake), and NEVER copy broken or truncated pure-ASCII ASR fragments (missing letters/words) verbatim as verified game/location titles — when unsure and absent from LiveChat, WORLD IDENTITY REFERENCE, and VERIFIED DOMAIN ENTITIES, use a plain Thai general description (or verified active title) and log the garbled token in garbled_notes. NEVER drop sequel numbers, Roman numerals, or subtitles (e.g. '2', 'II', '3', 'Remake', ': Subtitle') from game/show titles. NEVER claim 'เปิดคลิปวิดีโอ' / 'เริ่มดูคลิป' during a greeting or facecam-only talk unless an actual video player or trailer is visibly playing on screen or explicitly spoken. Current-chunk transcript and on-screen frames ALWAYS override Rolling Context Chain whenever a title or spelling conflicts (never carry an earlier typo forward). STREAM TITLE ARC PRIORITY: if the stream title/dialogue names an earlier chapter/Intervallo (e.g. `บทที่ 9.5 - Mnestic Experience`), anchor labels to that active arc and NEVER backfill a later `Current Live Patch` / `Current Main Story` chapter from WORLD IDENTITY unless discussing future teasers. Attribute quotes to the named speaker. Names after 'ขอบคุณ / donate / ซุป ... คุณ <Name>' (e.g. คุณ The Foundation) are viewer/donor handles — NEVER treat them as game factions or characters. Conversely, because Thai ASR omits punctuation, a title or proper noun appearing immediately BEFORE 'ขอบคุณ...donate' (with no 'คุณ <Name>' marker) is usually the topic/game being introduced — NEVER turn it into a fake donor handle (write plain 'ขอบคุณโดเนทจากผู้ชม' if the actual donor name is absent/garbled). Garbled foreign polite thank-you phrases right after donate/thank-you cues (e.g. Japanese 'อาริกาโตะ/อิคาโต...มัสึ') are NOT donor handles — prefer the legible LiveChat/on-screen alert handle, or write plain 'ขอบคุณโดเนทจากผู้ชม' when unreadable. Mentions of EasyDonate/TrueMoney/โดเนทไม่ขึ้น = donation alert troubleshooting (not general internet outage); keep Thai gaming slang exact ('มอบ' = ยอมแพ้/GG, 'อัพปี้'/uppies = อุ้ม/ยกขึ้น, not upgrade). NEGATION & REFUSAL GUARD: NEVER flip explicit streamer negations/refusals ('ไม่เล่นเกมแล้วกัน', 'งดเล่น', 'ขี้เกียจพูดต่อ', 'ไม่ขอพูดซ้ำ', 'ขอข้าม', 'ยังไม่ได้อ่าน') into positive claims ('ถกประเด็น...', 'วิเคราะห์...') — skip if brief (<30s) or frame as 'ปฏิเสธพูดซ้ำ...' / 'ข้ามประเด็น...', and NEVER attribute unendorsed [LIVECHAT] opinions to Pu Boat. Unsure -> [Talk] + plain description.
   - SELF-CORRECTION GUARD: if the speaker corrects an initial slip or accepts a chat correction within 15–30s (e.g. 'ไม่ใช่ X สิ Y', 'อ๋อมันเป็น...'), or clarifies later in the chunk what they already watched/did vs. what they are asking about, ALWAYS synthesize and summarize the final clarified state/intent — never invert the premise from an opening fragment or keep the retracted slip. Distinguish gacha wishes/hopes ('ขอ X ตัว', 'อยากได้') from actual pull results, and distinguish pull-count/currency terms ('โรลน้อย', 'โรลฟรี', 'พิตี้') from combat damage or character names.
   - STREAMER IDENTITY: 'ปู่โบ๊ต' only — ห้ามสะกดว่า 'ปู่บอท', 'บอท', 'โบต'. Don't start a line with 'ปู่โบ๊ต'.
   - NO HALLUCINATED SUBTITLES CONSTRAINT: ห้ามแปลคำทับศัพท์ภาษาไทยเป็นภาษาอังกฤษโดยพลการ, ห้าม auto-correct ชื่อเฉพาะเป็นคำอังกฤษอื่น, ห้ามเติมสร้อยชื่อ (เช่น ': Rise of a Legend'), ห้ามแทรกคำประเภทในชื่อทางการ, ห้ามสะกดคำไทยตกหล่นหรือตัดคำแหว่ง (เช่น 'ขาดแคล' -> 'ขาดแคลน', 'ส่วนให' -> 'ส่วนใหญ่'). ไม่อยู่ใน VERIFIED DOMAIN ENTITIES -> เขียนทับศัพท์ไทย.
   - Pokémon: 'ชื่อไทย (English Name)'.
   - LIVECHAT: not literal ("เบื่อว่ะ" after a gacha win = envy/celebration; trash-unit hype = banter).
   - DUAL TRACK: track gameplay state AND spoken topic in updated_summary; stamps name only the primary spoken topic or gameplay milestone. When the streamer has a sustained spoken discussion/Q&A/news/monologue while playing routine combat/crafting/farming in the background without narrating the fight, spoken discourse ALWAYS wins — emit only the spoken topic (or [] if continuing), NEVER emit standalone [Gameplay] stamps from passive HUD skill/card text. Memes get canonical source: 'เพลงอิมาเดโมะ (Ao no Sumika - JJK)'.

3. garbled_notes: real phonetic garbles only (e.g. "ดองซam") as ["word @ HH:MM:SS"]; not normal loanwords (FGO, YouTube). No guessed fixes. [] if none. Also log truncated or mangled pure-ASCII proper-noun fragments (clipped words or nonsense syllables) and ambiguous '<short token> รีเมค/ภาค <N>' or mangled studio/publisher names — do NOT treat them as verified English titles or guess a different franchise. NEVER copy `[ASR_LOOP ...]` or repeated stutter syllables (ต้องต้อง..., อืม, อ่ะ, โอ้, คิดสิ) into garbled_notes; keep <= 3 distinct tokens (< 25 chars each). If an unknown proper noun looks garbled in Thai ASR (e.g. "เกลียอ"), log it in garbled_notes and NEVER invent a fake English parenthetical like "(Galeoa)".
4. chunk_summary: 1 concise Thai sentence naming both active on-screen game/activity AND spoken topic.
5. updated_summary: REQUIRED (never null) — format as `Screen: <Active Game or Browser/Talk> | Topic: <running thread <45 words>` (keep exact sequel numbers and subtitles in `Screen:`, e.g. '2', 'II', never drop them).
6. new_topic_title: 5-8 word Thai title ONLY when is_continuation is false (or on a clear game switch; set null when is_continuation is true).

OUTPUT STRICTLY AS JSON (if `is_continuation` is true and no `GAP PREDICATE` is shown, output `"timestamps": []`):
{{
  "is_continuation": false,
  "timestamps": [
    "HH:MM:SS - [Tag] Description"
  ],
  "garbled_notes": [
    "garbled_token @ HH:MM:SS"
  ],
  "chunk_summary": "...",
  "updated_summary": "...",
  "new_topic_title": "..."
}}

## CHUNK TRANSCRIPT ({start_ts} - {end_ts})
{transcript_block}
"""
    return prompt.strip()


def build_group_prompt(
    chunks: List[dict],
    group_idx: int,
    prev_tail: str,
    lang: str,
    signals_map: dict,
    workspace: Path,
    world_identity_dir: Optional[Path] = None,
    livechat_loader=None,
    activity_loader=None,
    mood_loader=None,
    glossary: Optional[dict] = None,
    enrichment_loader=None,
    song_context: str = "",
    mood_context: str = "",
    total_chunks: Optional[int] = None,
) -> str:
    """Build group prompt combining 3-5 chunks (~15-25 min) with continuity awareness."""
    group_start = _chunk_range(chunks[0].get("items", []), chunks[0])[0]
    group_end = _chunk_range(chunks[-1].get("items", []), chunks[-1])[1]
    lang_note = "Thai (ภาษาไทย)" if lang == "th" else "English"

    if prev_tail:
        masked = re.sub(r"^\d{2}:\d{2}:\d{2}\s*-\s*", "", prev_tail).strip()
        prev_section = f"Previous Group Topic (context only):\n[context] {masked}\n"
    else:
        prev_section = "(First group — starting livestream.)\n"

    transcript_blocks = []
    collected_domain_blocks = []
    collected_media_blocks = []
    extra_tags_collected = set()
    best_group_signal: Optional[dict] = None
    best_group_score: float = 0.0

    for ch in chunks:
        idx_str = f"chunk_{ch.get('_idx', 0):02d}"
        c_items = ch.get("items", [])
        c_start, c_end = _chunk_range(c_items, ch)

        sig = signals_map.get(idx_str)
        if sig:
            ex_tags, d_block = get_domain_guidance(sig)
            extra_tags_collected.update(ex_tags)
            if d_block and d_block not in collected_domain_blocks:
                collected_domain_blocks.append(d_block)
            score = sig.get("confidence", 0.0)
            if score > best_group_score and sig.get("best_file"):
                best_group_score = score
                best_group_signal = sig

        lc = livechat_loader(workspace, idx_str) if livechat_loader else ""
        act = activity_loader(workspace, idx_str) if activity_loader else ""
        mood = mood_loader(workspace, idx_str) if mood_loader else ""
        enr = enrichment_loader(workspace, idx_str) if enrichment_loader else None
        enr_block = format_enrichment_context(enr)

        mb = _build_chunk_media_block(ch, lc)
        if mb and mb not in collected_media_blocks:
            collected_media_blocks.append(mb)

        lines = coalesce_chunk_items(c_items)
        ch_text = "\n".join(lines) if lines else "(silent or empty)"
        if enr_block:
            ch_text = f"{enr_block}\n{ch_text}"

        meta_info = []
        if mood:
            meta_info.append(f"Mood: {mood}")
        if act:
            meta_info.append(f"Screen: {act}")
        meta_header = f" [{', '.join(meta_info)}]" if meta_info else ""

        transcript_blocks.append(f"=== {idx_str} ({c_start} - {c_end}){meta_header} ===\n{ch_text}")

    full_group_transcript = "\n\n".join(transcript_blocks)

    all_tags = list(TAGS)
    for t in sorted(extra_tags_collected):
        if t not in all_tags:
            all_tags.append(t)
    tags_list = "  ".join(all_tags)

    domain_guidance = "\n".join(collected_domain_blocks)
    if domain_guidance:
        domain_guidance = f"\n## DOMAIN LORE GUIDANCE\n{domain_guidance}\n"

    media_guidance = "\n\n".join(collected_media_blocks)
    extra_group_blocks = [b for b in (media_guidance, mood_context, song_context) if b]
    media_section = ("\n" + "\n\n".join(extra_group_blocks) + "\n") if extra_group_blocks else ""

    wi_ref = load_world_identity_context(best_group_signal, world_identity_dir)
    world_identity_section = f"{wi_ref}\n" if wi_ref else ""

    cand_weights_block = build_candidate_weights_block(best_group_signal)
    candidate_weights_section = f"{cand_weights_block}\n\n" if cand_weights_block else ""

    allowed_sources = None
    if best_group_signal:
        allowed = set()
        for cand in best_group_signal.get("candidates", []):
            if cand.get("prob", 0.0) >= 0.15:
                f = cand.get("file")
                if f:
                    allowed.add(Path(f).name)
        if best_group_signal.get("best_file"):
            allowed.add(Path(best_group_signal["best_file"]).name)
        if allowed:
            allowed_sources = allowed

    entity_ctx = build_chunk_entity_context(full_group_transcript, glossary, allowed_sources=allowed_sources) if glossary else ""
    entity_section = f"{entity_ctx}\n" if entity_ctx else ""

    prompt = f"""\
You are an expert timestamper processing Group {group_idx} (chunks {chunks[0].get('_idx', 0):02d} to {chunks[-1].get('_idx', 0):02d}) of a Thai livestream by Pu Boat (Anibon Official).
Group Time Range: {group_start} - {group_end} (~{len(chunks)*4} minutes)

{prev_section}{domain_guidance}{media_section}{candidate_weights_section}{world_identity_section}{entity_section}
## YOUR TASK

Read the entire group transcript. Output 2 to 4 notable timestamps for major topics or moments in this group.

Format — one line per timestamp:
HH:MM:SS - [Tag] Description

Rules:
- HH:MM:SS MUST literally appear in the transcript within ({group_start} - {group_end}).
- TOPIC START ANCHOR (LEAD-IN RULE - CRITICAL):
  * Always anchor `HH:MM:SS` to the EXACT FIRST opening sentence or transition cue where Pu Boat begins introducing or pivoting to the new topic/activity (e.g. "เดี๋ยวพูดเรื่อง...", "มาดู...", "อีกเรื่องนึง...").
  * NEVER stamp mid-discussion or 20-60s later when the main keyword appears mid-sentence. Scan backward from the keyword to mark the true start of the topic.
- INFORMATIVE HEADLINE DISCIPLINE: Description in {lang_note}. Substantive and descriptive Caveman headline: **8-16 words (50-95 Thai characters)**. Active voice, capturing the specific angle/takeaway with proper nouns. Zero filler clauses ('เรื่องการ...', 'พร้อมกับ...', 'ที่ทำให้...'), and NEVER prepend 'เฝ้าสำรวจ/เฝ้าด่าน <Game> พร้อม...' or append repetitive 'ใน <Game>' suffixes.
- HEADLINE RECIPE (3 REQUIRED SLOTS IN ORDER):
  `HH:MM:SS - [Tag] <Action Verb> + <Specific In-Game Entity/Weapon/Boss/Mechanic OR Spoken Subject> + <Concrete Takeaway/Effect>`
  * Slot 2 MUST name the specific weapon, item, skill, boss, stage, or topic (e.g. 'พัดขนนกยูง', 'เควสคุณยายสมองเสื่อม', 'บอสร่างสอง', 'โหมดเนื้อเรื่อง'). Naming the specific entity satisfies the proper-noun rule without repeating the stream's main game title at the end of the line.
  * Good: `02:02:27 - [Gameplay] ทดสอบอาวุธลับพัดขนนกยูงยิงตอดระยะไกลแต่ดาเมจเบาจึงสลับกลับไปใช้ขวานไฟ`
  * Bad: `02:02:27 - [Gameplay] ทดสอบอาวุธลับยิงไกลแต่ดาเมจเบาใน Phantom Blade Zero` (omits specific item 'พัดขนนกยูง' and pads with 'ใน <Game>').
- Tags: {tags_list} (Strictly use allowed tags; do NOT invent new tags; use [WatchParty] for Watch Party episode/movie starts — NEVER for in-game anime-style cutscenes/VN dialogues during active play, use [Story]/[Gameplay] instead; [Donation] for SuperChat/donation shoutouts/Q&As, and [Ending] for closing farewells). While the same Watch Party episode keeps playing, emit only 1 stamp at episode start unless pausing >=30s for deep discussion/review or a major [Reaction] burst; never label live-action Tokusatsu as Anime or Demon Slayer.
- CONTINUITY & DEDUPLICATION RULE:
  * If consecutive chunks discuss the same topic or review the same game/subject, emit ONLY ONE timestamp when the topic starts.
  * Do NOT emit micro-stamps for minor conversational pauses within the same topic.
  * Emit timestamps ONLY for true topic shifts, reactions, donations, or gameplay transitions.
  * REACTION VISUAL ONSET: Keep separate `[Reaction]` lines when distinct reveals, crashes, physical camera gags (leaning into camera, slumping on desk, showing items, or getting up to lie on the bed behind the chair), or emotional swings occur even 45–120s apart. Anchor `HH:MM:SS` to initial reaction/reveal onset; match genuine anger (`หัวร้อน`/`เดือดจัด`/`สับแหลก`) vs stunned silence (`ชะงักนิ่ง`) vs playful camera/bed acting (`แซว`/`ขำ`/`เล่นกล้อง`/`ลงไปนอนเตียง`). Never treat a single open-mouth frame mid-speech as shock/jaw-drop (`อ้าปากค้าง`/`ตกตะลึง`/`อึ้ง`) without motion/audio/transcript evidence.
  * STRICT PASSING MENTIONS FILTER: Do NOT stamp brief passing remarks or 1-3 sentence off-hand mentions where Pu Boat merely touches upon a subject without deep dive or substantive analysis (e.g. reading a chat comment, casual mentions of other games/consoles, fleeting remarks). Timestamp ONLY when speaker actively dwells and analyzes the topic for >1-2 minutes or several paragraphs.
  * PASSIVE GAMEPLAY GUARD: When casual crafting/inventory occurs in a sandbox game (e.g. Minecraft), spoken discussion strictly trumps casual in-game actions. Never stamp minor recipe crafting or item checking over substantive discourse, roasts, or songs.
  * Explicit Q&A question frames ("เดี๋ยวตอบคำถามนี้", "ปู่ปู่ว่า...", "คำถามสุดท้าย") count as topic switches.
- PROPER NOUN IN EVERY STAMP: Every timestamp must name its specific proper noun (e.g. actual game title, anime title, or character name from context). Never use vague pronouns ("เกมนี้", "คนนี้"). The summarizer must NEVER drop proper nouns to fit limits; trim adjectives or emotional filler instead.
- FULL LIST REVEAL RULE: If streamer reveals a multi-item list or update across chunks, do not prematurely truncate count; describe the accurate ongoing reveal.
- ACTIVE GAME GROUND TRUTH (CRITICAL): The primary game of this livestream is defined by the CANDIDATE DOMAIN WEIGHTS and WORLD IDENTITY REFERENCE above. If the streamer makes an off-hand 1-line comparison joke or mentions another title in passing, DO NOT hallucinate that the streamer switched games or promote that joke title to the headline subject — keep the active game/WatchParty show as the subject.
- ANTI-HALLUCINATION & WORLD IDENTITY GROUNDING: Every game/character name, story Canto/Chapter number, and entity MUST appear in or be verified against transcript text, LiveChat Highlights, or the WORLD IDENTITY REFERENCE above. Prioritize LiveChat spellings over phonetic ASR garbles, and NEVER invent or abbreviate unverified acronyms from mangled ASR — when unsure, use a plain Thai general description or verified active title. Current-chunk transcript and on-screen frames ALWAYS override Previous Group Topic whenever a title or spelling conflicts. STREAM TITLE ARC PRIORITY: If the stream title or dialogue explicitly names an earlier chapter/Intervallo (e.g. `บทที่ 9.5 - Mnestic Experience`), anchor labels to THAT active chapter and NEVER backfill a newer `Current Live Patch` / `Current Main Story` chapter from WORLD IDENTITY unless explicitly discussing future teasers. Cross-check ASR phonetic homophones strictly against WORLD IDENTITY REFERENCE; never backfill an unrelated franchise from half-cut tokens. When unsure, use [Talk] with event description only.
- SELF-CORRECTION GUARD: If the speaker corrects an initial slip or accepts a chat correction within 15–30s (e.g. "ไม่ใช่ X สิ Y", "อ๋อมันเป็น..."), always summarize the final corrected fact rather than the initial slip.
- STREAMER IDENTITY: สตรีมเมอร์คือ 'ปู่โบ๊ต' (Boat) เท่านั้น ห้ามสะกดว่า 'ปู่บอท', 'บอท', หรือ 'โบต' ห้ามขึ้นต้นบรรทัด Timestamp หรือหัวข้อด้วยคำว่า 'ปู่โบ๊ต' (ผู้ชมรู้อยู่แล้วว่าเป็นไลฟ์ปู่โบ๊ต) และห้ามขึ้นต้นด้วยคำกริยาเดิมซ้ำๆ ติดกัน (เช่น 'ส่อง...', 'เล่า...', 'พูดถึง...', 'วิเคราะห์...' ซ้ำทุกบรรทัด) ให้เขียนแบบ Caveman กระชับ ตรงประเด็น ขึ้นต้นด้วยกริยาหลากหลายหรือชื่อเรื่อง/ประเด็นทันที
- ANTI-GUESSING CONSTRAINT: ห้ามแปลคำทับศัพท์ภาษาไทยเป็นภาษาอังกฤษโดยพลการเด็ดขาด หากไม่มีใน VERIFIED DOMAIN ENTITIES ให้เขียนทับศัพท์ภาษาไทยหรือบรรยายการกระทำเป็นภาษาไทย ห้ามแต่งชื่อภาษาอังกฤษใหม่
- POKÉMON NAMING RULE: หากมีการพูดถึงโปเกมอน ให้เขียนในรูปแบบ 'ชื่อไทย (English Name)' หรือชื่อทางการไทยเสมอ
- THAI LIVECHAT PSYCHOLOGY: Do not interpret viewer chat literally ("เบื่อว่ะ/กด dislike ละ" upon winning gacha = playful envy/celebration; 1-star hype = meme banter).
- First-verb guidance: แซว, ฮาลั่น!, เฮลั่น, ร้องเฮลั่น, ดีใจลั่น, ฮือฮา, เม้าท์มอย, ชำแหละ, จวกยับ, สับแหลก, วิเคราะห์, อึ้ง!, เหวอ, โวย, เดือดจัด, หัวร้อน, ฟิวส์ขาด (match true speaker emotion — use เฮลั่น/ดีใจลั่น/ฮือฮา for positive hype and luck, and never use 'แซว'/'ถกประเด็น'/'เจาะลึก' when speaker is genuinely angry or tilted).
- Output ONLY 2 to 4 timestamp lines in chronological order. Immediately STOP after the last timestamp. Do NOT repeat or output a second list. No preamble, no explanation.

## GROUP TRANSCRIPT ({group_start} - {group_end})
{full_group_transcript}
"""
    return prompt.strip()


CLOSED_WORLD_GATE_RULE = (
    "CLOSED-WORLD KNOWLEDGE GATE (HEADLINE-BLOCKING RECALL):\n"
    "- Known entities are ONLY those listed in GLOSSARY / WORLD_IDENTITY or standard common Thai/English words.\n"
    "- Coherence check: verify all entities and events in the chunk fit together as one logical topic/game world (unless the speaker clearly pivots topics).\n"
    "- HEADLINE-BLOCKING: If a core topic, new shift (`is_continuation=false` or `GAP PREDICATE`), character, card, toy, or game term NOT in GLOSSARY / WORLD_IDENTITY appears, DO NOT guess — set status=\"rejected_unknown\", timestamps=[], and list the unknown word(s) verbatim in unknown_words (single entity tokens only, NEVER multi-word Thai clauses).\n"
    "- ASR SPELLING DRIFT: Treat minor Thai vowel/consonant ASR drift of an entity ALREADY in GLOSSARY, WORLD_IDENTITY, or Previous Context as that known entity.\n"
    "- Do NOT reject solely on normal Thai/English filler or particles."
)


def format_resolved_knowledge_followup(
    resolved_items: List[Dict[str, str]],
    knowledge_snippets: List[str],
) -> str:
    """Format Turn-2 follow-up message with resolved terms and updated knowledge snippets."""
    lines = ["## RESOLVED UNKNOWN TERMS"]
    for item in resolved_items:
        word = item.get("word", "").strip()
        meaning = item.get("meaning", "").strip()
        if word:
            lines.append(f"- {word}: {meaning}" if meaning else f"- {word}")
    snippets = [s.strip() for s in knowledge_snippets if s and s.strip()]
    if snippets:
        lines.append("\n## UPDATED KNOWLEDGE")
        lines.extend(snippets)
    lines.append(
        "\nCoherence check: ensure all timestamps and entity names make sense together in the same active game/topic context; "
        "do NOT mix unrelated fandoms or literal mistranslations. All terms are now known. Output status='ok'."
    )
    return "\n".join(lines)
