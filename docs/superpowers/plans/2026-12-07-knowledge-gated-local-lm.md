# Knowledge-Gated Local LM (Reject, Resolve, Create Knowledge + Trigger Words, Retry) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teach the local LM timestamping pipeline to reject chunks containing unknown topic-critical words not covered by injected knowledge files, resolve them via agent/user into a new or updated World Identity knowledge file + trigger words, and re-send the updated knowledge in a 2-turn ChatGPT-replica retry.

**Architecture:** Extend `lib/common/lmstudio.py` with optional `response_format` (`json_schema`) and multi-turn `messages` replay; add a focused `lib/process/knowledge/updater.py` module to scaffold/update `references/<Slug>.md`, `INDEX.md` / `thai_phonetic_bridge.json` trigger words, and per-stream `entity_glossary.json`; wire closed-world prompt rules in `lib/process/prompts.py`; and add a 1-retry reject-resolve-resend loop in `lib/process/runners/recursive.py`.

**Tech Stack:** Python 3.12+, `urllib.request`, OpenAI-compatible LM Studio `/v1/chat/completions` (`json_schema` strict mode), `anibon-world-identity` markdown + JSON store, `pytest`.

## Global Constraints

- `max_tokens` for Gemma-4 structured 2-turn chunks must be `>= 8192` (our live `chunk_09.txt` test hit `finish_reason=length` at `4096` due to `reasoning_content`).
- Root/substring matching is required when mapping Turn 2 resolved meanings back to model-emitted `unknown_words` (models may attach Thai particles such as `เฮโซูนะฮะ`).
- Turn 2 retry must explicitly state all terms are resolved and require `status="ok"`, capped at `max_unknown_retries = 1` per chunk to prevent loops.
- Existing `call_local(...)` and `recursive.py` callers without `--knowledge-gate` / `strict_unknown_gate=True` must remain 100% backward-compatible.
- Keep each new/edited module under 200 lines and functions under 20 lines (Clean Code standard).

## Review Focus

- **Over-rejection on noisy Thai ASR**: Minor filler/particles must not trigger `rejected_unknown`; prompt + schema must scope rejection to topic-critical proper nouns/entities.
- **Token exhaustion in `reasoning_content`**: Empty `content` with `finish_reason="length"` must surface a clear error or fallback, never silent `JSONDecodeError`.
- **Unresolved unknown after retry=1**: If Turn 2 still returns `rejected_unknown` or no resolver is attached (headless batch mode), persist `pending_unknowns.json` in workspace and pause/skip cleanly without infinite loops.
- **Trigger word persistence**: New trigger words written to `INDEX.md` / `thai_phonetic_bridge.json` / `entity_glossary.json` must be deduplicated and immediately visible to subsequent chunks in the same run.
- **Existing tests**: `tests/test_recursive_runner.py` and `tests/test_interface.py` must continue passing unchanged.

---

### Task 1: Structured Schema & Multi-Turn Support in `lmstudio.py`

**Files:**
- Modify: `lib/common/lmstudio.py:248-270,468-506`
- Test: `tests/test_knowledge_gate_lmstudio.py`

**Interfaces:**
- Produces:
  - `CHUNK_GATE_JSON_SCHEMA: dict` (in `lib/common/lmstudio.py`)
  - `build_chat_payload(..., response_format: Optional[Dict[str, Any]] = None, messages: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]`
  - `call_local_messages(endpoint: str, model: str, messages: List[Dict[str, Any]], max_tokens: int = 8192, temperature: float = DEFAULT_TEMPERATURE, response_format: Optional[Dict[str, Any]] = None) -> str`

- [ ] **Step 1: Write the failing test**

```python
from common.lmstudio import CHUNK_GATE_JSON_SCHEMA, build_chat_payload

def test_build_chat_payload_supports_schema_and_messages():
    msgs = [{"role": "user", "content": "hi"}]
    payload = build_chat_payload(
        model="gemma-4",
        prompt="",
        max_tokens=8192,
        temperature=0.1,
        response_format=CHUNK_GATE_JSON_SCHEMA,
        messages=msgs,
    )
    assert payload["messages"] == msgs
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert "rejected_unknown" in payload["response_format"]["json_schema"]["schema"]["properties"]["status"]["enum"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_lmstudio.py -v`
Expected: FAIL with `ImportError: cannot import name 'CHUNK_GATE_JSON_SCHEMA'`

