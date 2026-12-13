# Knowledge Visual Signatures Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a compact, scannable `> **Visual Signature:** **Art:** ... | **HUD:** ... | **Trap:** ...` header inside the top 1,800-character runtime snippet of every playable game knowledge file across `skills/anibon-world-identity/references/` (41 files) and `anibon_wiki/wiki/games/` (30 single-game pages), backed by automated validation and VLM prompt grounding.

**Architecture:** `load_world_identity_context` in `lib/process/prompts.py` clips each matched knowledge file to `WI_SNIPPET_LIMIT` (`1800` chars) before sending storyboard tiles (`960x540`) to Gemma 4. Placing a 1-line `> **Visual Signature:**` blockquote above the first `\n---` separator guarantees VLM visibility without overflowing the 1,800-char budget, while blockquote syntax plus `ENTITY_STOPWORDS` hardening in `lib/process/knowledge/reader.py` prevents `Visual Signature` from leaking into `entity_glossary.json`. A small validator module (`audit_visual_signatures.py`) plus unit tests enforce format, coverage, and byte/char limits across all game files.

**Tech Stack:** Python 3, `unittest`, Markdown knowledge bases (`skills/anibon-world-identity/references/`, `anibon_wiki/wiki/games/`), Anibon local VLM pipeline (`lib/process/prompts.py`, `lib/process/knowledge/reader.py`).

**Spec:** User design directive from session `b0598277-f2e3-4fb8-a942-78360bb6596f` ("Visual Signature (`Art` + `HUD` + `Trap`) for every playable game in knowledge markdown / llm-wiki, highlighting distinctive artstyles such as Limbus Company").

## Global Constraints

- **Budget cap (`_WI_SNIPPET_LIMIT = 1800`):** Every `skills/anibon-world-identity/references/<Game>.md` file MUST contain its complete `> **Visual Signature:**` line **before the first `\n---` separator** AND the end of that line MUST fall at character index `<= 1800` from the start of the file.
- **Wiki budget cap:** Every playable game page in `anibon_wiki/wiki/games/<slug>.md` MUST place `> **Visual Signature:**` right after its `# Title` / intro block so its end index is `<= 1800` characters (including YAML frontmatter, because `_format_reference_snippet` slices raw `text[:1800]`).
- **Fixed single-line format:** `> **Visual Signature:** **Art:** <concise visual artstyle/rendering/palette/camera> | **HUD:** <distinctive UI/bars/lanes/buttons> | **Trap:** <visual lookalike game(s) + differentiating cue>` (~150–280 chars; never multi-line).
- **Zero entity-glossary pollution:** `parse_markdown_entities()` in `lib/process/knowledge/reader.py` MUST NOT emit `Visual Signature`, `Art`, `HUD`, or `Trap` keys into `entity_glossary.json`.
- **Clean Code & file size limits:** New Python files `< 200` lines; functions `<= 20` lines; no duplicate path-discovery logic (reuse `common.resources.plugin_root()` and standard directory layouts).
- **Explicit non-game exemptions:** Non-game files in `skills/anibon-world-identity/references/` (`Bleach.md`, `Godzilla_Minus_Zero.md`, `Golden_Joystick_Awards_2026.md`, `Japan_Event_Convention.md`, `MAPPA_Studio.md`, `Ramayana_Indian_Cinema.md`, `Thai_Book_Fair_Convention.md`, `Thailand_Game_Show_2026.md`, `The_Game_Awards_2026.md`, `Tokusatsu_Project_RED.md`, `miHoYo_Connected_Lore.md`, `INDEX.md`, `FGO and DATA/*.md`, `Yu-Gi-Oh DATA/*.md`) and `anibon_wiki/wiki/games/variety-and-indie-games.md` must be listed in an explicit `NON_GAME_EXEMPTIONS` set in the validator rather than silently ignored, so any newly added playable game missing `Visual Signature` fails CI.

## Review Focus

