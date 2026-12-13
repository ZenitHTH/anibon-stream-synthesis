"""Tests for OBS layout detection, FaceBox derivation, and cut-boundary splitting."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from video.auto_tracker import track_webcam_any_position
from video.motion_types import WEBCAM_BOX_PRESETS, FaceBox, WindowBounds
from video.obs_layout import (
    classify_layout_from_frames,
    detect_layout_cuts,
    detect_obs_layout,
    resolve_webcam_and_face_boxes,
    split_around_cuts,
)


def _solid_frame(size: int, rgb: tuple[int, int, int]) -> bytes:
    return bytes(rgb) * (size * size)


def _paint_box(size: int, box: FaceBox, rgb: tuple[int, int, int]) -> bytes:
    buf = bytearray(_solid_frame(size, (15, 15, 15)))
    x0, x1 = int(box.x * size), int((box.x + box.w) * size)
    y0, y1 = int(box.y * size), int((box.y + box.h) * size)
    for y in range(max(0, y0), min(size, y1)):
        for x in range(max(0, x0), min(size, x1)):
            idx = (y * size + x) * 3
            buf[idx : idx + 3] = bytes(rgb)
    return bytes(buf)


class TestObsLayout(unittest.TestCase):
    def test_corner_presets_and_tight_face_within_unit_bounds(self) -> None:
        for name in ("top-right", "mid-right", "lower-right", "mid-left", "bottom-right", "bottom-left", "top-left"):
            wb = WEBCAM_BOX_PRESETS[name]
            self.assertIsNotNone(wb)
            fb = wb.derive_tight_face()
            self.assertGreaterEqual(fb.x, wb.x)
            self.assertGreaterEqual(fb.y, wb.y)
            self.assertLessEqual(fb.x + fb.w, wb.x + wb.w + 1e-6)
            self.assertLessEqual(fb.y + fb.h, wb.y + wb.h + 1e-6)

    def test_fullscreen_keeps_full_room_and_no_crop(self) -> None:
        wb, fb = resolve_webcam_and_face_boxes("fullscreen")
        self.assertEqual((wb.x, wb.y, wb.w, wb.h), (0.0, 0.0, 1.0, 1.0))
        self.assertIsNone(wb.to_ffmpeg_crop())
        self.assertIsNotNone(fb)
        self.assertIsNotNone(fb.to_ffmpeg_crop())

    def test_layout_cut_mid_window_splits_and_suppresses_zone(self) -> None:
        pre = [_solid_frame(16, (20, 20, 20)) for _ in range(16)]
        post = [_solid_frame(16, (230, 230, 230)) for _ in range(24)]
        frames = pre + post
        cuts = detect_layout_cuts(frames, fps=2.0, cut_mad_floor=0.22)
        self.assertEqual(cuts, [16])
        lo, hi = split_around_cuts(len(frames), cuts, fps=2.0)
        self.assertGreaterEqual(lo, 20)
        self.assertEqual(hi, 40)

    def test_classify_layout_detects_mid_left_and_fullscreen(self) -> None:
        ml_box = WEBCAM_BOX_PRESETS["mid-left"]
        ml_frames = [_paint_box(32, ml_box, ((i * 55) % 250, 40, 80)) for i in range(6)]
        self.assertEqual(classify_layout_from_frames(ml_frames, sample_size=32, fps=2.0).layout, "mid-left")

        center = FaceBox(0.32, 0.15, 0.36, 0.55)
        fs_frames = [_paint_box(32, center, ((i * 55) % 250, 90, 40)) for i in range(6)]
        self.assertEqual(classify_layout_from_frames(fs_frames, sample_size=32, fps=2.0).layout, "fullscreen")

    def test_offline_fallback_honors_preset(self) -> None:
        bounds = WindowBounds(start_sec=10.0, end_sec=30.0)
        with patch("video.obs_layout._probe_full_frames", return_value=[]) as mock_probe:
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="mid-right")
        mock_probe.assert_called_once()
        self.assertEqual(seg.layout, "mid-right")
        self.assertEqual(seg.webcam_box, WEBCAM_BOX_PRESETS["mid-right"])

    def test_auto_tracker_handles_wide_fullscreen_and_static_none(self) -> None:
        wide = [_paint_box(32, FaceBox(0.1, 0.1, 0.8, 0.8), ((i * 55) % 250, 80, 90)) for i in range(4)]
        label_w, box_w = track_webcam_any_position(wide, sample_size=32)
        self.assertEqual(label_w, "fullscreen")
        self.assertEqual(box_w, WEBCAM_BOX_PRESETS["fullscreen"])
        static = [_solid_frame(32, (20, 20, 20)) for _ in range(4)]
        self.assertEqual(track_webcam_any_position(static, sample_size=32), ("none", None))

    def test_mid_window_pip_teleport_to_custom_box_splits_subsegment(self) -> None:
        bounds = WindowBounds(start_sec=0.0, end_sec=12.0)
        tr_box = WEBCAM_BOX_PRESETS["top-right"]
        custom = FaceBox(0.35, 0.58, 0.22, 0.28)
        h1 = [_paint_box(48, tr_box, ((i * 55) % 250, 70, 90)) for i in range(6)]
        h2 = [_paint_box(48, custom, ((i * 55) % 250, 90, 70)) for i in range(6)]
        with patch("video.obs_layout._probe_full_frames", return_value=h1 + h2):
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="auto")
        self.assertEqual(seg.layout, "auto-tracked")
        self.assertIsNotNone(seg.clean_start_sec)
        self.assertGreaterEqual(seg.clean_start_sec, 5.0)
        self.assertEqual(seg.clean_end_sec, 12.0)
        self.assertTrue(len(seg.cut_secs) >= 1)
        self.assertGreater(seg.webcam_box.y, 0.45)

    def test_mid_window_pip_teleport_to_mid_left_under_fixed_preset(self) -> None:
        bounds = WindowBounds(start_sec=10.0, end_sec=22.0)
        tr_box, ml_box = WEBCAM_BOX_PRESETS["top-right"], WEBCAM_BOX_PRESETS["mid-left"]
        h1 = [_paint_box(48, tr_box, ((i * 55) % 250, 70, 90)) for i in range(6)]
        h2 = [_paint_box(48, ml_box, ((i * 55) % 250, 90, 70)) for i in range(6)]
        with patch("video.obs_layout._probe_full_frames", return_value=h1 + h2):
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="top-right")
        self.assertIn(seg.layout, ("mid-left", "auto-tracked"))
        self.assertLess(seg.webcam_box.x, 0.05)
        self.assertGreaterEqual(seg.clean_start_sec, 15.0)
        self.assertEqual(seg.clean_end_sec, 22.0)

    def test_fixed_valid_skips_auto_tracker(self) -> None:
        bounds = WindowBounds(start_sec=0.0, end_sec=10.0)
        tr_box = WEBCAM_BOX_PRESETS["top-right"]
        frames = [_paint_box(48, tr_box, ((i * 55) % 250, 50, 90)) for i in range(6)]
        with patch("video.obs_layout._probe_full_frames", return_value=frames), \
             patch("video.obs_layout.track_webcam_any_position") as mock_auto:
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="top-right")
        mock_auto.assert_not_called()
        self.assertEqual(seg.layout, "top-right")

    def test_fixed_empty_triggers_auto_tracker_at_custom_box(self) -> None:
        bounds = WindowBounds(start_sec=0.0, end_sec=10.0)
        custom = FaceBox(0.38, 0.62, 0.22, 0.28)
        frames = [_paint_box(48, custom, ((i * 55) % 250, 90, 40)) for i in range(6)]
        with patch("video.obs_layout._probe_full_frames", return_value=frames):
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="top-right")
        self.assertEqual(seg.layout, "auto-tracked")
        self.assertIsNotNone(seg.webcam_box)
        self.assertGreater(seg.webcam_box.x, 0.25)
        self.assertGreater(seg.webcam_box.y, 0.50)

    def test_auto_mode_falls_back_to_arbitrary_box(self) -> None:
        bounds = WindowBounds(start_sec=0.0, end_sec=10.0)
        custom = FaceBox(0.38, 0.62, 0.22, 0.28)
        frames = [_paint_box(48, custom, ((i * 60) % 250, 40, 110)) for i in range(6)]
        with patch("video.obs_layout._probe_full_frames", return_value=frames):
            seg = detect_obs_layout(Path("dummy.mp4"), bounds, preferred="auto")
        self.assertEqual(seg.layout, "auto-tracked")
        self.assertIsNotNone(seg.face_box)

    def test_face_detector_fullscreen_then_corner_centering(self) -> None:
        from video.face_detector import FaceDetection, classify_faces_to_webcam_box
        full = classify_faces_to_webcam_box([FaceDetection(0.375, 0.192, 0.241, 0.429, 0.82)])
        self.assertIsNotNone(full)
        self.assertEqual(full.name, "fullscreen")
        self.assertTrue(0.15 < full.x < 0.35 and 0.40 < full.w < 0.65)

        bl = classify_faces_to_webcam_box([FaceDetection(0.077, 0.670, 0.050, 0.090, 0.75)])
        self.assertIsNotNone(bl)
        self.assertIn(bl.name, ("lower-left", "bottom-left"))
        cx = bl.x + bl.w * 0.5
        cy = bl.y + bl.h * 0.5
        self.assertAlmostEqual(cx, 0.102, delta=0.02)
        self.assertAlmostEqual(cy, 0.72, delta=0.03)

        self.assertIsNone(classify_faces_to_webcam_box([FaceDetection(0.45, 0.45, 0.05, 0.09, 0.8)]))

    def test_face_detector_prefers_mic_and_sticker_over_larger_actor(self) -> None:
        from video.face_detector import FaceDetection, classify_faces_to_webcam_box
        actor_center = FaceDetection(0.35, 0.15, 0.25, 0.45, conf=0.95, mic=0.0, red=0.0, red_frac=0.0)
        red_ui_char = FaceDetection(0.207, 0.432, 0.131, 0.23, conf=0.65, mic=0.39, red=103.0, red_frac=0.34)
        streamer_corner = FaceDetection(0.841, 0.048, 0.062, 0.110, conf=0.82, mic=0.67, red=4.0, red_frac=0.06)
        chosen = classify_faces_to_webcam_box([actor_center, red_ui_char, streamer_corner])
        self.assertIsNotNone(chosen)
        self.assertGreater(chosen.x, 0.70)
        self.assertLess(chosen.y, 0.20)
        self.assertIsNone(classify_faces_to_webcam_box([actor_center], require_cues=True))
        self.assertIsNone(classify_faces_to_webcam_box([red_ui_char], require_cues=True))

    def test_face_detector_prefers_true_corner_pip_over_video_faces(self) -> None:
        from video.face_detector import FaceDetection, classify_faces_to_webcam_box
        video_full = FaceDetection(0.63, 0.29, 0.19, 0.34, conf=0.81, mic=0.35, red=4.0, red_frac=0.01)
        video_edge = FaceDetection(0.74, 0.59, 0.09, 0.15, conf=0.86, mic=0.92, red=4.0, red_frac=0.01)
        streamer_pip = FaceDetection(0.83, 0.05, 0.06, 0.11, conf=0.78, mic=0.78, red=8.0, red_frac=0.018)
        chosen = classify_faces_to_webcam_box([video_full, video_edge, streamer_pip])
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.name, "top-right")
        low_frac = FaceDetection(0.73, 0.62, 0.08, 0.15, conf=0.82, mic=0.92, red=6.0, red_frac=0.006)
        self.assertIsNone(classify_faces_to_webcam_box([low_frac], require_cues=True))

    def test_filter_does_not_rescue_non_streamer_face_as_afk(self) -> None:
        from unittest.mock import patch
        from video.chunk_webcam import _filter_verified_webcam_frames
        frames = [("00:01:00", Path("bad_face.jpg"), "", "WEBCAM CLOSEUP"), ("00:01:02", Path("good_face.jpg"), "", "WEBCAM CLOSEUP")]
        with patch("video.chunk_webcam.verify_rendered_crop_has_face", side_effect=lambda p, require_cues=False: (p.name == "good_face.jpg") if require_cues else True), \
             patch("video.chunk_webcam.check_afk_room_cues", return_value=True):
            kept = _filter_verified_webcam_frames(frames)
        self.assertEqual([Path(f[1]).name for f in kept], ["good_face.jpg"])


if __name__ == "__main__":
    unittest.main()
