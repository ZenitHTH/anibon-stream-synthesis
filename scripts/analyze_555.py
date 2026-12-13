#!/usr/bin/env python3
"""Detect Thai-laugh / meme pulses from aligned LiveChat logs.

Thai watchers mark laughter with "555..." (and the "5" family), "xD", "haha",
"ฮา", "ขำ", "555555...". A pulse = clustered burst of these markers within a
short window. This is the only reliable laugh proxy when the autotranscript
cannot hear the streamer actually laughing (audio unclear / no laugh glyph).

This script is downstream of align_live_chat.py: it reads per-chunk LiveChat
logs (the same files the timestamper subagents read) and emits a JSON verdict
that the subagent prompt must weight when writing mood-bearing descriptions.

Pipeline follows the "Dual-Side Thai Stream & Chat Mood Detection" design doc
Stage 2 (Live Chat Pulse Processing):
  time windowing/chunking -> message velocity -> 555/laugh-marker filter -> verdict.

Input:   --livechat  dir of per-chunk chat logs (livechat/livechat_chunk_*.txt)
         --index     livechat_index.json  (chunk name -> file), optional
         --out       output json path
Output:  JSON dict chunk -> {density, n_markers, n_messages, peak_windows,
                             mood, verdict}

Heuristic verdicts:
  - QUIET        low chat, no burst            -> neutral mood, normal sampling
  - MEME_PULSE   strong burst (count >= pulse) -> funny/meme mood: laugh firstverb
  - WARM         some markers, no burst        -> light banter, optional laugh verb

Peak windows are computed by sliding a BUCKET seconds bucket over the sorted
message timestamps and finding buckets with the most laugh markers.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from speaker_mood import (
    SpeakerStats,
    classify_speaker_override,
    load_jsonl_gz_chunks,
    parse_speaker_chunk,
    resolve_speaker_chunk_path,
)

LAUGH_RE = re.compile(r"(5{3,}|[xX][dD]{1,}|haha+|ฮา+|ขำ+|\blol\b|\bhaha\b)", re.IGNORECASE)
# Stage 2.5-2.7: Unicode laugh emojis, Anibon custom emotes (:_Name:)_ and
# YouTube global emotes (:word-word:) count as peer laugh markers even when a
# message has no 5 5 5 text. 💀/☠/🤡 are "ตายแป๊บ"/"ลั่น" (dead laughing) in Thai
# subculture, not sadness; 😭 here means "ขำจนร้องไห้", not crying.
EMOJI_CODEPOINTS = (
    "\U0001F602" "\U0001F923" "\U0001F480" "\U0001F921" "\U0001F62D"
    "\U0001F525" "\U0001F5A4" "\U0001F451" "\U0001F44D"
)
EMOJI_MARKER_RE = re.compile(
    rf"([{re.escape(EMOJI_CODEPOINTS)}\u2620]|:[A-Za-z_][A-Za-z0-9_-]*:|\+1)"
)
_EMOTE_TOKEN_RE = re.compile(r":[A-Za-z0-9_-]+:")
TS_RE = re.compile(r"\[(\d{2}):(\d{2}):(\d{2})\]")


def _load_raw_emoji_dict(path: Optional[Path] = None) -> dict:
    """Read raw JSON from resources/emoji_dictionary.json safely."""
    res = path or (Path(__file__).resolve().parent.parent / "resources" / "emoji_dictionary.json")
    try:
        with open(res, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_emoji_dictionary(path: Optional[Path] = None) -> Dict[str, bool]:
    """Load emote->laugh-intent map from resources/emoji_dictionary.json."""
    data = _load_raw_emoji_dict(path)
    return {code: bool(info.get("laugh", False)) for code, info in data.get("emotes", {}).items()}


def _load_emote_specs(path: Optional[Path] = None) -> Dict[str, dict]:
    """Load lowercase-keyed full emote specs (code, mood, weight, laugh, meaning, masking)."""
    data = _load_raw_emoji_dict(path)
    specs: Dict[str, dict] = {}
    for code, info in data.get("emotes", {}).items():
        if not isinstance(info, dict):
            continue
        specs[code.lower()] = {
            "code": code,
            "mood": str(info.get("mood") or ""),
            "weight": float(info.get("weight", 1.0) or 1.0),
            "laugh": bool(info.get("laugh", False)),
            "meaning": str(info.get("meaning") or ""),
            "masking": bool(info.get("masking", False)),
        }
    return specs


# emote_code -> is_laugh (matched case-insensitively at runtime)
LAUGH_EMOTES: Dict[str, bool] = _load_emoji_dictionary()
EMOTE_SPECS: Dict[str, dict] = _load_emote_specs()


def _is_laugh_emote(message: str) -> bool:
    """True if the message contains any dictionary-confirmed laugh emote."""
    msg_lower = message.lower()
    return any(laugh and code.lower() in msg_lower for code, laugh in LAUGH_EMOTES.items())


@dataclass(frozen=True)
class Config:
    """Tunable detection thresholds (Stage 2 hyperparameters)."""
    # markers needed in one bucket to call a MEME_PULSE
    pulse_threshold: int = 12
    # per-chunk minimum markers for the "hot" flag regardless of bucket
    hot_min: int = 14
    # minimum markers for WARM verdict (avoid single stray 555 triggering WARM)
    warm_min: int = 2
    # for low-message chunks (< low_msg) absolute counts understate bursts:
    # use marker density >= low_msg_density as the pulse signal instead,
    # provided at least min_pulse_markers are present
    low_msg: int = 100
    low_msg_density: float = 0.20
    min_pulse_markers: int = 3
    # bucket width for peak-window detection (seconds)
    bucket: int = 90
    # how many high buckets can be reported
    max_peaks: int = 4


@dataclass
class ChatStats:
    """Parsed signals from a single chunk's chat log."""
    n_markers: int = 0
    n_messages: int = 0
    # (window_start_sec, window_end_sec, marker_count) desc by marker count
    peak_windows: List[Tuple[int, int, int]] = field(default_factory=list)
    emote_counts: Dict[str, int] = field(default_factory=dict)
    emote_mood_scores: Dict[str, float] = field(default_factory=dict)
    masking_triggers: List[str] = field(default_factory=list)


