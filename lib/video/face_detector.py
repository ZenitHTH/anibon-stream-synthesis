"""Native face+mic+sticker OBS webcam detector (fullscreen -> corner -> center box)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from video.dynamic_balance import decode_tile_box
from video.motion_types import FaceBox, WindowBounds

_SWIFT_FACE_SRC = """\
import Foundation
import Vision
import AppKit
import CoreGraphics

let args = CommandLine.arguments
if args.count < 2 { print("[]"); exit(0) }
guard let img = NSImage(contentsOfFile: args[1]),
      let cgImg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    print("[]"); exit(0)
}

let gw = 256, gh = 144
var buf = [UInt8](repeating: 0, count: gw * gh * 4)
let cs = CGColorSpaceCreateDeviceRGB()
var hasPixels = false
if let ctx = CGContext(data: &buf, width: gw, height: gh, bitsPerComponent: 8, bytesPerRow: gw * 4,
                       space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) {
    ctx.draw(cgImg, in: CGRect(x: 0, y: 0, width: gw, height: gh))
    hasPixels = true
}

func sampleCues(_ fx: Double, _ fy: Double, _ fw: Double, _ fh: Double) -> (Double, Double, Double) {
    if !hasPixels { return (0.0, 0.0, 0.0) }
    let x0 = max(0, min(gw - 1, Int((fx + fw * 0.70) * Double(gw))))
    let x1 = max(x0 + 1, min(gw, Int((fx + fw * 2.15) * Double(gw))))
    let y0 = max(0, min(gh - 1, Int((fy + fh * 0.35) * Double(gh))))
    let y1 = max(y0 + 1, min(gh, Int((fy + fh * 1.75) * Double(gh))))
    var micDark = 0, redHits = 0, total = 0
    for y in y0..<y1 {
        for x in x0..<x1 {
            let idx = (y * gw + x) * 4
            let r = Int(buf[idx]), g = Int(buf[idx + 1]), b = Int(buf[idx + 2])
            total += 1
            if r < 68 && g < 68 && b < 68 { micDark += 1 }
            let isPink = r > 125 && (r - g) >= 42 && b >= g + 10
            let isRed = r > 145 && (r - g) >= 75 && (r - b) >= 65 && g < 80
            if isPink || isRed { redHits += 1 }
        }
    }
    let denom = Double(max(1, total))
    return (Double(micDark) / denom, Double(redHits), Double(redHits) / denom)
}

