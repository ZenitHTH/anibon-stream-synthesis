import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from common.cleaner import clean_text, clean_text_with_count, load_replacements
from common.resources import resource_path


class TestCleanerV2(unittest.TestCase):
    def test_v2_schema_and_word_boundary_patterns(self):
        compiled = load_replacements(resource_path("garbled_replacements.json"))
        self.assertGreater(len(compiled), 2000)
        cleaned, count = clean_text_with_count("เล่น 2SKO กับปู่บอท", compiled)
        self.assertIn("2XKO", cleaned)
        self.assertIn("ปู่โบ๊ต", cleaned)
        self.assertGreaterEqual(count, 2)

    def test_xml_cleaning_does_not_double_escape_ampersand(self):
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "chunk_01.xml"
            xml_path.write_text(
                '<transcript start_sec="0"><item timestamp="00:00:01">Tom &amp; Jerry เล่น 2SKO</item></transcript>',
                encoding="utf-8",
            )
            tree = ET.parse(xml_path)
            for item in tree.getroot().iter("item"):
                item.text = clean_text((item.text or "").strip())
            tree.write(xml_path, encoding="utf-8", xml_declaration=False)
            raw_out = xml_path.read_text(encoding="utf-8")
            self.assertIn("Tom &amp; Jerry เล่น 2XKO", raw_out)
            self.assertNotIn("&amp;amp;", raw_out)

    def test_correct_transcript_preserves_word_boundaries(self):
        from common.cleaner import correct_transcript
        mappings = {
            "mappings": [
                {
                    "correct": "2XKO",
                    "patterns": [r"\b2SKO\b"],
                    "exclude_if_contains": [],
                }
            ]
        }
        transcript = [
            {"text": "เล่น 2SKO ตรงนี้"},
            {"text": "เลข 12SKO99 ไม่ควรแก้"},
        ]
        corrected = correct_transcript(transcript, mappings)
        self.assertEqual(corrected[0]["text"], "เล่น 2XKO ตรงนี้")
        self.assertEqual(corrected[1]["text"], "เลข 12SKO99 ไม่ควรแก้")

    def test_compile_mapping_entries_cached(self):
        from common.cleaner import compile_mapping_entries
        entries = [
            {"correct": "FGO", "patterns": ["เฟท", "fgo"]}
        ]
        res1 = compile_mapping_entries(entries)
        res2 = compile_mapping_entries(entries)
        self.assertIs(res1, res2)

    def test_short_latin_pattern_does_not_corrupt_midword_thai(self):
        from common.cleaner import compile_mapping_entries, clean_text_with_count
        compiled = compile_mapping_entries([
            {"correct": "Super Chat", "patterns": ["superช"]},
            {"correct": "Nintendo Direct", "patterns": ["N dirก"]},
        ])
        cleaned, _ = clean_text_with_count("เทกะsuperชฟช superช ไฮbridก", compiled)
        self.assertNotIn("เทกะSuper Chatฟช", cleaned)
        self.assertIn("Super Chat", cleaned)

    def test_pad_ascii_replacement_spaces_adjacent_thai(self):
        from common.cleaner import pad_ascii_replacement, compile_mapping_entries, clean_text_with_count
        self.assertEqual(pad_ascii_replacement("เล่นNintendoอยู่", 4, 12, "Nintendo"), " Nintendo ")
        self.assertEqual(pad_ascii_replacement("เล่น Nintendo อยู่", 5, 13, "Nintendo"), "Nintendo")
        compiled = compile_mapping_entries([{"correct": "Nintendo", "patterns": ["Nintando"]}])
        cleaned, count = clean_text_with_count("เล่นNintandoอยู่", compiled)
        self.assertEqual(cleaned, "เล่น Nintendo อยู่")
        self.assertEqual(count, 1)

    def test_garbled_dictionary_excludes_unsafe_bare_substrings(self):
        compiled = load_replacements(resource_path("garbled_replacements.json"))
        cleaned, count = clean_text_with_count("เทกะsuperชฟช ซatก swี่ก N dirก", compiled)
        self.assertNotIn("Super Chat", cleaned)
        self.assertNotIn("Superchat", cleaned)
        self.assertNotIn("Switch", cleaned)
        self.assertNotIn("Nintendo Direct", cleaned)
        self.assertEqual(count, 0)

    def test_boundary_rules_for_thai_ascii_and_mixed_literals(self):
        from common.cleaner import compile_mapping_entries

        self.assertEqual(clean_text("ของเซนฟุ ในDiscord"), "ของเซโนลู (Xenolhu) ในDiscord")
        ascii_short = compile_mapping_entries([{"correct": "2XKO", "patterns": ["2SKO"]}])
        self.assertEqual(clean_text("เล่น2SKO", ascii_short), "เล่น 2XKO")
        self.assertEqual(clean_text("12SKO99", ascii_short), "12SKO99")
        mixed = compile_mapping_entries([{"correct": "Super Chat", "patterns": ["superช"]}])
        self.assertEqual(clean_text("เทกะsuperชฟช", mixed), "เทกะsuperชฟช")
        self.assertEqual(clean_text("เทกะsuperชฟช"), "เทกะsuperชฟช")

    def test_long_mixed_pattern_matches_inside_spaceless_thai(self):
        from common.cleaner import compile_mapping_entries
        compiled = compile_mapping_entries([{"correct": "Deadlock", "patterns": ["Deadl็อ"]}])
        cleaned, count = clean_text_with_count("มีdeadl็อตรงนั้น", compiled)
        self.assertEqual(cleaned, "มี Deadlock ตรงนั้น")
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
