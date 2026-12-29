"""Local VLM behavior scanner for pre-cropped webcam frames (anibon_wiki schema)."""
from __future__ import annotations

import base64
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from common.resources import plugin_root
from common.time import fmt_ts

DEFAULT_WIKI_ROOT = plugin_root() / "anibon_wiki"
_WC_RE = re.compile(r"^wc_(\d+)\.jpg$")
_OBS_BLOCK_RE = re.compile(r"\n?## Observed Behaviors \(Local Gemma 4\).*?(?=\n## |\Z)", re.DOTALL)
_NOTABLE_EMOTIONS = frozenset({"shock", "stunned_freeze", "angry", "physical_act"})
_NOTABLE_PRESENCE = frozenset({"empty_chair_afk", "lying_on_bed"})
_REFUSAL_TOKENS = (
    "no image of",
    "none of the provided images",
    "cannot fulfill this request",
    "no real pu boat",
    "does not contain a real",
)
_NET_TOKENS = ("urlopen error", "connection", "timed out", "unreachable", "no route to host", "name or service")

BEHAVIOR_PROMPT = (
    "Inspect this cropped livestream webcam frame of speaker Pu Boat. NEVER refuse in prose — always output JSON. "
    "Rules: (1) If the crop shows NO real Pu Boat webcam (only game/anime/standby/UI), "
    "return presence='no_webcam', wardrobe='unknown', emotion='unknown'. "
    "(2) Tank tops, sleeveless, or dark/black shirts in a dim room are wardrobe='shirt_on'. "
    "If bare skin shoulders/chest with NO fabric/collar are unmistakably visible, return wardrobe='shirt_off' "
    "(do NOT mistake bare skin for a white shirt). "
    "(3) Do NOT mark empty_chair_afk when a person is sitting on the chair or lying on the bed. "
    "(4) Mention shirt color/pattern (or 'ไม่สวมเสื้อ') and action in Thai note (<=12 words). "
    "Return a SINGLE JSON object ONLY (no array):\n"
    '{"presence":"at_desk|empty_chair_afk|lying_on_bed|no_webcam",'
    '"wardrobe":"shirt_on|shirt_off|unknown",'
    '"emotion":"shock|stunned_freeze|angry|joy_flex|playful_tease|physical_act|calm_talking|unknown",'
    '"note":"<short Thai description incl. shirt color/pattern>","conf":0.0}'
)


@dataclass(frozen=True)
class BehaviorScanConfig:
    """Runtime settings for scanning cropped webcam frames via local VLM."""

    endpoint: str
    model: str
    step_sec: int = 300
    workers: int = 4
    limit: int = 0
    timeout_sec: int = 60
    pause_file: Optional[Path] = None
    resume: bool = True
    write_wiki: bool = False
    wiki_root: Path = DEFAULT_WIKI_ROOT


@dataclass(frozen=True)
class BehaviorTarget:
    """Target stream workspace and pre-sampled webcam inputs."""

    workspace: Path
    video_id: str
    source_kind: str = "local_webcam_chunk"
    dry_run: bool = False
    explicit_samples: Optional[Tuple[Tuple[int, Path], ...]] = None
    no_webcam_secs: Tuple[int, ...] = ()


def extract_video_id(workspace: Path) -> str:
    """Extract YouTube video ID from youtube_<ID>_workspace naming convention."""
    m = re.match(r"^youtube_(.+?)_workspace(?:_.*)?$", workspace.name)
    return m.group(1) if m else workspace.name


def collect_webcam_chunk_samples(workspace: Path, step_sec: int, limit: int = 0) -> List[Tuple[int, Path]]:
    """Collect sorted wc_XXXXXX.jpg frames spaced by at least step_sec."""
    wc_dir = Path(workspace) / "frames" / "webcam_chunk"
    if not wc_dir.is_dir():
        return []
    raw = [(int(m.group(1)), p) for p in wc_dir.iterdir() if (m := _WC_RE.match(p.name))]
    raw.sort(key=lambda pair: pair[0])
    picked: List[Tuple[int, Path]] = []
    for sec, path in raw:
        if not picked or (sec - picked[-1][0]) >= max(1, int(step_sec)):
            picked.append((sec, path))
    return picked[:limit] if limit > 0 else picked


def _behavior_json_path(cfg: BehaviorScanConfig, video_id: str) -> Path:
    return cfg.wiki_root / "raw" / "behaviors" / f"stream-{video_id.lower()}.json"