var out: [[String: Double]] = []
let req = VNDetectFaceRectanglesRequest { request, _ in
    guard let obs = request.results as? [VNFaceObservation] else { return }
    for f in obs {
        let b = f.boundingBox
        let fx = Double(b.origin.x), fy = Double(1.0 - b.origin.y - b.size.height)
        let fw = Double(b.size.width), fh = Double(b.size.height)
        let (mic, red, redFrac) = sampleCues(fx, fy, fw, fh)
        out.append([
            "x": fx, "y": fy, "w": fw, "h": fh,
            "conf": Double(f.confidence), "mic": mic, "red": red, "red_frac": redFrac,
        ])
    }
}
try? VNImageRequestHandler(cgImage: cgImg, options: [:]).perform([req])
if let data = try? JSONSerialization.data(withJSONObject: out),
   let text = String(data: data, encoding: .utf8) {
    print(text)
} else {
    print("[]")
}
"""

_VISION_BIN_PATH = Path.home() / ".cache" / "anibon" / "vision_face_detect_v5"
_VISION_BIN_CHECKED = False
_VISION_AVAILABLE = False
_FULL_BOX = FaceBox(0.0, 0.0, 1.0, 1.0, "full")
_MIN_MIC_FRAC = 0.08
_MIN_RED_HITS = 3
_MIN_RED_FRAC = 0.008
_MAX_RED_FRAC = 0.24


@dataclass(frozen=True)
class FaceDetection:
    """Normalized top-left bounding box + optional streamer mic/sticker cues."""

    x: float
    y: float
    w: float
    h: float
    conf: float = 1.0
    mic: float = 0.0
    red: float = 0.0
    red_frac: float = 0.0


def _ensure_vision_binary() -> Optional[Path]:
    """Compile and cache the macOS Apple Vision face+cue detector once."""
    global _VISION_BIN_CHECKED, _VISION_AVAILABLE
    if _VISION_BIN_CHECKED:
        return _VISION_BIN_PATH if _VISION_AVAILABLE else None
    _VISION_BIN_CHECKED = True
    if sys.platform != "darwin":
        return None
    if _VISION_BIN_PATH.is_file():
        _VISION_AVAILABLE = True
        return _VISION_BIN_PATH
    swiftc = Path("/usr/bin/swiftc")
    if not swiftc.is_file():
        return None
    try:
        _VISION_BIN_PATH.parent.mkdir(parents=True, exist_ok=True)
        src_file = _VISION_BIN_PATH.with_suffix(".swift")
        src_file.write_text(_SWIFT_FACE_SRC, encoding="utf-8")
        res = subprocess.run(
            [str(swiftc), "-O", str(src_file), "-o", str(_VISION_BIN_PATH)],
            capture_output=True,
            timeout=60,
        )
        _VISION_AVAILABLE = res.returncode == 0 and _VISION_BIN_PATH.is_file()
    except Exception:
        _VISION_AVAILABLE = False
    return _VISION_BIN_PATH if _VISION_AVAILABLE else None


def _detect_faces_image(img_path: Path) -> List[FaceDetection]:
    """Run native Apple Vision face detection + mic/sticker scoring on an image."""
    bin_path = _ensure_vision_binary()
    if bin_path is None or not img_path.is_file():
        return []
    try:
        res = subprocess.run([str(bin_path), str(img_path)], capture_output=True, text=True, timeout=15)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        raw = json.loads(res.stdout.strip())
        return [
            FaceDetection(
                float(r["x"]),
                float(r["y"]),
                float(r["w"]),
                float(r["h"]),
                float(r.get("conf", 1.0)),
                float(r.get("mic", 0.0)),
                float(r.get("red", 0.0)),
                float(r.get("red_frac", 0.0)),
            )
            for r in raw
            if isinstance(r, dict)
        ]
    except Exception:
        return []


def _infer_corner_label(cx: float, cy: float) -> str:
    """Assign semantic OBS layout label from normalized face center."""
    horiz = "left" if cx < 0.5 else "right"
    if cy < 0.36:
        return f"top-{horiz}"
    if cy > 0.68:
        return f"bottom-{horiz}"
    if cy > 0.52:
        return f"lower-{horiz}"
    return f"mid-{horiz}"


def _build_centered_box(face: FaceDetection, is_fullscreen: bool, aspect: float = 16.0 / 9.0) -> FaceBox:
    """Build a square FaceBox keeping the detected person centered without head clipping."""
    cx = face.x + face.w * 0.5
    cy = face.y + face.h * 0.5
    if is_fullscreen:
        bw = max(0.44, min(0.86, face.w * 2.15))
        bh = max(0.70, min(0.96, face.h * 2.00))
        cy_adj = cy + face.h * 0.10
        label = "fullscreen"
    else:
        bh = max(0.20, min(0.30, face.h * 2.45))
        bw = max(0.11, min(0.28, bh / max(aspect, 0.5)))
        cy_adj = cy + face.h * 0.06
        label = _infer_corner_label(cx, cy)
    bx = max(0.0, min(1.0 - bw, cx - bw * 0.5))
    by = max(0.0, min(1.0 - bh, cy_adj - bh * 0.5))
    return FaceBox(bx, by, bw, bh, label).clamped()


def _has_streamer_cues(face: FaceDetection) -> bool:
    """Return True when dark condenser mic + bounded pink/red sticker sit below-right of chin."""
    return (
        face.mic >= _MIN_MIC_FRAC
        and face.red >= _MIN_RED_HITS
        and _MIN_RED_FRAC <= face.red_frac <= _MAX_RED_FRAC
    )


def _is_true_corner(face: FaceDetection) -> bool:
    """Return True when face center sits in an outer OBS PIP corner rather than mid-edge video."""
    cx, cy = face.x + face.w * 0.5, face.y + face.h * 0.5
    return (cx <= 0.22 or cx >= 0.78) and (cy <= 0.28 or cy >= 0.68)


def _corner_rank_key(face: FaceDetection) -> tuple:
    """Rank PIP corner candidates by true corner position and streamer mic/sticker cues."""
    return (_is_true_corner(face), _has_streamer_cues(face), face.red_frac, min(face.mic, 0.85), face.conf)


def classify_faces_to_webcam_box(
    faces: Sequence[FaceDetection],
    aspect: float = 16.0 / 9.0,
    require_cues: bool = False,
) -> Optional[FaceBox]:
    """Check verified PIP corners vs whole-frame facecam, preferring true streamer cues."""
    valid = [f for f in faces if f.conf >= 0.45 and f.w >= 0.025 and f.h >= 0.040]
    if not valid:
        return None
    verified = [f for f in valid if _has_streamer_cues(f)]
    if verified:
        pool = verified
    elif require_cues:
        return None
    else:
        pool = valid

    corner_cands = [
        f for f in pool
        if (f.x + f.w * 0.5) <= 0.24 or (f.x + f.w * 0.5) >= 0.76
    ]
    verified_corners = [f for f in verified if _is_true_corner(f)]
    if verified_corners:
        best = max(verified_corners, key=_corner_rank_key)
        return _build_centered_box(best, is_fullscreen=False, aspect=aspect)

    full_cands = [
        f for f in pool
        if (f.w >= 0.14 or f.h >= 0.25) and 0.12 <= (f.x + f.w * 0.5) <= 0.88
    ]
    if full_cands:
        best = max(full_cands, key=lambda f: f.w * f.h * f.conf)
        return _build_centered_box(best, is_fullscreen=True, aspect=aspect)
    if not corner_cands:
        return None
    best = max(corner_cands, key=_corner_rank_key)
    return _build_centered_box(best, is_fullscreen=False, aspect=aspect)


def _extract_probe_jpeg(source: Path | str, sec: float, out_jpg: Path) -> bool:
    """Extract one temporary full frame JPEG at sec for native face detection."""
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, sec):.3f}",
        "-i", str(source), "-frames:v", "1", "-q:v", "2", str(out_jpg),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=20)
        return res.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 1200
    except Exception:
        return False


def _matches_preferred(box: FaceBox, preferred: str) -> bool:
    """Return True when auto mode is active or detected box matches preferred layout."""
    if not preferred or preferred == "auto":
        return True
    return box.name == preferred or (preferred.split("-")[-1] in box.name)


def detect_face_box_for_window(
    source: Path | str,
    bounds: WindowBounds,
    preferred: str = "auto",
    require_cues: bool = False,
) -> Optional[FaceBox]:
    """Detect real human facecam (fullscreen -> corner) prioritizing face+mic+sticker cues."""
    src_str = str(source or "")
    if not src_str:
        return None
    if not src_str.startswith(("http://", "https://")):
        p = Path(src_str)
        if not p.is_file() or p.stat().st_size < 1024:
            return None
    if _ensure_vision_binary() is None:
        return None
    span = max(2.0, bounds.end_sec - bounds.start_sec)
    probes = [bounds.start_sec + span * 0.5, bounds.start_sec + span * 0.25, bounds.start_sec + span * 0.75]
    fallback: Optional[FaceBox] = None
    with tempfile.TemporaryDirectory() as tmp:
        jpg = Path(tmp) / "probe.jpg"
        for sec in probes:
            if not _extract_probe_jpeg(source, sec, jpg):
                continue
            detections = _detect_faces_image(jpg)
            box = classify_faces_to_webcam_box(detections, require_cues=True)
            if box is not None and _matches_preferred(box, preferred):
                return box
            if not require_cues and fallback is None:
                cand = classify_faces_to_webcam_box(detections, require_cues=False)
                if cand is not None and _matches_preferred(cand, preferred):
                    fallback = cand
    return fallback


def is_dark_blank_jpeg(img_path: Path) -> bool:
    """Return True when a real JPEG frame is pitch-black or blown-out white flash."""
    if not img_path.is_file():
        return True
    raw = img_path.read_bytes()
    if len(raw) < 4:
        return True
    if raw[:2] != b"\xff\xd8":
        return False
    rgb = decode_tile_box(img_path, _FULL_BOX, size=32)
    if not rgb:
        return len(raw) < 1200
    mean_v = sum(rgb) / len(rgb)
    peak_v = max(rgb)
    low_v = min(rgb)
    return (mean_v < 10.0 and peak_v < 28) or (mean_v > 235.0 and low_v > 210)


def verify_rendered_crop_has_face(
    img_path: Path,
    require_cues: bool = False,
) -> bool:
    """Verify a real rendered webcam crop contains a detected face (and streamer cues if required)."""
    if not img_path.is_file():
        return False
    raw = img_path.read_bytes()
    if raw[:2] != b"\xff\xd8" or _ensure_vision_binary() is None:
        return True
    faces = _detect_faces_image(img_path)
    valid = [f for f in faces if f.conf >= 0.40 and f.w >= 0.08]
    if not valid:
        return False
    if not require_cues:
        return True
    return any(_has_streamer_cues(f) for f in valid)


def check_afk_room_cues(img_path: Path) -> bool:
    """Return True when a crop shows Pu Boat's desk/room (mic + bounded red sticker + chair) without close-up face."""
    if not img_path.is_file():
        return False
    raw = img_path.read_bytes()
    if raw[:2] != b"\xff\xd8":
        return True
    rgb = decode_tile_box(img_path, _FULL_BOX, size=48)
    if not rgb or len(rgb) < 48 * 48 * 3:
        return False
    w = 48
    mic_d, red_p, tot_m, ctr_sum, ctr_n = 0, 0, 0, 0.0, 0
    for y in range(w):
        for x in range(w):
            i = (y * w + x) * 3
            r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
            if 12 <= x <= 35 and 12 <= y <= 38:
                ctr_sum += (r + g + b) / 3.0
                ctr_n += 1
            if x >= 28 and y >= 17:
                tot_m += 1
                if r < 68 and g < 68 and b < 68:
                    mic_d += 1
                is_pink = r > 125 and (r - g) >= 42 and b >= g + 10
                is_red = r > 145 and (r - g) >= 75 and (r - b) >= 65 and g < 80
                if is_pink or is_red:
                    red_p += 1
    ctr_luma = ctr_sum / max(1, ctr_n)
    mic_frac = mic_d / max(1, tot_m)
    return 30.0 <= ctr_luma <= 200.0 and mic_frac >= 0.25 and 4 <= red_p <= 45