def to_sec(hh: str, mm: str, ss: str) -> int:
    return int(hh) * 3600 + int(mm) * 60 + int(ss)


def _record_line_emotes(line: str, stats: ChatStats) -> None:
    """Count known Anibon/YouTube emotes in one chat line case-insensitively."""
    for tok in _EMOTE_TOKEN_RE.findall(line):
        spec = EMOTE_SPECS.get(tok.lower())
        if not spec:
            continue
        code = spec["code"]
        stats.emote_counts[code] = stats.emote_counts.get(code, 0) + 1
        mood = spec["mood"]
        if mood:
            stats.emote_mood_scores[mood] = stats.emote_mood_scores.get(mood, 0.0) + spec["weight"]
        if spec["masking"] and code not in stats.masking_triggers:
            stats.masking_triggers.append(code)


def parse_chat(path: Path) -> ChatStats:
    """Stage 2a: time-window the log and count 555/laugh markers + emotes + all msgs."""
    marker_secs: List[int] = []
    all_secs: List[int] = []
    stats = ChatStats()
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = TS_RE.search(line)
            if not m:
                continue
            all_secs.append(to_sec(*m.groups()))
            _record_line_emotes(line, stats)
            if _is_laugh(line):
                marker_secs.append(to_sec(*m.groups()))
    stats.n_markers = len(marker_secs)
    stats.n_messages = len(all_secs)
    stats.peak_windows = _find_peaks(marker_secs)
    return stats


def _is_laugh(line: str) -> bool:
    """True if a chat line is a laugh marker: 555/words, unicode laugh emojis,
    or a dictionary-confirmed laugh emote. Flat/AFK/confusion/political emotes
    are NOT markers."""
    if LAUGH_RE.search(line):
        return True
    # unicode laugh codepoints / ☠ / +1 always count
    for ch in EMOJI_CODEPOINTS + "\u2620":
        if ch in line:
            return True
    if "+1" in line:
        return True
    return _is_laugh_emote(line)


