# World Identity FTS5 Knowledge Bundle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a zero-dependency SQLite FTS5 knowledge indexer and two-stage retrieval store for `skills/anibon-world-identity/` that scales to 10,000+ entities while preserving existing `references/*.md` files and prompt budgets.

**Architecture:** Core indexing and retrieval live in `lib/process/knowledge/` (`bundle_builder.py` and `identity_store.py`) so pipeline code imports cleanly alongside `reader.py` and `domain_db.py`, with thin CLI wrappers in `skills/anibon-world-identity/scripts/`. The builder indexes both `## ` identity cards and existing markdown tables in `skills/anibon-world-identity/references/**/*.md` plus `thai_phonetic_bridge.json` into a gitignored `data/world_identity.db` (`unicode61 remove_diacritics 0`), and `WorldIdentityStore` merges guarded Thai/alias substring hits with weighted FTS5 BM25 results under a strict `max_chars` ceiling.

**Tech Stack:** Python 3 standard library (`sqlite3`, `pathlib`, `re`, `json`, `argparse`), `unittest`.

**Spec:** User-supplied `# Proposal: skills/anibon-world-identity Scalable Anime & Game Knowledge Bundle` (adapted in-place to preserve existing `skills/anibon-world-identity/references/*.md`, `resources/knowledge.json`, and `audit_visual_signatures.py` contracts).

## Global Constraints

- Zero heavy dependencies: pure Python standard library only (`sqlite3`, `pathlib`, `re`, `json`).
- SQLite FTS5 tokenizer MUST use `tokenize='unicode61 remove_diacritics 0'` to preserve Thai vowel and tone marks.
- Keep existing `skills/anibon-world-identity/references/*.md` in place; do NOT reorganize into `anime/`/`gacha/`/`games/` or break `audit_visual_signatures.py` (`<= 1,800` char headers) or `resources/knowledge.json`.
- Short Thai Pattern Guard: never match unanchored Thai substrings `<= 4` chars without word/whitespace/punctuation boundary checks.
- Strict prompt budget: retrieval enforces `max_chars` (default `2500`, ~600-800 tokens).
- Gitignore compiled DB: `skills/anibon-world-identity/data/*.db` must be in `.gitignore`.

## Review Focus

- **Unanchored short Thai aliases (`<= 4` chars like `ซิม`, `ฟู`, `นอ`):** Stage 1 substring scan must reject mid-word matches inside unrelated Thai words; test with an embedded substring trap.
- **Missing or unbuilt `world_identity.db` at prompt runtime:** `WorldIdentityStore.match_transcript()` must return `""` gracefully without crashing `lib/process/prompts.py`.
- **Existing table-based `references/*.md` files vs `## ` card files:** Parser must extract entities from both formats without crashing on files lacking YAML frontmatter.
- **FTS5 special characters in noisy Whisper transcripts (`"`, `*`, `:`, `-`, `(`, `)`):** Stage 2 FTS5 query builder must sanitize/escape tokens so `sqlite3.OperationalError: fts5: syntax error` never occurs.
- **Incremental delete & update:** When a `.md` file is edited or deleted from `references/`, incremental `build_bundle()` must remove stale `entity_meta` rows and update FTS5 without leaving orphan rows.

---

### Task 1: Markdown & Bridge Parser + SQLite FTS5 Indexer

**Files:**
- Create: `lib/process/knowledge/bundle_builder.py`
- Create: `skills/anibon-world-identity/scripts/build_bundle.py`
- Modify: `.gitignore`
- Test: `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py`

**Interfaces:**
- Produces:
  - `ParsedEntity(source_path: str, domain: str, franchise: str, entity: str, aliases: list[str], entity_type: str, body: str)`
  - `build_bundle(refs_dir: Path, db_path: Path, *, rebuild: bool = False, validate: bool = False) -> dict[str, int]` (returns `{"files_indexed": int, "files_removed": int, "entities_total": int, "warnings": int}`)

