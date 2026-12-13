from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
LOCAL_SCRIPTS_DIR = PLUGIN_ROOT / "skills" / "anibon-timestamper-local" / "scripts"
LIB_DIR = PLUGIN_ROOT / "lib"

for p in (str(LIB_DIR), str(LOCAL_SCRIPTS_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import prepare_video as pv
import process_chunks_local as pcl


class TestPrepareTranscriptMappings(unittest.TestCase):
    def test_whisper_list_unknown_source_enables_garbled_cleaning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "raw_transcript.json").write_text(
                json.dumps([{"text": "สวัสดีครับ", "start": 0.0, "duration": 2.0}]),
                encoding="utf-8",
            )
            fake_garbled = [{"pattern": "foo", "replacement": "bar"}]
            with patch.object(pcl, "load_garbled_replacements", return_value=fake_garbled), \
                 patch.object(pcl, "load_mappings", return_value=[]):
                combined, garbled, clean_enabled = pcl._prepare_transcript_mappings(ws)

            self.assertTrue(clean_enabled)
            self.assertEqual(garbled, fake_garbled)
            self.assertEqual(combined, fake_garbled)

    def test_explicit_whisper_source_enables_garbled_cleaning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "info.json").write_text(json.dumps({"transcript_source": "whisper"}), encoding="utf-8")
            (ws / "raw_transcript.json").write_text(
                json.dumps([{"text": "ทดสอบ", "start": 0.0, "duration": 1.0}]),
                encoding="utf-8",
            )
            fake_garbled = [{"pattern": "a", "replacement": "b"}]
            with patch.object(pcl, "load_garbled_replacements", return_value=fake_garbled), \
                 patch.object(pcl, "load_mappings", return_value=[]):
                _, garbled, clean_enabled = pcl._prepare_transcript_mappings(ws)

            self.assertTrue(clean_enabled)
            self.assertEqual(garbled, fake_garbled)

    def test_human_or_manual_verified_source_skips_garbled_cleaning(self) -> None:
        for src_value in ("human", "manual", "manual-verified"):
            with self.subTest(transcript_source=src_value), tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                (ws / "info.json").write_text(
                    json.dumps({"transcript_source": src_value}),
                    encoding="utf-8",
                )
                (ws / "raw_transcript.json").write_text(
                    json.dumps([{"text": "Verified text", "start": 0.0, "duration": 1.0}]),
                    encoding="utf-8",
                )
                fake_mappings = [{"pattern": "m", "replacement": "n"}]
                with patch.object(pcl, "load_garbled_replacements", return_value=[{"pattern": "x", "replacement": "y"}]), \
                     patch.object(pcl, "load_mappings", return_value=fake_mappings):
                    combined, garbled, clean_enabled = pcl._prepare_transcript_mappings(ws)

                self.assertFalse(clean_enabled)
                self.assertEqual(garbled, [])
                self.assertEqual(combined, fake_mappings)


