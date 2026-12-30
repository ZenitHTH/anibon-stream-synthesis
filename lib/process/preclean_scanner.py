"""
anibon.preclean_scanner — Multi-core UTF-8 script-boundary scanner for ASR garbled tokens.
"""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_LINE_TS_RE = re.compile(r"^\((\d{2}:\d{2}:\d{2})\)\s*(.*)$")
_TOKEN_RE = re.compile(r"[^\s()\[\],.;:!?\"'/\\|]+")
_THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_FOREIGN_CHAR_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]")
_COMBINING_MARK_RE = re.compile(r"[\u0E31\u0E34-\u0E3A\u0E47-\u0E4E]")
_BOUNDARY_RE = re.compile(
    r"[\u0E00-\u0E7F][A-Za-z]|[A-Za-z][\u0E00-\u0E7F]"
    r"|[\u0E00-\u0E7F][\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]"
    r"|[\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF][\u0E00-\u0E7F]"
)
_CLEAN_PREFIX_RE = re.compile(r"^([\u0E00-\u0E7F]+)([A-Za-z][A-Za-z0-9'\-]{2,})$")
_CLEAN_SUFFIX_RE = re.compile(r"^([A-Za-z][A-Za-z0-9'\-]{2,})([\u0E00-\u0E7F]+)$")

_THAI_PREFIXES = (
    "เล่น", "ใช้", "กด", "ออก", "เจอ", "ตัว", "ชื่อ", "ไอ้", "มี", "ไป", "มา", "ก็",
    "ดู", "ทำ", "เป็น", "อยู่", "กับ", "ของ", "ให้", "ได้", "ใน", "ที่", "และ", "หรือ",
    "ว่า", "คือ", "นะ", "ครับ", "ฮะ", "แต่", "เพราะ", "ถ้า", "แบบ", "มัน", "เขา", "เรา",
    "ผม", "คุณ", "พี่", "ปู่", "น้อง", "คน", "สาย", "ทีม", "ฝั่ง", "เกม", "แมตช์",
    "สกิล", "อัลติ", "ไอเทม", "บิลด์", "ม็อด", "สกิน", "คูลดาวน์", "ดาเมจ", "ฮีล",
    "ฟาร์ม", "ดัน", "เปิด", "ปิด", "เรื่อง", "ตอน", "ช่วง", "อัน", "ซึ่ง", "อย่าง",
    "ไม่", "ยัง", "ต้อง", "จะ", "แล้ว", "เลย", "ด้วย", "กว่า",
)
_THAI_SUFFIXES = (
    "ครับ", "ฮะ", "นะ", "จ้ะ", "ป่ะ", "มั้ย", "เลย", "แล้ว", "ด้วย", "มาก", "สุด",
    "กัน", "อยู่", "ไว้", "ไป", "มา", "ได้", "เอง", "ก็",
)
_SPAN_RADIUS = 2
_MAX_SPAN_LEN = 24
_TRIM_PREFIXES = (
    "คู่กับ", "เรียกว่าแบบ", "เป็นตัว", "อนหน้า", "อนอยู่", "มาเป็น", "จะเป็น", "ไม่เล่น",
    "รับคุณ", "ไปทำ", "มันเป็น", "ผมเล่น", "เล่น", "เป็น", "มีตัว", "มี", "ไม่มี",
    "แบบ", "ด้วย", "ต้อง", "ไม่", "หรือ", "แล้ว", "ก็", "จะ", "ที่", "แต่", "กับ",
    "ของ", "ให้", "ได้", "ใน", "ว่า", "คือ", "ไอ้", "อยาก", "หา", "ใช้", "กด", "ออก",
    "เจอ", "ชื่อ", "อยู่", "ไป", "มา", "ดู", "ทำ", "พูด", "บอก", "เออ", "อ๋อ", "ครับ", "ฮะ", "นะ",
    "ไงะ", "คำโ", "น้า", "ป็น", "ล่น", "ยู่", "ตัว", "มัด", "เรท", "คตร", "ออเ", "อเด", "บว", "นี้", "ำ",
)
_TRIM_SUFFIXES = (
    "นะครับ", "เลยครับ", "ครับ", "ฮะ", "นะ", "เลย", "แล้ว", "ด้วย", "มาก", "สุด",
    "กัน", "อยู่", "ไว้", "ได้", "เอง", "มั้ย", "ป่ะ", "อ่ะ", "ค่ะ", "จ้ะ", "เนี่ย", "นี่",
    "แบบ", "ตรง", "ก็", "แล้วก็", "นะฮะ", "นะฮ", "ใช่ป่ะ", "ใช่มั้ย", "ใช่", "อย่าง",
    "วที", "เข้", "เรา", "ก็ใ", "ผ", "ใ",
)
_NOTES_BATCH_SIZE = 20
_MIN_PARALLEL_CHUNKS = 2


