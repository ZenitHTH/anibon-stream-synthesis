"""Integrity tests for resources/garbled_replacements.json and dictionary scrubber."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "skills" / "cleaning-auto-transcripts" / "scripts"))

from process.garbled_rules import _has_embedded_canonical, starts_with_thai_combining_mark
import update_garbled_dictionary as ugd

DICT_PATH = ROOT / "resources" / "garbled_replacements.json"
_REGEX_META_RE = re.compile(r"\\b|\\B|\\d|\\w|\\s|[\[\]()^$?*+{|]")
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
_NON_THAI_CHAR_RE = re.compile(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")


def _load_mappings() -> dict[str, list[str]]:
    """Load the mappings object from garbled_replacements.json."""
    return json.loads(DICT_PATH.read_text(encoding="utf-8"))["mappings"]


def _is_unsafe_mixed_literal(pat: str) -> bool:
    """Return True when a non-regex mixed Thai+ASCII literal is too short/fragile."""
    if _REGEX_META_RE.search(pat):
        return False
    if _THAI_RE.search(pat) and _ASCII_ALNUM_RE.search(pat):
        return len(pat) < 4 or len(_NON_THAI_CHAR_RE.findall(pat)) < 2
    return False


class TestGarbledDictionaryIntegrity(unittest.TestCase):
    """Verify garbled_replacements.json contains only safe, non-conflicting rules."""

    def test_no_thai_combining_mark_starts(self) -> None:
        mappings = _load_mappings()
        bad_keys = [k for k in mappings if starts_with_thai_combining_mark(k)]
        bad_pats = [
            (k, p)
            for k, pats in mappings.items()
            for p in pats
            if starts_with_thai_combining_mark(p)
        ]
        self.assertEqual(bad_keys, [], f"Combining-mark keys: {bad_keys}")
        self.assertEqual(bad_pats, [], f"Combining-mark patterns: {bad_pats}")

    def test_no_unsafe_mixed_or_short_ascii_patterns(self) -> None:
        mappings = _load_mappings()
        bad_mixed = [
            (k, p)
            for k, pats in mappings.items()
            for p in pats
            if _is_unsafe_mixed_literal(p)
        ]
        bad_ascii = [
            (k, p)
            for k, pats in mappings.items()
            for p in pats
            if p.isascii() and not _REGEX_META_RE.search(p) and len(p) < 5
        ]
        self.assertEqual(bad_mixed, [], f"Unsafe mixed patterns ({len(bad_mixed)}): {bad_mixed[:10]}")
        self.assertEqual(bad_ascii, [], f"Short ASCII patterns: {bad_ascii[:10]}")

    def test_no_duplicate_conflicting_targets_or_patterns(self) -> None:
        mappings = _load_mappings()
        by_lower_key: dict[str, list[str]] = {}
        by_lower_pat: dict[str, set[str]] = {}
        for target, pats in mappings.items():
            by_lower_key.setdefault(target.strip().lower(), []).append(target)
            for pat in pats:
                by_lower_pat.setdefault(pat.strip().lower(), set()).add(target)
        dup_keys = {k: v for k, v in by_lower_key.items() if len(v) > 1}
        dup_pats = {p: sorted(ts) for p, ts in by_lower_pat.items() if len(ts) > 1}
        self.assertEqual(dup_keys, {}, f"Case-variant duplicate keys: {dup_keys}")
        self.assertEqual(dup_pats, {}, f"Conflicting duplicate patterns: {dup_pats}")

    def test_no_embedded_canonical_compounds(self) -> None:
        mappings = _load_mappings()
        canon = frozenset(k.lower().strip() for k in mappings)
        bad = [
            (k, p)
            for k, pats in mappings.items()
            for p in pats
            if _has_embedded_canonical(p, k, canon)
        ]
        self.assertEqual(bad, [], f"Embedded canonical compounds ({len(bad)}): {bad[:10]}")

    def test_no_false_thai_words_or_particle_compounds(self) -> None:
        mappings = _load_mappings()
        bad_words = {"อคังตุกะ", "อคาตุกะ", "อาคตุกะ"}
        hits = [
            (k, p)
            for k, pats in mappings.items()
            for p in pats
            if p in bad_words or "งั้นเหรอ" in p or "งั้นหรอ" in p
        ]
        self.assertEqual(hits, [], f"False Thai words/particles: {hits}")

    def test_preserves_valid_curated_pure_thai_rules(self) -> None:
        mappings = _load_mappings()
        self.assertIn("เซนฟุ", mappings.get("เซโนลู (Xenolhu)", []))
        self.assertIn("ไอคาสึ", mappings.get("Aikatsu!", []))

    def test_validate_and_sort_mappings_hardening(self) -> None:
        sample = {
            "ิติคอล": ["ิtical"],
            "Endive": ["ีดอฟ", "เอนไดฟ์"],
            "Abnormality": ["แnนอนเลฟ", "Le Noirmalityงั้นเหรอ"],
            "about": ["adม"],
            "Amataka Akira": ["อคังตุกะ", "อคาตุกะ", "อาคตุกะ"],
            "Spright Elf": ["สไปรท์เอลฟ์"],
            "Bitcoin": ["BitcoiSpright Elfะ"],
            "Easy": ["easี่"],
            "easy": ["eaซี่่"],
            "Bundle": ["บundิ"],
            "bundle": ["บันดle"],
            "Calculate": ["คculate"],
            "calculate": ["แคลcu"],
            "Undertale": ["unียal", "อันเดอร์เทล"],
            "Unreal": ["unียal", "อันเรียล"],
            "2XKO": [r"\b2SKO\b"],
            "เซโนลู (Xenolhu)": ["เซนฟุ"],
            "Aikatsu!": ["ไอคาสึ"],
        }
        cleaned = ugd.validate_and_sort_mappings(sample)
        self.assertNotIn("ิติคอล", cleaned)
        self.assertEqual(cleaned.get("Endive"), ["เอนไดฟ์"])
        self.assertNotIn("Abnormality", cleaned)
        self.assertNotIn("about", cleaned)
        self.assertNotIn("Amataka Akira", cleaned)
        self.assertNotIn("Bitcoin", cleaned)
        self.assertIn("Easy", cleaned)
        self.assertNotIn("easy", cleaned)
        self.assertEqual(cleaned["Easy"], ["eaซี่่", "easี่"])
        self.assertIn("Bundle", cleaned)
        self.assertNotIn("bundle", cleaned)
        self.assertIn("Calculate", cleaned)
        self.assertNotIn("calculate", cleaned)
        self.assertEqual(cleaned["Undertale"], ["อันเดอร์เทล"])
        self.assertEqual(cleaned["Unreal"], ["อันเรียล"])
        self.assertEqual(cleaned["2XKO"], [r"\b2SKO\b"])
        self.assertEqual(cleaned["เซโนลู (Xenolhu)"], ["เซนฟุ"])
        self.assertEqual(cleaned["Aikatsu!"], ["ไอคาสึ"])


if __name__ == "__main__":
    unittest.main()