class TestPrepareVideoWhisperFallback(unittest.TestCase):
    def test_cli_help_exposes_whisper_fallback_flags(self) -> None:
        res = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "prepare_video.py"), "--help"],
            capture_output=True,
            text=True,
            cwd=str(PLUGIN_ROOT),
        )
        self.assertEqual(res.returncode, 0)
        for flag in ("--whisper-fallback", "--stem-first", "--whisper-endpoint", "--audiocpp-url"):
            self.assertIn(flag, res.stdout)

    def test_no_captions_with_whisper_fallback_and_stem_first_runs_batch_and_fix_before_chunking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            audio = ws / "audio.opus"
            audio.write_bytes(b"fake-audio")

            calls: list[list[str]] = []

            def fake_subproc_run(cmd, **kwargs):
                cmd_list = [str(c) for c in cmd]
                calls.append(cmd_list)
                joined = " ".join(cmd_list)
                if "batch_transcribe_slices.py" in joined:
                    (ws / "raw_transcript.json").write_text(
                        json.dumps([{"text": "สวัสดีครับ", "start": 1.0, "duration": 2.0}]),
                        encoding="utf-8",
                    )
                return subprocess.CompletedProcess(cmd, 0)

            argv = [
                "prepare_video.py",
                "https://www.youtube.com/watch?v=test123",
                "--workspace", str(ws),
                "--no-storyboard",
                "--whisper-fallback",
                "--stem-first",
                "--whisper-endpoint", "http://127.0.0.1:8082/inference",
                "--audiocpp-url", "http://127.0.0.1:8080/v1/tasks/run",
            ]

            with patch.object(sys, "argv", argv), \
                 patch.object(pv, "save_metadata", return_value=None), \
                 patch.object(pv, "download_transcript", side_effect=SystemExit(1)), \
                 patch.object(pv.subprocess, "run", side_effect=fake_subproc_run):
                pv.main()

            batch_calls = [c for c in calls if any("batch_transcribe_slices.py" in part for part in c)]
            fix_calls = [c for c in calls if any("fix_hallucinations.py" in part for part in c)]
            self.assertEqual(len(batch_calls), 1)
            self.assertEqual(len(fix_calls), 1)
            self.assertIn("--stem-first", batch_calls[0])
            self.assertIn("http://127.0.0.1:8082/inference", batch_calls[0])
            self.assertIn("http://127.0.0.1:8080/v1/tasks/run", batch_calls[0])
            self.assertIn("http://127.0.0.1:8082/inference", fix_calls[0])
            self.assertIn("http://127.0.0.1:8080/v1/tasks/run", fix_calls[0])
            self.assertLess(calls.index(batch_calls[0]), calls.index(fix_calls[0]))
            self.assertTrue((ws / "chunks" / "chunk_00.json").is_file())

    def test_no_captions_without_whisper_fallback_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            argv = [
                "prepare_video.py",
                "https://www.youtube.com/watch?v=test123",
                "--workspace", str(ws),
                "--no-storyboard",
            ]
            with patch.object(sys, "argv", argv), \
                 patch.object(pv, "save_metadata", return_value=None), \
                 patch.object(pv, "download_transcript", side_effect=SystemExit(1)):
                with self.assertRaises(SystemExit) as ctx:
                    pv.main()
            self.assertEqual(ctx.exception.code, 1)

    def test_no_captions_whisper_fallback_without_stem_first_and_downloads_audio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            calls: list[list[str]] = []

            def fake_subproc_run(cmd, **kwargs):
                cmd_list = [str(c) for c in cmd]
                calls.append(cmd_list)
                joined = " ".join(cmd_list)
                if "bestaudio/best" in joined:
                    (ws / "audio.m4a").write_bytes(b"dl-audio")
                elif "batch_transcribe_slices.py" in joined:
                    (ws / "raw_transcript.json").write_text(
                        json.dumps([{"text": "ทดสอบเสียง", "start": 0.5, "duration": 1.5}]),
                        encoding="utf-8",
                    )
                return subprocess.CompletedProcess(cmd, 0)

            argv = [
                "prepare_video.py",
                "https://www.youtube.com/watch?v=test123",
                "--workspace", str(ws),
                "--no-storyboard",
                "--whisper-fallback",
            ]

            with patch.object(sys, "argv", argv), \
                 patch.object(pv, "save_metadata", return_value=None), \
                 patch.object(pv, "download_transcript", side_effect=SystemExit(1)), \
                 patch.object(pv.subprocess, "run", side_effect=fake_subproc_run):
                pv.main()

            batch_calls = [c for c in calls if any("batch_transcribe_slices.py" in part for part in c)]
            fix_calls = [c for c in calls if any("fix_hallucinations.py" in part for part in c)]
            self.assertEqual(len(batch_calls), 1)
            self.assertEqual(len(fix_calls), 1)
            self.assertNotIn("--stem-first", batch_calls[0])
            self.assertTrue((ws / "chunks" / "chunk_00.json").is_file())

    def test_captions_present_skips_whisper_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)

            def fake_download(url, workspace, sub_langs=None):
                (workspace / "raw_transcript.json").write_text(
                    json.dumps([{"text": "มีซับอยู่แล้ว", "start": 0.0, "duration": 2.0}]),
                    encoding="utf-8",
                )

            argv = [
                "prepare_video.py",
                "https://www.youtube.com/watch?v=test123",
                "--workspace", str(ws),
                "--no-storyboard",
                "--whisper-fallback",
                "--stem-first",
            ]

            with patch.object(sys, "argv", argv), \
                 patch.object(pv, "save_metadata", return_value=None), \
                 patch.object(pv, "download_transcript", side_effect=fake_download), \
                 patch.object(pv.subprocess, "run") as mock_run:
                pv.main()

            mock_run.assert_not_called()
            self.assertTrue((ws / "chunks" / "chunk_00.json").is_file())


if __name__ == "__main__":
    unittest.main()