def _find_peaks(marker_secs: List[int], bucket: int = 90, max_peaks: int = 4
                ) -> List[Tuple[int, int, int]]:
    """Stage 2b: bucket markers and rank the liveliest windows (desc count)."""
    if not marker_secs:
        return []
    buckets: "defaultdict[int, List[int]]" = defaultdict(list)
    for s in marker_secs:
        buckets[s // bucket].append(s)
    rows = []
    for k, times in buckets.items():
        rows.append((k * bucket, k * bucket + bucket, len(times)))
    rows.sort(key=lambda r: r[2], reverse=True)
    return rows[:max_peaks]


@dataclass
class Verdict:
    """Stage 2c: classification of one chunk's mood."""
    verdict: str
    mood: str
    pulse: bool


def classify(stats: ChatStats, cfg: Config,
             speaker: Optional[SpeakerStats] = None) -> Verdict:
    """Stage 2c: fuse speaker transcript mood with chat signals into a verdict."""
    if speaker is not None:
        override = classify_speaker_override(speaker)
        if override is not None:
            return Verdict(*override)
    n_msgs = stats.n_messages
    n_markers = stats.n_markers
    density = n_markers / n_msgs if n_msgs else 0.0
    peak_thresh = stats.peak_windows[0][2] if stats.peak_windows else 0
    low_msg_pulse = (
        n_markers >= cfg.min_pulse_markers
        and n_msgs < cfg.low_msg
        and density >= cfg.low_msg_density
    )
    has_peak_burst = peak_thresh >= cfg.pulse_threshold or low_msg_pulse
    if has_peak_burst:
        return Verdict("MEME_PULSE", "funny", True)
    if n_markers >= cfg.hot_min:
        return Verdict("HOT", "warm", False)
    if n_markers >= cfg.warm_min:
        return Verdict("WARM", "warm", False)
    return Verdict("QUIET", "neutral", False)


TONE_HINTS = {
    "RAGE_QUIT_PULSE": {
        "tone": "ปู่โบ๊ตฟิวส์ขาด/อารมณ์เสียจัดจนประกาศเลิกเล่น ห้ามใช้คำว่าแซว/ขำ/ถกประเด็น",
        "verbs": ["ฟิวส์ขาด", "เทเกม", "สับแหลก", "เดือดจัด", "โวย", "บ่นยับ"],
    },
    "ANGRY_TILT_PULSE": {
        "tone": "ปู่โบ๊ตหัวร้อน/หงุดหงิดระบบเกมจริงจัง ห้ามใช้คำว่าแซว/ขำ/ถกประเด็น/เจาะลึก",
        "verbs": ["หัวร้อน", "เดือดจัด", "โวย", "สับแหลก", "บ่นยับ", "หงุดหงิด"],
    },
    "PANIC_SHOCK_PULSE": {
        "tone": "ปู่โบ๊ตสะดุ้งตกใจ/ลนลาน/งานงอก/ของหายกะทันหัน",
        "verbs": ["สะดุ้ง", "ตกใจ", "ลนลาน", "งานงอก", "โวย", "หัวจะปวด"],
    },
    "SICK_AFK_PULSE": {
        "tone": "ปู่โบ๊ตมีอาการปวดท้อง/พักเบรกเข้าห้องน้ำ",
        "verbs": ["แจ้งอาการ", "พักเบรก", "อัปเดตอาการ", "ชี้แจง"],
    },
    "HYPE_CLUTCH_PULSE": {
        "tone": "ปู่โบ๊ตสะใจ/ดีใจสุดขีดหลังเอาตัวรอดหวุดหวิดหรือได้ของแรร์",
        "verbs": ["สะใจ", "เฮลั่น", "เอาตัวรอด", "คว้าชัย", "ชุบมือเปิบ"],
    },
    "SLEEPY_DRAIN_PULSE": {
        "tone": "ปู่โบ๊ตเริ่มง่วงนอน/ล้าจากการเล่นต่อเนื่องดึกดื่น",
        "verbs": ["บ่นง่วง", "ฝืนเล่น", "สำรวจ", "ประคองสติ"],
    },
    "MEME_PULSE": {"tone": "แชทขำ/ปั่นมีม (ยึดอารมณ์ผู้พูดในซับไตเติลเป็นหลัก)", "verbs": ["แซว", "ขำ", "ปั่น", "โวย", "บ่นยับ"]},
    "HOT": {"tone": "แชทคึกคัก", "verbs": ["กระตุ้น", "ปั่น", "ลุย"]},
    "WARM": {"tone": "บรรยากาศเป็นกันเอง", "verbs": ["เล่า", "เม้าท์", "บ่น"]},
    "QUIET": {"tone": "คุยสบาย ๆ เลือกคำตามเหตุการณ์จริง", "verbs": ["พูดคุย", "วิเคราะห์"]},
}


def fmt_ts(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _summarize_emotes(stats: ChatStats) -> Tuple[List[dict], str]:
    """Return top 3 counted emotes and dominant emote mood (threshold >= 3.0)."""
    ranked = sorted(stats.emote_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    top_emotes = []
    for code, count in ranked:
        spec = EMOTE_SPECS.get(code.lower(), {})
        top_emotes.append({
            "code": code,
            "count": count,
            "mood": spec.get("mood", ""),
            "meaning": spec.get("meaning", ""),
        })
    dom_mood = ""
    if stats.emote_mood_scores:
        best_mood, best_score = max(stats.emote_mood_scores.items(), key=lambda kv: (kv[1], kv[0]))
        if best_score >= 3.0:
            dom_mood = best_mood
    return top_emotes, dom_mood


def serialize(stats: ChatStats, verdict: Verdict, cfg: Config,
              speaker: Optional[SpeakerStats] = None) -> dict:
    """Build the on-disk JSON record for one chunk (schema for validate_mood.py)."""
    density = stats.n_markers / stats.n_messages if stats.n_messages else 0.0
    peak_windows = [
        {"start": fmt_ts(a), "end": fmt_ts(b), "count": c}
        for a, b, c in stats.peak_windows
        if c >= cfg.pulse_threshold
    ]
    sp = speaker or SpeakerStats()
    top_emotes, emote_mood = _summarize_emotes(stats)
    return {
        "density": round(density, 3),
        "n_markers": stats.n_markers,
        "n_messages": stats.n_messages,
        "pulse": verdict.pulse,
        "verdict": verdict.verdict,
        "mood": verdict.mood,
        "tone": TONE_HINTS.get(verdict.verdict, TONE_HINTS["QUIET"]),
        "peak_windows": peak_windows,
        "top_emotes": top_emotes,
        "emote_mood": emote_mood,
        "masking_required": bool(stats.masking_triggers),
        "masking_emotes": sorted(set(stats.masking_triggers)),
        "speaker_swears": sp.n_swears,
        "speaker_frust": sp.n_frust,
        "speaker_rage_quit": sp.n_rage_quit,
        "speaker_sick_afk": sp.n_sick_afk,
        "speaker_panic_shock": sp.n_panic_shock,
        "speaker_hype_clutch": sp.n_hype_clutch,
        "speaker_sleepy": sp.n_sleepy,
        "speaker_cues": sp.cues,
    }


def resolve_chunk_name(chat_path: Path, index: dict) -> str:
    """Stage 1b: map a livechat file back to its chunk id via the index."""
    for name, info in index.items():
        rel = info["file"] if isinstance(info, dict) else info
        if Path(rel).name == chat_path.name:
            return name
    return chat_path.stem.replace("livechat_chunk_", "chunk_")


def load_index(index_path: str) -> dict:
    if not index_path or not Path(index_path).exists():
        return {}
    with open(index_path, encoding="utf-8") as f:
        return json.load(f)


def _resolve_chunks_dir(livechat_dir: str, chunks_dir: str) -> Optional[Path]:
    """Return explicit chunks_dir or auto-discover <workspace>/chunks."""
    if chunks_dir and Path(chunks_dir).is_dir():
        return Path(chunks_dir)
    if livechat_dir:
        sibling = Path(livechat_dir).resolve().parent / "chunks"
        return sibling if sibling.is_dir() else None
    return None


def _print_summary(result: dict) -> None:
    """Print detected mood verdict counts and chunk lists."""
    print(f"chunks analyzed: {len(result)}")
    key_sort = lambda c: int(re.search(r"(\d+)$", c).group(1)) if re.search(r"(\d+)$", c) else 0
    verdict_order = (
        "RAGE_QUIT_PULSE",
        "ANGRY_TILT_PULSE",
        "PANIC_SHOCK_PULSE",
        "SICK_AFK_PULSE",
        "HYPE_CLUTCH_PULSE",
        "SLEEPY_DRAIN_PULSE",
        "MEME_PULSE",
    )
    for v_name in verdict_order:
        matched = sorted([k for k, v in result.items() if v["verdict"] == v_name], key=key_sort)
        if matched or v_name == "MEME_PULSE":
            print(f"{v_name} chunks ({len(matched)}): {matched}")


def _iter_speaker_chunks(sp_dir: Optional[Path]) -> dict[str, Path]:
    """Collect numeric chunk_<N>.(txt|json|xml) files, ignoring metadata files."""
    if not sp_dir or not sp_dir.is_dir():
        return {}
    seen: dict[str, Path] = {}
    for ext in (".txt", ".json", ".xml"):
        for f in sp_dir.glob(f"chunk_*{ext}"):
            if re.fullmatch(r"chunk_\d+", f.stem):
                seen.setdefault(f.stem, f)
    return seen


def _merge_missing_speaker_chunks(
    result: dict, sp_dir: Optional[Path], gz_map: dict, cfg: Config
) -> None:
    """Fill chunks present in speaker dir or gz archive that lacked livechat logs."""
    key_fn = lambda c: int(re.search(r"(\d+)$", c).group(1)) if re.search(r"(\d+)$", c) else 0
    seen = _iter_speaker_chunks(sp_dir)
    for cid in sorted(seen, key=key_fn):
        if cid not in result:
            sp_stats = parse_speaker_chunk(seen[cid])
            result[cid] = serialize(ChatStats(), classify(ChatStats(), cfg, sp_stats), cfg, sp_stats)
    for cid, sp_stats in gz_map.items():
        if cid not in result:
            result[cid] = serialize(ChatStats(), classify(ChatStats(), cfg, sp_stats), cfg, sp_stats)


def analyze(livechat_dir: str, index_path: str, out_path: str,
            cfg: Optional[Config] = None, chunks_dir: str = "",
            transcript_gz: str = "") -> dict:
    """Full pipeline: parse chunk livechat + speaker transcript, classify, write JSON."""
    cfg = cfg or Config()
    index = load_index(index_path)
    sp_dir = _resolve_chunks_dir(livechat_dir, chunks_dir)
    gz_map = load_jsonl_gz_chunks(Path(transcript_gz)) if transcript_gz and Path(transcript_gz).is_file() else {}
    chat_files = sorted(Path(livechat_dir).glob("livechat_chunk_*.txt")) if livechat_dir and Path(livechat_dir).is_dir() else []
    result = {}
    for f in chat_files:
        chunk = resolve_chunk_name(f, index)
        stats = parse_chat(f)
        sp_path = resolve_speaker_chunk_path(sp_dir, chunk)
        sp_stats = parse_speaker_chunk(sp_path) if sp_path else gz_map.get(chunk, SpeakerStats())
        result[chunk] = serialize(stats, classify(stats, cfg, sp_stats), cfg, sp_stats)
    _merge_missing_speaker_chunks(result, sp_dir, gz_map, cfg)
    with open(out_path, "w", encoding="utf-8") as out_f:
        json.dump(result, out_f, ensure_ascii=False, indent=1)
    _print_summary(result)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--livechat", default="")
    ap.add_argument("--index", default="")
    ap.add_argument("--chunks", default="")
    ap.add_argument("--transcript-gz", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    analyze(a.livechat, a.index, a.out, chunks_dir=a.chunks, transcript_gz=a.transcript_gz)
    return 0


if __name__ == "__main__":
    main()