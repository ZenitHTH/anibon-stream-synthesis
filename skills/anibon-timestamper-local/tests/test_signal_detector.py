import json
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
_LIB = Path(__file__).resolve().parent.parent.parent.parent / "lib"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from signal_detector import detect_signals_for_chunks, extract_metadata_signals, discover_reference_games


class TestSignalDetector(unittest.TestCase):
    def test_detect_signals_preserves_specific_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            chunks_dir = tmp_path / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "chunk_00.txt").write_text("ปู่บอทเล่น Chaos Zero Nightmare เล่นเกม สนุกมาก", encoding="utf-8")
            signals = detect_signals_for_chunks(tmp_path)
            self.assertIn("chunk_00", signals)
            files = [w["file"] for w in signals["chunk_00"]["weighted_files"]]
            self.assertTrue(any("chaos_zero_nightmare" in f.lower() for f in files))

    def test_detect_signals_prioritizes_specific_game_over_stream_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            chunks_dir = tmp_path / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "chunk_00.txt").write_text("เล่นเกม เล่นเกม เล่นเกม เล่นเกม Chaos Zero Nightmare", encoding="utf-8")
            signals = detect_signals_for_chunks(tmp_path)
            self.assertIn("chunk_00", signals)
            best = signals["chunk_00"]["best_file"]
            self.assertIsNotNone(best)
            self.assertIn("chaos_zero_nightmare", best.lower())

    def test_extract_metadata_signals_from_info_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            info_file = tmp_path / "info.json"
            info_file.write_text(json.dumps({
                "title": "สตรีมเล่น Deadlock กับเพื่อนๆ และเปิดตู้ CZN",
                "description": "วันนี้มาลุย Deadlock ยาวๆ และรีวิว Chaos Zero Nightmare",
                "tags": ["Deadlock", "CZN", "Gaming"]
            }, ensure_ascii=False), encoding="utf-8")

            signals = extract_metadata_signals(tmp_path)
            self.assertIn("deadlock", signals)
            self.assertIn("czn", signals)

    def test_discover_reference_games_from_markdown_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            refs = tmp_path / "references"
            refs.mkdir()
            (refs / "Deadlock.md").write_text("# Deadlock\n", encoding="utf-8")
            (refs / "Sekiro_Shadows_Die_Twice.md").write_text("# Sekiro\n", encoding="utf-8")

            discovered = discover_reference_games(refs)
            self.assertIn("deadlock", discovered)
            self.assertIn("sekiro", discovered)

    def test_filter_standing_gaming_words_strips_dupe_codes_and_generic_terms(self):
        from signal_detector import filter_standing_gaming_words
        raw = "เปิดกาชา ตัวใหม่ C5 E6 S1 บอส ดาเมจ รอซึวสึ พเนอร์ โอเมก้าโค้ด"
        filtered, standing = filter_standing_gaming_words(raw)
        self.assertIn("c5", standing)
        self.assertIn("e6", standing)
        self.assertIn("s1", standing)
        self.assertNotIn(" c5 ", f" {filtered} ")
        self.assertNotIn(" e6 ", f" {filtered} ")
        self.assertIn("รอซึวสึ", filtered)
        self.assertIn("พเนอร์", filtered)
        self.assertIn("โอเมก้าโค้ด", filtered)

    def test_discover_reference_games_registers_special_words_and_blocks_common_character_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            refs = Path(tmp) / "references"
            refs.mkdir()
            for fn in ("Blue_Archive.md", "Chaos_Zero_Nightmare.md", "Wuthering_Waves.md", "Zenless_Zone_Zero.md", "Eternal_Return.md", "Thai_Book_Fair_Convention.md"):
                (refs / fn).write_text(f"# {fn}\n", encoding="utf-8")

            discovered = discover_reference_games(refs)
            for blocked in ("blue", "thai", "parry", "solo", "เกลือ", "yuki", "ยูกิ", "rin", "ริน", "mika", "มิกะ", "hoshino", "shiroko", "arona", "lucy", "alice", "yvonne", "kuro", "emma", "chizuru"):
                self.assertNotIn(blocked, discovered)
            for czn_kw in ("เคอส", "รอซึวสึ", "พเนอร์", "memory fragment", "โอเมก้าโค้ด", "เซรนิว"):
                self.assertIn("chaos_zero_nightmare", discovered[czn_kw].lower())
            self.assertIn("wuthering_waves", discovered["jinhsi"].lower())
            self.assertIn("zenless_zone_zero", discovered["bangboo"].lower())
            self.assertIn("blue_archive", discovered["kivotos"].lower())

    def test_chaining_weight_ignores_common_japanese_names_and_standing_dupe_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "info.json").write_text(json.dumps({
                "title": "1 ปีแล้ว ของ ฝันร้าย",
                "description": "เล่น Chaos Zero Nightmare",
                "tags": ["CZN"]
            }, ensure_ascii=False), encoding="utf-8")
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("สวัสดีครับ วันนี้มาเล่น Chaos Zero Nightmare ครบรอบ 1 ปี", encoding="utf-8")
            (chunks / "chunk_01.txt").write_text("เปิดกาชา ได้ยูกิ E3 ได้ริน ได้มิกะ C5 E6 S1 เกลือมาก ตีบอส", encoding="utf-8")
            (chunks / "chunk_02.txt").write_text("อัปเกรดพเนอร์ รอซึวสึ โอเมก้าโค้ด เมมโมรี่แฟรกเมนต์", encoding="utf-8")

            signals = detect_signals_for_chunks(ws)
            self.assertIn("chaos_zero_nightmare", signals["chunk_01"]["best_file"].lower())
            self.assertNotIn("ยูกิ", signals["chunk_01"]["matched_keywords"])
            self.assertIn("e6", signals["chunk_01"]["standing_keywords"])
            self.assertIn("chaos_zero_nightmare", signals["chunk_02"]["best_file"].lower())
            self.assertIn("รอซึวสึ", signals["chunk_02"]["special_keywords"])
            self.assertGreater(signals["chunk_02"]["candidates"][0]["prob"], 0.85)

    def test_chaining_weight_switches_on_sustained_new_game_special_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("เล่น Chaos Zero Nightmare ตีบอส เคอส", encoding="utf-8")
            (chunks / "chunk_01.txt").write_text("เปลี่ยนเกมมาเล่น Deadlock กับ Vindicta และ Grey Talon ใน Deadlock", encoding="utf-8")
            (chunks / "chunk_02.txt").write_text("Deadlock ตานี้ Bebop เก็บไหวิญญาณสวยมาก เล่น Deadlock ยาวๆ", encoding="utf-8")

            signals = detect_signals_for_chunks(ws)
            self.assertIn("chaos_zero_nightmare", signals["chunk_00"]["best_file"].lower())
            self.assertIn("deadlock", signals["chunk_02"]["best_file"].lower())

    def test_detect_signals_ignores_stream_rule_docs_as_game_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "info.json").write_text(json.dumps({
                "title": "สตรีมพูดคุย อนิเมะ และเล่น CZN",
                "tags": ["anime", "อนิเมะ", "CZN"]
            }, ensure_ascii=False), encoding="utf-8")
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("สวัสดีครับ วันนี้มาเล่น Chaos Zero Nightmare", encoding="utf-8")
            signals = detect_signals_for_chunks(ws)
            for cand in signals["chunk_00"]["candidates"]:
                self.assertNotIn("phuboat-anime-talking-style", cand["file"].lower())
                self.assertNotIn("references/stream/", cand["file"].lower())

    def test_short_ascii_and_ego_do_not_misclassify_tokusatsu(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "Mission impossible Side Vision Ego อีโก้สูงมาก พูดถึงการ์ดเกมทั่วไป",
                encoding="utf-8",
            )
            (chunks / "chunk_01.txt").write_text(
                "เริ่มดูโอเมก้าฮอร์นตอนที่ 13 เอ็นคาคุ อิบารุ อีโมเกียร์ กาวาเรียน อุลตร้าแมนเทโอ",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            c0_files = [w["file"].lower() for w in signals["chunk_00"]["candidates"]]
            self.assertFalse(any("arknights_endfield" in f for f in c0_files))
            self.assertFalse(any("limbus_company" in f for f in c0_files))
            self.assertIn("tokusatsu_project_red", (signals["chunk_01"]["best_file"] or "").lower())

    def test_lily_blacklisted_in_stage1_and_new_toku_and_channel_signals(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "ลิลี่ ตัวใหม่ แต่พูดถึง Suoming Unspoken Rue และ New Federation ใน WuWa",
                encoding="utf-8",
            )
            (chunks / "chunk_01.txt").write_text(
                "มาดู Kamen Rider My-Th ต่อด้วย Xenolhu กับคุณนินุ คุยข่าว James Gunn และ Skydance",
                encoding="utf-8",
            )
            discovered = discover_reference_games()
            for blocked in ("lily", "ลิลี่", "anna", "แอนนา", "rebecca", "รีเบคก้า"):
                self.assertNotIn(blocked, discovered)

            signals = detect_signals_for_chunks(ws)
            self.assertIn("wuthering_waves", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertNotIn("ลิลี่", signals["chunk_00"]["matched_keywords"])
            c1_weighted = [w["file"].lower() for w in signals["chunk_01"]["weighted_files"]]
            self.assertTrue(any("channel-and-news-knowledge.md" in f for f in c1_weighted))
            self.assertNotIn("channel-and-news-knowledge", (signals["chunk_01"]["best_file"] or "").lower())
            self.assertTrue(any("tokusatsu_project_red" in f or "godzilla_minus_zero" in f for f in c1_weighted))

    def test_noisy_generic_thai_and_asr_tokens_blocked_in_stage1(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "โซล soul ชาวบ้าน villager รานะ ซิน ไม่รานะ ตีชาวบ้านเก็บโซลในฉาก",
                encoding="utf-8",
            )
            discovered = discover_reference_games()
            for noisy in ("soul", "โซล", "villager", "ชาวบ้าน", "rana", "รานะ", "hsin", "ซิน"):
                self.assertNotIn(noisy, discovered)
            signals = detect_signals_for_chunks(ws)
            self.assertIsNone(signals["chunk_00"]["best_file"])
            self.assertEqual(signals["chunk_00"]["candidates"], [])

    def test_thai_substring_and_homophone_routing_accuracy(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "อยากให้โคโรคูโมะกับทีมเฮโซ ชีชุนกลับมา", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "ภาพยนตร์มาโฮโย ราตรีจอมเวท มีภาคต่อแน่ๆ", encoding="utf-8"
            )
            (chunks / "chunk_02.txt").write_text(
                "Heaven Ber จะเพิ่ม Back Mode ของอาจารย์ไมดาจุนจบในบท 6", encoding="utf-8"
            )
            (chunks / "chunk_03.txt").write_text(
                "เปิด Digimon Alysion แล้วลงเววูฟ Imperial Drมอน ต่อด้วย Yu-Gi-Oh! Master Duel Exซอ",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            c0_files = [w["file"].lower() for w in signals["chunk_00"]["weighted_files"]]
            c1_files = [w["file"].lower() for w in signals["chunk_01"]["weighted_files"]]
            c2_files = [w["file"].lower() for w in signals["chunk_02"]["weighted_files"]]
            c3_files = [w["file"].lower() for w in signals["chunk_03"]["weighted_files"]]
            self.assertIn("limbus_company", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertFalse(any("deadlock" in f or "zelda" in f for f in c0_files))
            self.assertTrue(any("fate_grand_order" in f or "fgo-knowledge" in f for f in c1_files))
            self.assertFalse(any("honkai_star_rail" in f for f in c1_files))
            self.assertTrue(any("heaven_burns_red" in f for f in c2_files))
            self.assertTrue(any("digimon_alysion" in f for f in c3_files))
            self.assertTrue(any("ygo_cards" in f for f in c3_files))
            self.assertFalse(any("wuthering_waves" in f for f in c3_files))

    def test_all_knowledge_docs_registered_in_special_words_and_knowledge_json(self):
        from common.resources import plugin_root, resource_path
        from process.signals.constants import GAME_SPECIAL_WORDS
        root = plugin_root()
        refs = [p.name for p in (root / "skills/anibon-world-identity/references").glob("*.md") if p.name.upper() not in ("INDEX.MD", "README.MD")]
        stream_k = ["references/stream/" + p.name for p in (root / "references/stream").glob("*-knowledge.md")]
        all_docs = refs + stream_k
        missing_gsw = [d for d in all_docs if d not in GAME_SPECIAL_WORDS]
        kj = json.loads(Path(resource_path("knowledge.json")).read_text(encoding="utf-8"))["entries"]
        kj_files = {Path(v["file"]).name for v in kj.values() if isinstance(v, dict) and v.get("file")}
        missing_kj = [d for d in all_docs if Path(d).name not in kj_files]
        self.assertEqual(missing_gsw, [])
        self.assertEqual(missing_kj, [])

    def test_llm_wiki_games_and_entities_route_special_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("เปิด Roblox โรบล็อกซ์ เล่นกับผู้ชม", encoding="utf-8")
            (chunks / "chunk_01.txt").write_text("ดูตัวอย่าง GTA 6 จีทีเอ 6 และ สาวม้า Uma Musume", encoding="utf-8")
            (chunks / "chunk_02.txt").write_text("ชิสะ ตัวใหม่ WuWa และ ทาลูลาห์ แคสทอเรีย เซสซึ", encoding="utf-8")
            signals = detect_signals_for_chunks(ws)
            self.assertIn("roblox.md", (signals["chunk_00"]["best_file"] or "").lower())
            c1_files = [w["file"].lower() for w in signals["chunk_01"]["weighted_files"]]
            self.assertTrue(any("gta-6.md" in f for f in c1_files))
            self.assertTrue(any("uma-musume.md" in f for f in c1_files))
            c2_files = [w["file"].lower() for w in signals["chunk_02"]["weighted_files"]]
            self.assertTrue(any("wuthering_waves.md" in f for f in c2_files))
            self.assertTrue(any("arknights.md" in f for f in c2_files))
            self.assertTrue(any("fate_grand_order.md" in f for f in c2_files))
            self.assertTrue(any("tokusatsu_project_red.md" in f for f in c2_files))

    def test_candidates_carry_isolated_per_file_keywords(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("เปิด Roblox แล้วก็สลับไป Heaven Burns Red เลย", encoding="utf-8")
            signals = detect_signals_for_chunks(ws)
            cands = {Path(c["file"]).name: c["keywords"] for c in signals["chunk_00"]["candidates"]}
            self.assertIn("roblox.md", cands)
            self.assertIn("Heaven_Burns_Red.md", cands)
            self.assertNotIn("heaven burns red", [k.lower() for k in cands["roblox.md"]])
            self.assertNotIn("roblox", [k.lower() for k in cands["Heaven_Burns_Red.md"]])

    def test_pokopia_valor_mortis_and_new_references_route_accurately(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "สรุป Pokémon วันนี้มี expansion ของ โปโกเปีย แล้วก็ expansion โปโกเปีย นะครับ",
                encoding="utf-8",
            )
            (chunks / "chunk_01.txt").write_text(
                "ถ้าผิดหวังสุดคือ เ Mortis กับ Vortิ ที่พยายามทำเป็น First Person",
                encoding="utf-8",
            )
            (chunks / "chunk_02.txt").write_text(
                "ดูข่าว Kuro ทำเกมใหม่ Bernal BL แล้วก็ Petit Planet กับ MindsEye ฟ้องสตรีมเมอร์",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            self.assertIn("pokemon_pokopia", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertIn("valor_mortis", (signals["chunk_01"]["best_file"] or "").lower())
            c2_files = [w["file"].lower() for w in signals["chunk_02"]["weighted_files"]]
            self.assertTrue(any("burn_nor_blaze.md" in f for f in c2_files))
            self.assertTrue(any("petit_planet.md" in f for f in c2_files))
            self.assertTrue(any("mindseye.md" in f for f in c2_files))

    def test_phoenix_blocked_in_stage1_and_single_keyword_cannot_bleed_tokusatsu(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "info.json").write_text(
                json.dumps({"title": "Watch Party - Tokusatsu", "tags": ["Tokusatsu"]}, ensure_ascii=False),
                encoding="utf-8",
            )
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "ดูมาสค์ไรเดอร์ ร่างสุดยอด แปลงร่าง ไรเดอร์",
                encoding="utf-8",
            )
            (chunks / "chunk_01.txt").write_text(
                "ยูนะเป็นฟีนิกซ์ ฟีนิกซ์มีเรื่องตายแล้วเกิดใหม่ ฟีนิกซ์",
                encoding="utf-8",
            )
            discovered = discover_reference_games()
            self.assertNotIn("phoenix", discovered)
            self.assertNotIn("ฟีนิกซ์", discovered)
            signals = detect_signals_for_chunks(ws)
            self.assertIn("tokusatsu_project_red", (signals["chunk_01"]["best_file"] or "").lower())
            self.assertNotIn("ฟีนิกซ์", signals["chunk_01"]["matched_keywords"])

    def test_generic_play_words_do_not_carryover_game_into_talk_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "เล่น Genshin Impact เปิดกาชา Fontaine", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "พูดถึงซีรีส์ Harry Potter และนักแสดงที่มารับบทเล่นเป็น Snape ในเกมการเมือง",
                encoding="utf-8",
            )
            (chunks / "chunk_02.txt").write_text(
                "วิเคราะห์เรื่อง Harry Potter ต่อว่าเล่นบทนี้เหมาะไหม เกมนี้ดราม่าเยอะ",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            self.assertIn("genshin_impact", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertIsNone(signals["chunk_01"]["best_file"])
            self.assertIsNone(signals["chunk_02"]["best_file"])

    def test_two_consecutive_generic_lull_chunks_drop_carryover_even_after_streak(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "เล่น Genshin Impact เปิดกาชา Fontaine", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "กลับมาเล่น Genshin Impact ใน Fontaine ต่อ", encoding="utf-8"
            )
            (chunks / "chunk_02.txt").write_text(
                "เล่นเกมนี้ต่อ", encoding="utf-8"
            )
            (chunks / "chunk_03.txt").write_text(
                "พูดถึงซีรีส์ Harry Potter และนักแสดงที่มารับบทเล่นเป็น Snape ในเกมการเมือง",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            self.assertIn("genshin_impact", (signals["chunk_02"]["best_file"] or "").lower())
            self.assertIsNone(signals["chunk_03"]["best_file"])

    def test_thai_short_standing_crit_does_not_match_christian_or_christmas(self):
        from signal_detector import filter_standing_gaming_words

        _, standing = filter_standing_gaming_words("คริสเตียน วันคริสต์มาสนี้ คริสRedฟield")
        self.assertNotIn("คริ", standing)
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "เล่น Genshin Impact เปิดกาชา Fontaine", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "พูดถึง Harry Potter และนักแสดงคริสเตียนกับวันคริสต์มาสนี้",
                encoding="utf-8",
            )
            (chunks / "chunk_02.txt").write_text(
                "ดู Harry Potter วันคริสต์มาสกับคริสRedฟield",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            self.assertIn("genshin_impact", (signals["chunk_00"]["best_file"] or "").lower())
            self.assertNotIn("คริ", signals["chunk_01"]["standing_keywords"])
            self.assertNotIn("คริ", signals["chunk_02"]["standing_keywords"])
            self.assertIsNone(signals["chunk_01"]["best_file"])
            self.assertIsNone(signals["chunk_02"]["best_file"])

    def test_channel_tag_yugioh_does_not_lock_late_anchors_across_unrelated_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "info.json").write_text(json.dumps({
                "title": "ข่าวเกม Summer Game Fest",
                "description": "สตรีมข่าวเกม",
                "tags": ["ยูกิโอ ปู่โบ๊ต", "อนิเมะ"],
            }, ensure_ascii=False), encoding="utf-8")
            chunks = ws / "chunks"
            chunks.mkdir()
            for i in range(7):
                (chunks / f"chunk_{i:02d}.txt").write_text(
                    "สวัสดีครับ ดูข่าวเกม Summer Game Fest กันต่อเลย", encoding="utf-8"
                )
            signals = detect_signals_for_chunks(ws)
            self.assertIsNone(signals["chunk_06"]["best_file"])

    def test_ambiguous_tokens_do_not_hijack_to_unrelated_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "ดู Zenless Zone Zero 3.0 ตัวละครแปลงร่าง ลูเซีย ลีโน่", encoding="utf-8"
            )
            (chunks / "chunk_01.txt").write_text(
                "พูดถึง Ace Combat 8 และเกม Saber Interactive กับ until dawn ใน State of Play",
                encoding="utf-8",
            )
            signals = detect_signals_for_chunks(ws)
            c0 = (signals["chunk_00"]["best_file"] or "").lower()
            self.assertNotIn("tokusatsu_project_red", c0)
            self.assertNotIn("eternal_return", c0)
            self.assertNotIn("arknights_endfield", c0)
            c1 = (signals["chunk_01"]["best_file"] or "").lower()
            self.assertNotIn("tokusatsu_project_red", c1)
            self.assertNotIn("dawn_of_war", c1)


if __name__ == "__main__":
    unittest.main()
