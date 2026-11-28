from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

_ROOT = Path(__file__).resolve().parents[1]
_LIB = str(_ROOT / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import process.music.sensor as sensor
from process.music.sensor import TrackMetadata, recognize_shazam_slice
from process.music.song_context import format_song_prompt_section, load_chunk_songs
from process.stem_transcribe import StemSliceConfig, _scan_instrumental_shazam


class TestSongMetadataAndContext(unittest.TestCase):
    def test_track_metadata_defaults_backwards_compatible(self) -> None:
        meta = TrackMetadata("Unravel", "TK")
        self.assertEqual(meta.confidence, 1.0)
        self.assertEqual(meta.genre, "")
        self.assertEqual(meta.about, "")

    def test_recognize_shazam_slice_extracts_genre_and_capped_about(self) -> None:
        long_line = "A" * 200
        fake_resp = {
            "track": {
                "title": "Idol",
                "subtitle": "YOASOBI",
                "genres": {"primary": "J-Pop"},
                "sections": [
                    {
                        "type": "SONG",
                        "metadata": [
                            {"title": "Album", "text": "THE BOOK 3"},
                            {"title": "Released", "text": "2023"},
                        ],
                    },
                    {"type": "LYRICS", "text": [long_line, "Second line"]},
                ],
            }
        }
        fake_shazam_cls = MagicMock()
        fake_shazam_cls.return_value.recognize = AsyncMock(return_value=fake_resp)
        fake_mod = MagicMock(Shazam=fake_shazam_cls)
        with patch.dict(sys.modules, {"shazamio": fake_mod}):
            track = asyncio.run(recognize_shazam_slice("slice.wav"))

        self.assertIsNotNone(track)
        self.assertEqual(track.title, "Idol")
        self.assertEqual(track.artist, "YOASOBI")
        self.assertEqual(track.genre, "J-Pop")
        self.assertIn("Album: THE BOOK 3", track.about)
        self.assertLessEqual(len(track.about), 160)
        self.assertTrue(track.about.endswith("..."))

    def test_scan_instrumental_shazam_includes_genre_and_about(self) -> None:
        cfg = StemSliceConfig(slice_sec=120.0, run_shazam=True)
        meta = TrackMetadata("Idol", "YOASOBI", genre="J-Pop", about="Album: THE BOOK 3")
        with patch("process.stem_transcribe.recognize_shazam_slice", new=AsyncMock(return_value=meta)):
            anchor = _scan_instrumental_shazam(Path("inst.wav"), 60.0, cfg)
        self.assertIsNotNone(anchor)
        self.assertEqual(anchor["genre"], "J-Pop")
        self.assertEqual(anchor["about"], "Album: THE BOOK 3")
        self.assertEqual(anchor["offset_ms"], 60000)
        self.assertEqual(anchor["duration_sec"], 120.0)

    def test_load_chunk_songs_overlaps_merges_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {
                    "title": "Before",
                    "artist": "Art0",
                    "offset_ms": 0,
                    "duration_sec": 120.0,
                },
                {
                    "title": "Idol",
                    "artist": "YOASOBI",
                    "genre": "J-Pop",
                    "about": "Released: 2023",
                    "offset_ms": 120000,
                    "duration_sec": 120.0,
                },
                {
                    "title": "After",
                    "artist": "Art2",
                    "offset_ms": 300000,
                    "duration_sec": 60.0,
                },
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            enrich_dir = ws / "enrichment"
            enrich_dir.mkdir()
            (enrich_dir / "c01.json").write_text(
                json.dumps({"song": {"title": "idol", "artist": "yoasobi", "genre": ""}}),
                encoding="utf-8",
            )
            (enrich_dir / "c02.json").write_text(
                json.dumps({"song": {"title": "Blue Bird", "artist": "Ikimonogakari"}}),
                encoding="utf-8",
            )

            songs_c01 = load_chunk_songs(ws, 120.0, 240.0, cid="c01")
            self.assertEqual(len(songs_c01), 1)
            self.assertEqual(songs_c01[0]["title"], "Idol")
            self.assertEqual(songs_c01[0]["genre"], "J-Pop")

            songs_c02 = load_chunk_songs(ws, 120.0, 240.0, cid="c02")
            self.assertEqual([s["title"] for s in songs_c02], ["Idol", "Blue Bird"])

    def test_format_song_prompt_section_empty_and_populated(self) -> None:
        self.assertEqual(format_song_prompt_section([]), "")
        block = format_song_prompt_section(
            [
                {"title": "Idol", "artist": "YOASOBI", "genre": "J-Pop", "about": "Released: 2023"},
                {"title": "Mystery BGM", "artist": "Unknown", "genre": "", "about": ""},
            ]
        )
        self.assertIn("Idol — YOASOBI (แนว: J-Pop) | Released: 2023", block)
        self.assertIn("Mystery BGM — Unknown (แนว: ไม่ทราบแนว)", block)
        self.assertIn("lyrics", block)

    def test_stem_rms_anchor_loads_and_formats_lyrics_guidance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "stem_rms", "type": "music_bgm", "title": "", "artist": "", "rms": 0.042, "offset_ms": 60000, "duration_sec": 30.0},
                {"source": "stem_rms", "type": "music_bgm", "title": "", "artist": "", "rms": 0.088, "offset_ms": 90000, "duration_sec": 30.0},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            songs = load_chunk_songs(ws, 0.0, 150.0)
            self.assertEqual(len(songs), 1)
            self.assertAlmostEqual(songs[0]["rms"], 0.088, places=3)
            block = format_song_prompt_section(songs)
            self.assertIn("instrumental RMS=0.0880", block)
            self.assertIn("ห้ามเดาชื่อศิลปินเองถ้าไม่มีหลักฐาน", block)

    def test_titled_song_requests_music_tag_preserved_by_sanitize_and_prune(self) -> None:
        from common.timestamps import sanitize_timestamp_line
        from process.prune import _ensure_bookend_stamps

        block = format_song_prompt_section([{"source": "lyrics_search", "title": "ต้นไม้ของพ่อ", "artist": "เบิร์ด ธงไชย"}])
        self.assertIn("[Music]", block)
        self.assertIn("lyrics", block)
        music_line = "04:26:00 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย เวอร์ชันโลฟิ"
        self.assertEqual(sanitize_timestamp_line(music_line), music_line)
        self.assertEqual(sanitize_timestamp_line("00:01:00 - [เพลง] เปิดเพลง ไม่อยากให้พ่อเหนื่อย"), "00:01:00 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย")
        kept = _ensure_bookend_stamps(["00:00:00 - [Intro] start", "07:46:32 - [Ending] bye"], ["00:00:00 - [Intro] start", music_line, "07:46:32 - [Ending] bye"])
        self.assertIn(music_line, kept)

    def test_deduplicate_keeps_music_milestone_after_intro_under_two_minutes(self) -> None:
        from common.timestamps import deduplicate_consecutive_timestamps

        stamps = [
            "00:00:00 - [Intro] เปิดไลฟ์เตรียมความพร้อม",
            "00:01:49 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย ของ พิสุทธิ์ ทรัพย์วิจิตร",
            "00:07:32 - [Talk] แนะนำเกม Family Time",
        ]
        deduped = deduplicate_consecutive_timestamps(stamps, ensure_no_gaps=True)
        self.assertEqual(deduped, stamps)

    def test_deduplicate_merges_continuous_same_song_but_keeps_different_song(self) -> None:
        from common.timestamps import deduplicate_consecutive_timestamps

        stamps = [
            "04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย",
            "04:28:36 - [Talk] ทดสอบระบบโดเนทผ่าน TrueMoney",
            "04:33:41 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของเบิร์ด ธงไชย เวอร์ชันโลฟิ",
            "04:38:00 - [Music] เปิดเพลง ลมหนาว ของ Tea For Three",
        ]
        deduped = deduplicate_consecutive_timestamps(stamps, ensure_no_gaps=True)
        self.assertEqual(
            deduped,
            [
                "04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย",
                "04:28:36 - [Talk] ทดสอบระบบโดเนทผ่าน TrueMoney",
                "04:38:00 - [Music] เปิดเพลง ลมหนาว ของ Tea For Three",
            ],
        )


if __name__ == "__main__":
    unittest.main()
