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

    def test_parses_cards_and_version_tables_and_skips_metadata_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            (refs / "Wuthering_Waves.md").write_text(
                "# Wuthering Waves\n\n"
                "## สถานะแพตช์ล่าสุด (Current Live Patch)\n"
                "- **Patch:** 3.8\n"
                "- **Note:** Active banner.\n\n"
                "| รายการ | รายละเอียด |\n| :--- | :--- |\n"
                "| **ชื่อเกม** | Wuthering Waves |\n\n"
                "| เวอร์ชัน | ตัวละคร | ธาตุ |\n| :---: | :--- | :---: |\n"
                "| **3.8** | **Chisa (ชิสะ)** | Havoc |\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            store = WorldIdentityStore(db_path)
            out = store.match_transcript("วันนี้เล่น ชิสะ ครับ")
            self.assertIn("Chisa", out)
            self.assertNotIn("สถานะแพตช์ล่าสุด", out)
            self.assertNotIn("ชื่อเกม", out)

    def test_incremental_update_purges_old_entity_from_fts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            f = refs / "game.md"
            f.write_text(
                "---\nfranchise: TestGame\ndomain: game\n---\n\n"
                "## OldBoss\n- **aliases:** OldBoss\n- **identity:** First boss.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            f.write_text(
                "---\nfranchise: TestGame\ndomain: game\n---\n\n"
                "## NewBoss\n- **aliases:** NewBoss\n- **identity:** Second boss.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path)
            store = WorldIdentityStore(db_path)
            self.assertEqual(store.match_transcript("OldBoss"), "")
            self.assertIn("NewBoss", store.match_transcript("NewBoss"))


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

    def test_4char_ascii_thai_marks_stopwords_and_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            (refs / "traps.md").write_text(
                "---\nfranchise: TestFranchise\ndomain: game\n---\n\n"
                "## Ines\n- **aliases:** Ines, ริโอ้\n- **type:** Guard\n- **identity:** All new game unit.\n\n"
                "## Ashe\n- **aliases:** Ashe\n- **type:** Archer\n- **identity:** Frost archer.\n\n"
                "## DuplicateRow\n- **aliases:** DupUnit\n- **type:** Unit\n- **identity:** Row 1.\n\n"
                "## DuplicateRow\n- **aliases:** DupUnit\n- **type:** Unit\n- **identity:** Row 2.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            store = WorldIdentityStore(db_path)

            # 4-char ASCII must not match inside words; Thai with tone mark (ริโอ้ = 3 base chars) must not match inside 'คาริโอ้'
            self.assertEqual(store.match_transcript("this business crashed คาริโอ้"), "")
            # Common English stopwords must not trigger FTS5 false hits
            self.assertEqual(store.match_transcript("the game is all new and good for you"), "")
            # Duplicate entity rows must be deduplicated
            dup_out = store.match_transcript("DupUnit")
            self.assertEqual(dup_out.count("DuplicateRow"), 1)
            # Single-card max_chars clipping must never exceed max_chars
            clipped = store.match_transcript("Ines", max_chars=60)
            self.assertLessEqual(len(clipped), 60)

    def test_10k_entities_performance_targets(self):
        import time

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            for f_idx in range(200):
                cards = [f"---\nfranchise: Franchise{f_idx}\ndomain: game\n---\n"]
                for e_idx in range(50):
                    cards.append(
                        f"## Hero_{f_idx}_{e_idx}\n"
                        f"- **aliases:** Alias_{f_idx}_{e_idx}, ฮีโร่_{f_idx}_{e_idx}\n"
                        f"- **type:** Unit\n"
                        f"- **identity:** Synthetic benchmark unit {f_idx}-{e_idx}.\n"
                    )
                (refs / f"franchise_{f_idx:03d}.md").write_text("\n".join(cards), encoding="utf-8")

            t0 = time.perf_counter()
            stats = build_bundle(refs, db_path, rebuild=True)
            full_sec = time.perf_counter() - t0
            self.assertEqual(stats["entities_total"], 10000)
            self.assertLess(full_sec, 3.0)

            target_file = refs / "franchise_000.md"
            target_file.write_text(target_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            t1 = time.perf_counter()
            inc_stats = build_bundle(refs, db_path)
            inc_sec = time.perf_counter() - t1
            self.assertEqual(inc_stats["files_indexed"], 1)
            self.assertLess(inc_sec, 0.25)

            store = WorldIdentityStore(db_path)
            t2 = time.perf_counter()
            out = store.match_transcript("วันนี้เล่น ฮีโร่_199_49 และ Hero_150_25")
            lookup_sec = time.perf_counter() - t2
            self.assertIn("Hero_199_49", out)
            self.assertLess(lookup_sec, 0.05)
