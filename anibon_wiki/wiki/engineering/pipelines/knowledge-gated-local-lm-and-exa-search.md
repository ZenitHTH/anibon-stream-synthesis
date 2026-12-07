---
title: "Knowledge-Gated Local LM & Batched Exa Search"
category: "engineering-pipeline"
updated: "2026-12-07"
tags: ["engineering", "pipeline", "knowledge-gate", "exa", "lm-studio", "gemma-4", "closed-world"]
sources: ["[[prep-first-full-context-48k]]", "[[process-chunks-local-py]]", "[[prompts-py]]", "[[stream-uygk08wrczc]]", "[[stream-7bmvdkj2os0]]"]
status: "active"
---

# Knowledge-Gated Local LM & Batched Exa Search (`--knowledge-gate`)

- **CLI Flag**: `skills/anibon-timestamper-local/scripts/process_chunks_local.py --knowledge-gate` ([[process-chunks-local-py]])
- **Core Modules**:
  - [lmstudio.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/lmstudio.py) (`CHUNK_GATE_JSON_SCHEMA`, `build_vision_payload`, `call_local_messages`)
  - [prompts.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prompts.py) (`CLOSED_WORLD_GATE_RULE`, `format_resolved_knowledge_followup`)
  - [exa_resolver.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/knowledge/exa_resolver.py) (`load_exa_api_key`, `build_batched_exa_query`, `resolve_unknowns_with_exa`)
  - [updater.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/knowledge/updater.py) (`KnowledgeUpdate`, `upsert_knowledge_and_triggers`)
  - [recursive.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/runners/recursive.py) (`resolve_and_retry_unknowns`, `_append_knowledge_gate_log`, `_log_exa_gate_event`)

## 1. Problem & Closed-World Design
Local 12B models (`gemma-4-12b-it-qat@q4_k_xl`) hallucinate plausible-sounding names when encountering unfamiliar Thai ASR garbles (`วาฟริน`, `เensซีer`, `พิกมอส`, `Silver P`). The **Knowledge-Gated Local LM** system flips inference into a closed-world 2-turn loop:

1. **Turn 1 (Closed-World Gate + Visual Grounding)**:
   - System prompt enforces `CLOSED_WORLD_GATE_RULE` (`"DO NOT guess."`, coherence check) with `CHUNK_GATE_JSON_SCHEMA` (`status: "ok" | "rejected_unknown"`, `visual_context`, `unknown_words`, `timestamps`).
   - Uses `max_tokens >= 8192` because Gemma-4 places `reasoning_content` inside `max_tokens` (`1024`/`4096` truncate to empty `content`).
2. **Batched 4-Part Exa `deep` Search (`exa_resolver.py`)**:
   - Sends **1** HTTPS POST call (`type="deep"`, `BATCH_EXA_SCHEMA` with `confidence: "high" | "medium" | "low"`) containing:
     1. `visual_context` (storyboard UI/character/banner text)
     2. `situation` (Turn-1 tentative timestamps)
     3. `unknown_words` (all unknown ASR words batched together)
     4. `transcript_excerpt` + anti-invention rule
   - Reads `EXA_API_KEY` from environment or `~/.zshrc`.
3. **Confidence Partitioning & Manual Curation Guard**:
   - `high` → upserted only to per-video `<workspace>/references/` (global `skills/anibon-world-identity/references/*.md` stays **manual**).
   - `medium` → saved to `<workspace>/pending_unknowns.json` and injected as `[TENTATIVE]` context for Turn 2.
   - `low` → saved to `<workspace>/pending_unknowns.json` (`unresolved` if no `high`/`medium` items exist).
4. **Turn 2 (`format_resolved_knowledge_followup`)**:
   - Single retry with resolved meanings + coherence check; outputs final `status="ok"` timestamps.

