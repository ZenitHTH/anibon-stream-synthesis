import unittest
from pathlib import Path
import tempfile

from process.prompts import (
    load_world_identity_context,
    build_recursive_prompt,
    build_group_prompt,
    build_chunk_entity_context,
)



class TestPrompts(unittest.TestCase):

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.ref_dir = Path(self.tmp_dir.name)
        # Create a mock reference file
        (self.ref_dir / "Honkai_Star_Rail.md").write_text("# Honkai Star Rail lore snippet", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_load_world_identity_context(self):
        signal = {"best_file": "Honkai_Star_Rail.md", "confidence": 0.8}
        ctx = load_world_identity_context(signal, self.ref_dir)
        self.assertIn("WORLD IDENTITY REFERENCE", ctx)
        self.assertIn("Honkai Star Rail lore snippet", ctx)

    def test_load_world_identity_context_from_stream_references(self):
        signal = {"best_file": "references/stream/gaming-stream.md", "confidence": 1.0}
        ctx = load_world_identity_context(signal, self.ref_dir)
        self.assertIn("WORLD IDENTITY REFERENCE", ctx)
        self.assertIn("gaming-stream", ctx.lower())

    def test_build_recursive_prompt(self):
        chunk = {
            "_idx": 1,
            "items": [{"timestamp": "00:00:10", "start": 10.0, "text": "สวัสดีครับทุกคน"}]
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="เริ่มต้นสตรีม",
            rolling_summary="ทักทายคนดู",
            lang="th",
            web_context="- Verified entity context",
        )
        self.assertIn('"timestamps": [', prompt)
        self.assertIn("VERIFIED EXTERNAL CONTEXT", prompt)
        self.assertIn("สวัสดีครับทุกคน", prompt)

    def test_build_group_prompt(self):
        chunks = [
            {"_idx": 0, "items": [{"start": 0, "duration": 300, "text": "Chunk 0"}]},
            {"_idx": 1, "items": [{"start": 300, "duration": 300, "text": "Chunk 1"}]},
        ]
        prompt = build_group_prompt(
            chunks=chunks,
            group_idx=0,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=Path(self.tmp_dir.name),
        )
        self.assertIn("Group 0", prompt)
        self.assertIn("00:00:00 - 00:10:00", prompt)

    def test_build_chunk_entity_context_filters_relevant_entities(self):
        glossary = {
            "Maribell": {"th": "มาริเบล", "role": "Vanguard"},
            "Kayron": {"th": "ไครอน", "role": "Psionic"},
            "Ashiya Douman": {"th": "อาชิยะ โดมัน", "class": "alterEgo"},
        }
        chunk_text = "ตอนนี้มาริเบลใช้สกิลเกราะหนามากครับ"
        context = build_chunk_entity_context(chunk_text, glossary)
        self.assertIn("Maribell (มาริเบล)", context)
        self.assertNotIn("Ashiya Douman", context)

    def test_prompts_contain_anti_guessing_and_streamer_invariants(self):
        chunks = [
            {"_idx": 0, "start_sec": 0, "end_sec": 300, "items": [{"start": 0, "timestamp": "00:00:00", "text": "hello"}]}
        ]
        group_prompt = build_group_prompt(
            chunks=chunks,
            group_idx=0,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=Path(self.tmp_dir.name),
        )
        self.assertIn("ปู่โบ๊ต", group_prompt)
        self.assertIn("ห้ามสะกดว่า 'ปู่บอท'", group_prompt)
        self.assertIn("ห้ามแปลคำทับศัพท์ภาษาไทยเป็นภาษาอังกฤษโดยพลการ", group_prompt)
        self.assertIn("STREAM TITLE ARC PRIORITY", group_prompt)

        rec_prompt = build_recursive_prompt(
            chunk=chunks[0],
            current_topic="Test",
            rolling_summary="",
            lang="th",
        )
        self.assertIn("ปู่โบ๊ต", rec_prompt)
        self.assertIn("ห้ามสะกดว่า 'ปู่บอท'", rec_prompt)
        self.assertIn("ห้ามแปลคำทับศัพท์ภาษาไทยเป็นภาษาอังกฤษโดยพลการ", rec_prompt)
        self.assertIn("STREAM TITLE ARC PRIORITY", rec_prompt)

    def test_build_recursive_prompt_injects_candidate_weights_and_standing_word_guard(self):
        chunk = {
            "_idx": 17,
            "items": [{"timestamp": "01:16:36", "start": 4596.0, "text": "ตัวใหม่ C5 เปิดพเนอร์ รอซึวสึ E2"}]
        }
        signal = {
            "best_file": "../anibon-world-identity/references/Chaos_Zero_Nightmare.md",
            "primary_topic": "Chaos Zero Nightmare",
            "confidence": 0.91,
            "special_keywords": ["พเนอร์", "รอซึวสึ"],
            "standing_keywords": ["c5", "e2"],
            "candidates": [
                {"file": "Chaos_Zero_Nightmare.md", "topic": "Chaos Zero Nightmare", "weight": 34.2, "prob": 0.91, "keywords": ["พเนอร์", "รอซึวสึ"]},
            ],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="เล่น Chaos Zero Nightmare",
            rolling_summary="ปู่โบ๊ตเปิดกาชา",
            lang="th",
            signal=signal,
        )
        self.assertIn("CANDIDATE DOMAIN WEIGHTS", prompt)
        self.assertIn("Chaos Zero Nightmare: weight=34.2 (91%)", prompt)
        self.assertIn("พเนอร์, รอซึวสึ", prompt)
        self.assertIn("GENERIC GAMING STANDING WORDS", prompt)
        self.assertNotIn("e.g. Wuthering Waves", prompt)

    def test_build_chunk_entity_context_filters_by_allowed_sources(self):
        glossary = {
            "Yuki": {"th": "ยูกิ", "role": "Striker", "source_file": "Chaos_Zero_Nightmare.md"},
            "Hoshino": {"th": "โฮชิโนะ", "role": "Tank", "source_file": "Blue_Archive.md"},
        }
        ctx = build_chunk_entity_context("ยูกิ กับ โฮชิโนะ", glossary, allowed_sources={"Chaos_Zero_Nightmare.md"})
        self.assertIn("Yuki", ctx)
        self.assertNotIn("Hoshino", ctx)

    def test_build_chunk_entity_context_filters_db_sources_with_source_attribute(self):
        glossary = {
            "Ashiya Douman": {"th": "อาชิยะ โดมัน", "class": "alterEgo", "source": "atlas_fgo.db"},
            "Maribell": {"th": "มาริเบล", "role": "Vanguard", "source_file": "Chaos_Zero_Nightmare.md"},
        }
        ctx = build_chunk_entity_context("มาริเบล กับ อาชิยะ โดมัน", glossary, allowed_sources={"Chaos_Zero_Nightmare.md"})
        self.assertIn("Maribell", ctx)
        self.assertNotIn("Ashiya Douman", ctx)

    def test_build_recursive_prompt_thresholds_allowed_sources(self):
        chunk = {
            "_idx": 17,
            "items": [{"timestamp": "01:16:36", "start": 4596.0, "text": "ตัวใหม่ มาริเบล C5 โฮชิโนะ"}]
        }
        signal = {
            "best_file": "Chaos_Zero_Nightmare.md",
            "candidates": [
                {"file": "Chaos_Zero_Nightmare.md", "prob": 0.95},
                {"file": "Blue_Archive.md", "prob": 0.05},
            ],
        }
        glossary = {
            "Maribell": {"th": "มาริเบล", "role": "Vanguard", "source_file": "Chaos_Zero_Nightmare.md"},
            "Hoshino": {"th": "โฮชิโนะ", "role": "Tank", "source_file": "Blue_Archive.md"},
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="Test",
            rolling_summary="",
            lang="th",
            signal=signal,
            glossary=glossary,
        )
        self.assertIn("Maribell", prompt)
        self.assertNotIn("Hoshino", prompt)

    def test_build_recursive_prompt_includes_recent_timestamps_and_mid_chunk_shift_rule(self):
        chunk = {
            "_idx": 5,
            "items": [{"timestamp": "00:20:00", "start": 1200.0, "text": "เปลี่ยนมาดูเกมใหม่กันครับ"}]
        }
        recent = [
            "00:12:00 - [WatchParty] ส่องตัวอย่างเกมแรก",
            "00:16:30 - [Talk] วิเคราะห์ระบบกาชา",
        ]
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="วิเคราะห์ระบบกาชา",
            rolling_summary="คุยเรื่องเรทกาชา -> เปรียบเทียบราคาสกิน",
            lang="th",
            recent_timestamps=recent,
        )
        self.assertIn("Recent Emitted Timestamps", prompt)
        self.assertIn("00:16:30 - [Talk] วิเคราะห์ระบบกาชา", prompt)
        self.assertIn("mid-chunk", prompt.lower())

    def test_prompts_enforce_topic_start_anchor_and_short_headline(self):
        chunks = [
            {"_idx": 0, "items": [{"start": 0, "timestamp": "00:00:00", "text": "เดี๋ยวพูดเรื่องเกมใหม่"}]}
        ]
        rec_prompt = build_recursive_prompt(
            chunk=chunks[0],
            current_topic="เริ่มสตรีม",
            rolling_summary="",
            lang="th",
        )
        self.assertIn("TOPIC START ANCHOR (LEAD-IN RULE - CRITICAL)", rec_prompt)
        self.assertIn("8-16 words (50-95 Thai characters)", rec_prompt)
        self.assertIn("NEVER prepend 'เฝ้า <Game/Action> พร้อม...'", rec_prompt)

        grp_prompt = build_group_prompt(
            chunks=chunks,
            group_idx=0,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=Path(self.tmp_dir.name),
        )
        self.assertIn("TOPIC START ANCHOR (LEAD-IN RULE - CRITICAL)", grp_prompt)
        self.assertIn("8-16 words (50-95 Thai characters)", grp_prompt)

    def test_build_recursive_prompt_injects_gap_predicate_when_elapsed_over_threshold(self):
        chunk = {
            "_idx": 45,
            "items": [{"timestamp": "03:22:40", "start": 12160.0, "text": "ผมไม่รีบรัดดาเมจแล้วกันเพราะไม่รู้เฟสสองทำอะไรได้"}]
        }
        recent = ["03:12:35 - [Gameplay] ปรับกลยุทธ์เน้นทำดาเมจใส่บอสแทนการตั้งรับ"]
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="ปะทะบอสด่านน้ำแข็ง",
            rolling_summary="สู้บอสต่อเนื่อง",
            lang="th",
            recent_timestamps=recent,
        )
        self.assertIn("GAP PREDICATE:", prompt)
        self.assertIn("10 minutes elapsed since last timestamp (03:12:35)", prompt)

    def test_build_recursive_prompt_omits_gap_predicate_when_recent(self):
        chunk = {
            "_idx": 45,
            "items": [{"timestamp": "03:22:40", "start": 12160.0, "text": "ตีบอสต่อ"}]
        }
        recent = ["03:18:00 - [Gameplay] ปรับกลยุทธ์เน้นทำดาเมจใส่บอสแทนการตั้งรับ"]
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="ปะทะบอสด่านน้ำแข็ง",
            rolling_summary="สู้บอสต่อเนื่อง",
            lang="th",
            recent_timestamps=recent,
        )
        self.assertNotIn("GAP PREDICATE:", prompt)

    def test_prompts_use_positive_three_slot_headline_recipe(self):
        chunks = [
            {"_idx": 0, "items": [{"start": 0, "timestamp": "00:00:00", "text": "ทดสอบพัดขนนกยูง"}]}
        ]
        rec_prompt = build_recursive_prompt(
            chunk=chunks[0],
            current_topic="เริ่มสตรีม",
            rolling_summary="",
            lang="th",
        )
        self.assertIn("HEADLINE RECIPE (3 REQUIRED SLOTS", rec_prompt)
        self.assertIn("STRICT VERB DIVERSITY", rec_prompt)
        self.assertIn("NO HALLUCINATED SUBTITLES CONSTRAINT", rec_prompt)
        self.assertIn("Rise of a Legend", rec_prompt)

    def test_build_recursive_prompt_injects_preroll_and_watchparty_guards(self):
        chunk = {
            "_idx": 0,
            "items": [{"timestamp": "00:00:00", "start": 0.0, "text": "เฮ ป อา"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="",
            rolling_summary="",
            lang="th",
        )
        self.assertIn("PRE-ROLL STANDBY / OPENING RULE", prompt)
        self.assertIn("00:00:00 - [Intro]", prompt)
        self.assertIn("ACTIVE GAME & WATCHPARTY GROUND TRUTH", prompt)
        self.assertIn("BROADCAST HIATUS VS. STREAMER SCHEDULE GUARD", prompt)

    def test_build_recursive_prompt_guards_visual_hud_and_premature_victory(self):
        chunk = {
            "_idx": 1,
            "items": [{"timestamp": "01:00:00", "start": 3600.0, "text": "ตีบอสต่อ"}],
        }
        kf = [("01:01:00", "dummy_b64", "frame")]
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="สู้บอส",
            rolling_summary="",
            lang="th",
            keyframes=kf,
        )
        self.assertIn("STRICT VISUAL HUD & BOSS NAME GROUNDING", prompt)
        self.assertIn("VICTORY GUARD (STRICT)", prompt)
        self.assertIn("จนจบการต่อสู้", prompt)
        self.assertIn("EMOTIONAL TONE MATCHING (CRITICAL)", prompt)
        self.assertIn("ฟิวส์ขาด", prompt)

    def test_prompts_instruct_splitting_distinct_reaction_onsets(self):
        chunk = {"_idx": 1, "items": [{"timestamp": "03:04:10", "start": 11050.0, "text": "test"}]}
        rec = build_recursive_prompt(chunk=chunk, current_topic="Gaming", rolling_summary="ok")
        grp = build_group_prompt(
            chunks=[chunk],
            group_idx=0,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=Path(self.tmp_dir.name),
        )
        self.assertIn("REACTION VISUAL ONSET", rec)
        self.assertIn("REACTION VISUAL ONSET", grp)

    def test_coalesce_chunk_items_reduces_line_count_without_dropping_words(self):
        from process.prompts import coalesce_chunk_items
        items = [
            {"start": i * 2, "timestamp": f"00:{(i*2)//60:02d}:{(i*2)%60:02d}", "text": f"คำที่{i}"}
            for i in range(120)
        ]
        lines = coalesce_chunk_items(items, max_lines=65)
        self.assertLessEqual(len(lines), 65)
        joined = "\n".join(lines)
        for i in range(120):
            self.assertIn(f"คำที่{i}", joined)
        self.assertTrue(lines[0].startswith("(00:00:00)"))

    def test_recursive_prompt_adds_webcam_rules_only_when_webcam_present(self):
        chunk = {"_idx": 1, "items": [{"timestamp": "03:37:10", "start": 13030.0, "text": "โอ้โห"}]}
        sb_only = build_recursive_prompt(
            chunk=chunk, current_topic="Gacha", rolling_summary="ok",
            keyframes=[("03:37:05", Path("t.jpg"), "AA==")],
        )
        self.assertNotIn("WEBCAM STORYBOARD (panels read", sb_only)

        with_wc = build_recursive_prompt(
            chunk=chunk, current_topic="Gacha", rolling_summary="ok",
            keyframes=[
                ("03:37:05", Path("t.jpg"), "AA=="),
                ("03:37:10-03:37:25", Path("wc.jpg"), "BB==", "WEBCAM STORYBOARD (3x2 grid, left-to-right top-to-bottom; 6 panels: [1]=03:37:10 WEBCAM CLOSEUP)"),
            ],
        )
        self.assertIn("WEBCAM STORYBOARD (panels read left-to-right top-to-bottom)", with_wc)

    def test_coalesce_collapses_asr_loops_and_prompt_guards_hallucinations(self):
        from process.prompts import coalesce_chunk_items
        from process.prune import _build_prune_prompt

        loop_items = [
            {"start": i * 2, "timestamp": f"04:34:{i*2:02d}", "text": "ต้องหัดงาน"}
            for i in range(6)
        ] + [{"start": 20, "timestamp": "04:34:20", "text": "ขุดเขื่อนต่อ"}]
        lines = coalesce_chunk_items(loop_items)
        self.assertEqual(len(lines), 2)
        self.assertIn("[ASR_LOOP x6", lines[0])
        self.assertIn("ขุดเขื่อนต่อ", lines[1])

        rec = build_recursive_prompt(
            chunk={"_idx": 2, "items": loop_items},
            current_topic="เปิดไลฟ์",
            rolling_summary="ช่วงพรีโรล",
            keyframes=[("00:05:10", Path("s.jpg"), "AA==")],
        )
        self.assertIn("CRITICAL PRE-ROLL CHECK", rec)
        self.assertIn("BROWSER/DESKTOP VS GAMEPLAY", rec)
        self.assertIn("NO HALLUCINATED MENUS", rec)
        self.assertIn("NEVER invent 'ชะงักนิ่งเมื่อเกิดความเงียบกริบ'", rec)
        self.assertIn("NEVER copy `[ASR_LOOP ...]`", rec)

        prune_p = _build_prune_prompt(["00:00:00 - [Intro] เปิดไลฟ์", "07:46:33 - [Ending] ปิดไลฟ์"], 40)
        self.assertIn("ALWAYS keep the final [Ending] line", prune_p)
        self.assertIn("repetitive [Reaction] filler", prune_p)

    def test_build_recursive_prompt_injects_song_and_mood_context_from_workspace(self):
        import json
        from process.mood_context import load_chunk_mood_context
        from process.music.song_context import format_song_prompt_section, load_chunk_songs

        ws = Path(self.tmp_dir.name)
        (ws / "music_anchors.json").write_text(
            json.dumps([
                {
                    "title": "Bling-Bang-Bang-Born",
                    "artist": "Creepy Nuts",
                    "genre": "Hip-Hop/Rap",
                    "about": "Mashle OP2 high-energy rap anthem",
                    "offset_ms": 60000,
                    "duration_sec": 120.0,
                }
            ], ensure_ascii=False),
            encoding="utf-8",
        )
        (ws / "mood_555.json").write_text(
            json.dumps({
                "chunk_01": {
                    "verdict": "ANGRY_TILT_PULSE",
                    "tone": "หัวร้อนเดือดจัด",
                    "verbs": ["หัวร้อน", "เดือดจัด", "โวย"],
                }
            }, ensure_ascii=False),
            encoding="utf-8",
        )

        song_ctx = format_song_prompt_section(load_chunk_songs(ws, 0.0, 300.0, "chunk_01"))
        mood_ctx = load_chunk_mood_context(ws, "chunk_01")
        chunk = {
            "_idx": 1,
            "start_sec": 0,
            "end_sec": 300,
            "items": [{"timestamp": "00:01:10", "start": 70.0, "text": "เพลงนี้มันส์มากแต่บอสตีแรงเกิน"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="สู้บอส",
            rolling_summary="ลองรอบสอง",
            lang="th",
            mood="ANGRY_TILT_PULSE",
            song_context=song_ctx,
            mood_context=mood_ctx,
        )
        self.assertIn("Bling-Bang-Bang-Born", prompt)
        self.assertIn("Creepy Nuts", prompt)
        self.assertIn("Hip-Hop/Rap", prompt)
        self.assertIn("Mashle OP2 high-energy rap anthem", prompt)
        self.assertIn("CHAT ATMOSPHERE", prompt)
        self.assertIn("หัวร้อนเดือดจัด", prompt)
        self.assertIn("เดือดจัด", prompt)
        self.assertNotIn("Viewer Reaction: ANGRY_TILT_PULSE", prompt)

        grp = build_group_prompt(
            chunks=[chunk],
            group_idx=0,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=ws,
            song_context=song_ctx,
            mood_context=mood_ctx,
        )
        self.assertIn("Bling-Bang-Bang-Born", grp)
        self.assertIn("CHAT ATMOSPHERE", grp)

    def test_low_conf_empty_signal_skips_world_identity_and_fgo_knowledge_switches(self):
        from process.prompts import _build_game_switch_hint
        ctx = load_world_identity_context({"best_file": "Honkai_Star_Rail.md", "confidence": 0.18}, self.ref_dir)
        self.assertEqual(ctx, "")
        hint = _build_game_switch_hint({"primary_topic": "Fgo Knowledge", "confidence": 0.8}, "Limbus Company", "")
        self.assertIn("Fgo Knowledge", hint)

    def test_multi_topic_secondary_world_identity_per_candidate_keywords_and_asr_traps(self):
        from process.prompts import build_candidate_weights_block
        (self.ref_dir / "Limbus_Company.md").write_text("# Limbus Company\nSchemacraft mode", encoding="utf-8")
        (self.ref_dir / "Heaven_Burns_Red.md").write_text("# Heaven Burns Red\nBack Mode Main Story", encoding="utf-8")
        signal = {
            "best_file": "Limbus_Company.md",
            "confidence": 0.53,
            "special_keywords": ["โคโรกูโม", "heaven ber", "minecraft", "fgo"],
            "candidates": [
                {"file": "Limbus_Company.md", "weight": 27.5, "prob": 0.53, "keywords": ["โคโรกูโม"]},
                {"file": "Heaven_Burns_Red.md", "weight": 11.8, "prob": 0.23, "keywords": ["heaven ber"]},
                {"file": "Minecraft.md", "weight": 5.9, "prob": 0.11, "keywords": ["minecraft"]},
            ],
            "weighted_files": [
                {"file": "Limbus_Company.md", "score": 21.5},
                {"file": "Heaven_Burns_Red.md", "score": 11.8},
                {"file": "Minecraft.md", "score": 5.9},
            ],
        }
        wi = load_world_identity_context(signal, self.ref_dir)
        self.assertIn("WORLD IDENTITY REFERENCE: Limbus_Company", wi)
        self.assertIn("SECONDARY WORLD IDENTITY REFERENCE: Heaven_Burns_Red", wi)
        self.assertNotIn("Minecraft", wi)

        weights_block = build_candidate_weights_block(signal)
        self.assertIn("Limbus Company: weight=27.5 (53%) [matched special words: โคโรกูโม]", weights_block)
        self.assertIn("Heaven Burns Red: weight=11.8 (23%) [matched special words: heaven ber]", weights_block)
        self.assertNotIn("Minecraft", weights_block)
        self.assertNotIn("fgo", weights_block.lower())

        glossary = {
            "Back Mode Main Story": {
                "en": "Back Mode Main Story",
                "th": "",
                "asr_traps": ["Black Mod Story", "Gold Main Story"],
                "source_file": "Heaven_Burns_Red.md",
                "sources": ["Heaven_Burns_Red.md"],
            }
        }
        entity_ctx = build_chunk_entity_context(
            "จะเพิ่ม FGO Black Mod Gold Main Story ด้วย AI",
            glossary,
            allowed_sources={"Heaven_Burns_Red.md"},
        )
        self.assertIn("Back Mode Main Story", entity_ctx)

    def test_pokemon_entities_format_thai_first_and_allow_pokemon_db(self):
        glossary = {
            "Shaymin": {"en": "Shaymin", "th": "เชมิน", "source_file": "Pokemon_Names.md", "sources": ["Pokemon_Names.md"]},
            "Phanpy": {"en": "Phanpy", "th": "โกมาโซ", "source": "pokemon.db", "sources": ["pokemon.db"]},
        }
        ctx = build_chunk_entity_context(
            "Shaymin กับ Phanpy",
            glossary,
            allowed_sources={"Pokemon_PvP.md"},
        )
        self.assertIn("- โกมาโซ (Phanpy)", ctx)
        self.assertIn("- เชมิน (Shaymin)", ctx)

    def test_prompts_stay_free_of_hardcoded_game_asr_trivia(self):
        chunk = {"_idx": 1, "items": [{"timestamp": "01:00:00", "start": 3600.0, "text": "คุยทั่วไป"}]}
        rec = build_recursive_prompt(chunk=chunk, current_topic="Talk", rolling_summary="ok")
        grp = build_group_prompt(
            chunks=[chunk], group_idx=0, prev_tail="", lang="th",
            signals_map={}, workspace=Path(self.tmp_dir.name),
        )
        for p in (rec, grp):
            for trivia in ("Heaven Ber", "พี่เวบ", "มาโฮโย", "Trickcal", "Where Winds Meet", "บัวใคร", "MP4"):
                self.assertNotIn(trivia, p)

    def test_prompts_include_positive_hype_verbs_and_self_correction_guard(self):
        chunk = {"_idx": 1, "items": [{"timestamp": "01:00:00", "start": 3600.0, "text": "เอาว่ะตรงเรท"}]}
        rec = build_recursive_prompt(chunk=chunk, current_topic="Gacha", rolling_summary="ok")
        grp = build_group_prompt(
            chunks=[chunk], group_idx=0, prev_tail="", lang="th",
            signals_map={}, workspace=Path(self.tmp_dir.name),
        )
        for p in (rec, grp):
            for verb in ("เฮลั่น", "ร้องเฮลั่น", "ดีใจลั่น", "ฮือฮา"):
                self.assertIn(verb, p)
            self.assertIn("SELF-CORRECTION GUARD", p)

    def test_ygo_db_signal_resolves_yugioh_markdown_and_domain_entities(self):
        (self.ref_dir / "Yu_Gi_Oh.md").write_text("# Yu-Gi-Oh!\nSelection Pack = ไม่หลุดเรท", encoding="utf-8")
        signal = {
            "best_file": "../anibon-world-identity/references/Yu-Gi-Oh DATA/ygo_cards.db",
            "confidence": 0.85,
            "candidates": [{"file": "../anibon-world-identity/references/Yu-Gi-Oh DATA/ygo_cards.db", "prob": 0.85}],
        }
        wi = load_world_identity_context(signal, self.ref_dir)
        self.assertIn("WORLD IDENTITY REFERENCE: Yu_Gi_Oh", wi)
        self.assertIn("Selection Pack = ไม่หลุดเรท", wi)

        glossary = {
            "Elder Entity Norden": {
                "en": "Elder Entity Norden",
                "th": "",
                "source_file": "Yu_Gi_Oh.md",
                "sources": ["Yu_Gi_Oh.md"],
            },
            "The Chaotic Phantasmal Sacred Beasts": {
                "en": "The Chaotic Phantasmal Sacred Beasts",
                "th": "",
                "source": "ygo_cards.db",
                "sources": ["ygo_cards.db"],
            },
        }
        ctx = build_chunk_entity_context(
            "ได้ Elder Entity Norden กับ The Chaotic Phantasmal Sacred Beasts",
            glossary,
            allowed_sources={"ygo_cards.db"},
        )
        self.assertIn("Elder Entity Norden", ctx)
        self.assertIn("The Chaotic Phantasmal Sacred Beasts", ctx)

    def test_resolve_next_topic_title_ignores_new_title_on_continuation(self):
        from process.runners.recursive import _resolve_next_topic_title
        res = {"is_continuation": True, "new_topic_title": "หัวข้อเปลี่ยนกลางคัน", "chunk_summary": "สรุปเดิม"}
        self.assertEqual(_resolve_next_topic_title(res, "ข่าว Dawn of War IV"), "ข่าว Dawn of War IV")
        shift = {"is_continuation": False, "new_topic_title": "สลับไปเล่น Digimon Alysion", "chunk_summary": "เปิดเกม"}
        self.assertEqual(_resolve_next_topic_title(shift, "ข่าว Dawn of War IV"), "สลับไปเล่น Digimon Alysion")

    def test_prompts_include_donation_ending_routing_and_rolling_override(self):
        chunk = {"_idx": 55, "items": [{"timestamp": "02:03:56", "start": 7436.0, "text": "Star Fighter นะครับ"}]}
        rec = build_recursive_prompt(
            chunk=chunk,
            current_topic="คุยข่าวเกม",
            rolling_summary="Screen: Browser/Talk | Topic: ดูทีเซอร์ Star Wars: Starlighter",
            lang="th",
        )
        grp = build_group_prompt(
            chunks=[chunk], group_idx=1, prev_tail="ดูทีเซอร์ Star Wars: Starlighter",
            lang="th", signals_map={}, workspace=Path(self.tmp_dir.name),
        )
        for p in (rec, grp):
            self.assertIn("[Donation]", p)
            self.assertIn("[Ending]", p)
            self.assertIn("ALWAYS override", p)
        self.assertIn("PRIORITY OVERRIDE: Rolling Context Chain", rec)

    def test_prompts_include_anti_copy_youtube_talk_dual_track_and_gacha_rules(self):
        chunk = {"_idx": 17, "items": [{"timestamp": "00:40:24", "start": 2424.0, "text": "โลน้อยมากเลยครับ"}]}
        rec = build_recursive_prompt(
            chunk=chunk,
            current_topic="ทำนา ZZZ",
            rolling_summary="Screen: Zenless Zone Zero | Topic: คุยเรื่องกาชา",
            recent_timestamps=["00:39:11 - [Talk] ส่องโมเดลตัวละคร"],
            keyframes=[("00:40:24", "a.jpg")],
            lang="th",
        )
        self.assertIn("NEVER copy or recycle phrasing/entities", rec)
        self.assertIn("news/trailer page", rec)
        self.assertIn("[WatchParty]", rec)
        self.assertIn("spoken discourse ALWAYS wins", rec)
        self.assertIn("Distinguish gacha wishes/hopes", rec)
        self.assertIn("fake-out goodbye", rec)

    def test_match_glossary_entities_injects_world_identity_store_hits(self):
        from unittest.mock import patch
        from process.knowledge.bundle_builder import build_bundle
        from process.prompts import build_chunk_entity_context

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            (refs / "fgo.md").write_text(
                "---\nfranchise: Fate/Grand Order\ndomain: gacha\n---\n\n"
                "## Artoria Caster\n"
                "- **aliases:** Castoria, แคสโทเรีย\n"
                "- **type:** Servant (Caster)\n"
                "- **identity:** Premier Arts support in FGO.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            with patch("process.knowledge.identity_store.DEFAULT_BUNDLE_DB", db_path):
                out = build_chunk_entity_context(
                    "วันนี้คุยเรื่อง แคสโทเรีย ครับ",
                    {"Dummy": {"en": "Dummy"}},
                    max_tokens=200,
                )
            self.assertIn("Artoria Caster", out)

    def test_build_chunk_entity_context_scopes_allowed_sources_and_allows_empty_glossary(self):
        from unittest.mock import patch
        from process.knowledge.bundle_builder import build_bundle
        from process.prompts import build_chunk_entity_context

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "references"
            refs.mkdir()
            db_path = root / "world_identity.db"
            (refs / "Fate_Grand_Order.md").write_text(
                "---\nfranchise: Fate/Grand Order\ndomain: gacha\n---\n\n"
                "## Artoria Caster\n- **aliases:** แคสโทเรีย\n- **identity:** Caster.\n",
                encoding="utf-8",
            )
            (refs / "Blue_Archive.md").write_text(
                "---\nfranchise: Blue Archive\ndomain: gacha\n---\n\n"
                "## Shiroko\n- **aliases:** ชิโรโกะ\n- **identity:** Striker.\n",
                encoding="utf-8",
            )
            build_bundle(refs, db_path, rebuild=True)
            with patch("process.knowledge.identity_store.DEFAULT_BUNDLE_DB", db_path):
                # Works with empty glossary AND respects allowed_sources isolation
                out = build_chunk_entity_context(
                    "วันนี้คุยเรื่อง แคสโทเรีย และ ชิโรโกะ",
                    glossary={},
                    max_tokens=200,
                    allowed_sources={"Fate_Grand_Order.md"},
                )
            self.assertIn("Artoria Caster", out)
            self.assertNotIn("Shiroko", out)

    def test_load_world_identity_context_injects_tokusatsu_stream_secondary(self):
        signal = {
            "best_file": "../anibon-world-identity/references/Tokusatsu_Project_RED.md",
            "confidence": 1.0,
            "candidates": [
                {
                    "file": "../anibon-world-identity/references/Tokusatsu_Project_RED.md",
                    "prob": 1.0,
                }
            ],
            "weighted_files": [],
        }
        wi = load_world_identity_context(signal)
        self.assertIn("WORLD IDENTITY REFERENCE: Tokusatsu_Project_RED", wi)
        self.assertIn("SECONDARY WORLD IDENTITY REFERENCE: tokusatsu-stream", wi)
        self.assertIn("Watch party", wi)

    def test_prompts_include_livechat_priority_no_unverified_acronyms_joke_and_website_rules(self):
        chunk = {
            "_idx": 100,
            "items": [{"timestamp": "03:46:37", "start": 13597.0, "text": "ทดสอบ"}],
        }
        rec = build_recursive_prompt(
            chunk=chunk,
            current_topic="WatchParty",
            rolling_summary="Screen: WatchParty | Topic: test",
            lang="th",
            keyframes=[("04:23:04", "tile.jpg", None, "STORYBOARD SCREEN")],
        )
        self.assertIn("LIVECHAT SPELLING PRIORITY", rec)
        self.assertIn("NEVER invent, guess, or abbreviate unverified acronyms", rec)
        self.assertIn("comparison joke", rec)
        self.assertIn("official game website, download/pre-register page", rec)
        self.assertIn("official game websites/download/spec pages", rec)

        grp = build_group_prompt(
            chunks=[chunk],
            group_idx=20,
            prev_tail="",
            lang="th",
            signals_map={},
            workspace=Path(self.tmp_dir.name),
        )
        self.assertIn("Prioritize LiveChat spellings", grp)
        self.assertIn("unverified acronyms", grp)
        self.assertIn("comparison joke", grp)

    def test_recursive_prompt_guards_negation_reaction_and_final_outro(self):
        chunk = {
            "_idx": 207,
            "items": [{"timestamp": "07:45:45", "start": 27945.0, "text": "ขอบคุณทุกคนมากครับ ฝันดี"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="คุยเรื่องข่าว",
            rolling_summary="ข่าวทั่วไป",
            lang="th",
            total_chunks=209,
        )
        self.assertIn("OUTRO / FINAL CHUNKS RULE", prompt)
        self.assertIn("MUST set is_continuation=false", prompt)
        self.assertIn("NEGATION & REFUSAL GUARD", prompt)
        self.assertIn("ปฏิเสธพูดซ้ำ", prompt)
        self.assertIn("ข้ามประเด็น", prompt)
        self.assertIn("ไม่เล่น", prompt)
        self.assertIn("CONTINUOUS-SPEECH REACTION GUARD", prompt)
        self.assertIn("NEVER copy an earlier trailer/title from Rolling Context Chain", prompt)

    def test_non_final_chunk_omits_outro_rule(self):
        chunk = {
            "_idx": 50,
            "items": [{"timestamp": "02:00:00", "start": 7200.0, "text": "คุยต่อ"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="คุยต่อ",
            rolling_summary="คุยต่อ",
            lang="th",
            total_chunks=209,
        )
        self.assertNotIn("OUTRO / FINAL CHUNKS RULE", prompt)

    def test_partial_number_remake_guard_and_garbled_trigger(self):
        chunk = {
            "_idx": 194,
            "items": [{"timestamp": "07:16:36", "start": 26196.0, "text": "SO นั่นรีเมคอ่ะ 4 รีเมค มาพร้อมกับ expedition 33"}],
        }
        prompt = build_recursive_prompt(
            chunk=chunk,
            current_topic="วิเคราะห์ข่าว Xbox",
            rolling_summary="Screen: Browser | Topic: วิเคราะห์ข่าว Xbox",
            lang="th",
            total_chunks=255,
        )
        self.assertIn("NEVER guess a high-frequency franchise purely from a partial number+word clue", prompt)
        self.assertIn("ambiguous '<short token> รีเมค/ภาค <N>'", prompt)


if __name__ == "__main__":
    unittest.main()