- [ ] **Step 1: Write the failing test**

Create `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py`:

```python
import sqlite3
import tempfile
import unittest
from pathlib import Path

from process.knowledge.bundle_builder import build_bundle


class TestBundleBuilder(unittest.TestCase):
    def test_build_indexes_cards_tables_and_incremental_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "data" / "world_identity.db"

            card_file = refs / "fgo.md"
            card_file.write_text(
                "---\nfranchise: Fate/Grand Order\ndomain: gacha\n---\n\n"
                "## Artoria Caster\n"
                "- **aliases:** Castoria, แคสโทเรีย, ป้าแคส\n"
                "- **type:** Servant (Caster)\n"
                "- **identity:** Avalon le Fae protagonist; premier Arts support.\n",
                encoding="utf-8",
            )
            table_file = refs / "Dawn_of_War.md"
            table_file.write_text(
                "# Warhammer 40,000: Dawn of War\n\n"
                "| ตัวละคร | บทบาท |\n| :--- | :--- |\n"
                "| **Gabriel Angelos (กาเบรียล)** | Blood Ravens Chapter Master |\n",
                encoding="utf-8",
            )

            res1 = build_bundle(refs, db_path, rebuild=True, validate=True)
            self.assertEqual(res1["files_indexed"], 2)
            self.assertEqual(res1["entities_total"], 2)

            # Incremental no-op
            res2 = build_bundle(refs, db_path)
            self.assertEqual(res2["files_indexed"], 0)

            # Delete one file and verify stale rows removed
            table_file.unlink()
            res3 = build_bundle(refs, db_path)
            self.assertEqual(res3["files_removed"], 1)
            self.assertEqual(res3["entities_total"], 1)

            conn = sqlite3.connect(db_path)
            cols = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name='identities_fts'"
            ).fetchone()[0]
            self.assertIn("remove_diacritics 0", cols)
            conn.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_identity_bundle.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.knowledge.bundle_builder'`.

- [ ] **Step 3: Add `skills/anibon-world-identity/data/*.db` to `.gitignore` and implement `lib/process/knowledge/bundle_builder.py` + `skills/anibon-world-identity/scripts/build_bundle.py`**

Implement in `lib/process/knowledge/bundle_builder.py`:
- Schema: `source_files(path, mtime, entity_count)`, `entity_meta(id, source_path, domain, franchise, entity, aliases, entity_type, body)`, and FTS5 `identities_fts` with `content='entity_meta', content_rowid='id', tokenize='unicode61 remove_diacritics 0'`.
- Parser supporting: (a) YAML frontmatter (`franchise`, `domain`) with fallback to filename stem / H1 heading, (b) `## Entity` cards with `- **aliases:**` / `- **type:**` / `- **identity:**`, (c) existing markdown table rows (`| **Name (Thai)** | ... |`), and (d) optional `thai_phonetic_bridge.json` in `refs_dir` mapping `phoneme -> en` into aliases.
- Incremental `mtime` check: skip unchanged files, delete + re-insert modified files, delete rows for removed files, and rebuild FTS5 content sync (`INSERT INTO identities_fts(identities_fts) VALUES('rebuild')` when any file changed).
- Thin CLI in `skills/anibon-world-identity/scripts/build_bundle.py` with `--rebuild`, `--validate`, `--refs-dir`, `--db`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_identity_bundle.py -v`
Expected: PASS (`Ran 1 test ... OK`).

- [ ] **Step 5: Commit**

```bash
git add .gitignore lib/process/knowledge/bundle_builder.py skills/anibon-world-identity/scripts/build_bundle.py skills/anibon-timestamper-local/tests/test_world_identity_bundle.py
git commit -m "feat(world-identity): add incremental FTS5 bundle builder"
```

---

### Task 2: Two-Stage Retrieval Store & CLI

**Files:**
- Create: `lib/process/knowledge/identity_store.py`
- Create: `skills/anibon-world-identity/scripts/lookup_identity.py`
- Modify: `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py`

**Interfaces:**
- Consumes: `build_bundle()` schema (`entity_meta`, `identities_fts`) from Task 1.
- Produces:
  - `WorldIdentityStore(db_path: Path | None = None)`
  - `WorldIdentityStore.search(query: str, *, franchise_hint: str | None = None, limit: int = 10, max_chars: int = 2500) -> list[dict]`
  - `WorldIdentityStore.match_transcript(transcript_text: str, *, franchise_hint: str | None = None, limit: int = 10, max_chars: int = 2500) -> str`

- [ ] **Step 1: Write the failing tests**

Append to `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py`:

```python
from process.knowledge.identity_store import WorldIdentityStore


