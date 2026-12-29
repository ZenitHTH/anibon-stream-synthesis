"""Unit tests for HLS webcam sampling, behavior_scanner, behavior_hook, and CLI wiring."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[3]
_LIB_DIR = str(_REPO_ROOT / "lib")
_SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
for _p in (_LIB_DIR, _SCRIPTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from process.behavior_hook import BehaviorJob, run_post_timestamp_behavior_scan
from process.behavior_scanner import (
    BehaviorScanConfig,
    BehaviorTarget,
    _parse_vlm_response,
    collect_webcam_chunk_samples,
    is_complete_behavior_json,
    scan_workspace_behaviors,
    summarize_behavior_records,
    update_wiki_source_behaviors,
)
from video.hls_source import (
    WebcamSampleConfig,
    plan_sample_timestamps,
    probe_initial_webcam_box,
    resolve_hls_stream,
    sample_stream_webcam_crops,
)
from video.motion_types import FaceBox, LayoutSegment


class TestHlsSourceAndChunkWebcam(unittest.TestCase):
    def test_plan_sample_timestamps_handles_edges(self) -> None:
        self.assertEqual(plan_sample_timestamps(0, 300), [0])
        self.assertEqual(plan_sample_timestamps(900, 300), [0, 300, 600])

    def test_resolve_hls_stream_prefers_format_231(self) -> None:
        fake_meta = {
            "duration": 3600,
            "formats": [
                {"format_id": "230", "protocol": "m3u8_native", "url": "https://ex/230.m3u8"},
                {"format_id": "231", "protocol": "m3u8_native", "url": "https://ex/231.m3u8"},
            ],
        }
        with mock.patch("video.hls_source.subprocess.check_output", return_value=json.dumps(fake_meta)):
            stream = resolve_hls_stream("abc123def45")
        self.assertIsNotNone(stream)
        self.assertEqual(stream.format_id, "231")
        self.assertEqual(stream.url, "https://ex/231.m3u8")
        self.assertEqual(stream.duration_sec, 3600.0)

    def test_probe_initial_webcam_box_skips_standby_zero(self) -> None:
        seen_starts = []
        box = FaceBox(0.0, 0.3, 0.25, 0.35, "mid-left")

        def fake_layout(_src, bounds, preferred="auto"):
            seen_starts.append(bounds.start_sec)
            return LayoutSegment("mid-left", box, None)

        cfg = WebcamSampleConfig(
            workspace=Path("/tmp/nonexistent"),
            source="https://ex/231.m3u8",
            duration_sec=3600,
            layout_fn=fake_layout,
        )
        got = probe_initial_webcam_box(cfg)
        self.assertEqual(got, box)
        self.assertGreater(seen_starts[0], 0.0)

    def test_sample_stream_webcam_crops_handles_no_webcam_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = WebcamSampleConfig(
                workspace=Path(tmp),
                source="https://ex/231.m3u8",
                duration_sec=600,
                step_sec=300,
                layout_fn=lambda *a, **kw: LayoutSegment("none", None, None),
            )
            res = sample_stream_webcam_crops(cfg)
        self.assertFalse(res.webcam_found)
        self.assertEqual(res.kept, ())
        self.assertEqual(res.no_webcam_secs, (0, 300))

    def test_sample_stream_webcam_crops_uses_chunk_webcam_without_sheets(self) -> None:
        box = FaceBox(0.7, 0.5, 0.25, 0.35, "bottom-right")

        def fake_render(src_and_vf, out_jpg: Path, sec: float) -> bool:
            out_jpg.write_bytes(f"crop:{sec}:{src_and_vf[1]}".encode("utf-8"))
            return True

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cfg = WebcamSampleConfig(
                workspace=ws,
                source="https://ex/231.m3u8",
                duration_sec=900,
                step_sec=300,
                batch_size=2,
                layout_fn=lambda *a, **kw: LayoutSegment("bottom-right", box, None),
                render_fn=fake_render,
            )
            res = sample_stream_webcam_crops(cfg)
            self.assertTrue(res.webcam_found)
            self.assertFalse(res.paused)
            self.assertEqual([sec for sec, _ in res.kept], [0, 300, 600])
            self.assertEqual(list((ws / "frames" / "webcam_chunk").glob("wc_sheet_*.jpg")), [])


class TestBehaviorScannerAndHook(unittest.TestCase):
    def test_parse_vlm_response_normalizes_refusal_and_no_webcam(self) -> None:
        refusal = _parse_vlm_response(
            120, Path("wc_000120.jpg"), "I cannot fulfill this request because there is no image of Pu Boat."
        )
        self.assertEqual(refusal["presence"], "no_webcam")
        self.assertEqual(refusal["wardrobe"], "unknown")
        self.assertEqual(refusal["emotion"], "unknown")

        bogus_nw = _parse_vlm_response(
            180,
            Path("wc_000180.jpg"),
            '{"presence":"no_webcam","wardrobe":"shirt_on","emotion":"calm_talking","note":"x","conf":0.9}',
        )
        self.assertEqual(bogus_nw["wardrobe"], "unknown")
        self.assertEqual(bogus_nw["emotion"], "unknown")

    def test_scan_resume_pause_and_wiki_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wiki = root / "wiki_root"
            src_md = wiki / "wiki" / "sources" / "stream-vid12345678.md"
            src_md.parent.mkdir(parents=True)
            src_md.write_text("# Test Stream\n", encoding="utf-8")

            ws = root / "youtube_VID12345678_workspace"
            wc = ws / "frames" / "webcam_chunk"
            wc.mkdir(parents=True)
            for s in (0, 300):
                (wc / f"wc_{s:06d}.jpg").write_bytes(b"fake")

            pause_f = root / "behavior.pause"
            pause_f.write_text("pause", encoding="utf-8")
            cfg = BehaviorScanConfig(
                endpoint="http://127.0.0.1:1234/v1/chat/completions",
                model="test-model",
                pause_file=pause_f,
                write_wiki=True,
                wiki_root=wiki,
            )
            target = BehaviorTarget(workspace=ws, video_id="VID12345678", no_webcam_secs=(600,))
            self.assertEqual(scan_workspace_behaviors(target, cfg), "paused")

            pause_f.unlink()
            fake_res = {
                "sec": 0, "ts": "00:00:00", "file": "wc_000000.jpg",
                "presence": "at_desk", "wardrobe": "shirt_on", "emotion": "calm_talking",
                "note": "ใส่เสื้อดำพูดคุย", "conf": 0.95,
            }
            with mock.patch("process.behavior_scanner.classify_webcam_crop", side_effect=lambda it, _c: {**fake_res, "sec": it[0], "file": it[1].name}):
                self.assertEqual(scan_workspace_behaviors(target, cfg), "done")

            out_json = wiki / "raw" / "behaviors" / "stream-vid12345678.json"
            self.assertTrue(is_complete_behavior_json(out_json))
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["ok_frames"], 3)
            self.assertIn("## Observed Behaviors (Local Gemma 4)", src_md.read_text(encoding="utf-8"))
            self.assertEqual(scan_workspace_behaviors(target, cfg), "skipped")

    def test_process_chunks_local_exposes_behavior_flags_and_skips_when_disabled(self) -> None:
        from process_chunks_local import build_argument_parser

        args = build_argument_parser().parse_args(["/tmp/ws"])
        self.assertFalse(args.scan_behaviors)
        self.assertEqual(args.behavior_step_sec, 300)
        self.assertEqual(run_post_timestamp_behavior_scan(Path("/tmp/ws"), ("http://x", "m"), args), "skipped")

        on_args = build_argument_parser().parse_args(["/tmp/ws", "--scan-behaviors", "--behavior-step-sec", "180"])
        self.assertTrue(on_args.scan_behaviors)
        self.assertEqual(on_args.behavior_step_sec, 180)


if __name__ == "__main__":
    unittest.main()
