import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def _setup_rejection_workspace(tmp: str) -> tuple[Path, Path]:
    ws = Path(tmp)
    raw_tx = {"events": [{"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "สตรีม ON และ โยA"}]}]}
    (ws / "raw_transcript.th-orig.json3").write_text(json.dumps(raw_tx, ensure_ascii=False), encoding="utf-8")
    notes_path = ws / "garbled_notes.json"
    notes_payload = {
        "version": 1,
        "notes": [
            {"garbled": "ON", "google_sentence": "สตรีม ON", "whisper_segment": "สตรีม Nexon", "correct": None},
            {"garbled": "โยA", "google_sentence": "ค่าย โยA สตรีม", "whisper_segment": "ค่ายอนิเมะสตรีม", "correct": None},
        ],
    }
    notes_path.write_text(json.dumps(notes_payload, ensure_ascii=False), encoding="utf-8")
    return ws, notes_path


class TestGarbledCollector(unittest.TestCase):
    def test_format_garbled_line_preserves_arrow_mapping(self):
        from process.runners.recursive import _format_garbled_line
        line = _format_garbled_line("neกon -> Nexon @ 03:05:14", "chunk_41")
        self.assertEqual(line, '- "neกon" -> Nexon @ 03:05:14 (chunk_41)')

    def test_resolve_garbled_notes_populates_correct_and_filters_unsafe(self):
        from process.garbled_collector import resolve_garbled_notes

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            raw_tx = {
                "events": [
                    {"tStartMs": 431000, "dDurationMs": 3000, "segs": [{"utf8": "ตัวของมาเป็น Blue Arvึ นะครับ"}]},
                    {"tStartMs": 1996000, "dDurationMs": 3000, "segs": [{"utf8": "เรื่องของ บีด ในอนาคต"}]},
                    {"tStartMs": 11114000, "dDurationMs": 3000, "segs": [{"utf8": "ค่าย neกon จัดจำหน่าย"}]},
                ]
            }
            (ws / "raw_transcript.th-orig.json3").write_text(
                json.dumps(raw_tx, ensure_ascii=False), encoding="utf-8"
            )
            notes_path = ws / "garbled_notes.json"
            notes_payload = {
                "version": 1,
                "notes": [
                    {
                        "garbled": "Blue Arvึ",
                        "google_sentence": "ตัวของมาเป็น Blue Arvึ นะครับ",
                        "whisper_segment": "ตัวว่าเป็น Blue Archive นะครับ",
                        "correct": None,
                        "chunk": "chunk_01",
                        "ts": "00:07:11",
                    },
                    {
                        "garbled": "บีด",
                        "google_sentence": "เรื่องของ บีด ในอนาคต",
                        "whisper_segment": "เรื่องของบรีชในอนาคต",
                        "correct": None,
                        "chunk": "chunk_07",
                        "ts": "00:33:16",
                    },
                    {
                        "garbled": "neกon",
                        "google_sentence": "ค่าย neกon จัดจำหน่าย",
                        "whisper_segment": "ค่าย Nexon จัดจำหน่าย",
                        "correct": None,
                        "chunk": "chunk_41",
                        "ts": "03:05:14",
                    },
                ],
            }
            notes_path.write_text(json.dumps(notes_payload, ensure_ascii=False), encoding="utf-8")

            mock_llm_json = json.dumps({
                "Blue Arvึ": "Blue Archive",
                "บีด": "Bleach",
                "neกon": "Nexon",
            }, ensure_ascii=False)

            with patch("process.garbled_collector.call_local", return_value=mock_llm_json):
                resolved_count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")

            self.assertEqual(resolved_count, 2)
            updated = json.loads(notes_path.read_text(encoding="utf-8"))
            by_garbled = {n["garbled"]: n["correct"] for n in updated["notes"]}
            self.assertEqual(by_garbled["Blue Arvึ"], "Blue Archive")
            self.assertEqual(by_garbled["neกon"], "Nexon")
            self.assertIsNone(by_garbled["บีด"])

    def test_clean_garbled_english_supports_txt_chunks(self):
        import sys
        plugin_root = Path(__file__).resolve().parents[3]
        script_dir = str(plugin_root / "skills" / "cleaning-auto-transcripts" / "scripts")
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import clean_garbled_english

        with tempfile.TemporaryDirectory() as tmp:
            chunks_dir = Path(tmp)
            txt_chunk = chunks_dir / "chunk_00.txt"
            txt_chunk.write_text("(00:05:00) เล่นเกม Archen สนุกมาก\n", encoding="utf-8")
            count = clean_garbled_english.process_dir(chunks_dir, dry_run=False)
            self.assertGreater(count, 0)
            self.assertIn("Arcane", txt_chunk.read_text(encoding="utf-8"))

    def test_short_ascii_token_and_substring_replacement_rejected(self):
        from process.garbled_rules import is_safe_replacement, is_valid_candidate_token

        self.assertFalse(is_valid_candidate_token("ON"))
        self.assertFalse(is_valid_candidate_token("anp"))
        self.assertFalse(is_valid_candidate_token("MDB"))
        self.assertFalse(is_safe_replacement("ON", "Nexon"))
        self.assertFalse(is_safe_replacement("Blue", "Blue Archive"))
        self.assertTrue(is_valid_candidate_token("neกon"))
        self.assertTrue(is_safe_replacement("neกon", "Nexon"))

    def test_unverified_hallucinated_target_rejected_by_grounding(self):
        from process.garbled_grounding import GroundingContext, is_grounded_target

        context = GroundingContext(
            known_canonical_terms=frozenset({"nexon", "blue archive"}),
            stream_title="Live Stream Discussion",
        )
        self.assertFalse(is_grounded_target("Toyosa", "เรื่องของโยดาสตรีม", context))
        self.assertFalse(is_grounded_target("Sora", "เรื่องของขบวนการเซ็นไต", context))
        self.assertTrue(is_grounded_target("Nexon", "เรื่องของค่าย Nexon", context))
        self.assertTrue(is_grounded_target("Blue Archive", "ไม่กล่าวถึง", context))

    def test_resolve_garbled_notes_rejects_hallucinated_and_unsafe_targets(self):
        from process.garbled_collector import resolve_garbled_notes

        with tempfile.TemporaryDirectory() as tmp:
            ws, notes_path = _setup_rejection_workspace(tmp)
            mock_llm = json.dumps({"ON": "Nexon", "โยA": "Toyosa"}, ensure_ascii=False)
            with patch("process.garbled_collector.call_local", return_value=mock_llm):
                count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")

            self.assertEqual(count, 0)
            updated = json.loads(notes_path.read_text(encoding="utf-8"))
            self.assertTrue(all(n.get("correct") is None for n in updated["notes"]))

    def test_split_json3_case_mismatch_and_trigram_hint_selection(self):
        from process.garbled_collector import resolve_garbled_notes
        from process.garbled_grounding import GroundingContext, select_batch_domain_hint

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            raw_tx = {
                "events": [
                    {"tStartMs": 1000, "segs": [{"utf8": "nept Glob"}, {"utf8": "บin vial กับ transฟusion"}]},
                ]
            }
            (ws / "raw_transcript.json").write_text(json.dumps(raw_tx, ensure_ascii=False), encoding="utf-8")
            (ws / "entity_glossary.json").write_text(
                json.dumps({"Nephtoglobin Vial": {}, "10-Pull Ticket": {}}, ensure_ascii=False),
                encoding="utf-8",
            )
            notes_path = ws / "garbled_notes.json"
            notes_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "notes": [
                            {"garbled": "Nept Globบin Vial", "google_sentence": "Nept Globบin Vial", "whisper_segment": "เนปโตโกลบินวายออล", "correct": None},
                            {"garbled": "transฟusion", "google_sentence": "transฟusion", "whisper_segment": "ทรัมพิวชั่น", "correct": None},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            hint = select_batch_domain_hint(
                [{"garbled": "Nept Globบin Vial", "whisper_segment": ""}],
                GroundingContext(known_canonical_terms=frozenset({f"item-{i:03d}" for i in range(90)} | {"nephtoglobin vial"})),
                limit=2,
            )
            self.assertIn("nephtoglobin vial", hint)
            mock_llm = json.dumps({"Nept Globบin Vial": "nephtoglobin vial", "transฟusion": "transfusion"}, ensure_ascii=False)
            with patch("process.garbled_collector.call_local", return_value=mock_llm):
                count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")
            self.assertEqual(count, 2)
            resolved = json.loads(notes_path.read_text(encoding="utf-8"))["notes"]
            self.assertEqual(resolved[0]["correct"], "Nephtoglobin Vial")

    def test_empty_whisper_segment_skips_llm_resolution(self):
        from process.garbled_collector import resolve_garbled_notes

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            notes_path = ws / "garbled_notes.json"
            notes_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "notes": [
                            {"garbled": "crั wooden miracle", "google_sentence": "crัช wooden manacิle", "whisper_segment": "", "correct": None},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with patch("process.garbled_collector.call_local", side_effect=AssertionError("LLM must not run on empty whisper")) as mocked:
                count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")
            mocked.assert_not_called()
            self.assertEqual(count, 0)
            self.assertIsNone(json.loads(notes_path.read_text(encoding="utf-8"))["notes"][0]["correct"])

    def test_bracketed_prompt_markers_rejected_by_garbled_pipeline(self):
        from process.garbled_rules import is_valid_candidate_token
        from process.runners.recursive import _format_garbled_line, _save_chunk_garbled_notes

        token = "อื[STORYBOARD SCREEN Frame 4 at timestamp 00:22:23]"
        self.assertFalse(is_valid_candidate_token(token))
        self.assertFalse(is_valid_candidate_token("อื[FRAME 1]"))
        self.assertIsNone(_format_garbled_line(f'"{token}" @ 00:22:28', "chunk_09"))
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _save_chunk_garbled_notes(
                {"garbled_notes": [f'"{token}" @ 00:22:28']}, ws, "chunk_09"
            )
            self.assertFalse((ws / "garbled_notes_raw").exists())

    def test_resolve_local_audio_source_prefers_local_video_over_youtube_url(self):
        from process.whisper_dispatcher import _resolve_local_audio_source, dispatch_verification

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            local_mp4 = ws / "video_360p.mp4"
            local_mp4.write_bytes(b"fake-mp4-data")
            explicit_mp4 = ws / "custom.mp4"
            explicit_mp4.write_bytes(b"custom-mp4-data")

            self.assertEqual(_resolve_local_audio_source(str(ws)), str(local_mp4))
            self.assertEqual(
                _resolve_local_audio_source(str(ws), video_file=str(explicit_mp4)),
                str(explicit_mp4),
            )

            raw_dir = ws / "garbled_notes_raw"
            raw_dir.mkdir()
            (raw_dir / "chunk_00.txt").write_text('- "zqxกxy" @ 00:05:00 (chunk_00)\n', encoding="utf-8")

            with (
                patch("process.whisper_dispatcher.find_whisper_cli", return_value="whisper-cli"),
                patch("process.whisper_dispatcher.find_whisper_model", return_value="ggml.bin"),
                patch("process.whisper_dispatcher.get_youtube_stream_url", side_effect=AssertionError("Must not fetch URL when video_360p.mp4 exists")),
                patch("process.whisper_dispatcher.detect_audio_transcript_offset", return_value=0.0),
                patch("process.whisper_dispatcher.slice_audio", return_value=False) as mock_slice,
            ):
                dispatch_verification(
                    workspace=str(ws),
                    raw_notes_dir=str(raw_dir),
                    video_url="https://www.youtube.com/watch?v=VryPQgcdRjE",
                    workers_override=1,
                )
            self.assertTrue(mock_slice.called)
            self.assertEqual(mock_slice.call_args[0][0], str(local_mp4))

    def test_anti_poison_rejects_short_mixed_combining_and_inverted_canonicals(self):
        import sys
        from process.garbled_rules import is_safe_replacement, is_valid_candidate_token

        for bad_tok in ("ิo", "สc", "คi", "โยA"):
            self.assertFalse(is_valid_candidate_token(bad_tok), bad_tok)
            self.assertFalse(is_safe_replacement(bad_tok, "Re:Zero"), bad_tok)

        canon = frozenset({"heaven burns red", "dawn of war"})
        self.assertFalse(is_safe_replacement("Dawn of War", "Don at War", canonical_keys=canon))

        plugin_root = Path(__file__).resolve().parents[3]
        script_dir = str(plugin_root / "skills" / "cleaning-auto-transcripts" / "scripts")
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import update_garbled_dictionary as ugd

        mappings = {"Heaven Burns Red": ["Heaven เบส"]}
        with tempfile.TemporaryDirectory() as tmp:
            notes_path = Path(tmp) / "garbled_notes.json"
            notes_path.write_text(
                json.dumps({
                    "notes": [
                        {"garbled": "Heaven Burns Red", "correct": "Heaven Ber"},
                        {"garbled": "ิo", "correct": "Re:Zero"},
                        {"garbled": "Heen Berส", "correct": "Heaven Burns Red"},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            added = ugd.import_from_notes_json(mappings, notes_path)
        self.assertEqual(added, 1)
        self.assertNotIn("Heaven Ber", mappings)
        self.assertNotIn("ิo", mappings.get("Re:Zero", []))
        self.assertIn("Heen Berส", mappings["Heaven Burns Red"])

    def test_rejects_single_ascii_mixed_and_precorrupted_embedded_canonical_false_positives(self):
        import sys
        from process.garbled_collector import resolve_garbled_notes
        from process.garbled_rules import is_safe_replacement, is_valid_candidate_token

        self.assertFalse(is_valid_candidate_token("Hโนทรัน"))
        self.assertFalse(is_safe_replacement("Hโนทรัน", "ซองจินอู"))
        self.assertFalse(
            is_safe_replacement("PriigChiikawal", "ออริจินัล", canonical_keys=frozenset({"chiikawa", "ออริจินัล"}))
        )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            raw_tx = {
                "events": [
                    {"tStartMs": 1000, "segs": [{"utf8": "เออซิ ซอง Hโนท รัน คนเดียวและ Priigจิal"}]},
                    {"tStartMs": 2000, "segs": [{"utf8": "เนซense และ triกอ"}]},
                ]
            }
            (ws / "raw_transcript.th.json3").write_text(json.dumps(raw_tx, ensure_ascii=False), encoding="utf-8")
            chunks_dir = ws / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "chunk_159.txt").write_text("(05:58:53) ตัวออกมา PriigChiikawal เนาะ", encoding="utf-8")

            notes_path = ws / "garbled_notes.json"
            notes_path.write_text(
                json.dumps({
                    "version": 1,
                    "notes": [
                        {
                            "garbled": "Hโนทรัน",
                            "google_sentence": "เออซิ ซอง Hโนท รัน คน เดียว",
                            "whisper_segment": "เป็นสิ้วซองโธโลนัยที่รันคนเดียว",
                            "correct": None,
                        },
                        {
                            "garbled": "PriigChiikawal",
                            "google_sentence": "ตัว ออก มา Priigจิal เนาะ",
                            "whisper_segment": "ตัวมาพระโอริจินอลเนอะ",
                            "correct": None,
                        },
                        {
                            "garbled": "เนซense",
                            "google_sentence": "เนซense และ 80%",
                            "whisper_segment": "Tencent และ Tencent 80%",
                            "correct": None,
                        },
                        {
                            "garbled": "triกอ",
                            "google_sentence": "อยู่ใน triกอ ไอคอน",
                            "whisper_segment": "อยู่ในทริกเกอร์ ไอคอนนะ",
                            "correct": None,
                        },
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            mock_llm = json.dumps({
                "Hโนทรัน": "ซองจินอู",
                "PriigChiikawal": "ออริจินัล",
                "เนซense": "Tencent",
                "triกอ": "ทริกเกอร์",
            }, ensure_ascii=False)
            with patch("process.garbled_collector.call_local", return_value=mock_llm):
                count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")

            self.assertEqual(count, 2)
            by_garbled = {n["garbled"]: n["correct"] for n in json.loads(notes_path.read_text(encoding="utf-8"))["notes"]}
            self.assertIsNone(by_garbled["Hโนทรัน"])
            self.assertIsNone(by_garbled["PriigChiikawal"])
            self.assertEqual(by_garbled["เนซense"], "Tencent")
            self.assertEqual(by_garbled["triกอ"], "ทริกเกอร์")

            plugin_root = Path(__file__).resolve().parents[3]
            script_dir = str(plugin_root / "skills" / "cleaning-auto-transcripts" / "scripts")
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            import update_garbled_dictionary as ugd

            notes_path.write_text(
                json.dumps({
                    "notes": [
                        {"garbled": "Hโนทรัน", "correct": "ซองจินอู"},
                        {"garbled": "PriigChiikawal", "correct": "ออริจินัล"},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            mappings = {"Chiikawa": ["จิอิกาวะ"], "ซองจินอู": ["ซนจินอูบี"], "ออริจินัล": ["อริจินal"]}
            self.assertEqual(ugd.import_from_notes_json(mappings, notes_path), 0)

    def test_rejects_whisper_hallucinations_mixed_thai_latin_and_cross_db_cards(self):
        import sys
        from process.garbled_collector import resolve_garbled_notes
        from process.garbled_rules import is_safe_replacement

        self.assertFalse(is_safe_replacement("deกเพิ", "Deck ประภิทย์"))
        self.assertFalse(is_safe_replacement("Beast of Recation", "Recardination"))

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            raw_tx = {
                "events": [
                    {"tStartMs": 1000, "segs": [{"utf8": "assal orิโอ Beast of Recation สreี beat deกเพิ"}]},
                ]
            }
            (ws / "raw_transcript.json").write_text(json.dumps(raw_tx, ensure_ascii=False), encoding="utf-8")
            (ws / "entity_glossary.json").write_text(
                json.dumps({"Recardination": {"source": "ygo_cards.db"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (ws / "signals.json").write_text(
                json.dumps({"chunk_69": {"best_file": "Valor_Mortis.md", "candidates": []}}),
                encoding="utf-8",
            )
            notes_path = ws / "garbled_notes.json"
            notes_path.write_text(
                json.dumps({
                    "version": 1,
                    "notes": [
                        {"garbled": "assal orิโอ", "google_sentence": "assal orิโอ", "whisper_segment": "ASA Original", "correct": None, "chunk": "chunk_14"},
                        {"garbled": "Beast of Recation", "google_sentence": "Beast of Recation", "whisper_segment": "บีซอบริคเนชัน", "correct": None, "chunk": "chunk_69"},
                        {"garbled": "สreี beat", "google_sentence": "สreี beat", "whisper_segment": "มังกร Screenbeat อ่ะ", "correct": None, "chunk": "chunk_189"},
                        {"garbled": "deกเพิ", "google_sentence": "deกเพิ", "whisper_segment": "พวก Deck ประภิทย์", "correct": None, "chunk": "chunk_189"},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            mock_llm = json.dumps({
                "assal orิโอ": "ASA Original",
                "Beast of Recation": "Recardination",
                "สreี beat": "Screenbeat",
                "deกเพิ": "Deck ประภิทย์",
            }, ensure_ascii=False)
            with patch("process.garbled_collector.call_local", return_value=mock_llm):
                count = resolve_garbled_notes(ws, notes_path, endpoint="http://127.0.0.1:1234", model="test")
            self.assertEqual(count, 0)

            plugin_root = Path(__file__).resolve().parents[3]
            script_dir = str(plugin_root / "skills" / "cleaning-auto-transcripts" / "scripts")
            if script_dir not in sys.path:
                sys.path.insert(0, script_dir)
            import update_garbled_dictionary as ugd

            notes_path.write_text(
                json.dumps({
                    "notes": [
                        {"garbled": "deกเพิ", "correct": "Deck ประภิทย์"},
                        {"garbled": "Beast of Recation", "correct": "Recardination"},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertEqual(ugd.import_from_notes_json({}, notes_path), 0)

    def test_rejects_phonetically_unrelated_canonical_bleed_from_misaligned_whisper(self):
        from process.garbled_grounding import GroundingContext, is_grounded_target

        ctx = GroundingContext(
            known_canonical_terms=frozenset({"avengers: doomsday", "fate/extra record", "robert downey jr."}),
            stream_glossary_terms=frozenset({"avengers: doomsday", "fate/extra record", "robert downey jr."}),
        )
        # Misaligned whisper does NOT contain target and garbled ASCII has low similarity to target
        self.assertFalse(
            is_grounded_target(
                "Avengers: Doomsday",
                "คุยเรื่องหนังในการตลาด",
                ctx,
                garbled="Aner being",
                chunk="chunk_13",
            )
        )
        self.assertFalse(
            is_grounded_target(
                "Fate/EXTRA Record",
                "วางแผนอะไรอยู่",
                ctx,
                garbled="exra recค",
                chunk="chunk_86",
            )
        )
        # Close phonetic corruption still passes
        self.assertTrue(
            is_grounded_target(
                "Avengers: Doomsday",
                "พูดถึงหนัง",
                ctx,
                garbled="Avengure Doom Day",
                chunk="chunk_09",
            )
        )


if __name__ == "__main__":
    unittest.main()