@dataclass(frozen=True)
class PrecleanHit:
    span: str
    timestamp: str
    chunk_name: str
    reason: str
    context: str


@dataclass(frozen=True)
class ScanConfig:
    workers: int = 0
    cluster_window_sec: int = 5
    span_radius: int = _SPAN_RADIUS
    include_clipped_thai: bool = False


@dataclass(frozen=True)
class ScanReport:
    chunk_count: int
    workers_used: int
    elapsed_ms: float
    hits: Tuple[PrecleanHit, ...]
    clusters: Tuple[PrecleanHit, ...]


def _ts_to_seconds(ts: str) -> int:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _count_script_transitions(token: str) -> int:
    prev = ""
    transitions = 0
    for ch in token:
        kind = _classify_char(ch)
        if not kind:
            continue
        if prev and kind != prev:
            transitions += 1
        prev = kind
    return transitions


def _classify_char(ch: str) -> str:
    if "\u0e00" <= ch <= "\u0e7f":
        return "T"
    if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
        return "L"
    if _FOREIGN_CHAR_RE.match(ch):
        return "F"
    return ""


def _is_combining_mark(ch: str) -> bool:
    return bool(_COMBINING_MARK_RE.match(ch))


def _is_clean_join(token: str) -> bool:
    m_pre = _CLEAN_PREFIX_RE.fullmatch(token)
    if m_pre and not _is_combining_mark(m_pre.group(1)[0]):
        if m_pre.group(1).endswith(_THAI_PREFIXES) or len(m_pre.group(1)) >= 4:
            return True
    m_suf = _CLEAN_SUFFIX_RE.fullmatch(token)
    if m_suf and not _is_combining_mark(m_suf.group(2)[0]):
        return m_suf.group(2).startswith(_THAI_SUFFIXES)
    return False


def _has_latin_combining_collision(token: str) -> bool:
    for idx in range(1, len(token)):
        if _is_combining_mark(token[idx]) and ("A" <= token[idx - 1] <= "Z" or "a" <= token[idx - 1] <= "z"):
            return True
    return False


def _classify_token(token: str, include_clipped_thai: bool = False) -> Optional[str]:
    has_th = bool(_THAI_CHAR_RE.search(token))
    has_latin = bool(_LATIN_CHAR_RE.search(token))
    has_foreign = bool(_FOREIGN_CHAR_RE.search(token))
    if _has_latin_combining_collision(token):
        return "bad_combining_mark"
    if _is_combining_mark(token[0]) and (has_latin or has_foreign or include_clipped_thai):
        return "bad_combining_mark"
    if not has_th:
        return None
    if has_foreign:
        return "foreign_glued"
    if not has_latin:
        return None
    if _count_script_transitions(token) >= 2:
        return "multi_transition"
    return None if _is_clean_join(token) else "script_boundary"


def _trim_thai_affixes(span: str) -> str:
    text = span.strip()
    changed = True
    while changed and len(text) > 4:
        changed = False
        for pre in _TRIM_PREFIXES:
            if text.startswith(pre) and len(text) - len(pre) >= 3:
                if _LATIN_CHAR_RE.search(text[len(pre):]):
                    text = text[len(pre):]
                    changed = True
                    break
        for suf in _TRIM_SUFFIXES:
            if text.endswith(suf) and len(text) - len(suf) >= 3:
                if _LATIN_CHAR_RE.search(text[:-len(suf)]):
                    text = text[:-len(suf)]
                    changed = True
                    break
    return text


def _expand_latin_edges(text: str, start: int, end: int) -> Tuple[int, int]:
    while start > 0 and text[start - 1].isascii() and text[start - 1].isalpha():
        start -= 1
    while end < len(text) and text[end].isascii() and text[end].isalpha():
        end += 1
    return start, end


def _extract_tight_span(token: str, radius: int) -> str:
    matches = list(_BOUNDARY_RE.finditer(token))
    if not matches:
        return _trim_thai_affixes(token[:_MAX_SPAN_LEN])
    trimmed = _trim_thai_affixes(token)
    t_matches = list(_BOUNDARY_RE.finditer(trimmed))
    if not t_matches:
        return trimmed[:_MAX_SPAN_LEN]
    left, right = _expand_latin_edges(trimmed, t_matches[0].start(), t_matches[-1].end())
    start = max(0, left - radius)
    end = min(len(trimmed), right + radius)
    start, end = _expand_latin_edges(trimmed, start, end)
    raw_span = trimmed[start:end][:_MAX_SPAN_LEN]
    while raw_span and _is_combining_mark(raw_span[0]):
        raw_span = raw_span[1:]
    return _trim_thai_affixes(raw_span)


