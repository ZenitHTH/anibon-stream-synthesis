import sys
import tempfile
import unittest
from pathlib import Path

from process.knowledge.reader import parse_markdown_entities
from process.prompts import _format_reference_snippet, build_recursive_prompt

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "anibon-world-identity" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
from audit_visual_signatures import (  # noqa: E402
    NON_GAME_EXEMPTIONS,
    audit_all_knowledge_files,
    validate_visual_signature,
)


class TestVisualSignatures(unittest.TestCase):
    def test_validate_visual_signature_accepts_compact_line_within_1800_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            refs = Path(tmp) / "references"
            refs.mkdir()
            p = refs / "Sample_Game.md"
            p.write_text(
                "# Sample Game\n\n"
                "> **Visual Signature:** **Art:** Cel-shaded anime 3D | **HUD:** Bottom skill bar | **Trap:** Not Genshin\n\n"
                "---\n\n"
                "## Details\n",
                encoding="utf-8",
            )
            status = validate_visual_signature(p)
            self.assertTrue(status.ok, status.reason)
            self.assertLessEqual(status.end_offset, 1800)
            self.assertGreater(status.header_len, status.end_offset)

    def test_validate_visual_signature_rejects_missing_slots_or_over_1800_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            refs = Path(tmp) / "references"
            refs.mkdir()

            missing_trap = refs / "Missing_Trap.md"
            missing_trap.write_text(
                "# Game\n\n> **Visual Signature:** **Art:** 2D pixel | **HUD:** Top HP\n\n---\n",
                encoding="utf-8",
            )
            self.assertFalse(validate_visual_signature(missing_trap).ok)

            multiline = refs / "Multiline.md"
            multiline.write_text(
                "# Game\n\n> **Visual Signature:** **Art:** 2D pixel\n> | **HUD:** Top HP | **Trap:** Not X\n\n---\n",
                encoding="utf-8",
            )
            self.assertFalse(validate_visual_signature(multiline).ok)

            after_sep = refs / "After_Sep.md"
            after_sep.write_text(
                "# Game\n\n---\n\n> **Visual Signature:** **Art:** 2D | **HUD:** HP | **Trap:** X\n",
                encoding="utf-8",
            )
            self.assertFalse(validate_visual_signature(after_sep).ok)

            over_budget = refs / "Over_Budget.md"
            over_budget.write_text(
                "# Game\n\n" + ("x" * 1780) + "\n> **Visual Signature:** **Art:** 2D | **HUD:** HP | **Trap:** X\n\n---\n",
                encoding="utf-8",
            )
            self.assertFalse(validate_visual_signature(over_budget).ok)

            no_sep = refs / "No_Sep.md"
            no_sep.write_text(
                "# Game\n\n> **Visual Signature:** **Art:** 2D | **HUD:** HP | **Trap:** X\n",
                encoding="utf-8",
            )
            self.assertFalse(validate_visual_signature(no_sep).ok)

    def test_large_yaml_frontmatter_stripped_for_snippet_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wiki = Path(tmp) / "games"
            wiki.mkdir()
            sources = ", ".join(f'"[[stream-{i:04d}]]"' for i in range(150))
            frontmatter = f'---\ntitle: "Large Frontmatter Game"\nsources: [{sources}]\n---\n\n'
            self.assertGreater(len(frontmatter), 2000)

            sig = "> **Visual Signature:** **Art:** Dark sepia noir 2D | **HUD:** Sin gauge | **Trap:** Not FGO"
            p = wiki / "large-fm.md"
            p.write_text(f"{frontmatter}# Large Frontmatter Game\n\n{sig}\n\n## Overview\nBody text.\n", encoding="utf-8")

            status = validate_visual_signature(p)
            self.assertTrue(status.ok, status.reason)
            self.assertLessEqual(status.end_offset, 1800)

            snippet = _format_reference_snippet(p, wiki, 1800)
            self.assertIn("**Visual Signature:**", snippet)
            self.assertNotIn("sources: [", snippet)

    def test_parse_markdown_entities_ignores_visual_signature_callout_and_bullet(self) -> None:
        md = (
            "# Limbus Company\n\n"
            "> **Visual Signature:** **Art:** Dark sepia noir 2D | **HUD:** Sin gauge | **Trap:** Not FGO\n"
            "- **Visual Signature:** **Art:** bullet form | **HUD:** Sin | **Trap:** None\n"
        )
        ents = parse_markdown_entities(md)
        for bad in ("Visual Signature", "Visual Signature:", "Art", "HUD", "Trap"):
            self.assertNotIn(bad, ents)

    def test_recursive_prompt_instructs_visual_signature_verification(self) -> None:
        chunk = {"_idx": 1, "items": [{"timestamp": "00:05:00", "start": 300.0, "text": "ลองเกมใหม่"}]}
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="Gaming",
            rolling_summary="Playing",
            world_identity_ref="## WORLD IDENTITY REFERENCE: Limbus_Company\n> **Visual Signature:** **Art:** Sepia | **HUD:** Sin | **Trap:** FGO",
            keyframes=[("00:05:10", Path("frame.jpg"), "AA==")],
        )
        for token in ("Visual Signature", "Art", "HUD", "Trap", "storyboard"):
            self.assertIn(token, prompt)

    def test_non_game_exemptions_explicit(self) -> None:
        self.assertIn("variety-and-indie-games.md", NON_GAME_EXEMPTIONS)
        self.assertIn("INDEX.md", NON_GAME_EXEMPTIONS)
        self.assertIn("Bleach.md", NON_GAME_EXEMPTIONS)

    def test_all_playable_knowledge_files_have_valid_visual_signature(self) -> None:
        root = Path(__file__).resolve().parents[3]
        results = audit_all_knowledge_files(root)
        failures = [f"{r.path.name}: {r.reason}" for r in results if not r.ok]
        self.assertEqual(failures, [], "Invalid/missing Visual Signatures:\n" + "\n".join(failures))
