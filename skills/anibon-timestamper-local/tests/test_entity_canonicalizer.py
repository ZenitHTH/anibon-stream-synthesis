"""Tests for cross-part entity canonicalization and updated Pass 1/Pass 2 prompt rules."""
import unittest

from process.entity_canonicalizer import canonicalize_cross_part_entities
from process.prompts import build_recursive_prompt
from process.summarizer_prompt import build_summarizer_prompt


class TestEntityCanonicalizer(unittest.TestCase):
    def test_preserves_dominant_sequel_number(self):
        stamps = [
            "03:09:04 - [Talk] ตกใจขนาดไฟล์เกม Mortal Shell 2 ที่ใหญ่ผิดปกติ",
            "03:23:50 - [Talk] ตกใจขนาดไฟล์เกม Mortal Shell ที่ใหญ่ถึง 60 GB",
            "03:48:22 - [Gameplay] เริ่มเล่น Mortal Shell 2 ในหมู่บ้าน Forlorn Village",
            "03:49:56 - [Talk] พูดคุยเรื่องขนาดไฟล์เกม Mortal Shell ที่มีขนาดใหญ่ถึง 60 GB",
        ]
        out = canonicalize_cross_part_entities(stamps)
        self.assertTrue(all("Mortal Shell 2" in line for line in out))
        self.assertNotIn("Mortal Shell 2 2", "\n".join(out))

    def test_unifies_near_duplicate_ascii_titles(self):
        stamps = [
            "00:50:47 - [Talk] แนะนำเกม Sand Raiders of Soe แนว Extraction Shooter",
            "00:56:40 - [Talk] พูดคุยเรื่อง Sand Raiders of Sophie ในช่วง Server Test",
            "01:00:45 - [Talk] สำรวจระบบ Inventory ในเกม Sand Raiders of Sophie",
            "03:05:05 - [Talk] พูดคุยเกี่ยวกับเกม Grave Seasons",
            "05:38:30 - [Talk] วิเคราะห์เกมแนวสืบสวน Graf Season ที่มีเนื้อเรื่องฆาตกรรม",
        ]
        out = canonicalize_cross_part_entities(stamps)
        self.assertIn("Sand Raiders of Sophie", out[0])
        self.assertNotIn("Sand Raiders of Soe", out[0])
        self.assertIn("Grave Seasons", out[4])
        self.assertNotIn("Graf Season", out[4])

    def test_does_not_merge_distinct_sequels(self):
        stamps = [
            "06:50:12 - [Talk] ดูตัวอย่างเกม Wo Long 2 Wings of Ember",
            "06:54:18 - [Talk] เซอร์ไพรส์เมื่อประกาศทำ Wo Long 2",
            "07:07:16 - [Talk] ตื่นเต้นกับข่าวลือ Wo Long: Fallen Dynasty ภาคต่อ",
        ]
        out = canonicalize_cross_part_entities(stamps)
        self.assertIn("Wo Long 2", out[0])
        self.assertIn("Wo Long: Fallen Dynasty", out[2])


class TestUpdatedPromptRules(unittest.TestCase):
    def test_recursive_prompt_has_sequel_and_ascii_garble_rules(self):
        chunk = {"_idx": 22, "items": [{"start": 3047, "text": "Sand Raider of Soe"}]}
        prompt = build_recursive_prompt(chunk, current_topic="", rolling_summary="")
        self.assertIn("NEVER drop sequel numbers", prompt)
        self.assertIn("truncated or mangled pure-ASCII", prompt)

    def test_summarizer_prompt_has_cross_part_canonicalization_rule(self):
        stamps = ["00:00:00 - [Talk] ทดสอบ"]
        prompt = build_summarizer_prompt(stamps)
        self.assertIn("CROSS-PART CANONICALIZATION", prompt)


if __name__ == "__main__":
    unittest.main()