def _scan_single_chunk(args: Tuple[str, int, bool]) -> List[PrecleanHit]:
    path_str, radius, include_clipped_thai = args
    path = Path(path_str)
    hits: List[PrecleanHit] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        ts_match = _LINE_TS_RE.match(line)
        if not ts_match:
            continue
        ts, body = ts_match.group(1), ts_match.group(2)
        for token in _TOKEN_RE.findall(body):
            reason = _classify_token(token, include_clipped_thai)
            if reason:
                hits.append(PrecleanHit(_extract_tight_span(token, radius), ts, path.name, reason, body[:80]))
    return hits


def _partition_files(paths: Sequence[Path], workers: int) -> List[List[Path]]:
    buckets: List[List[Path]] = [[] for _ in range(workers)]
    for idx, path in enumerate(paths):
        buckets[idx % workers].append(path)
    return [b for b in buckets if b]


def _scan_batch(args: Tuple[List[str], int, bool]) -> List[PrecleanHit]:
    file_list, radius, include_clipped_thai = args
    collected: List[PrecleanHit] = []
    for fp in file_list:
        collected.extend(_scan_single_chunk((fp, radius, include_clipped_thai)))
    return collected


def _dedupe_hits(hits: Iterable[PrecleanHit]) -> Tuple[PrecleanHit, ...]:
    seen: set[Tuple[str, str]] = set()
    unique: List[PrecleanHit] = []
    for hit in sorted(hits, key=lambda h: (_ts_to_seconds(h.timestamp), h.span)):
        key = (hit.timestamp, hit.span)
        if key not in seen:
            seen.add(key)
            unique.append(hit)
    return tuple(unique)


def _cluster_hits(hits: Iterable[PrecleanHit], window_sec: int) -> Tuple[PrecleanHit, ...]:
    ordered = sorted(hits, key=lambda h: (_ts_to_seconds(h.timestamp), h.span))
    clustered: List[PrecleanHit] = []
    last_sec = -window_sec - 1
    for hit in ordered:
        cur_sec = _ts_to_seconds(hit.timestamp)
        if cur_sec - last_sec > window_sec:
            clustered.append(hit)
            last_sec = cur_sec
    return tuple(clustered)


def _resolve_workers(requested: int, chunk_count: int) -> int:
    count = requested if requested > 0 else (os.cpu_count() or 1)
    return max(1, min(count, chunk_count))


def scan_workspace_chunks(workspace: Path, config: Optional[ScanConfig] = None) -> ScanReport:
    cfg = config or ScanConfig()
    chunk_files = sorted((workspace / "chunks").glob("chunk_*.txt"))
    t0 = time.perf_counter()
    workers = _resolve_workers(cfg.workers, len(chunk_files))
    if not chunk_files:
        return ScanReport(0, 0, 0.0, (), ())
    if workers == 1 or len(chunk_files) < _MIN_PARALLEL_CHUNKS:
        raw_hits = _scan_batch(([str(p) for p in chunk_files], cfg.span_radius, cfg.include_clipped_thai))
        workers_used = 1
    else:
        batches = [
            ([str(p) for p in b], cfg.span_radius, cfg.include_clipped_thai)
            for b in _partition_files(chunk_files, workers)
        ]
        with ProcessPoolExecutor(max_workers=workers) as pool:
            raw_hits = [h for group in pool.map(_scan_batch, batches) for h in group]
        workers_used = len(batches)
    deduped_hits = _dedupe_hits(raw_hits)
    clusters = _cluster_hits(deduped_hits, cfg.cluster_window_sec)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return ScanReport(len(chunk_files), workers_used, elapsed_ms, deduped_hits, clusters)


def write_garbled_notes_raw(workspace: Path, report: ScanReport) -> List[Path]:
    out_dir = workspace / "garbled_notes_raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for idx in range(0, len(report.clusters), _NOTES_BATCH_SIZE):
        batch = report.clusters[idx : idx + _NOTES_BATCH_SIZE]
        out_path = out_dir / f"preclean_{idx // _NOTES_BATCH_SIZE:02d}.txt"
        lines = ["GARBLED_NOTES:"]
        for h in batch:
            safe_span = h.span.replace('"', "'")
            chunk_stem = Path(h.chunk_name).stem
            lines.append(f'- "{safe_span}" @ {h.timestamp} ({chunk_stem})')
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(out_path)
    return written