```mermaid
flowchart LR
    T1["Turn 1: Local VLM<br/>(CLOSED_WORLD_GATE_RULE)"] -->|status=ok| OUT["Emit Timestamps"]
    T1 -->|rejected_unknown| EXA["Batched Exa deep search<br/>(visual + situation + words + excerpt)"]
    EXA -->|high| WSREF["workspace/references/<br/>(local only)"]
    EXA -->|medium/low| PEND["pending_unknowns.json"]
    WSREF --> T2["Turn 2: Single Retry<br/>(max_tokens >= 8192)"]
    PEND -->|medium tentative| T2
    T2 --> LOG["knowledge_gate_log.jsonl<br/>+ .pretty.json"]
    T2 --> OUT
```

## 2. Observability & Live Terminal Display
- **Console Logs (`recursive.py`)**: Prints `[visual]`, `[exa] search_words=[...]`, `[exa] prompt: ...`, `[exa] answer [conf]: ...`, and keeps `SHIFT (...)` focused on the Thai topic summary.
- **Structured Logs**: Writes `<workspace>/knowledge_gate_log.jsonl` and auto-syncs indented `<workspace>/knowledge_gate_log.pretty.json` for editor readability.

## 3. First Production Benchmark (`[[stream-uygk08wrczc]]`, 139 chunks)
- **Trigger & Recovery**: `137 / 139` chunks triggered (`144` log entries: `97 retried` → `97/97 ok`, `47 unresolved`; Exa confidence `40 high`, `58 medium`, `43 low`).
- **Key Wins**: Resolved `วาฟริน` → *Warfarin (Arknights)*, `เensซีer` → *Zenless Zone Zero*, `Silver P` → *Silver Palace*, `He Kิen Thailand` → *Hell's Kitchen Thailand*, `พิกมอส` → *Pickmos*, and self-corrected `chunk_14` (*Wuthering Waves* → *Arknights: Endfield*).
- **Known Follow-ups**: `medium`-confidence Exa guesses (`Dracaene` for ZZZ `โหมดทาคอ`) still require Stage 5 LiveChat audit (`stage5-audit-checklist.md`); adding an in-memory per-run `exa_cache` will avoid re-searching recurring titles across chunks.

## 4. `7BmVDKJ2os0` Upgrades: Caching, Watch Party Pacing & Gate Tightening
- **Per-Run `exa_cache` & Live `glossary` Merge (`recursive.py`)**: Added `_partition_cached_unknowns`, `_cache_exa_results`, `_merge_live_glossary`, `_resolve_with_exa_cache`, and `empty_unknown_bypass` (when `status == "rejected_unknown"` with empty `unknown_words`), plus fixed `_format_chunk_excerpt` to read `it.get("timestamp") or it.get("ts")`.
- **Watch Party & Tokusatsu Grounding (`prompts.py`)**:
  - Auto-injected `tokusatsu-stream.md` as `SECONDARY WORLD IDENTITY REFERENCE` whenever `Tokusatsu_Project_RED.md` is primary (`load_world_identity_context`), preventing Watch Party rules from being skipped.
  - Added `[WatchParty]` tag routing, `is_continuation=true` + `[]` during ongoing single-episode playback, and explicit Tokusatsu vs. Anime / *Demon Slayer* disambiguation (fixing the `นักล่าอสูร` YouTube title bleed when `signals.json` missed `chunk_12`).
- **Headline-Blocking & ASR Drift Guards (`CLOSED_WORLD_GATE_RULE`)**: Tightened Turn-1 rejection criteria (`HEADLINE-BLOCKING TEST`, common Thai/typo/slang/multi-word guard, `ASR SPELLING DRIFT` reuse) so passing ASR syllables (`เยด`, `มูตกะ`, `Projectเนี่ย`, `อคังตุกะ`/`อคาตุกะ`) stop triggering redundant Exa searches (`62 passed` in pytest).
- **Stage 5 Benchmark (`[[stream-7bmvdkj2os0]]`, 102 chunks -> 39 stamps)**: Zero non-Tokusatsu drift after locking `signals.json`; Stage 5 caught `To Alleria` -> *Tom and Jerry* (`to แอเจอี่`) and `Dex Martin Rangel` -> *เด็ค Magiranger* (Cardfight!! Vanguard Thai). Added 23 Tokusatsu signal entries (`constants.py`, `resources/knowledge.json`) and 12 ASR patterns (`garbled_replacements.json`).
