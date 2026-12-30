"""Unit tests for bounded pre-timestamp garbled cleanup loop."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[3]
_LIB_DIR = str(_PLUGIN_ROOT / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from process.preclean_loop import LoopConfig, LoopHooks, run_preclean_loop
from process.preclean_scanner import PrecleanHit, ScanReport


def _make_report(cluster_count: int) -> ScanReport:
    hits = tuple(
        PrecleanHit(f"tok{i}x", f"00:0{i}:00", "chunk_00.txt", "multi_transition", "ctx")
        for i in range(cluster_count)
    )
    return ScanReport(1, 1, 1.0, hits, hits)


class PrecleanLoopTests(unittest.TestCase):
    def test_stops_immediately_when_clean(self) -> None:
        calls = {"clean": 0, "collect": 0}

        def clean_fn(_ws: Path) -> None:
            calls["clean"] += 1

        def collect_fn(_ws: Path, _opts) -> None:
            calls["collect"] += 1

        hooks = LoopHooks(
            clean_fn=clean_fn,
            scan_fn=lambda _ws, _cfg: _make_report(0),
            write_notes_fn=lambda _ws, _r: [],
            collect_fn=collect_fn,
        )
        with tempfile.TemporaryDirectory() as tmp:
            res = run_preclean_loop(Path(tmp), LoopConfig(max_rounds=3), hooks)
        self.assertEqual(res.stop_reason, "clean")
        self.assertEqual(len(res.rounds), 0)
        self.assertEqual(calls["collect"], 0)
        self.assertEqual(calls["clean"], 1)

    def test_stops_when_stalled_no_progress(self) -> None:
        hooks = LoopHooks(
            clean_fn=lambda _ws: None,
            scan_fn=lambda _ws, _cfg: _make_report(3),
            write_notes_fn=lambda _ws, _r: [],
            collect_fn=lambda _ws, _opts: None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            res = run_preclean_loop(Path(tmp), LoopConfig(max_rounds=3), hooks)
        self.assertEqual(res.stop_reason, "stalled")
        self.assertEqual(len(res.rounds), 1)
        self.assertEqual(res.final_clusters, 3)

    def test_loops_until_clean_within_max_rounds(self) -> None:
        seq = iter([4, 2, 2, 0])
        hooks = LoopHooks(
            clean_fn=lambda _ws: None,
            scan_fn=lambda _ws, _cfg: _make_report(next(seq)),
            write_notes_fn=lambda _ws, _r: [],
            collect_fn=lambda _ws, _opts: None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            res = run_preclean_loop(Path(tmp), LoopConfig(max_rounds=3), hooks)
        self.assertEqual(res.stop_reason, "clean")
        self.assertEqual(len(res.rounds), 2)
        self.assertEqual(res.rounds[0].clusters_before, 4)
        self.assertEqual(res.rounds[0].clusters_after, 2)
        self.assertEqual(res.rounds[1].clusters_after, 0)

    def test_stops_at_max_rounds_even_when_improving(self) -> None:
        seq = iter([5, 3, 3, 1])
        hooks = LoopHooks(
            clean_fn=lambda _ws: None,
            scan_fn=lambda _ws, _cfg: _make_report(next(seq)),
            write_notes_fn=lambda _ws, _r: [],
            collect_fn=lambda _ws, _opts: None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            res = run_preclean_loop(Path(tmp), LoopConfig(max_rounds=2), hooks)
        self.assertEqual(res.stop_reason, "max_rounds")
        self.assertEqual(len(res.rounds), 2)
        self.assertEqual(res.final_clusters, 1)


if __name__ == "__main__":
    unittest.main()
