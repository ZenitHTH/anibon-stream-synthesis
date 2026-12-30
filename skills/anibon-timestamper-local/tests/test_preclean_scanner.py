"""Unit tests for multi-core UTF-8 script-boundary preclean_scanner."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[3]
_LIB_DIR = str(_PLUGIN_ROOT / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from process.preclean_scanner import (
    ScanConfig,
    _classify_token,
    _extract_tight_span,
    scan_workspace_chunks,
    write_garbled_notes_raw,
)


class PrecleanScannerTests(unittest.TestCase):
    def test_detects_multi_transition_tokens(self) -> None:
        self.assertEqual(_classify_token("Mobบile"), "multi_transition")
        self.assertEqual(_classify_token("TวinTurอโบ"), "multi_transition")
        self.assertEqual(_classify_token("สเตyป"), "multi_transition")

    def test_detects_single_boundary_garbled_and_ignores_clean_joins(self) -> None:
        self.assertEqual(_classify_token("deadล็อ"), "script_boundary")
        self.assertEqual(_classify_token("disารม"), "script_boundary")
        self.assertIsNone(_classify_token("เล่นViper"))
        self.assertIsNone(_classify_token("Deadlockครับ"))
        self.assertIsNone(_classify_token("Deadlock"))
        self.assertIsNone(_classify_token("ภาษาไทยล้วน"))

    def test_detects_combining_mark_and_foreign_glued(self) -> None:
        self.assertEqual(_classify_token("infั"), "bad_combining_mark")
        self.assertEqual(_classify_token("ิtaต้าบot"), "bad_combining_mark")
        self.assertEqual(_classify_token("ไทยは"), "foreign_glued")
        self.assertIsNone(_classify_token("่าได้โอเคได้"))
        self.assertIsNone(_classify_token("ุพ่อใหญ่มา"))
        self.assertEqual(_classify_token("่าได้โอเคได้", include_clipped_thai=True), "bad_combining_mark")

    def test_dedupes_overlapping_chunk_hits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text("(00:01:00) เล่น deadล็อ\n", encoding="utf-8")
            (chunks / "chunk_01.txt").write_text("(00:01:00) เล่น deadล็อ\n", encoding="utf-8")
            report = scan_workspace_chunks(ws, ScanConfig(workers=2))
            self.assertEqual(len(report.hits), 1)
            self.assertEqual(len(report.clusters), 1)

    def test_extract_tight_span_trims_long_thai_string(self) -> None:
        tok = "ผมก็เล่นเรื่อยๆฮผมไม่เล่นdeadล็อก็เล่น"
        span = _extract_tight_span(tok, radius=3)
        self.assertIn("dead", span)
        self.assertLess(len(span), len(tok))
        self.assertFalse(span.startswith("ไม่เล่น"))
        self.assertEqual(_extract_tight_span("คู่กับMerคียalMagnนั่ม", radius=3), "MerคียalMagnนั่ม")

    def test_parallel_scan_clusters_and_writes_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks = ws / "chunks"
            chunks.mkdir()
            (chunks / "chunk_00.txt").write_text(
                "(00:01:00) เล่น deadล็อ สนุกมาก\n(00:01:03) ยังอยู่ deadล็อ\n",
                encoding="utf-8",
            )
            (chunks / "chunk_01.txt").write_text(
                "(00:02:00) ใช้ infั แล้วออก Mobบile\n",
                encoding="utf-8",
            )
            report = scan_workspace_chunks(ws, ScanConfig(workers=2, cluster_window_sec=5))
            self.assertEqual(report.chunk_count, 2)
            self.assertEqual(report.workers_used, 2)
            self.assertEqual(len(report.hits), 4)
            self.assertEqual(len(report.clusters), 2)
            written = write_garbled_notes_raw(ws, report)
            self.assertEqual(len(written), 1)
            text = written[0].read_text(encoding="utf-8")
            self.assertTrue(text.startswith("GARBLED_NOTES:\n"))
            self.assertIn('@ 00:01:00 (chunk_00)', text)
            self.assertIn('@ 00:02:00 (chunk_01)', text)


if __name__ == "__main__":
    unittest.main()