class TestWorldIdentityStore(unittest.TestCase):
    def test_missing_db_returns_empty_gracefully(self):
        store = WorldIdentityStore(Path("/tmp/nonexistent_world_identity_12345.db"))
        self.assertEqual(store.match_transcript("แคสโทเรีย Arts loop"), "")

    def test_two_stage_thai_guard_and_budget_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            (refs / "fgo.md").write_text(
                "---\nfranchise: Fate/Grand Order\ndomain: gacha\n---\n\n"
                "## Artoria Caster\n"
                "- **aliases:** Castoria, แคสโทเรีย, ซิม\n"
                "- **type:** Servant (Caster)\n"
                "- **identity:** Premier Arts support in FGO.\n\n"
                "## Sen no Rikyu\n"
                "- **aliases:** Rikyu, ริคิว\n"
                "- **type:** Servant (Berserker)\n"
                "- **identity:** Quick AoE Berserker.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            store = WorldIdentityStore(db_path)

            # Short Thai alias 'ซิม' (3 chars) must NOT match inside 'ซิมูเลชัน'
            self.assertEqual(store.match_transcript("เกมซิมูเลชันวันนี้"), "")

            # Valid Thai alias + noisy FTS punctuation must match and respect max_chars
            out = store.match_transcript('คุยเรื่อง "แคสโทเรีย" (Arts*)!', max_chars=140)
            self.assertIn("Artoria Caster", out)
            self.assertLessEqual(len(out), 140)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_identity_bundle.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'process.knowledge.identity_store'`.

- [ ] **Step 3: Implement `WorldIdentityStore` in `lib/process/knowledge/identity_store.py` and CLI in `skills/anibon-world-identity/scripts/lookup_identity.py`**

- Open SQLite in read-only mode (`file:<path>?mode=ro`, `uri=True`) when DB exists; if missing, mark unavailable and return `[]` / `""`.
- Cache normalized alias lookup table in memory on init.
- **Stage 1:** Scan `transcript_text.lower()` for aliases: aliases `>= 5` chars match via substring; Thai aliases `<= 4` chars require non-Thai character boundaries (`(?<![\u0E00-\u0E7F])...(?![\u0E00-\u0E7F])`).
- **Stage 2:** Extract alphanumeric/English tokens (`[A-Za-z0-9]{3,}`), escape/quote for FTS5 `OR` query, rank with `bm25(identities_fts, 1.5, 5.0, 4.0, 1.0)` (filtering by `franchise` if `franchise_hint` is given).
- Merge Stage 1 + Stage 2, deduplicate by `id`, format compact cards (`- **Entity** (Franchise) [type]: body`), and stop before exceeding `max_chars`.
- Thin CLI in `skills/anibon-world-identity/scripts/lookup_identity.py` supporting `--query`, `--transcript`, `--franchise`, `--limit`, `--max-chars`.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_identity_bundle.py -v`
Expected: PASS (`Ran 3 tests ... OK`).

- [ ] **Step 5: Commit**

```bash
git add lib/process/knowledge/identity_store.py skills/anibon-world-identity/scripts/lookup_identity.py skills/anibon-timestamper-local/tests/test_world_identity_bundle.py
git commit -m "feat(world-identity): add two-stage WorldIdentityStore and CLI"
```

---

### Task 3: Pipeline Integration & `SKILL.md` Documentation

**Files:**
- Modify: `lib/process/knowledge/__init__.py`
- Modify: `lib/process/prompts.py:341-365`
- Modify: `skills/anibon-world-identity/SKILL.md`
- Modify: `skills/anibon-timestamper-local/tests/test_prompts.py`

**Interfaces:**
- Consumes: `WorldIdentityStore.match_transcript()` from Task 2.
- Produces: Re-exported `build_bundle` and `WorldIdentityStore` in `process.knowledge.__all__`, and prompt injection inside `lib/process/prompts.py`.

- [ ] **Step 1: Write the failing test**

Add a test in `skills/anibon-timestamper-local/tests/test_prompts.py` verifying that when `WorldIdentityStore.match_transcript` returns an entity block (mocked or backed by a temp DB), `prompts.py` includes it within `max_tokens * 4` chars without breaking existing `resolve_entities_for_chunk` behavior.

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_prompts.py -v`
Expected: FAIL on the new assertion.

- [ ] **Step 3: Wire `WorldIdentityStore` into `lib/process/knowledge/__init__.py`, `lib/process/prompts.py`, and document CLI in `skills/anibon-world-identity/SKILL.md`**

- Export `build_bundle` and `WorldIdentityStore` in `lib/process/knowledge/__init__.py`.
- In `lib/process/prompts.py` (right after `resolve_entities_for_chunk` around line 355), call `WorldIdentityStore().match_transcript(chunk_text, limit=10, max_chars=max_tokens * 4)` inside a guarded `try/except`, appending non-duplicate lines to `matched_lines` before the `char_limit` loop.
- Document `build_bundle.py` and `lookup_identity.py` CLI usage in `skills/anibon-world-identity/SKILL.md`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_prompts.py skills/anibon-timestamper-local/tests/test_knowledge_reader.py skills/anibon-timestamper-local/tests/test_phonetic_bridge.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add lib/process/knowledge/__init__.py lib/process/prompts.py skills/anibon-world-identity/SKILL.md skills/anibon-timestamper-local/tests/test_prompts.py
git commit -m "feat(world-identity): wire WorldIdentityStore into prompt assembly"
```

---

### Task 4: Real-Data Build & 10,000-Entity Scale Benchmark

**Files:**
- Modify: `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py`

**Interfaces:**
- Consumes: `build_bundle` (Task 1) and `WorldIdentityStore` (Task 2).

- [ ] **Step 1: Add synthetic 10,000-entity benchmark test**

Add `test_10k_entities_performance_targets` in `skills/anibon-timestamper-local/tests/test_world_identity_bundle.py` generating 200 `.md` files x 50 entities (10,000 total) and asserting:
- Full rebuild `< 3.0s`
- Incremental 1-file touch + rebuild `< 0.1s` (50ms target)
- `store.match_transcript(...)` `< 0.05s` (15ms target)

- [ ] **Step 2: Run full test suite, visual signature audit, and live `build_bundle.py`**

Run:
```bash
PYTHONPATH="lib" python3 -m unittest skills/anibon-timestamper-local/tests/test_world_identity_bundle.py skills/anibon-timestamper-local/tests/test_knowledge_reader.py skills/anibon-timestamper-local/tests/test_phonetic_bridge.py -v
python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py
python3 skills/anibon-world-identity/scripts/build_bundle.py --rebuild --validate
```
Expected: All tests PASS, `audit_visual_signatures.py` PASS, and `data/world_identity.db` built cleanly with 0 errors.

- [ ] **Step 3: Commit**

```bash
git add skills/anibon-timestamper-local/tests/test_world_identity_bundle.py
git commit -m "test(world-identity): add 10k-entity scale benchmark"
```
