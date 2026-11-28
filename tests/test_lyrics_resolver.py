from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from process.music.lyrics_resolver import LyricsResolveConfig, resolve_workspace_lyrics
from process.music.lyrics_search import SearchHit
from process.music.song_context import format_song_prompt_section, load_chunk_songs


class TestLyricsResolver(unittest.TestCase):
    def _seed_workspace(self, ws: Path) -> None:
        anchors = [
            {"source": "stem_rms", "type": "music_bgm", "rms": 0.035, "offset_ms": 60000, "duration_sec": 30.0, "title": "", "artist": ""},
            {"source": "stem_rms", "type": "music_bgm", "rms": 0.037, "offset_ms": 90000, "duration_sec": 30.0, "title": "", "artist": ""},
        ]
        (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
        segs = [{"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่"}, {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"}]
        (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")

    def test_resolves_song_and_updates_all_cluster_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            lm_replies = iter([
                '```json\n{"is_song": true, "queries": ["ไม่อยากให้พ่อเหนื่อย"], "theme": "เพลงรักพ่อ"}\n```',
                '{"matched": true, "confidence": 0.92, "title": "ไม่อยากให้พ่อเหนื่อย", "artist": "พิสุทธิ์ ทรัพย์วิจิตร", "genre": "Thai Pop", "about": "เพลงเฉลิมพระเกียรติ"}',
            ])
            hits = [SearchHit("youtube", "MV ไม่อยากให้พ่อเหนื่อย", "พิสุทธิ์ ทรัพย์วิจิตร", "จะเดินตามคำสอนพ่อ")]
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"), search_fn=lambda q: hits, lm_fn=lambda **kw: next(lm_replies)
            )
            self.assertEqual(stats, {"blocks": 1, "resolved": 1, "speech_bgm": 0, "unresolved": 0})
            saved = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertEqual(len(saved), 2)
            self.assertTrue(all(a["source"] == "lyrics_search" and a["title"] == "ไม่อยากให้พ่อเหนื่อย" for a in saved))

    def test_marks_bgm_plus_talk_without_calling_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            (ws / "raw_transcript.json").write_text(json.dumps([
                {"start": 65.0, "text": "เฮ้ยทุกคน บอสตัวนี้ตีแรงมากเลยนะ ระวังด้วย"}
            ]), encoding="utf-8")
            called: list = []
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"),
                search_fn=lambda q: called.append(q) or [],
                lm_fn=lambda **kw: '{"is_song": false, "queries": [], "theme": ""}',
            )
            self.assertEqual(called, [])
            self.assertEqual(stats, {"blocks": 1, "resolved": 0, "speech_bgm": 1, "unresolved": 0})
            saved = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertTrue(all(a["source"] == "stem_bgm_speech" for a in saved))
            self.assertEqual(load_chunk_songs(ws, 60.0, 120.0), [])

    def test_malformed_lm_json_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"), search_fn=lambda q: [], lm_fn=lambda **kw: "not json at all"
            )
            self.assertEqual(stats, {"blocks": 1, "resolved": 0, "speech_bgm": 0, "unresolved": 1})
            saved = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertEqual(len(saved), 2)
            self.assertTrue(all(a["source"] == "stem_rms" for a in saved))

    def test_fenced_trailing_prose_and_stage2_malformed_stores_theme(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            replies = iter([
                '```json\n{"is_song": true, "queries": ["คำสอนพ่อ", "เพลงพ่อ", "เกินสอง"], "theme": "เพลงรักพ่อ"}\n```\nสรุปผลด้านบน',
                "invalid {json reply",
            ])
            seen_queries: list = []
            hits = [SearchHit("lrclib", "Track", "Artist", "Snippet")]
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"),
                search_fn=lambda q: seen_queries.append(q) or hits,
                lm_fn=lambda **kw: next(replies),
            )
            self.assertEqual(seen_queries, [["คำสอนพ่อ", "เพลงพ่อ"]])
            self.assertEqual(stats, {"blocks": 1, "resolved": 0, "speech_bgm": 0, "unresolved": 1})
            saved = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertTrue(all(a["source"] == "stem_rms" and a["about"] == "เพลงรักพ่อ" for a in saved))

    def test_resume_skips_titled_and_instrumental_hallucinations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "lyrics_search", "rms": 0.04, "offset_ms": 0, "duration_sec": 60.0, "title": "Known", "artist": "A"},
                {"source": "stem_rms", "rms": 0.03, "offset_ms": 120000, "duration_sec": 60.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [{"start": 130.0, "text": "[?] ที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"}]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
            calls: list = []
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"),
                search_fn=lambda q: calls.append(q) or [],
                lm_fn=lambda **kw: calls.append(kw) or "",
            )
            self.assertEqual(calls, [])
            self.assertEqual(stats, {"blocks": 0, "resolved": 0, "speech_bgm": 0, "unresolved": 0})

    def test_default_lm_forwards_config_to_call_local(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            cfg = LyricsResolveConfig("http://localhost:1234", "qwen", api_key="k123")
            with patch("process.music.lyrics_resolver.call_local", return_value='{"is_song": false, "queries": [], "theme": ""}') as mock_lm:
                stats = resolve_workspace_lyrics(ws, cfg, search_fn=lambda q: [])
            self.assertEqual(stats["speech_bgm"], 1)
            mock_lm.assert_called_once()
            self.assertEqual(mock_lm.call_args.kwargs.get("api_key"), "k123")

    def test_unresolved_stem_rms_theme_appears_in_song_context(self) -> None:
        sec = format_song_prompt_section([{"source": "stem_rms", "title": "", "rms": 0.035, "about": "เพลงเฉลิมพระเกียรติ/รักพ่อ"}])
        self.assertIn("เพลงเฉลิมพระเกียรติ/รักพ่อ", sec)


if __name__ == "__main__":
    unittest.main()