- **Over-budget tight headers (`Fate_Grand_Order.md` at 1793 pre-`---`, `Arknights_Endfield.md` at 1671, `Yu_Gi_Oh.md` at 1662, `Fire_Emblem_Three_Houses.md` at 1625, plus wiki pages with 150–250 char YAML frontmatter):** Inserting 240 chars blindly pushes `Fate_Grand_Order.md` / tight headers past 1800 chars, silently truncating the bottom of the live patch block in Gemma 4 prompts -> Task 1 adds a hard `<= 1800` end-offset check on `> **Visual Signature:**` and full pre-`---` block length; Task 2 & Task 3 trim redundant prose where tight headers exceed 1800.
- **`parse_markdown_entities` key leak:** If someone later writes `- **Visual Signature:** ...` (bullet) instead of blockquote `> **Visual Signature:** ...`, regex line 151 in `reader.py` captures `"Visual Signature:"` into `entity_glossary.json` -> Task 1 adds `"visual signature"` (stripping trailing colons in `_is_entity_stopword`) and tests both blockquote and bullet forms.
- **Multi-line wrapping or missing `Art:` / `HUD:` / `Trap:` slots:** A freeform paragraph loses scannability for 12B VLM inference -> Task 1 parser validates all three labeled slots on one single `> **Visual Signature:**` line.
- **Wiki-only runtime games without a `references/` twin (`reverse-1999.md`, `uma-musume.md`, `chaotic-plartima.md`, `resonance-solstice.md`, `gta-6.md`, `cyberpunk.md`, `monster-hunter.md`, `roblox.md`, `the-sims.md`, `re9-marathon-mewgenics.md`):** `_resolve_wi_reference` resolves these from `anibon_wiki/wiki/games/` directly at runtime; omitting wiki pages leaves those 10 games blind -> Task 1 enumerates BOTH directories and Task 6 covers all 10 wiki-only games plus mirrors paired pages.
- **New game file added later without `Visual Signature`:** Unlisted files could slip through if a script hardcodes a positive allowlist instead of checking every `.md` minus explicit `NON_GAME_EXEMPTIONS` -> Task 1 tests fail on any unlisted unexempted `.md` file.

---

### Task 1: Validator, Entity-Stopword Guard, Skill Rule & Prompt Grounding

**Files:**
- Create: `skills/anibon-world-identity/scripts/audit_visual_signatures.py`
- Modify: `lib/process/knowledge/reader.py:35-44`
- Modify: `lib/process/prompts.py:625-645` (and multimodal prompt instruction block if separate; inspect lines 620–695 before editing)
- Modify: `skills/anibon-world-identity/SKILL.md:63-71`
- Test: `skills/anibon-timestamper-local/tests/test_visual_signatures.py`

**Interfaces:**
- Produces in `skills/anibon-world-identity/scripts/audit_visual_signatures.py`:
  - `NON_GAME_EXEMPTIONS: frozenset[str]` (exact filenames exempt from game Visual Signature check)
  - `VisualSignatureStatus` dataclass (`path: Path`, `ok: bool`, `reason: str`, `end_offset: int`, `header_len: int`)
  - `validate_visual_signature(path: Path, max_offset: int = 1800) -> VisualSignatureStatus`
  - `audit_all_knowledge_files(root: Path) -> list[VisualSignatureStatus]`
- Produces in `lib/process/knowledge/reader.py`:
  - Updated `ENTITY_STOPWORDS` / `_is_entity_stopword(val: str) -> bool` ignoring `"visual signature"` even with trailing `:`

- [ ] **Step 1: Inspect prompt visual-grounding block in `lib/process/prompts.py:600-710`**

Run `read_file` on `lib/process/prompts.py` lines 600–710 so exact visual instruction wording is preserved when adding `Visual Signature` matching guidance.

- [ ] **Step 2: Write failing tests in `skills/anibon-timestamper-local/tests/test_visual_signatures.py`**

