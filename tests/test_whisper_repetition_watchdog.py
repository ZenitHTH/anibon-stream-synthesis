# tests/test_whisper_repetition_watchdog.py
from __future__ import annotations

import unittest
from process.whisper_dispatcher import detect_repetition_anomaly, scrub_repetition_loop

class TestWhisperRepetitionWatchdog(unittest.TestCase):
    def test_single_token_loop(self):
        text = "คุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณ"
        self.assertTrue(detect_repetition_anomaly(text))

    def test_multi_token_loop(self):
        text = "เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย"
        self.assertTrue(detect_repetition_anomaly(text))

    def test_normal_speech(self):
        text = "วันนี้เรามาสร้างบ้านกลางลาวาในมายคราฟกันนะครับทุกคน"
        self.assertFalse(detect_repetition_anomaly(text))

    def test_whisper_hum_loop(self):
        text = "มมมมมมมมมมมมมมมมมมมมมมมมม"
        self.assertTrue(detect_repetition_anomaly(text))

    def test_whisper_repeated_interjection(self):
        text = "เฮ้ย เฮ้ย เฮ้ย เฮ้ย เฮ้ย เฮ้ย เฮ้ย"
        self.assertTrue(detect_repetition_anomaly(text))

    def test_normal_speech_with_short_repetition(self):
        text = "เดี๋ยวเราไปดูบ้านใหม่กันนะครับทุกคน สวยมากๆๆ และมีของเยอะมาก"
        self.assertFalse(detect_repetition_anomaly(text))

    def test_scrub_repetition_loop(self):
        loop_single = "คุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณคุณ"
        self.assertEqual(scrub_repetition_loop(loop_single), "")

        loop_phrase = "เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย เกิดไปโร่ของเมืองไทย"
        self.assertEqual(scrub_repetition_loop(loop_phrase), "เกิดไปโร่ของเมืองไทย")

        loop_hum = "มมมมมมมมมมมมมมมมมมมมมมมมม"
        self.assertEqual(scrub_repetition_loop(loop_hum), "")


class TestWhisperOffsetCalibration(unittest.TestCase):
    def test_extract_opening_speech_ref_skips_english_preroll_for_thai(self):
        from process.whisper_dispatcher import _extract_opening_speech_ref
        events = [
            {"tStartMs": 7000, "segs": [{"utf8": "Can you hear my heartbeat"}]},
            {"tStartMs": 188000, "segs": [{"utf8": "สวัสดีทุกคนนะครับยินดีต้อนรับเข้าสู่ไลฟ์วันนี้"}]},
        ]
        ref_clean, anchor_sec = _extract_opening_speech_ref(events)
        self.assertAlmostEqual(anchor_sec, 188.0)
        self.assertIn("สวสดทกคน", ref_clean)
        self.assertNotIn("heartbeat", ref_clean)

    def test_detect_audio_offset_returns_zero_when_direct_probe_matches(self):
        import json, tempfile, os
        from unittest.mock import patch
        from process.whisper_dispatcher import detect_audio_transcript_offset

        events = [
            {"tStartMs": 7000, "segs": [{"utf8": "Can you hear my heartbeat"}]},
            {"tStartMs": 188000, "segs": [{"utf8": "สวัสดีทุกคนนะครับยินดีต้อนรับเข้าสู่ไลฟ์วันนี้"}]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tr_path = os.path.join(tmp, "raw_transcript.json")
            with open(tr_path, "w", encoding="utf-8") as f:
                json.dump({"events": events}, f, ensure_ascii=False)
            with patch("process.whisper_dispatcher.slice_audio", return_value=True) as mock_slice, \
                 patch("process.whisper_dispatcher.run_whisper_slice",
                       return_value=("สวัสดีทุกคนนะครับยินดีต้อนรับเข้าสู่ไลฟ์วันนี้", [])):
                offset = detect_audio_transcript_offset("dummy.mp4", tr_path, "wbin", "mbin")
            self.assertEqual(offset, 0.0)
            self.assertEqual(mock_slice.call_args[0][1], 186)


if __name__ == "__main__":
    unittest.main()
