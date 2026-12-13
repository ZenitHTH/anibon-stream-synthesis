"""Unit tests for lib/process/mood_context.py."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from process.mood_context import load_chunk_mood_context


class TestMoodContext(unittest.TestCase):
    def _write_mood(self, tmpdir: str, payload: dict) -> Path:
        ws = Path(tmpdir)
        (ws / "mood_555.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        return ws

    def test_missing_file_returns_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_chunk_mood_context(Path(tmp), "chunk_01"), "")

    def test_missing_chunk_returns_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._write_mood(tmp, {"chunk_02": {"verdict": "QUIET"}})
            self.assertEqual(load_chunk_mood_context(ws, "chunk_01"), "")

    def test_verdict_fallbacks(self) -> None:
        cases = {
            "QUIET": ("คุยสบาย ๆ เลือกคำอิสระ", "พูดคุย"),
            "MEME_PULSE": ("ตลกปั่น ๆ แซวขำ ๆ", "แซว"),
            "ANGRY_TILT_PULSE": ("หัวร้อน/หงุดหงิดระบบเกมจริงจัง", "หัวร้อน"),
            "RAGE_QUIT_PULSE": ("ฟิวส์ขาด/อารมณ์เสียจัดจนประกาศเลิกเล่น", "ฟิวส์ขาด"),
        }
        for verdict, (expected_tone, expected_verb) in cases.items():
            with self.subTest(verdict=verdict), tempfile.TemporaryDirectory() as tmp:
                ws = self._write_mood(tmp, {"chunk_01": {"verdict": verdict}})
                out = load_chunk_mood_context(ws, "chunk_01")
                self.assertIn("💬 CHAT ATMOSPHERE (validate_mood):", out)
                self.assertIn(verdict, out)
                self.assertIn(expected_tone, out)
                self.assertIn(expected_verb, out)

    def test_custom_tone_and_verbs_override_fallback(self) -> None:
        payload = {
            "chunk_03": {
                "verdict": "MEME_PULSE",
                "tone": {
                    "tone": "แชทปั่นมุกเฉพาะกิจสุดฮา",
                    "verbs": ["ปั่นยับ", "ฮาแตก"],
                },
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._write_mood(tmp, payload)
            out = load_chunk_mood_context(ws, "chunk_03")
            self.assertIn("แชทปั่นมุกเฉพาะกิจสุดฮา", out)
            self.assertIn("ปั่นยับ / ฮาแตก", out)
            self.assertNotIn("ตลกปั่น ๆ แซวขำ ๆ", out)

    def test_cid_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._write_mood(tmp, {"chunk_01": {"verdict": "MEME_PULSE"}})
            from_short = load_chunk_mood_context(ws, "01")
            from_full = load_chunk_mood_context(ws, "chunk_01")
            self.assertEqual(from_short, from_full)
            self.assertIn("MEME_PULSE", from_short)

    def test_pulse_segments_included_when_present(self) -> None:
        payload = {
            "chunk_04": {
                "verdict": "ANGRY_TILT_PULSE",
                "segments": [
                    {"start": "00:10:00", "end": "00:12:00", "mood": "natural"},
                    {"start": "00:12:00", "end": "00:14:30", "mood": "angry_tilt"},
                ],
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._write_mood(tmp, payload)
            out = load_chunk_mood_context(ws, "04")
            self.assertIn("00:12:00-00:14:30 (angry_tilt)", out)
            self.assertNotIn("00:10:00-00:12:00", out)

    def test_top_emotes_dominant_mood_and_masking_rendered(self) -> None:
        payload = {
            "chunk_05": {
                "verdict": "QUIET",
                "emote_mood": "AFK_BRB_PULSE",
                "masking_required": True,
                "top_emotes": [
                    {"code": ":_noname:", "count": 5, "mood": "AFK_BRB_PULSE", "meaning": "ปู่โบ๊ตลุก AFK"},
                    {"code": ":_Slim:", "count": 2, "mood": "POLITICAL_ROLEPLAY_MEME", "meaning": "การเมืองมีม"},
                ],
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._write_mood(tmp, payload)
            out = load_chunk_mood_context(ws, "05")
            self.assertIn("- Dominant emote mood: AFK_BRB_PULSE", out)
            self.assertIn(":_noname: x5 (ปู่โบ๊ตลุก AFK)", out)
            self.assertIn(":_Slim: x2 (การเมืองมีม)", out)
            self.assertIn("masking-royal-news", out)


if __name__ == "__main__":
    unittest.main()