```python
import unittest
from pathlib import Path
from process.knowledge.reader import parse_markdown_entities
import sys

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "anibon-world-identity" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
from audit_visual_signatures import audit_all_knowledge_files, validate_visual_signature  # noqa: E402


class TestVisualSignatures(unittest.TestCase):
    def test_validate_visual_signature_accepts_compact_line_within_1800_chars(self) -> None:
        ...

    def test_validate_visual_signature_rejects_missing_slots_or_over_1800_offset(self) -> None:
        ...

    def test_parse_markdown_entities_ignores_visual_signature_callout_and_bullet(self) -> None:
        md = (
            "# Limbus Company\n\n"
            "> **Visual Signature:** **Art:** Dark sepia noir 2D | **HUD:** Sin gauge | **Trap:** Not FGO\n"
            "- **Visual Signature:** **Art:** bullet form\n"
        )
        ents = parse_markdown_entities(md)
        self.assertNotIn("Visual Signature", ents)
        self.assertNotIn("Visual Signature:", ents)

    def test_all_playable_knowledge_files_have_valid_visual_signature(self) -> None:
        root = Path(__file__).resolve().parents[3]
        results = audit_all_knowledge_files(root)
        failures = [f"{r.path.name}: {r.reason}" for r in results if not r.ok]
        self.assertEqual(failures, [], f"Invalid/missing Visual Signatures:\n" + "\n".join(failures))
```

