"""anibon/multimodal.py — Storyboard keyframe extraction and multi-image chunk analysis."""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from common.config import (
    CHUNK_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    MULTIMODAL_TIMEOUT_SEC,
    EVAL_BATCH_SIZE,
    TOKENS_PER_IMAGE,
    SCENE_DELTA_THRESHOLD,
    MAX_CHUNK_FRAMES,
)
from common.log import log_warn
from process.multimodal_situations import (
    INCOMPLETE_CONTEXT_CUES,
    STRONG_VISUAL_CUES,
    collect_situational_candidates,
    compute_regional_rgb_delta,
    select_spaced_seconds,
)
from video.storyboard import calculate_tile_bbox

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore[assignment]

try:
    from download.ytdlp import download_storyboard
except ImportError:
    download_storyboard = None



SYSTEM_PROMPT = """\
You are an expert livestream editor for Thai livestreams by Pu Boat (Anibon Official).
CRITICAL INSTRUCTION: Keep your internal thinking under 2 sentences. \
Do NOT list items or transcribe text in your thinking. \
Proceed immediately to outputting the final decision."""


def unpack_mhtml_storyboard(mhtml_path: Path, out_dir: Path) -> int:
    """Unpack MHTML multipart storyboard slides into clean JPEG files."""
    mhtml_path = Path(mhtml_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not mhtml_path.exists():
        return 0

    with open(mhtml_path, "rb") as f:
        data = f.read()

    m = re.search(b"--[a-f0-9]{32}", data)
    if not m:
        return 0
    boundary = m.group(0)

    parts = data.split(boundary)
    count = 0
    for p in parts:
        if b"image/jpeg" in p or b"image/webp" in p:
            header_end = p.find(b"\r\n\r\n")
            if header_end != -1:
                body = p[header_end + 4 :]
            else:
                header_end = p.find(b"\n\n")
                body = p[header_end + 2 :]
            body = body.rstrip(b"\r\n-")
            if body:
                count += 1
                slide_file = out_dir / f"slide_{count:04d}.jpg"
                with open(slide_file, "wb") as sf:
                    sf.write(body)

    return count


def prepare_storyboard_slides(workspace: Path, video_url: Optional[str] = None) -> Optional[Path]:
    """Find or unpack storyboard slide sheets in workspace.

    If no slides exist and video_url or .video_url is present, automatically
    downloads storyboard images via yt-dlp before unpacking.
    """
    workspace = Path(workspace)
    frames_dir = workspace / "frames"

    # 1. Existing clean slides
    for d in [frames_dir / "slides_clean", frames_dir / "slides_sb0", frames_dir / "slides"]:
        if d.is_dir() and len(list(d.glob("slide_*.jpg"))) > 10:
            return d

    # 2. Check for MHTML storyboard to unpack
    for m in [frames_dir / "sb0.mhtml", frames_dir / "storyboard.mhtml", frames_dir / "sb1.mhtml"]:
        if m.is_file():
            clean_dir = frames_dir / "slides_clean"
            count = unpack_mhtml_storyboard(m, clean_dir)
            if count > 0:
                return clean_dir

    # 3. Auto-download storyboard if URL is available
    resolved_url = video_url
    if not resolved_url and (workspace / ".video_url").is_file():
        try:
            resolved_url = (workspace / ".video_url").read_text(encoding="utf-8").strip()
        except Exception:
            resolved_url = None

    if resolved_url and download_storyboard is not None:
        downloaded = download_storyboard(resolved_url, workspace)
        clean_dir = frames_dir / "slides_clean"
        if clean_dir.is_dir() and len(list(clean_dir.glob("slide_*.jpg"))) > 10:
            return clean_dir

        if downloaded and Path(downloaded).is_file():
            count = unpack_mhtml_storyboard(Path(downloaded), clean_dir)
            if count > 0:
                return clean_dir


    return None



def sec_to_ts(sec: int) -> str:
    """Format seconds into HH:MM:SS."""
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def compute_frame_budget(
    text_tokens: int,
    eval_batch_size: int = EVAL_BATCH_SIZE,
    tokens_per_image: int = TOKENS_PER_IMAGE,
    min_frames: int = 1,
    max_frames: int = MAX_CHUNK_FRAMES,
) -> int:
    """Calculate maximum frames that fit within the Evaluation Batch Size window."""
    avail = max(0, eval_batch_size - max(0, text_tokens))
    fit = avail // max(1, tokens_per_image)
    return max(min_frames, min(max_frames, fit))


_THUMB_CACHE: Dict[str, bytes] = {}


def _get_tile_downsampled_bytes(tile_path: Path) -> Optional[bytes]:
    """Extract 16x9 24-bit raw RGB bytes (432 bytes) via PIL or ffmpeg with .rgb sidecar and memory cache."""
    p = Path(tile_path)
    key = str(p.resolve())
    if key in _THUMB_CACHE:
        return _THUMB_CACHE[key]

    sidecar = p.with_suffix(".rgb")
    if sidecar.is_file() and sidecar.stat().st_size == 432:
        try:
            data = sidecar.read_bytes()
            if len(data) == 432:
                _THUMB_CACHE[key] = data
                return data
        except Exception:
            pass

    if not p.is_file():
        return None

    raw: Optional[bytes] = None
    if Image is not None:
        try:
            with Image.open(p) as im:
                thumb = im.convert("RGB").resize((16, 9))
                raw = thumb.tobytes()
        except Exception:
            pass

    if raw is None or len(raw) != 432:
        try:
            res = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(p), "-vf", "scale=16:9", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                capture_output=True,
                timeout=10,
            )
            if res.returncode == 0 and len(res.stdout) == 432:
                raw = res.stdout
        except Exception:
            pass

    if raw and len(raw) == 432:
        try:
            sidecar.write_bytes(raw)
        except Exception:
            pass
        _THUMB_CACHE[key] = raw
        return raw

    return None


