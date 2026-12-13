from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / "lib"), str(_ROOT / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from process.stream_pipeline import (
    StreamPipelineConfig,
    compute_chunk_windows,
    run_dual_gpu_stream,
    write_stream_chunk_txt,
)


class TestStreamPipeline(unittest.TestCase):
    def test_compute_chunk_windows_uses_block_minus_overlap_stride(self) -> None:
        wins = compute_chunk_windows(total_dur=300.0, block_sec=150.0, overlap_sec=15.0)
        self.assertEqual(wins, [(0, 0.0, 150.0), (1, 135.0, 285.0), (2, 270.0, 300.0)])

    def test_write_stream_chunk_txt_filters_and_formats_timestamps(self) -> None:
        from chunk.state import load_chunk_file

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "chunks" / "chunk_00.txt"
            segs = [
                {"start": 10.0, "text": "เปิดสตรีม"},
                {"start": 149.5, "text": "ปลายช่วง"},
                {"start": 150.0, "text": "ข้ามช่วงถัดไป"},
            ]
            write_stream_chunk_txt(out, segs, 0.0, 150.0)
            content = out.read_text(encoding="utf-8")
            parsed = load_chunk_file(out)
        self.assertIn("# chunk_00 | 00:00:00-00:02:30", content)
        self.assertEqual(parsed["start_sec"], 0)
        self.assertEqual(parsed["end_sec"], 150)
        self.assertEqual([it["text"] for it in parsed["items"]], ["เปิดสตรีม", "ปลายช่วง"])

    def test_dual_gpu_stream_overlaps_consumer_before_producer_finishes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cfg = StreamPipelineConfig(
                workspace=ws, audio_path=ws / "dummy.wav",
                whisper_endpoint="http://127.0.0.1:8082/inference",
                audiocpp_url="http://127.0.0.1:8080/v1/tasks/run",
                slice_sec=30.0, block_sec=60.0, overlap_sec=0.0,
            )
            timeline: list[str] = []
            lock = threading.Lock()

            def fake_slice(idx: int, offset: float, dur: float):
                if idx >= 2:
                    time.sleep(0.05)
                with lock:
                    timeline.append(f"slice_{idx}")
                anchor = {"title": "Song", "artist": "Art", "offset_ms": int(offset * 1000)} if idx == 0 else None
                return [{"start": offset + 1.0, "text": f"text_{idx}"}], anchor

            def fake_consume(chunk_path: Path) -> None:
                with lock:
                    timeline.append(f"consume_{chunk_path.stem}")

            res = run_dual_gpu_stream(cfg, 120.0, fake_slice, fake_consume)
            self.assertEqual(res["processed_chunks"], 2)
            self.assertLess(timeline.index("consume_chunk_00"), timeline.index("slice_3"))
            self.assertTrue((ws / "raw_transcript.json").is_file())
            self.assertTrue((ws / "music_anchors.json").is_file())
            self.assertEqual(len(json.loads((ws / "raw_transcript.json").read_text(encoding="utf-8"))), 4)

    def test_dual_gpu_stream_surfaces_producer_error_without_deadlock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cfg = StreamPipelineConfig(
                workspace=ws, audio_path=ws / "dummy.wav",
                whisper_endpoint="http://127.0.0.1:8082/inference",
                audiocpp_url="http://127.0.0.1:8080/v1/tasks/run",
                slice_sec=30.0, block_sec=60.0, overlap_sec=0.0,
            )

            def failing_slice(idx: int, _offset: float, _dur: float):
                raise RuntimeError("gpu boom")

            with self.assertRaisesRegex(RuntimeError, "gpu boom"):
                run_dual_gpu_stream(cfg, 60.0, failing_slice, lambda _p: None)


if __name__ == "__main__":
    unittest.main()