def _atomic_write_json(path: Path, payload: Dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def is_complete_behavior_json(path: Path) -> bool:
    """Return True when raw behavior log exists, is unpaused, non-empty, and error-free."""
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        summary = data.get("summary") or {}
        return (
            not bool(data.get("paused", False))
            and int(summary.get("errors", 1)) == 0
            and int(summary.get("sampled_frames", 0)) > 0
        )
    except (OSError, ValueError, TypeError):
        return False


def _extract_json(text: str) -> Optional[Dict[str, object]]:
    raw = (text or "").strip()
    for pat in (r"\{[^{}]*\}", r"\[.*\]", r"\{.*\}"):
        m = re.search(pat, raw, re.DOTALL)
        if not m:
            continue
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, list):
            for entry in obj:
                if isinstance(entry, dict):
                    return entry
    return None


def _normalize_fields(presence: str, wardrobe: str, emotion: str) -> Tuple[str, str, str]:
    if presence == "no_webcam":
        return presence, "unknown", "unknown"
    return presence, wardrobe, emotion


def _mime_for_path(path: Path) -> str:
    ext = path.suffix.lower()
    return {".webp": "image/webp", ".png": "image/png"}.get(ext, "image/jpeg")


def _no_webcam_record(sec: int, filename: str, note: str, conf: float = 1.0) -> Dict[str, object]:
    return {
        "sec": sec, "ts": fmt_ts(sec), "file": filename,
        "presence": "no_webcam", "wardrobe": "unknown", "emotion": "unknown",
        "note": note, "conf": conf,
    }


def _parse_vlm_response(sec: int, path: Path, content: str) -> Dict[str, object]:
    parsed = _extract_json(content)
    if not parsed:
        low = (content or "").lower()
        if any(tok in low for tok in _REFUSAL_TOKENS):
            return _no_webcam_record(sec, path.name, "ไม่พบกล้องเว็บแคมในเฟรม (โมเดลยืนยันเป็นข้อความ)", 0.85)
        return {"sec": sec, "ts": fmt_ts(sec), "file": path.name, "error": f"bad_json:{content[:100]}"}
    try:
        conf_val = float(parsed.get("conf") or 0.0)
    except (ValueError, TypeError):
        conf_val = 0.0
    presence, wardrobe, emotion = _normalize_fields(
        str(parsed.get("presence") or "unknown").strip(),
        str(parsed.get("wardrobe") or "unknown").strip(),
        str(parsed.get("emotion") or "unknown").strip(),
    )
    return {
        "sec": sec, "ts": fmt_ts(sec), "file": path.name,
        "presence": presence, "wardrobe": wardrobe, "emotion": emotion,
        "note": str(parsed.get("note") or "").strip(), "conf": conf_val,
    }


def classify_webcam_crop(item: Tuple[int, Path], cfg: BehaviorScanConfig) -> Dict[str, object]:
    """Classify one cropped 320x320 webcam image via OpenAI-compatible VLM endpoint."""
    sec, path = item
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    payload = {
        "model": cfg.model,
        "temperature": 0.0,
        "max_tokens": 256,
        "reasoning_effort": "none",
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": BEHAVIOR_PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:{_mime_for_path(path)};base64,{b64}"}},
        ]}],
    }
    req = urllib.request.Request(
        cfg.endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout_sec) as resp:
            content = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]
    except Exception as exc:
        return {"sec": sec, "ts": fmt_ts(sec), "file": path.name, "error": str(exc)[:160]}
    return _parse_vlm_response(sec, path, content)


def summarize_behavior_records(records: Sequence[Dict[str, object]]) -> Dict[str, object]:
    """Aggregate presence, wardrobe, and emotion counts across frame records."""
    ok = [r for r in records if "error" not in r]
    buckets: Dict[str, Dict[str, int]] = {"presence": {}, "wardrobe": {}, "emotion": {}}
    for rec in ok:
        for key, bucket in buckets.items():
            val = str(rec.get(key, "unknown"))
            bucket[val] = bucket.get(val, 0) + 1
    return {"sampled_frames": len(records), "ok_frames": len(ok), "errors": len(records) - len(ok), **buckets}


def _load_prior_ok_records(out: Path, expected_source: str) -> Dict[int, Dict[str, object]]:
    if not out.is_file():
        return {}
    try:
        data = json.loads(out.read_text(encoding="utf-8"))
        if expected_source and data.get("source") != expected_source:
            return {}
        events = data.get("events", [])
    except (OSError, ValueError, TypeError):
        return {}
    return {int(r["sec"]): r for r in events if isinstance(r, dict) and "sec" in r and "error" not in r}


def _is_network_error(err: str) -> bool:
    low = (err or "").lower()
    return any(tok in low for tok in _NET_TOKENS)


def _flush_json(out: Path, meta: Dict[str, object], records: List[Dict[str, object]], paused: bool) -> Dict[str, object]:
    records.sort(key=lambda r: int(r["sec"]))
    summary = summarize_behavior_records(records)
    _atomic_write_json(out, {**meta, "paused": paused, "summary": summary, "events": records})
    return summary