- [ ] **Step 3: Implement `CHUNK_GATE_JSON_SCHEMA`, optional `response_format`/`messages` in `build_chat_payload`, and `call_local_messages` in `lib/common/lmstudio.py`**

Add `CHUNK_GATE_JSON_SCHEMA` (`status` in `["ok", "rejected_unknown"]`, `unknown_words: [{word, quote}]`, `timestamps: [str]`, `additionalProperties: False`). Extend `build_chat_payload` with optional `response_format` and `messages` (falling back to `[system, user]` when `messages is None`). Add `call_local_messages` reusing `_prepare_request` / `_execute_http_call`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_lmstudio.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add lib/common/lmstudio.py tests/test_knowledge_gate_lmstudio.py
git commit -m "feat(lmstudio): add structured unknown-word schema and multi-turn messages"
```

---

### Task 2: Knowledge File & Trigger-Word Updater (`lib/process/knowledge/updater.py`)

**Files:**
- Create: `lib/process/knowledge/updater.py`
- Test: `tests/test_knowledge_updater.py`

**Interfaces:**
- Produces:
  - `KnowledgeUpdate(title: str, slug: str, summary: str, trigger_words: List[str], unknown_word: str)` dataclass
  - `upsert_knowledge_and_triggers(update: KnowledgeUpdate, refs_dir: Path, workspace: Optional[Path] = None) -> Path`

- [ ] **Step 1: Write the failing test**

```python
import json
from pathlib import Path
from process.knowledge.updater import KnowledgeUpdate, upsert_knowledge_and_triggers

