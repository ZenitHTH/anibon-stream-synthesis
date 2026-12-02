from __future__ import annotations

import asyncio
import builtins
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

_ROOT = Path(__file__).resolve().parents[1]
_LIB = str(_ROOT / "lib")
_SCRIPTS = str(_ROOT / "scripts")
for _p in (_LIB, _SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import batch_transcribe_slices as bts
import process.music.sensor as sensor
from process.music.sensor import TrackMetadata
from process.stem_transcribe import (
    StemSliceConfig,
    save_shazam_anchors,
    separate_and_scan_slice,
)


class TestStemTranscribe(unittest.TestCase):
    def test_separate_and_scan_slice_returns_vocals_and_shazam_anchor(self) -> None:
        cfg = StemSliceConfig(
            slice_sec=120.0,
            audiocpp_url="http://127.0.0.1:8080/v1/tasks/run",
            whisper_endpoint="http://127.0.0.1:8082/inference",
            run_shazam=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            raw_wav = work_dir / "raw.wav"
            vocals = work_dir / "vocals.wav"
            inst = work_dir / "instrumental.wav"
            raw_wav.write_bytes(b"RIFF")
            vocals.write_bytes(b"RIFF")
            inst.write_bytes(b"RIFF")

            shazam_mock = AsyncMock(return_value=TrackMetadata("Unravel", "TK"))
            with patch(
                "process.stem_transcribe.separate_via_audiocpp_api",
                return_value=(vocals, inst),
            ) as sep_mock, patch(
                "process.stem_transcribe.recognize_shazam_slice",
                new=shazam_mock,
            ):
                out_wav, anchor = separate_and_scan_slice(
                    raw_wav, work_dir, cfg, offset_sec=120.0
                )

        self.assertEqual(out_wav, vocals)
        sep_mock.assert_called_once_with(raw_wav, work_dir, server_url=cfg.audiocpp_url)
        shazam_mock.assert_awaited_once_with(str(inst))
        self.assertIsNotNone(anchor)
        self.assertEqual(anchor["title"], "Unravel")
        self.assertEqual(anchor["artist"], "TK")
        self.assertEqual(anchor["offset_ms"], 120000)

    def test_separate_and_scan_slice_falls_back_on_audiocpp_runtime_error(self) -> None:
        cfg = StemSliceConfig(
            slice_sec=120.0,
            audiocpp_url="http://127.0.0.1:8080/v1/tasks/run",
            whisper_endpoint="http://127.0.0.1:8082/inference",
            run_shazam=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            raw_wav = work_dir / "raw.wav"
            raw_wav.write_bytes(b"RIFF")
            with patch(
                "process.stem_transcribe.separate_via_audiocpp_api",
                side_effect=RuntimeError("connection refused"),
            ):
                out_wav, anchor = separate_and_scan_slice(raw_wav, work_dir, cfg)
        self.assertEqual(out_wav, raw_wav)
        self.assertIsNone(anchor)

    def test_save_shazam_anchors_writes_music_anchors_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [{"title": "Song A", "artist": "Art", "offset_ms": 120000, "start_ms": 120000}]
            out = save_shazam_anchors(anchors, ws)
            self.assertEqual(out, ws / "music_anchors.json")
            self.assertTrue(out.is_file())
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded, anchors)

    def test_recognize_shazam_slice_warns_once_on_import_error(self) -> None:
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "shazamio":
                raise ImportError("No module named 'shazamio'")
            return real_import(name, *args, **kwargs)

        with patch.object(sensor, "_SHAZAM_IMPORT_WARNED", False), \
             patch("process.music.sensor.log_warn") as warn_mock, \
             patch("builtins.__import__", side_effect=fake_import):
            first = asyncio.run(sensor.recognize_shazam_slice("a.wav"))
            second = asyncio.run(sensor.recognize_shazam_slice("b.wav"))
        self.assertIsNone(first)
        self.assertIsNone(second)
        warn_mock.assert_called_once()

    def test_extract_slice_wav_uses_48k_stereo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_wav = Path(tmp) / "slice.wav"
            def fake_run(cmd, **_kwargs):
                out_wav.write_bytes(b"RIFF")
                return MagicMock(returncode=0)

            with patch("batch_transcribe_slices.subprocess.run", side_effect=fake_run) as run_mock:
                ok = bts.extract_slice_wav(Path("in.mp4"), 0.0, 120.0, out_wav)
        self.assertTrue(ok)
        cmd = run_mock.call_args[0][0]
        self.assertIn("48000", cmd)
        self.assertEqual(cmd[cmd.index("-ar") + 1], "48000")
        self.assertEqual(cmd[cmd.index("-ac") + 1], "2")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "pcm_s16le")

    def test_batch_stem_first_routes_vocals_to_whisper_and_saves_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            audio = ws / "video.mp4"
            audio.write_bytes(b"mp4")
            cache_dir = ws / "whisper_slices_cache"
            out_json = ws / "raw_transcript.json"
            vocals_wav = ws / "vocals_stub.wav"
            vocals_wav.write_bytes(b"RIFF")

            cfg = StemSliceConfig(slice_sec=120.0, run_shazam=True)
            anchor = {"title": "Idol", "artist": "YOASOBI", "offset_ms": 0, "start_ms": 0}
            whisper_resp = {"segments": [{"start": 1.0, "end": 3.0, "text": "สวัสดี"}]}

            with patch("batch_transcribe_slices.get_audio_duration", return_value=100.0), \
                 patch("batch_transcribe_slices.extract_slice_wav", return_value=True), \
                 patch("batch_transcribe_slices.separate_and_scan_slice", return_value=(vocals_wav, anchor)) as sep_mock, \
                 patch("batch_transcribe_slices.query_whisper_server", return_value=whisper_resp) as wh_mock:
                ok = bts.run_batch_transcription(
                    audio, cache_dir, out_json, cfg.whisper_endpoint,
                    workers=1, slice_dur=120.0, stem_cfg=cfg,
                )

            self.assertTrue(ok)
            sep_mock.assert_called_once()
            wh_mock.assert_called_once_with(cfg.whisper_endpoint, vocals_wav)
            self.assertTrue((cache_dir / "slice_0000.json").is_file())
            self.assertTrue((ws / "music_anchors.json").is_file())
            saved_anchors = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_anchors[0]["title"], "Idol")

    def test_cli_defaults_for_stem_first_and_standard_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            audio = ws / "a.mp4"
            audio.write_bytes(b"x")
            with patch("batch_transcribe_slices.run_batch_transcription", return_value=True) as run_mock, \
                 patch.object(sys, "argv", ["batch_transcribe_slices.py", str(audio), "-w", str(ws), "--stem-first"]):
                rc = bts.main()
            self.assertEqual(rc, 0)
            kwargs = run_mock.call_args.kwargs
            self.assertEqual(kwargs["workers"], 1)
            self.assertEqual(kwargs["slice_dur"], 120.0)
            self.assertIsNotNone(kwargs["stem_cfg"])
            self.assertFalse(kwargs["stem_cfg"].run_shazam)

            with patch("batch_transcribe_slices.run_batch_transcription", return_value=True) as run_mock, \
                 patch.object(sys, "argv", ["batch_transcribe_slices.py", str(audio), "-w", str(ws), "--stem-first", "--shazam"]):
                rc = bts.main()
            self.assertEqual(rc, 0)
            self.assertTrue(run_mock.call_args.kwargs["stem_cfg"].run_shazam)

            with patch("batch_transcribe_slices.run_batch_transcription", return_value=True) as run_mock, \
                 patch.object(sys, "argv", ["batch_transcribe_slices.py", str(audio), "-w", str(ws)]):
                rc = bts.main()
            self.assertEqual(rc, 0)
            kwargs = run_mock.call_args.kwargs
            self.assertEqual(kwargs["slice_dur"], 600.0)
            self.assertIsNone(kwargs["stem_cfg"])

    def test_shazam_delay_sleeps_before_recognition(self) -> None:
        cfg = StemSliceConfig(slice_sec=30.0, run_shazam=True, shazam_delay_sec=2.0)
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            raw_wav = work_dir / "raw.wav"
            vocals = work_dir / "vocals.wav"
            inst = work_dir / "instrumental.wav"
            for p in (raw_wav, vocals, inst):
                p.write_bytes(b"RIFF")
            shazam_mock = AsyncMock(return_value=TrackMetadata("Song", "Art"))
            with patch("process.stem_transcribe.separate_via_audiocpp_api", return_value=(vocals, inst)), \
                 patch("process.stem_transcribe.recognize_shazam_slice", new=shazam_mock), \
                 patch("process.stem_transcribe.time.sleep") as sleep_mock:
                out_wav, anchor = separate_and_scan_slice(raw_wav, work_dir, cfg, offset_sec=30.0)
        sleep_mock.assert_called_once_with(2.0)
        self.assertEqual(out_wav, vocals)
        self.assertEqual(anchor["title"], "Song")

    def test_recognize_shazam_slice_closes_http_client_on_success_and_error(self) -> None:
        fake_http = MagicMock()
        fake_http.close = AsyncMock()
        fake_shazam = MagicMock()
        fake_shazam.http_client = fake_http
        fake_shazam.recognize = AsyncMock(return_value={"track": {"title": "T", "subtitle": "A"}})
        fake_mod = MagicMock(Shazam=MagicMock(return_value=fake_shazam))
        with patch.dict(sys.modules, {"shazamio": fake_mod}):
            ok_res = asyncio.run(sensor.recognize_shazam_slice("ok.wav"))
        self.assertEqual(ok_res, TrackMetadata("T", "A"))
        fake_http.close.assert_awaited_once()

        fake_http.close.reset_mock()
        fake_shazam.recognize = AsyncMock(side_effect=RuntimeError("boom"))
        with patch.dict(sys.modules, {"shazamio": fake_mod}):
            err_res = asyncio.run(sensor.recognize_shazam_slice("err.wav"))
        self.assertIsNone(err_res)
        fake_http.close.assert_awaited_once()

    def test_cached_slice_restores_shazam_anchor_without_rescanning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cache_dir = ws / "whisper_slices_cache"
            cache_dir.mkdir(parents=True)
            anchor = {"source": "shazam", "title": "Blue Bird", "artist": "Ikimonogakari", "offset_ms": 0}
            cached = {"segments": [{"start": 1.0, "end": 4.0, "text": "ร้องเพลง"}], "shazam_anchor": anchor}
            (cache_dir / "slice_0000.json").write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")

            audio = ws / "video.mp4"
            audio.write_bytes(b"mp4")
            out_json = ws / "raw_transcript.json"
            with patch("batch_transcribe_slices.get_audio_duration", return_value=20.0), \
                 patch("batch_transcribe_slices.separate_and_scan_slice") as sep_mock, \
                 patch("batch_transcribe_slices.query_whisper_server") as wh_mock:
                ok = bts.run_batch_transcription(
                    audio, cache_dir, out_json, "http://127.0.0.1:8082/inference",
                    workers=1, slice_dur=30.0, stem_cfg=StemSliceConfig(slice_sec=30.0),
                )
            self.assertTrue(ok)
            sep_mock.assert_not_called()
            wh_mock.assert_not_called()
            anchors = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertEqual(anchors[0]["title"], "Blue Bird")

    def test_detect_instrumental_music_from_loud_vs_silent_wav(self) -> None:
        import array
        import wave
        from process.stem_transcribe import detect_instrumental_music, measure_wav_rms

        with tempfile.TemporaryDirectory() as tmp:
            silent_wav = Path(tmp) / "silent.wav"
            loud_wav = Path(tmp) / "loud.wav"
            for path, amp in ((silent_wav, 10), (loud_wav, 6000)):
                with wave.open(str(path), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(array.array("h", [amp, -amp] * 2000).tobytes())

            cfg = StemSliceConfig(slice_sec=30.0, music_rms_threshold=0.025)
            self.assertLess(measure_wav_rms(silent_wav), 0.025)
            self.assertIsNone(detect_instrumental_music(silent_wav, 60.0, cfg))
            hit = detect_instrumental_music(loud_wav, 60.0, cfg)
            self.assertIsNotNone(hit)
            self.assertEqual(hit["source"], "stem_rms")
            self.assertGreaterEqual(hit["rms"], 0.025)


if __name__ == "__main__":
    unittest.main()
