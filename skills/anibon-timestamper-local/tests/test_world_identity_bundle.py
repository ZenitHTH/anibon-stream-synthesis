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
