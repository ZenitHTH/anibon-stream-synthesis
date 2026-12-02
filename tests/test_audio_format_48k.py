"""Unit tests for 48kHz stereo WAV standardization and direct vocal transcription."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

_LIB = str(Path(__file__).resolve().parent.parent / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import process.audio_separator_engine as engine
from process.music.chunk_scanner import SongScanConfig, SongScanRequest, _transcribe_vocals


class TestAudioFormat48k(unittest.TestCase):
    @patch("subprocess.run")
    def test_ensure_48k_stereo_wav_invokes_ffmpeg_48k_stereo(self, mock_run: MagicMock) -> None:
        src = Path("/tmp/in.opus")
        dst = Path("/tmp/out_48k.wav")
        res = engine.ensure_48k_stereo_wav(src, dst)
        self.assertEqual(res, dst)
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[0], "ffmpeg")
        ar_idx = cmd.index("-ar")
        ac_idx = cmd.index("-ac")
        codec_idx = cmd.index("-c:a")
        self.assertEqual(cmd[ar_idx + 1], "48000")
        self.assertEqual(cmd[ac_idx + 1], "2")
        self.assertEqual(cmd[codec_idx + 1], "pcm_s16le")

    @patch("process.audio_separator_engine.calculate_audio_duration", return_value=12.0)
    @patch("process.audio_separator_engine.run_whisper_transcription", return_value="สวัสดี")
    @patch("process.audio_separator_engine.convert_audio_to_16k_mono")
    @patch("process.audio_separator_engine.run_stem_separation")
    def test_recover_speech_passes_vocals_directly_without_16k_mono(
        self,
        mock_sep: MagicMock,
        mock_16k: MagicMock,
        mock_whisper: MagicMock,
        _mock_dur: MagicMock,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            vocals = out_dir / "vocals.wav"
            inst = out_dir / "instrumental.wav"
            mock_sep.return_value = (vocals, inst)
            res = engine.recover_speech_from_mixed_audio(out_dir / "mix.wav", out_dir)
        mock_16k.assert_not_called()
        mock_whisper.assert_called_once_with(vocals)
        self.assertEqual(res.transcript_text, "สวัสดี")

    def test_chunk_scanner_transcribe_vocals_passes_vocals_directly_without_16k_mono(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            vocals_wav = work_dir / "vocals.wav"
            vocals_wav.write_bytes(b"RIFF")
            req = SongScanRequest({"start_sec": 120, "end_sec": 180, "items": []}, Path("a.m4a"), work_dir)
            cfg = SongScanConfig(whisper_bin="/bin/whisper-cli", whisper_model="/models/ggml.bin")
            segs = [{"offsets": {"from": 2000, "to": 4000}, "text": "ทดสอบเสียง"}]
            with patch("process.music.chunk_scanner.convert_audio_to_16k_mono", create=True) as mock_16k, \
                 patch("process.music.chunk_scanner.run_whisper_slice", return_value=("ทดสอบเสียง", segs)) as mock_whisper:
                items = _transcribe_vocals(vocals_wav, req, cfg)
        mock_16k.assert_not_called()
        mock_whisper.assert_called_once_with("/bin/whisper-cli", "/models/ggml.bin", str(vocals_wav))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "ทดสอบเสียง")


if __name__ == "__main__":
    unittest.main()
