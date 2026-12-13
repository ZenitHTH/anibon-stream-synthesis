#!/usr/bin/env python3
"""Self-check for refactored detect_signals.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "anibon-timestamper" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "anibon-timestamper-local" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import process_chunks_local as pcl
from detect_signals import (
    _process_single_chunk,
    load_chunk_json,
    load_chunk_xml,
    load_chunks,
    load_knowledge,
    match_chunk,
)
from process.signals.detector import (
    _count_keyword_hits,
    detect_signals_for_chunks,
    get_domain_guidance,
)


class TestDetectSignals(unittest.TestCase):
    def test_load_knowledge(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            k_file = tmp_path / "knowledge.json"
            k_data = {"entries": {"FGO": {"kind": "game", "file": "fgo.md"}}}
            k_file.write_text(json.dumps(k_data), encoding="utf-8")

            result = load_knowledge(k_file)
            self.assertEqual(result, {"FGO": {"kind": "game", "file": "fgo.md"}})

    def test_load_chunk_json(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            c_file = tmp_path / "chunk_001.json"
            c_data = {
                "start_sec": 15,
                "items": [{"text": "Hello"}, {"text": "World"}]
            }
            c_file.write_text(json.dumps(c_data), encoding="utf-8")

            name, start_sec, text = load_chunk_json(c_file)
            self.assertEqual(name, "chunk_001")
            self.assertEqual(start_sec, 15)
            self.assertEqual(text, "Hello World")

    def test_load_chunk_xml(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            c_file = tmp_path / "chunk_001.xml"
            xml_content = '<transcript start_sec="30"><item>XML</item><item>Chunk</item></transcript>'
            c_file.write_text(xml_content, encoding="utf-8")

            name, start_sec, text = load_chunk_xml(c_file)
            self.assertEqual(name, "chunk_001")
            self.assertEqual(start_sec, 30)
            self.assertEqual(text, "XML Chunk")

    def test_load_chunks(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            # Single JSON file
            j_file = tmp_path / "chunk_001.json"
            j_file.write_text(json.dumps({"start_sec": 10, "items": [{"text": "one"}]}), encoding="utf-8")
            chunks_single = list(load_chunks(j_file))
            self.assertEqual(len(chunks_single), 1)
            self.assertEqual(chunks_single[0], ("chunk_001", 10, "one"))

            # Directory with JSON files
            dir_path = tmp_path / "chunks"
            dir_path.mkdir()
            (dir_path / "chunk_002.json").write_text(json.dumps({"start_sec": 20, "items": [{"text": "two"}]}), encoding="utf-8")
            (dir_path / "chunk_001.json").write_text(json.dumps({"start_sec": 10, "items": [{"text": "one"}]}), encoding="utf-8")

            chunks_dir = list(load_chunks(dir_path))
            self.assertEqual(len(chunks_dir), 2)
            self.assertEqual(chunks_dir[0][0], "chunk_001")
            self.assertEqual(chunks_dir[1][0], "chunk_002")

    def test_match_chunk_finds_keywords(self):
        entries = {
            "FGO": {"kind": "game", "file": "fgo-knowledge.md"},
            "Fate": {"kind": "game", "file": "fgo-knowledge.md"},
            "Unknown": {"kind": "other", "file": "other.md"},
        }
        matched, kinds = match_chunk("วันนี้พูดเรื่อง FGO กับ Fate ครับ", entries, threshold=1)
        self.assertTrue("FGO" in matched and "Fate" in matched)
        self.assertNotIn("Unknown", matched)
        self.assertEqual(kinds, ["game"])

    def test_match_chunk_threshold(self):
        entries = {
            "FGO": {"kind": "game", "file": "fgo-knowledge.md"},
            "Fate": {"kind": "game", "file": "fgo-knowledge.md"},
        }
        matched, _ = match_chunk("FGO FGO Fate", entries, threshold=2)
        self.assertIn("FGO", matched)
        self.assertNotIn("Fate", matched)

    def test_process_single_chunk(self):
        entries = {"FGO": {"kind": "game", "file": "fgo.md"}}
        item = ("chunk_001", 10, "พูดถึง FGO ครับ")
        name, res, matched = _process_single_chunk(item, entries, {"FGO": 1}, 1, 1)
        self.assertEqual(name, "chunk_001")
        self.assertEqual(res["start_sec"], 10)
        self.assertIn("FGO", res["matched_keywords"])
        self.assertTrue(matched)

    def test_multithreaded_execution(self):
        entries = {"FGO": {"kind": "game", "file": "fgo.md"}}
        items = [("chunk_01", 0, "FGO"), ("chunk_02", 10, "nothing")]
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda it: _process_single_chunk(it, entries, {"FGO": 1}, 2, 1), items))
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0][0], "chunk_01")
        self.assertTrue(results[0][2])
        self.assertEqual(results[1][0], "chunk_02")
        self.assertFalse(results[1][2])

    def _run_chunks_signal_detection(self, chunk_texts: list[str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks_dir = ws / "chunks"
            chunks_dir.mkdir()
            for idx, text in enumerate(chunk_texts):
                (chunks_dir / f"chunk_{idx:02d}.txt").write_text(text, encoding="utf-8")
            return detect_signals_for_chunks(ws)

    def test_ghost_carryover_cleared_on_nongame_and_talk_outro_chunks(self):
        signals = self._run_chunks_signal_detection([
            "โปเกมอน pokemon โปเกมอน pokemon โปเกมอน pokemon โปเกมอน",
            "บะหมี่เผ็ดอร่อยมากเลยครับ นิชินคอลแลปส์มิกุ เพชร",
            "วันนี้กินขนมอร่อยมาก นิชินคอลแลปส์มิกุ เพชร",
            "kamen rider zeztz gavan infinity kamen rider",
            "ขอบคุณทุกคนที่มาดูนะครับ ชวน คุย ซูเปอร์แชทก่อนปิดไลฟ์",
        ])
        self.assertIn("pokemon_pvp", (signals["chunk_00"]["best_file"] or "").lower())
        self.assertIsNone(signals["chunk_01"]["best_file"])
        self.assertIsNone(signals["chunk_02"]["best_file"])
        self.assertIn("tokusatsu_project_red", (signals["chunk_03"]["best_file"] or "").lower())
        self.assertIsNone(signals["chunk_04"]["best_file"])
        self.assertEqual(signals["chunk_04"]["confidence"], 0.0)
        self.assertEqual(get_domain_guidance(signals["chunk_04"]), ([], ""))

    def test_short_ingame_dialogue_lull_preserves_continuity(self):
        signals = self._run_chunks_signal_detection([
            "เปิด weiss schwarz ลงการ์ด waiting room จั่วการ์ด",
            "เล่นการ์ด waiting room เล่นเกมต่อเลยครับ",
            "เอ้ยอันนี้เล่นไงวะ กลับขึ้นมือได้ป่ะ",
            "ถ้าไม่โดนแคนเซิลทำคอมโบดาเมจเล่นต่อ",
        ])
        self.assertIn("weiss_schwarz", (signals["chunk_00"]["best_file"] or "").lower())
        self.assertIn("weiss_schwarz", (signals["chunk_02"]["best_file"] or "").lower())
        self.assertIn("weiss_schwarz", (signals["chunk_03"]["best_file"] or "").lower())

    def test_thai_short_keyword_leading_and_trailing_boundaries(self):
        self.assertEqual(_count_keyword_hits("นึกว่ารส โอริโอ อ่ะครับ", "ริโอ"), 0)
        self.assertEqual(_count_keyword_hits("มาริโอ กับ ลูคาริโอ และ ริโอะ", "ริโอ"), 0)
        self.assertEqual(_count_keyword_hits("พูดถึง ริโอ ครับ", "ริโอ"), 1)
        self.assertEqual(_count_keyword_hits("ดูดีดู แบบยอดเยี่ยม", "ดีดู"), 0)
        self.assertEqual(_count_keyword_hits("พูดถึง ดีดู ครับ", "ดีดู"), 1)
        self.assertEqual(_count_keyword_hits("เล่นเกม", "เกม"), 1)
        self.assertEqual(_count_keyword_hits("นี้เล่นไงวะ", "เล่น"), 1)
        self.assertEqual(_count_keyword_hits("ทีมเฮโซ แบบเฮโซ", "เฮโซ"), 2)
        self.assertEqual(_count_keyword_hits("ลงเววูฟ", "เววูฟ"), 1)
        self.assertEqual(_count_keyword_hits("เก่งเวอร์มากอีซัง", "อีซัง"), 1)
        self.assertEqual(_count_keyword_hits("ไปทำงาน", "ทำงาน"), 1)

    def test_detect_signals_retains_title_anchor_unless_strong_pivot(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "info.json").write_text('{"title": "Tokusatsu Watch Party - Project R.E.D."}', encoding="utf-8")
            chunks = tmp_path / "chunks"
            chunks.mkdir()
            for i in range(8):
                if i < 5:
                    txt = "(00:01:00) เซนไคเจอร์ Project RED"
                elif i < 7:
                    txt = "(00:20:00) คุยเรื่องทั่วไป ขอบคุณทุกคน"
                else:
                    txt = "(00:30:00) โลกิ ดูเหมือนตัวนั้นเลย"
                (chunks / f"chunk_{i:02d}.txt").write_text(txt, encoding="utf-8")
            sigs = detect_signals_for_chunks(tmp_path)
            allowed = [Path(c["file"]).name for c in sigs["chunk_07"].get("candidates", [])]
            if sigs["chunk_07"].get("best_file"):
                allowed.append(Path(sigs["chunk_07"]["best_file"]).name)
            self.assertIn("Tokusatsu_Project_RED.md", allowed)

    def test_detect_signals_allows_multi_keyword_pivot_over_title_anchor(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / "info.json").write_text('{"title": "Tokusatsu Watch Party - Project R.E.D."}', encoding="utf-8")
            chunks = tmp_path / "chunks"
            chunks.mkdir()
            for i in range(6):
                (chunks / f"chunk_{i:02d}.txt").write_text("(00:01:00) เซนไคเจอร์ Project RED", encoding="utf-8")
            (chunks / "chunk_06.txt").write_text("(00:25:00) Deadlock Vindicta Grey Talon Bebop", encoding="utf-8")
            (chunks / "chunk_07.txt").write_text("(00:30:00) Deadlock Vindicta Grey Talon Bebop", encoding="utf-8")
            sigs = detect_signals_for_chunks(tmp_path)
            self.assertIn("deadlock", (sigs["chunk_07"]["best_file"] or "").lower())
            sigs_locked = detect_signals_for_chunks(tmp_path, lock_topic=True)
            w_unlocked = next(c["weight"] for c in sigs["chunk_07"]["candidates"] if "Tokusatsu_Project_RED.md" in c["file"])
            w_locked = next(c["weight"] for c in sigs_locked["chunk_07"]["candidates"] if "Tokusatsu_Project_RED.md" in c["file"])
            self.assertGreater(w_locked, w_unlocked)

    def test_process_chunks_local_cli_flags(self):
        ap = pcl.build_argument_parser()
        default_args = ap.parse_args(["/tmp/ws"])
        self.assertFalse(default_args.lock_topic)
        self.assertFalse(default_args.strict_unknown_gate)
        parsed = ap.parse_args(["/tmp/ws", "--lock-topic", "--strict-unknown-gate"])
        self.assertTrue(parsed.lock_topic)
        self.assertTrue(parsed.strict_unknown_gate)

    def test_load_or_detect_signals_recomputes_when_lock_topic_true(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ws = Path(tmp_dir)
            stale = {"chunk_00": {"best_file": "stale.md"}}
            fresh = {"chunk_00": {"best_file": "fresh.md"}}
            (ws / "signals.json").write_text(json.dumps(stale), encoding="utf-8")
            with patch.object(pcl, "detect_signals_for_chunks", return_value=fresh) as m_detect:
                cached = pcl._load_or_detect_signals(ws)
                self.assertEqual(cached, stale)
                m_detect.assert_not_called()

                recomputed = pcl._load_or_detect_signals(ws, lock_topic=True)
                self.assertEqual(recomputed, fresh)
                m_detect.assert_called_once_with(ws, lock_topic=True)
                self.assertEqual(json.loads((ws / "signals.json").read_text(encoding="utf-8")), fresh)

    def test_run_active_pipeline_forwards_lock_topic(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            ws = Path(tmp_dir)
            (ws / "chunks").mkdir()
            chunk = ws / "chunks" / "chunk_00.txt"
            chunk.write_text("(00:00:05) test\n", encoding="utf-8")
            args = pcl.build_argument_parser().parse_args([str(ws), "--lock-topic", "--no-enrich", "--no-lyrics-search", "--no-knowledge-reader"])
            ctx = pcl._PipelineContext(args, ws, "test-model", [chunk], None)
            with patch.object(pcl, "_prepare_transcript_mappings", return_value=([], [], False)), \
                 patch.object(pcl, "_load_or_detect_signals", return_value={}) as m_sig, \
                 patch.object(pcl, "_dispatch_pipeline_mode"):
                pcl._run_active_pipeline(ctx)
            m_sig.assert_called_once_with(ws, True)

    def test_dispatch_pipeline_mode_warns_group_with_gate_flags(self):
        ap = pcl.build_argument_parser()
        with tempfile.TemporaryDirectory() as tmp_dir:
            ws = Path(tmp_dir)
            for flag in ("--knowledge-gate", "--strict-unknown-gate"):
                args = ap.parse_args([str(ws), "--mode", "group", flag])
                with patch.object(pcl, "run_group_mode"), patch.object(pcl, "log_warn") as m_warn:
                    pcl._dispatch_pipeline_mode(args, ws, "m", [], {}, [], None, {})
                self.assertTrue(m_warn.called, f"Expected warning for --mode group with {flag}")
                self.assertIn("recursive", " ".join(str(a) for a in m_warn.call_args[0]).lower())

            plain_args = ap.parse_args([str(ws), "--mode", "group"])
            with patch.object(pcl, "run_group_mode"), patch.object(pcl, "log_warn") as m_warn:
                pcl._dispatch_pipeline_mode(plain_args, ws, "m", [], {}, [], None, {})
            m_warn.assert_not_called()

    def test_signal_detector_cli_accepts_lock_topic(self):
        script = Path(__file__).resolve().parent.parent / "skills" / "anibon-timestamper-local" / "scripts" / "signal_detector.py"
        with tempfile.TemporaryDirectory() as tmp_dir:
            ws = Path(tmp_dir)
            (ws / "info.json").write_text('{"title": "Tokusatsu Watch Party - Project R.E.D."}', encoding="utf-8")
            chunks = ws / "chunks"
            chunks.mkdir()
            for i in range(6):
                (chunks / f"chunk_{i:02d}.txt").write_text("(00:01:00) เซนไคเจอร์ Project RED", encoding="utf-8")
            (chunks / "chunk_06.txt").write_text("(00:25:00) Deadlock Vindicta Grey Talon Bebop", encoding="utf-8")
            (chunks / "chunk_07.txt").write_text("(00:30:00) Deadlock Vindicta Grey Talon Bebop", encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent / "lib")
            proc_plain = subprocess.run([sys.executable, str(script), str(ws)], capture_output=True, text=True, env=env)
            proc_locked = subprocess.run([sys.executable, str(script), str(ws), "--lock-topic"], capture_output=True, text=True, env=env)
            self.assertEqual(proc_plain.returncode, 0, msg=proc_plain.stderr)
            self.assertEqual(proc_locked.returncode, 0, msg=proc_locked.stderr)
            plain_out = json.loads(proc_plain.stdout)
            locked_out = json.loads(proc_locked.stdout)
            w_plain = next(c["weight"] for c in plain_out["chunk_07"]["candidates"] if "Tokusatsu_Project_RED.md" in c["file"])
            w_locked = next(c["weight"] for c in locked_out["chunk_07"]["candidates"] if "Tokusatsu_Project_RED.md" in c["file"])
            self.assertGreater(w_locked, w_plain)


if __name__ == "__main__":
    unittest.main()