def update_wiki_source_behaviors(
    video_id: str, summary_and_records: Tuple[Dict[str, object], Sequence[Dict[str, object]]], wiki_root: Path
) -> bool:
    """Update Observed Behaviors section in anibon_wiki/wiki/sources/stream-<vid>.md."""
    summary, records = summary_and_records
    src = wiki_root / "wiki" / "sources" / f"stream-{video_id.lower()}.md"
    if not src.is_file():
        return False
    raw_log = wiki_root / "raw" / "behaviors" / f"stream-{video_id.lower()}.json"
    fmt = lambda k: ", ".join(f"`{label}`={n}" for label, n in sorted((summary.get(k) or {}).items())) or "-"
    notable = [
        f"- `{r['ts']}` — `{r['presence']}` / `{r['wardrobe']}` / `{r['emotion']}`: {r['note']}"
        for r in records
        if "error" not in r and (
            r.get("wardrobe") == "shirt_off"
            or r.get("presence") in _NOTABLE_PRESENCE
            or r.get("emotion") in _NOTABLE_EMOTIONS
        )
    ]
    lines = [
        "## Observed Behaviors (Local Gemma 4)",
        f"- **Raw Log**: [{raw_log.name}](file://{raw_log})",
        f"- **Sampled**: `{summary['ok_frames']}/{summary['sampled_frames']}` frames (`errors={summary['errors']}`)",
        f"- **Presence**: {fmt('presence')}",
        f"- **Wardrobe**: {fmt('wardrobe')}",
        f"- **Emotion**: {fmt('emotion')}",
    ]
    if notable:
        lines.append("- **Notable Events**:")
        lines.extend(f"  {ln}" for ln in notable[:20])
    block = "\n".join(lines).strip() + "\n"
    txt = src.read_text(encoding="utf-8")
    new_txt = _OBS_BLOCK_RE.sub("\n\n" + block, txt, count=1).rstrip() + "\n" if _OBS_BLOCK_RE.search(txt) else txt.rstrip() + "\n\n" + block
    src.write_text(new_txt, encoding="utf-8")
    return True


def _run_batches(
    todo: List[Tuple[int, Path]], records: List[Dict[str, object]], out: Path, meta: Dict[str, object], cfg: BehaviorScanConfig
) -> bool:
    batch_size = max(1, int(cfg.workers))
    with ThreadPoolExecutor(max_workers=batch_size) as pool:
        for i in range(0, len(todo), batch_size):
            if cfg.pause_file and cfg.pause_file.exists():
                return True
            futs = [pool.submit(classify_webcam_crop, item, cfg) for item in todo[i : i + batch_size]]
            batch_res = [fut.result() for fut in as_completed(futs)]
            records.extend(batch_res)
            _flush_json(out, meta, records, paused=True)
            if batch_res and all("error" in r and _is_network_error(str(r["error"])) for r in batch_res):
                records[:] = [r for r in records if not ("error" in r and _is_network_error(str(r["error"])))]
                return True
    return False


def scan_workspace_behaviors(target: BehaviorTarget, cfg: BehaviorScanConfig) -> str:
    """Scan cropped webcam frames into raw/behaviors JSON with atomic resume/pause."""
    vid = target.video_id or extract_video_id(target.workspace)
    out = _behavior_json_path(cfg, vid)
    if cfg.resume and is_complete_behavior_json(out):
        return "skipped"

    samples = list(target.explicit_samples) if target.explicit_samples is not None else collect_webcam_chunk_samples(target.workspace, cfg.step_sec, cfg.limit)
    no_wc = list(target.no_webcam_secs)
    if not samples and not no_wc:
        return "empty"
    if target.dry_run:
        return "dry_run"
    if cfg.pause_file and cfg.pause_file.exists():
        return "paused"

    prior = _load_prior_ok_records(out, target.source_kind) if cfg.resume else {}
    records: List[Dict[str, object]] = list(prior.values())
    for sec in no_wc:
        if sec not in prior:
            records.append(_no_webcam_record(sec, "", "ไม่พบกล้องเว็บแคมจากตัวตรวจ OBS/ใบหน้า", 1.0))
    todo = [item for item in samples if item[0] not in prior]
    meta = {"video_id": vid, "source": target.source_kind, "model": cfg.model, "step_sec": cfg.step_sec}
    paused = _run_batches(todo, records, out, meta, cfg) if todo else False
    summary = _flush_json(out, meta, records, paused=paused)
    if cfg.write_wiki and not paused:
        update_wiki_source_behaviors(vid, (summary, records), cfg.wiki_root)
    return "paused" if paused else "done"