def compute_tile_visual_delta(tile_a: Path, tile_b: Path) -> float:
    """Compute regional + global normalized difference [0.0..1.0] between two tiles.

    Returns 1.0 if either tile cannot be read (treating unreadable/missing as distinct).
    """
    bytes_a = _get_tile_downsampled_bytes(tile_a)
    bytes_b = _get_tile_downsampled_bytes(tile_b)
    if not bytes_a or not bytes_b or len(bytes_a) != len(bytes_b):
        return 1.0
    return compute_regional_rgb_delta(bytes_a, bytes_b)


def select_target_seconds(
    start_sec: int,
    end_sec: int,
    min_frames: int = 3,
    max_frames: int = 5,
    items: Optional[List[dict]] = None,
    num_frames: Optional[int] = None,
) -> List[int]:
    """Select keyframe timestamps across deictic, boss, gear/UI, topic-shift, and silence-gap situations."""
    if num_frames is not None:
        min_frames = num_frames
        max_frames = num_frames

    if not items:
        if min_frames <= 1:
            return [(start_sec + end_sec) // 2]
        if min_frames == 2:
            return [start_sec + 25, end_sec - 25]
        return [start_sec + 25, (start_sec + end_sec) // 2, max(start_sec + 30, end_sec - 25)]

    cue_candidates = collect_situational_candidates(items, start_sec, end_sec, pinned_only=False)
    selected_secs = select_spaced_seconds(cue_candidates, [], min_spacing=25, max_count=max_frames)

    if len(selected_secs) < min_frames:
        interesting_candidates: List[Tuple[float, int]] = []
        for it in items:
            txt = it.get("text", "")
            sec = int(it.get("start", 0))
            if sec < start_sec or sec > end_sec:
                continue
            int_score = len(txt) / 10.0
            if any(p in txt for p in ("!", "?", "555", "แต่ว่า", "เพราะว่า", "คือ")):
                int_score += 2.0
            interesting_candidates.append((int_score, sec))
        interesting_candidates.sort(key=lambda x: x[0], reverse=True)
        selected_secs = select_spaced_seconds(
            interesting_candidates, selected_secs, min_spacing=25, max_count=min_frames
        )

    fallback_pool = [
        start_sec + 25,
        (start_sec + end_sec) // 2,
        max(start_sec + 30, end_sec - 25),
        start_sec + 80,
        end_sec - 80,
    ]
    for fb in fallback_pool:
        if len(selected_secs) >= min_frames:
            break
        if all(abs(fb - s) >= 20 for s in selected_secs):
            selected_secs.append(fb)

    selected_secs.sort()
    return selected_secs[:max_frames]


def _crop_tile_from_slide(slide_file: Path, out_tile: Path, col: int, row: int) -> None:
    """Crop one grid cell dynamically using the 3x3 slide sheet's own dimensions."""
    if Image is not None:
        with Image.open(slide_file) as im:
            bbox = calculate_tile_bbox(row * 3 + col, 3, 3, im.width, im.height)
            im.crop(bbox).save(out_tile, quality=95)
        return
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(slide_file),
            "-vf", f"crop=iw/3:ih/3:{col}*iw/3:{row}*ih/3",
            "-frames:v", "1", "-q:v", "2", str(out_tile),
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )


def sample_chunk_keyframes(
    start_sec: int,
    end_sec: int,
    slides_dir: Path,
    out_dir: Path,
    min_frames: int = 3,
    max_frames: int = 5,
    sec_per_slide: float = 88.94,
    sec_per_tile: float = 9.88,
    items: Optional[List[dict]] = None,
    num_frames: Optional[int] = None,
    scene_dedup: bool = True,
    delta_threshold: float = SCENE_DELTA_THRESHOLD,
    text_tokens: Optional[int] = None,
    eval_batch_size: int = EVAL_BATCH_SIZE,
) -> List[Tuple[str, Path, str]]:
    """Sample keyframes across chunk bounds and crop individual grid tiles.

    If scene_dedup is True, adaptively detects visual scene transitions, drops duplicate
    static screens down to 1-2 frames, pins strong deictic cues, and scales up to the
    Evaluation Batch Size budget (up to MAX_CHUNK_FRAMES).

    Returns:
        List of tuples: (timestamp_string, tile_file_path, base64_encoded_image)
    """
    slides_dir = Path(slides_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    available_slides = sorted(slides_dir.glob("slide_*.jpg"))
    if not available_slides:
        return []

    max_slide_idx = len(available_slides) - 1

    def _ensure_tile(sec: int) -> Optional[Path]:
        out_tile = out_dir / f"tile_{sec:06d}.jpg"
        if out_tile.exists():
            return out_tile

        slide_idx = min(max_slide_idx, max(0, int(sec / sec_per_slide)))
        slide_file = slides_dir / f"slide_{slide_idx + 1:04d}.jpg"
        if not slide_file.exists():
            slide_file = available_slides[min(slide_idx, max_slide_idx)]

        offset = sec - slide_idx * sec_per_slide
        tile_idx = min(8, max(0, int(offset / sec_per_tile)))
        row, col = tile_idx // 3, tile_idx % 3

        try:
            _crop_tile_from_slide(slide_file, out_tile, col, row)
            return out_tile
        except Exception as e:
            log_warn("multimodal", f"tile crop error at {sec}s: {e}")
            return None

    if scene_dedup:
        effective_max = num_frames if num_frames is not None else MAX_CHUNK_FRAMES
        budget = compute_frame_budget(
            text_tokens if text_tokens is not None else 3000,
            eval_batch_size=eval_batch_size,
            max_frames=effective_max,
        )

        anchor_sec = start_sec
        pinned_candidates = collect_situational_candidates(items, start_sec, end_sec, pinned_only=True)
        pinned_priority = {sec: score for score, sec in pinned_candidates}
        pinned_secs: List[int] = []
        for _, sec in pinned_candidates:
            if abs(sec - anchor_sec) >= 10 and all(abs(sec - p) >= 15 for p in pinned_secs):
                pinned_secs.append(sec)
        pinned_secs.sort()

        step = max(5, int(round(sec_per_tile)))
        grid_secs = list(range(start_sec, end_sec + 1, step))
        candidate_secs = sorted(set([anchor_sec] + pinned_secs + grid_secs))

        kept: List[Tuple[int, Path, float, bool]] = []
        anchor_tile = _ensure_tile(anchor_sec)
        if anchor_tile:
            kept.append((anchor_sec, anchor_tile, 99.0, True))
            last_kept_tile = anchor_tile
            last_kept_sec = anchor_sec
        else:
            last_kept_tile = None
            last_kept_sec = -999

        for sec in candidate_secs:
            if sec == anchor_sec:
                continue
            is_pinned = (sec in pinned_secs)
            if not is_pinned and abs(sec - last_kept_sec) < 8:
                continue

            cand_tile = _ensure_tile(sec)
            if not cand_tile:
                continue

            if last_kept_tile is None:
                kept.append((sec, cand_tile, 1.0, is_pinned))
                last_kept_tile = cand_tile
                last_kept_sec = sec
                continue

            delta = compute_tile_visual_delta(last_kept_tile, cand_tile)
            if is_pinned or delta >= delta_threshold:
                rank_score = pinned_priority.get(sec, delta) if is_pinned else delta
                kept.append((sec, cand_tile, rank_score, is_pinned))
                last_kept_tile = cand_tile
                last_kept_sec = sec

        if len(kept) > budget:
            must_keep = [x for x in kept if x[3]]  # anchor and pinned
            others = [x for x in kept if not x[3]]
            if len(must_keep) > budget:
                must_keep.sort(key=lambda x: x[2], reverse=True)
                selected_items = must_keep[:budget]
            else:
                others.sort(key=lambda x: x[2], reverse=True)
                remaining_slots = max(0, budget - len(must_keep))
                selected_items = must_keep + others[:remaining_slots]
            kept = sorted(selected_items, key=lambda x: x[0])

        target_secs = [x[0] for x in kept]
    else:
        target_secs = select_target_seconds(
            start_sec, end_sec, min_frames=min_frames, max_frames=max_frames, items=items, num_frames=num_frames
        )

    results = []
    for sec in target_secs:
        ts_str = sec_to_ts(sec)
        out_tile = _ensure_tile(sec)
        if out_tile and out_tile.exists():
            try:
                with open(out_tile, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")
                results.append((ts_str, out_tile, b64))
            except Exception:
                pass

    return results


def build_multimodal_content(prompt_text: str, keyframes: List[tuple]) -> List[dict]:
    """Construct OpenAI multimodal payload pairing each image with source role and timestamp."""
    content: List[dict] = [{"type": "text", "text": prompt_text}]
    for i, item in enumerate(keyframes):
        ts_str, _, b64_data = item[0], item[1], item[2]
        label = str(item[3]) if len(item) > 3 and item[3] else "STORYBOARD SCREEN"
        content.append({
            "type": "text",
            "text": f"[{label} Frame {i+1} at timestamp {ts_str} — Save and use this exact timestamp {ts_str} when referencing this visual event]:",
        })
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_data}"}})
    return content


def _post_multimodal(url: str, payload: dict, headers: dict, timeout: int) -> str:
    """Send multimodal JSON payload, log think telemetry, and return clean text."""
    import time
    from common.lm_think_log import record_lm_response
    from common.lmstudio import extract_prompt_meta

    t0 = time.monotonic()
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    res = record_lm_response(
        data, "multimodal", str(payload.get("model") or ""), time.monotonic() - t0,
        prompt_meta=extract_prompt_meta(payload),
    )
    return res.clean_content or res.think_text or ""


def call_multimodal(
    endpoint: str,
    model: str,
    content_list: List[dict],
    max_tokens: int = CHUNK_MAX_TOKENS,
    temperature: float = DEFAULT_TEMPERATURE,
    timeout: int = MULTIMODAL_TIMEOUT_SEC,
    api_key: Optional[str] = None,
) -> str:
    """Send multimodal payload to OpenAI-compatible VLM endpoint."""
    img_items = [c for c in content_list if c.get("type") == "image_url"]
    if len(img_items) > 8 and "tokenme" in endpoint.lower():
        keep_imgs = set(id(img_items[int(i * len(img_items) / 8.0)]) for i in range(8))
        content_list = [c for c in content_list if c.get("type") != "image_url" or id(c) in keep_imgs]

    payload: Dict[str, object] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content_list},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if "tokenme" not in endpoint.lower():
        payload["reasoning_effort"] = "none"
    resolved_key = (
        api_key
        or os.environ.get("TOKENME_API_KEY")
        or os.environ.get("LM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
    )
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    }
    if resolved_key:
        headers["Authorization"] = f"Bearer {resolved_key}"

    url = endpoint.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions" if url.endswith("/v1") else f"{url}/v1/chat/completions"

    try:
        return _post_multimodal(url, payload, headers, timeout)
    except urllib.error.HTTPError as e:
        if e.code == 400 and "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            return _post_multimodal(url, payload, headers, timeout)
        raise