- [ ] **Step 3: Run test to verify it fails cleanly**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && PYTHONPATH=lib python3 -m unittest skills/anibon-timestamper-local/tests/test_visual_signatures.py`
Expected: `FAIL` / `ModuleNotFoundError: No module named 'audit_visual_signatures'`

- [ ] **Step 4: Implement `audit_visual_signatures.py`, stopword guard, prompt rule, and `SKILL.md` doc**

1. Create `skills/anibon-world-identity/scripts/audit_visual_signatures.py` (`< 140` lines, helpers `<= 20` lines):
   - Parse `> **Visual Signature:**` line requiring `**Art:**`, `**HUD:**`, and `**Trap:**` on a single line.
   - Verify signature end offset `<= 1800` chars from start of file and placed before the first `\n---` separator (ignoring leading YAML `---...---` frontmatter on wiki pages when finding section `\n---`, while measuring `end_offset` from byte/char index `0` of raw file to match `_format_reference_snippet`!).
   - Scan top-level `skills/anibon-world-identity/references/*.md` (excluding `NON_GAME_EXEMPTIONS`) AND `anibon_wiki/wiki/games/*.md` (excluding `variety-and-indie-games.md`).
   - Support `--json` / exit code `1` on failure when run as CLI.
2. In `lib/process/knowledge/reader.py`: normalize `v = val.strip().rstrip(":").lower()` in `_is_entity_stopword` and add `"visual signature"` to `ENTITY_STOPWORDS`.
3. In `lib/process/prompts.py`: add one concise rule line near `world_identity_section` instructing the model to verify `Visual Signature` (`Art`, `HUD`, `Trap`) in `WORLD IDENTITY REFERENCE` against storyboard screenshots before naming a game.
4. In `skills/anibon-world-identity/SKILL.md`: document the `> **Visual Signature:** **Art:** ... | **HUD:** ... | **Trap:** ...` contract inside bullet #4 (`Top-1800-Char Live Patch Snapshot Contract`).

- [ ] **Step 5: Run reader, prompt, and structure tests to verify Task 1 code & guardrails pass**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && PYTHONPATH=lib python3 -m unittest skills/anibon-timestamper-local/tests/test_visual_signatures.py -k "not test_all_playable" skills/anibon-timestamper-local/tests/test_knowledge_reader.py skills/anibon-timestamper-local/tests/test_prompts.py tests/test_skill_structure.py`
Expected: `OK` (while `test_all_playable_knowledge_files_have_valid_visual_signature` stays red until Tasks 2–6 populate all game files)

- [ ] **Step 6: Commit Task 1**

```bash
git add skills/anibon-world-identity/scripts/audit_visual_signatures.py \
        lib/process/knowledge/reader.py \
        lib/process/prompts.py \
        skills/anibon-world-identity/SKILL.md \
        skills/anibon-timestamper-local/tests/test_visual_signatures.py
git commit -m "feat(world-identity): add Visual Signature contract, validator, and glossary guard"
```

---

### Task 2: Visual Signatures — HoYoverse, Kuro & 3D Anime Action/RPG Batch (9 Files)

**Files:**
- Modify (top-of-file above `\n---`):
  - `skills/anibon-world-identity/references/Genshin_Impact.md`
  - `skills/anibon-world-identity/references/Honkai_Star_Rail.md`
  - `skills/anibon-world-identity/references/Zenless_Zone_Zero.md`
  - `skills/anibon-world-identity/references/Honkai_Impact_3.md`
  - `skills/anibon-world-identity/references/Honkai_Impact_3_Part2.md`
  - `skills/anibon-world-identity/references/Wuthering_Waves.md`
  - `skills/anibon-world-identity/references/Arknights_Endfield.md` (tighten header 1-2 lines if needed so pre-`---` stays `<= 1800`)
  - `skills/anibon-world-identity/references/Azur_Promilia.md`
  - `skills/anibon-world-identity/references/Homura_Hime.md`

**Interfaces:**
- Consumes: `validate_visual_signature` from `skills/anibon-world-identity/scripts/audit_visual_signatures.py`
- Produces: Valid single-line `> **Visual Signature:**` within char `<= 1800` in all 9 files

- [ ] **Step 1: Read lines 1–35 of all 9 target files and draft distinguishing `Art | HUD | Trap` lines**

Highlight distinctive style cues (e.g. *ZZZ* urban CRT/comic pop-shading + top-left Decibel/HP + Bangboo chain; *HSR* 3D anime turn-based bottom-right skill points + top-left Turn Action Order bar; *Wuthering Waves* muted painterly post-apocalyptic palette + bottom-center Forte Circuit gauge; *Endfield* industrial Talos-II factory + 4-operator squad AI bars; *Homura Hime* bright cel-shaded bullet-hell 3D hack-and-slash).

- [ ] **Step 2: Insert `> **Visual Signature:**` before `\n---` in each of the 9 files**

If `Arknights_Endfield.md` (`1671` chars pre-`---`) exceeds `1800` after insertion, trim verbose filler words in its header without deleting patch/entity facts.

- [ ] **Step 3: Validate batch with `audit_visual_signatures.py` & `test_knowledge_reader.py`**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py --files skills/anibon-world-identity/references/{Genshin_Impact,Honkai_Star_Rail,Zenless_Zone_Zero,Honkai_Impact_3,Honkai_Impact_3_Part2,Wuthering_Waves,Arknights_Endfield,Azur_Promilia,Homura_Hime}.md`
Expected: `9/9 PASS`, all `end_offset <= 1800`

- [ ] **Step 4: Commit Task 2**

```bash
git add skills/anibon-world-identity/references/{Genshin_Impact,Honkai_Star_Rail,Zenless_Zone_Zero,Honkai_Impact_3,Honkai_Impact_3_Part2,Wuthering_Waves,Arknights_Endfield,Azur_Promilia,Homura_Hime}.md
git commit -m "docs(world-identity): add Visual Signatures for HoYoverse/Kuro/3D action games"
```

---

### Task 3: Visual Signatures — Card, Turn-Based, Gacha & Tactics Batch (11 Files)

**Files:**
- Modify (top-of-file above `\n---`):
  - `skills/anibon-world-identity/references/Fate_Grand_Order.md` (currently `1793` chars pre-`---` — tighten header prose ~260 chars so `## 🔥 สถานะแพตช์ล่าสุด` + `Visual Signature` fit cleanly `<= 1800`)
  - `skills/anibon-world-identity/references/Limbus_Company.md` (currently `1541` chars — keep `<= 1800`, emphasize dark gritty Project Moon sepia/ink noir artstyle, Sin E.G.O icons, Schemacraft 5-card reward screen ≠ FGO/Reverse: 1999)
  - `skills/anibon-world-identity/references/Heaven_Burns_Red.md`
  - `skills/anibon-world-identity/references/Digimon_Alysion.md` (emphasize digital TCG Memory Gauge 10-0-10 + Breeding Egg area + vertical Security stack ≠ FGO/Yu-Gi-Oh!)
  - `skills/anibon-world-identity/references/Yu_Gi_Oh.md` (currently `1662` chars — keep `<= 1800`, emphasize 5×2 angled cyan Duel Field zones + LP counters + card pack opening ≠ Digimon Alysion)
  - `skills/anibon-world-identity/references/Arknights.md`
  - `skills/anibon-world-identity/references/Blue_Archive.md`
  - `skills/anibon-world-identity/references/Nikke.md`
  - `skills/anibon-world-identity/references/Chaos_Zero_Nightmare.md`
  - `skills/anibon-world-identity/references/Fire_Emblem_Three_Houses.md` (currently `1625` chars — trim if needed to keep `<= 1800`)
  - `skills/anibon-world-identity/references/Fire_Emblem_Fortunes_Weave.md`

**Interfaces:**
- Consumes: `validate_visual_signature`
- Produces: Valid single-line `> **Visual Signature:**` within char `<= 1800` in all 11 files

- [ ] **Step 1: Read top 30 lines of all 11 files and compress tight headers (`Fate_Grand_Order.md`, `Limbus_Company.md`, `Yu_Gi_Oh.md`, `Fire_Emblem_Three_Houses.md`)**

Preserve all canonical patch/ASR terms while removing redundant lead-in boilerplate above `\n---` so each file has `>= 250` chars headroom before `1800`.

- [ ] **Step 2: Add crisp `> **Visual Signature:**` lines highlighting distinctive artstyles and HUD traps**

Specifically contrast: `Digimon Alysion` vs `Yu-Gi-Oh! Master Duel` vs `Fate/Grand Order`, and `Limbus Company` (dark sepia/black ink painterly sprites + chaining coins / Schemacraft 5-card draft) vs `Chaos Zero Nightmare` vs `Heaven Burns Red`.

- [ ] **Step 3: Validate batch**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py --files skills/anibon-world-identity/references/{Fate_Grand_Order,Limbus_Company,Heaven_Burns_Red,Digimon_Alysion,Yu_Gi_Oh,Arknights,Blue_Archive,Nikke,Chaos_Zero_Nightmare,Fire_Emblem_Three_Houses,Fire_Emblem_Fortunes_Weave}.md`
Expected: `11/11 PASS`, all `end_offset <= 1800`

- [ ] **Step 4: Commit Task 3**

```bash
git add skills/anibon-world-identity/references/{Fate_Grand_Order,Limbus_Company,Heaven_Burns_Red,Digimon_Alysion,Yu_Gi_Oh,Arknights,Blue_Archive,Nikke,Chaos_Zero_Nightmare,Fire_Emblem_Three_Houses,Fire_Emblem_Fortunes_Weave}.md
git commit -m "docs(world-identity): add Visual Signatures for card/turn-based/tactics games"
```

---

### Task 4: Visual Signatures — Pokémon, Nintendo, Action/Souls & MOBA Batch (12 Files)

**Files:**
- Modify (top-of-file above `\n---`):
  - `skills/anibon-world-identity/references/Pokemon_Names.md`
  - `skills/anibon-world-identity/references/Pokemon_PvP.md`
  - `skills/anibon-world-identity/references/Pokemon_Radical_Red.md`
  - `skills/anibon-world-identity/references/Zelda_Breath_of_the_Wild.md`
  - `skills/anibon-world-identity/references/Deadlock.md`
  - `skills/anibon-world-identity/references/Eternal_Return.md`
  - `skills/anibon-world-identity/references/Phantom_Blade_Zero.md`
  - `skills/anibon-world-identity/references/Sekiro_Shadows_Die_Twice.md`
  - `skills/anibon-world-identity/references/Dinoblade.md`
  - `skills/anibon-world-identity/references/Burning_Sword_Death_Sun.md`
  - `skills/anibon-world-identity/references/Valor_Mortis.md`
  - `skills/anibon-world-identity/references/Annihilated.md`

**Interfaces:**
- Consumes: `validate_visual_signature`
- Produces: Valid single-line `> **Visual Signature:**` within char `<= 1800` in all 12 files

- [ ] **Step 1: Read top 30 lines of all 12 files**

Inspect art/UI notes already present in `Deadlock.md`, `Phantom_Blade_Zero.md`, `Pokemon_PvP.md` (Showdown vs console vs Champions/ROM hack `Radical Red`).

- [ ] **Step 2: Add concise `> **Visual Signature:**` lines above `\n---` in all 12 files**

Distinguish pixel GBA/sprite `Pokemon_Radical_Red` vs 3D/Showdown browser `Pokemon_PvP`, wuxia rain/ink-wash fast parry `Phantom_Blade_Zero` vs Sengoku `Sekiro` posture bar vs stylized 1940s noir occult `Deadlock` vs top-down MOBA `Eternal_Return`.

- [ ] **Step 3: Validate batch**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py --files skills/anibon-world-identity/references/{Pokemon_Names,Pokemon_PvP,Pokemon_Radical_Red,Zelda_Breath_of_the_Wild,Deadlock,Eternal_Return,Phantom_Blade_Zero,Sekiro_Shadows_Die_Twice,Dinoblade,Burning_Sword_Death_Sun,Valor_Mortis,Annihilated}.md`
Expected: `12/12 PASS`, all `end_offset <= 1800`

- [ ] **Step 4: Commit Task 4**

```bash
git add skills/anibon-world-identity/references/{Pokemon_Names,Pokemon_PvP,Pokemon_Radical_Red,Zelda_Breath_of_the_Wild,Deadlock,Eternal_Return,Phantom_Blade_Zero,Sekiro_Shadows_Die_Twice,Dinoblade,Burning_Sword_Death_Sun,Valor_Mortis,Annihilated}.md
git commit -m "docs(world-identity): add Visual Signatures for Pokemon/Nintendo/Action/MOBA games"
```

---

### Task 5: Visual Signatures — Strategy, Minecraft & Indie/Sim Batch (9 Files)

**Files:**
- Modify (top-of-file above `\n---`):
  - `skills/anibon-world-identity/references/Loop_Hero.md`
  - `skills/anibon-world-identity/references/Minecraft.md`
  - `skills/anibon-world-identity/references/Minecraft_Cisco.md`
  - `skills/anibon-world-identity/references/Heartopia.md`
  - `skills/anibon-world-identity/references/Family_Time.md`
  - `skills/anibon-world-identity/references/One_in_8_Billion_Life_Sim.md`
  - `skills/anibon-world-identity/references/PC_Store_Together.md`
  - `skills/anibon-world-identity/references/The_Great_Villainess_Strategy_of_Lily.md`
  - `skills/anibon-world-identity/references/Trees_Hate_You.md`

**Interfaces:**
- Consumes: `validate_visual_signature`
- Produces: Valid single-line `> **Visual Signature:**` within char `<= 1800` in all 9 files (41/41 `WI_REFS` complete)

- [ ] **Step 1: Read top 30 lines of all 9 files**

Note tight header lengths on `Loop_Hero.md` (`1327`), `The_Great_Villainess_Strategy_of_Lily.md` (`1192`), and `Family_Time.md` (`1165`) — ensure `\n---` separator exists if missing (`The_Great_Villainess_Strategy_of_Lily.md`, `Heaven_Burns_Red.md` need `\n---` below header block!).

- [ ] **Step 2: Add concise `> **Visual Signature:**` lines above `\n---` in all 9 files**

Emphasize distinctive artstyles: `Loop_Hero` dark retro CRT pixel art + top-right tile deck/equipment grid; `Minecraft` vs `Minecraft_Cisco` modded RPG spellbars/relic HUD & fantasy bosses; `The_Great_Villainess_Strategy_of_Lily` anime cel-shaded hex/route war-map strategy; `Trees_Hate_You` / `Heartopia` cozy 3D pastel sim.

- [ ] **Step 3: Validate all 41 playable files in `skills/anibon-world-identity/references/`**

Run: `cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py --scope references`
Expected: `41/41 playable game refs PASS`

- [ ] **Step 4: Commit Task 5**

```bash
git add skills/anibon-world-identity/references/{Loop_Hero,Minecraft,Minecraft_Cisco,Heartopia,Family_Time,One_in_8_Billion_Life_Sim,PC_Store_Together,The_Great_Villainess_Strategy_of_Lily,Trees_Hate_You}.md
git commit -m "docs(world-identity): add Visual Signatures for strategy/Minecraft/indie games"
```

---

### Task 6: Visual Signatures — `anibon_wiki/wiki/games/*.md` (10 Wiki-Only + 20 Paired Pages) & Full Gate Verification

**Files:**
- Modify (place `> **Visual Signature:**` immediately under `# <Game Title>` / before char `1800` of raw file):
  - **10 Wiki-only runtime files (priority):** `anibon_wiki/wiki/games/{chaotic-plartima,cyberpunk,gta-6,monster-hunter,re9-marathon-mewgenics,resonance-solstice,reverse-1999,roblox,the-sims,uma-musume}.md`
  - **20 Paired wiki game files (mirror `WI_REFS` signatures cleanly for Obsidian/LLM-wiki & fallback lookup):** `anibon_wiki/wiki/games/{arknights,azur-promilia,blue-archive,chaos-zero-nightmare,deadlock,digimon-alysion,fate-grand-order,fire-emblem,genshin-impact,heartopia,honkai-star-rail,limbus-company,minecraft,nikke,phantom-blade-zero,pokemon,sekiro,wuthering-waves,zelda,zenless-zone-zero}.md`
  - (Skip `variety-and-indie-games.md` per `NON_GAME_EXEMPTIONS`)

**Interfaces:**
- Consumes: `audit_visual_signatures.py` and existing `references/*.md` signatures for paired slugs
- Produces: 100% pass on `test_visual_signatures.py` across ALL playable game knowledge files in repo

- [ ] **Step 1: Read lines 1–20 of the 10 wiki-only game pages**

Inspect distinctive visual traits — e.g. `reverse-1999.md` (vintage painterly 20th-century British film / Live2D card battle), `uma-musume.md` (bright 3D anime horse-girl training menus + oval racecourse HUD), `resonance-solstice.md` (anime train/card RPG), `cyberpunk.md` (first-person neon Night City HUD + mini-map), `roblox.md`, `the-sims.md`, `monster-hunter.md`, `chaotic-plartima.md`.

- [ ] **Step 2: Add `> **Visual Signature:**` to the 10 wiki-only pages and sync the 20 paired wiki pages**

Ensure each line ends at raw offset `<= 1800` chars (accounting for YAML frontmatter length). Mirror concise wording from Task 2–5 on paired pages (`limbus-company.md`, `digimon-alysion.md`, `fate-grand-order.md`, etc.).

- [ ] **Step 3: Run full `audit_visual_signatures.py` + unittest suites**

Run:
```bash
cd /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis && \
  python3 skills/anibon-world-identity/scripts/audit_visual_signatures.py && \
  PYTHONPATH=lib python3 -m unittest \
    skills/anibon-timestamper-local/tests/test_visual_signatures.py \
    skills/anibon-timestamper-local/tests/test_knowledge_reader.py \
    skills/anibon-timestamper-local/tests/test_prompts.py \
    skills/anibon-timestamper-local/tests/test_signal_detector.py \
    tests/test_skill_structure.py
```
Expected: All `71` playable files (`41` `references/*.md` + `30` `anibon_wiki/wiki/games/*.md`) PASS `audit_visual_signatures.py` AND all `unittest` suites exit `0` (`OK`).

- [ ] **Step 4: Commit Task 6**

```bash
git add anibon_wiki/wiki/games/*.md
git commit -m "docs(wiki): add Visual Signatures across all wiki game pages"
```