def test_upsert_creates_reference_and_registers_triggers(tmp_path: Path):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "INDEX.md").write_text("# Index\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "entity_glossary.json").write_text("{}", encoding="utf-8")

    upd = KnowledgeUpdate(
        title="Limbus Company - Jia Xichun",
        slug="Limbus_Company",
        summary="เจียซีชุน (Jia Xichun) ตัวละครใน Limbus Company",
        trigger_words=["ชีชุน", "ชี่ชุน", "Jia Xichun"],
        unknown_word="ชีชุน",
    )
    out = upsert_knowledge_and_triggers(upd, refs_dir=refs, workspace=ws)
    assert out.exists()
    assert "เจียซีชุน" in out.read_text(encoding="utf-8")
    idx = (refs / "INDEX.md").read_text(encoding="utf-8")
    assert "ชีชุน" in idx and "Limbus_Company.md" in idx
    glossary = json.loads((ws / "entity_glossary.json").read_text(encoding="utf-8"))
    assert "ชีชุน" in glossary
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. pytest tests/test_knowledge_updater.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.knowledge.updater'`

- [ ] **Step 3: Implement `lib/process/knowledge/updater.py`**

Implement `upsert_knowledge_and_triggers(update, refs_dir, workspace=None) -> Path`:
- Create `refs_dir / f"{update.slug}.md"` if missing, or append a deduplicated `## Trigger & Entity Notes` bullet if present.
- Append deduplicated trigger words (`| {update.slug}.md | {', '.join(triggers)} |`) to `refs_dir / "INDEX.md"` if present.
- Update `workspace / "entity_glossary.json"` with `{trigger: update.summary}` for `update.unknown_word` and `update.trigger_words`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=. pytest tests/test_knowledge_updater.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add lib/process/knowledge/updater.py tests/test_knowledge_updater.py
git commit -m "feat(knowledge): add upsert_knowledge_and_triggers for unknown-word resolution"
```

---

### Task 3: Closed-World Prompt Rule & Turn-2 Follow-Up Formatter (`lib/process/prompts.py`)

**Files:**
- Modify: `lib/process/prompts.py`
- Test: `tests/test_knowledge_gate_prompts.py`

**Interfaces:**
- Produces:
  - `CLOSED_WORLD_GATE_RULE: str`
  - `format_resolved_knowledge_followup(resolved_items: List[Dict[str, str]], knowledge_snippets: List[str]) -> str`

- [ ] **Step 1: Write the failing test**

```python
from process.prompts import CLOSED_WORLD_GATE_RULE, format_resolved_knowledge_followup

def test_closed_world_rule_and_followup_formatting():
    assert "rejected_unknown" in CLOSED_WORLD_GATE_RULE
    msg = format_resolved_knowledge_followup(
        [{"word": "ชีชุน", "meaning": "เจียซีชุน (Jia Xichun)"}],
        ["# Limbus Company\nเจียซีชุน (Jia Xichun)"],
    )
    assert "ชีชุน" in msg
    assert "status='ok'" in msg
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_prompts.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement `CLOSED_WORLD_GATE_RULE` and `format_resolved_knowledge_followup` in `lib/process/prompts.py`**

`CLOSED_WORLD_GATE_RULE` instructs the model to treat injected `GLOSSARY` + `WORLD_IDENTITY` as closed-world knowledge, reject (`status="rejected_unknown"`, `timestamps=[]`) only on topic-critical unknown proper nouns/garbles, and never reject on filler/particles. `format_resolved_knowledge_followup` formats resolved word meanings + updated knowledge snippets and instructs `"All terms are now known. Output status='ok'."`

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_prompts.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add lib/process/prompts.py tests/test_knowledge_gate_prompts.py
git commit -m "feat(prompts): add closed-world gate rule and Turn-2 knowledge followup"
```

---

### Task 4: Reject -> Resolve -> Re-Send Loop in `lib/process/runners/recursive.py`

**Files:**
- Modify: `lib/process/runners/recursive.py:505-578`
- Test: `tests/test_knowledge_gate_runner.py`

**Interfaces:**
- Consumes: `CHUNK_GATE_JSON_SCHEMA`, `call_local_messages` (Task 1); `KnowledgeUpdate`, `upsert_knowledge_and_triggers` (Task 2); `CLOSED_WORLD_GATE_RULE`, `format_resolved_knowledge_followup` (Task 3)
- Produces:
  - `resolve_and_retry_unknowns(endpoint: str, model: str, messages: List[Dict[str, Any]], t1_res: dict, workspace: Path, chunk_idx: str, resolver_fn: Optional[Callable] = None, refs_dir: Optional[Path] = None) -> dict`

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path
from process.knowledge.updater import KnowledgeUpdate
from process.runners.recursive import resolve_and_retry_unknowns

def test_resolve_and_retry_unknowns_runs_turn2_and_updates_knowledge(tmp_path: Path, monkeypatch):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "INDEX.md").write_text("# Index\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "entity_glossary.json").write_text("{}", encoding="utf-8")

    t1 = {"status": "rejected_unknown", "unknown_words": [{"word": "ชีชุน", "quote": "สกิลของชีชุน"}], "timestamps": []}
    captured = {}

    def fake_call(endpoint, model, messages, max_tokens=8192, temperature=0.1, response_format=None):
        captured["messages"] = messages
        captured["max_tokens"] = max_tokens
        return '{"status": "ok", "unknown_words": [], "timestamps": ["00:22:17 - [Talk] พูดถึงเจียซีชุน"]}'

    monkeypatch.setattr("process.runners.recursive.call_local_messages", fake_call)

    def fake_resolver(unknowns, chunk_idx):
        return [KnowledgeUpdate("Limbus", "Limbus_Company", "เจียซีชุน (Jia Xichun)", ["ชีชุน"], "ชีชุน")]

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_09",
        resolver_fn=fake_resolver, refs_dir=refs,
    )
    assert res["status"] == "ok"
    assert captured["max_tokens"] >= 8192
    assert (refs / "Limbus_Company.md").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_runner.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement `resolve_and_retry_unknowns` and wire `strict_unknown_gate` opt-in in `_execute_and_persist_chunk` in `lib/process/runners/recursive.py`**

If `t1_res.get("status") == "rejected_unknown"`:
- If `resolver_fn` is None, write `workspace / "pending_unknowns.json"` and return `t1_res` cleanly (no loop).
- Otherwise call `resolver_fn(t1_res["unknown_words"], chunk_idx)`, run `upsert_knowledge_and_triggers` for each `KnowledgeUpdate`, build Turn 2 message via `format_resolved_knowledge_followup`, and call `call_local_messages(..., max_tokens=max(8192, max_tokens), response_format=CHUNK_GATE_JSON_SCHEMA)` once.

- [ ] **Step 4: Run test + existing runner tests**

Run: `PYTHONPATH=. pytest tests/test_knowledge_gate_runner.py tests/test_recursive_runner.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add lib/process/runners/recursive.py tests/test_knowledge_gate_runner.py
git commit -m "feat(runner): add 2-turn reject-resolve-resend knowledge gate loop"
```
