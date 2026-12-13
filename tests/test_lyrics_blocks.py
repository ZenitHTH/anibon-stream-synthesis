from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from process.music.lyrics_blocks import MusicBlockConfig, collect_music_blocks


class TestLyricsBlocks(unittest.TestCase):
    def test_clusters_contiguous_stem_rms_strips_hallucinations_and_collects_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "stem_rms", "rms": 0.031, "offset_ms": 60000, "duration_sec": 30.0, "title": ""},
                {"source": "stem_rms", "rms": 0.038, "offset_ms": 90000, "duration_sec": 30.0, "title": ""},
                {"source": "stem_rms", "rms": 0.030, "offset_ms": 600000, "duration_sec": 30.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [
                {"start": 62.0, "text": "[?] สวัสดีที่สุดที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"},
                {"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่"},
                {"start": 80.0, "text": "ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย"},
                {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"},
                {"start": 605.0, "text": "เสียงสั้นๆ ก่อนตัด"},
            ]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
            (ws / "livechat").mkdir()
            (ws / "livechat" / "livechat_chunk_00.txt").write_text(
                "[00:00:30] user0: ก่อนเพลง\n"
                "[00:01:15] user1: เพลงอะไรครับ\n"
                "[00:03:00] user2: หลังเพลง\n",
                encoding="utf-8",
            )

            blocks = collect_music_blocks(ws, MusicBlockConfig(min_duration_sec=45.0, max_gap_sec=35.0))
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].anchor_indices, (0, 1))
            self.assertAlmostEqual(blocks[0].start_sec, 60.0)
            self.assertAlmostEqual(blocks[0].end_sec, 120.0)
            self.assertAlmostEqual(blocks[0].max_rms, 0.038)
            self.assertEqual(blocks[0].transcript_lines, ("พ่อเป็นคำที่ช่างยิ่งใหญ่", "ไม่อยากให้พ่อเหนื่อย"))
            self.assertGreater(blocks[0].hallucinated_ratio, 0.4)
            self.assertEqual(blocks[0].chat_lines, ("[00:01:15] user1: เพลงอะไรครับ",))

    def test_skips_instrumental_only_hallucination_and_titled_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "lyrics_search", "title": "Known", "offset_ms": 60000, "duration_sec": 60.0},
                {"source": "stem_bgm_speech", "title": "", "offset_ms": 180000, "duration_sec": 60.0},
                {"source": "stem_rms", "rms": 0.032, "offset_ms": 300000, "duration_sec": 60.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [{"start": 310.0, "text": "[?] ที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"}]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
            self.assertEqual(collect_music_blocks(ws), [])

    def test_respects_min_text_chars_and_preserves_anchor_indices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "stem_rms", "rms": 0.029, "start_ms": 120000, "duration_sec": 50.0, "title": ""},
                {"source": "stem_rms", "rms": 0.035, "start_ms": 10000, "duration_sec": 50.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [
                {"start": 15.0, "text": "สั้น"},
                {"start": 125.0, "text": "ท่อนฮุคยาวพอสำหรับค้นหา"},
            ]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")

            blocks = collect_music_blocks(ws, MusicBlockConfig(min_text_chars=12))
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].anchor_indices, (0,))
            self.assertAlmostEqual(blocks[0].start_sec, 120.0)

    def test_missing_files_return_empty_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(collect_music_blocks(Path(tmp)), [])


if __name__ == "__main__":
    unittest.main()
