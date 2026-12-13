from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
for _rel in ("lib", "scripts", "skills/anibon-timestamper-local/scripts"):
    _p = str(_ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import process_chunks_local as pcl
import resolve_lyrics_anchors as rla
from process.chunk_enrichment import ChunkEnrichConfig, _maybe_recover_chunk_song
from process.music.chunk_scanner import SongRecoveryResult


class TestLyricsPipelineWiring(unittest.TestCase):
    def test_stage2_skips_shazam_when_stem_derived_anchor_overlaps(self) -> None:
        for src in ("stem_rms", "stem_bgm_speech"):
            with tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                anchors = [{"source": src, "offset_ms": 60000, "duration_sec": 30.0, "title": ""}]
                (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
                chunk = {"start_sec": 0, "end_sec": 150, "items": []}
                cfg = ChunkEnrichConfig(workspace=ws, audio_source=ws / "audio.wav")
                with patch("process.music.chunk_scanner._run_shazam_with_timeout") as mock_shazam, \
                     patch("process.music.chunk_scanner._probe_spectral_music", return_value=True):
                    res = _maybe_recover_chunk_song(chunk, "chunk_00", cfg)
                mock_shazam.assert_not_called()
                self.assertIsNone(res)

    def test_stage2_returns_resolved_lyrics_search_song_without_shazam(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [{
                "source": "lyrics_search",
                "offset_ms": 60000,
                "duration_sec": 30.0,
                "title": "ไม่อยากให้พ่อเหนื่อย",
                "artist": "พิสุทธิ์",
            }]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            chunk = {"start_sec": 0, "end_sec": 150, "items": []}
            cfg = ChunkEnrichConfig(workspace=ws, audio_source=ws / "audio.wav")
            with patch("process.music.chunk_scanner._run_shazam_with_timeout") as mock_shazam:
                res = _maybe_recover_chunk_song(chunk, "chunk_00", cfg)
            mock_shazam.assert_not_called()
            self.assertIsNotNone(res)
            self.assertEqual(res.title, "ไม่อยากให้พ่อเหนื่อย")
            self.assertEqual(res.artist, "พิสุทธิ์")
            self.assertEqual(res.recovered_items, ())

    def test_stage2_preserves_shazam_for_untagged_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [{"offset_ms": 60000, "duration_sec": 20.0}]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            chunk = {"start_sec": 0, "end_sec": 150, "items": []}
            cfg = ChunkEnrichConfig(workspace=ws, audio_source=ws / "audio.wav")
            fake_song = SongRecoveryResult("Idol", "YOASOBI", ())
            with patch("process.chunk_enrichment.scan_and_recover_chunk_song", return_value=fake_song) as mock_scan:
                res = _maybe_recover_chunk_song(chunk, "chunk_00", cfg)
            mock_scan.assert_called_once()
            self.assertEqual(res, fake_song)

    def test_cli_flag_and_active_pipeline_calls_lyrics_resolution_before_prep(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "chunks").mkdir()
            (ws / "chunks" / "chunk_00.txt").write_text("(00:00:05) test\n", encoding="utf-8")
            (ws / "music_anchors.json").write_text("[]", encoding="utf-8")
            ap = pcl.build_argument_parser()
            self.assertFalse(ap.parse_args([str(ws)]).no_lyrics_search)
            args = ap.parse_args([str(ws), "--no-knowledge-reader"])
            self.assertTrue(ap.parse_args([str(ws), "--no-lyrics-search"]).no_lyrics_search)

            ctx = pcl._PipelineContext(args, ws, "gemma-test", [ws / "chunks" / "chunk_00.txt"], None)
            order: list[str] = []
            with patch.object(pcl, "_run_lyrics_resolution", side_effect=lambda *a: order.append("lyrics")), \
                 patch.object(pcl, "_run_prep_stage", side_effect=lambda *a: order.append("prep")), \
                 patch.object(pcl, "_load_or_detect_signals", side_effect=lambda *a: order.append("signals") or {}), \
                 patch.object(pcl, "_dispatch_pipeline_mode", side_effect=lambda *a: order.append("pass1")):
                pcl._run_active_pipeline(ctx)
            self.assertEqual(order, ["lyrics", "prep", "signals", "pass1"])

    def test_run_lyrics_resolution_gates_and_catches_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ap = pcl.build_argument_parser()
            args = ap.parse_args([str(ws), "--endpoint", "http://local:1234/v1/chat/completions", "--api-key", "k1"])
            with patch("process.music.lyrics_resolver.resolve_workspace_lyrics") as m_res:
                pcl._run_lyrics_resolution(ws, "gemma", args)
            m_res.assert_not_called()

            (ws / "music_anchors.json").write_text("[]", encoding="utf-8")
            disabled = ap.parse_args([str(ws), "--no-lyrics-search"])
            with patch("process.music.lyrics_resolver.resolve_workspace_lyrics") as m_res:
                pcl._run_lyrics_resolution(ws, "gemma", disabled)
            m_res.assert_not_called()

            captured = {}
            def fake_resolve(path, cfg):
                captured["path"] = path
                captured["cfg"] = cfg
                return {"blocks": 1, "resolved": 1, "speech_bgm": 0, "unresolved": 0}
            with patch("process.music.lyrics_resolver.resolve_workspace_lyrics", side_effect=fake_resolve):
                pcl._run_lyrics_resolution(ws, "gemma", args)
            self.assertEqual(captured["path"], ws)
            self.assertEqual(captured["cfg"].endpoint, "http://local:1234/v1/chat/completions")
            self.assertEqual(captured["cfg"].model, "gemma")
            self.assertEqual(captured["cfg"].api_key, "k1")

            with patch("process.music.lyrics_resolver.resolve_workspace_lyrics", side_effect=RuntimeError("lm down")), \
                 patch.object(pcl, "log_warn") as m_warn:
                pcl._run_lyrics_resolution(ws, "gemma", args)
            self.assertTrue(m_warn.called)

    def test_resolve_lyrics_anchors_cli_dry_run_and_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "stem_rms", "rms": 0.035, "offset_ms": 60000, "duration_sec": 60.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            (ws / "raw_transcript.json").write_text(
                json.dumps([{"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่ ไม่อยากให้พ่อเหนื่อย"}]),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with patch("resolve_lyrics_anchors.resolve_workspace_lyrics") as m_res, \
                 redirect_stdout(buf):
                rla.main([str(ws), "--dry-run"])
            m_res.assert_not_called()
            self.assertIn("60", buf.getvalue())

            captured = {}
            def fake_run(path, cfg):
                captured["path"] = path
                captured["cfg"] = cfg
                return {"blocks": 1, "resolved": 1, "speech_bgm": 0, "unresolved": 0}
            with patch("resolve_lyrics_anchors.resolve_workspace_lyrics", side_effect=fake_run), \
                 redirect_stdout(io.StringIO()):
                rla.main([str(ws), "--endpoint", "http://host:1234/v1/chat/completions", "--model", "gemma", "--delay", "0.25"])
            self.assertEqual(captured["path"], ws.resolve())
            self.assertEqual(captured["cfg"].endpoint, "http://host:1234/v1/chat/completions")
            self.assertEqual(captured["cfg"].model, "gemma")
            self.assertAlmostEqual(captured["cfg"].delay_sec, 0.25)


if __name__ == "__main__":
    unittest.main()
