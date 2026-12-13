"""Pre-flight detector for bursty, low-frequency unknown entities in stream chunks."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'-]{2,}|[\u0E00-\u0E7F]{3,}")
_THAI_ONLY_RE = re.compile(r"^[\u0E00-\u0E7F]{3,}$")
_TS_RE = re.compile(r"\[\d{2}:\d{2}:\d{2}\]")

try:
    from pythainlp.corpus import thai_stopwords as _pythai_stopwords, thai_words as _pythai_words
    from pythainlp.tokenize import word_tokenize as _pythai_tokenize
    _HAS_PYTHAINLP = True
except ImportError:
    _HAS_PYTHAINLP = False

# Common English/Thai stopwords & YouTube auto-caption noise to ignore.
_STOPWORDS: Set[str] = {
    "the", "and", "for", "that", "this", "with", "you", "are", "not", "but",
    "have", "from", "they", "will", "what", "all", "can", "just", "like",
    "one", "out", "get", "now", "how", "when", "why", "who", "yes", "yeah",
    "okay", "ok", "bro", "man", "lol", "omg", "wtf", "rip", "gg", "sub",
    "live", "chat", "stream", "video", "youtube", "music", "applause",
    "laughter", "foreign", "inaudible", "um", "uh", "ah", "oh", "hmm",
    "want", "know", "think", "see", "look", "good", "bad", "new", "old",
    "time", "way", "day", "make", "take", "come", "going", "got", "did",
    "was", "were", "been", "has", "had", "does", "done", "more", "some",
    "very", "much", "here", "there", "then", "than", "them", "their",
    "your", "our", "his", "her", "its", "also", "only", "even", "still",
    "well", "back", "over", "into", "about", "after", "before", "really",
    "actually", "maybe", "probably", "sorry", "thank", "thanks", "please",
    "hello", "hey", "bye", "nice", "cool", "true", "false", "null", "none",
    "ครับ", "ค่ะ", "เลย", "มาก", "ด้วย", "แต่", "แล้ว", "ไม่", "ได้", "เป็น",
    "อยู่", "คือ", "ว่า", "ที่", "อัน", "นี้", "นั้น", "โน้น", "อะไร", "ทำไม",
    "ยังไง", "แบบ", "เหมือน", "จริง", "หรือ", "และ", "กับ", "จาก", "ถึง", "ให้",
    "พูด", "บอก", "ถาม", "รู้", "คิด", "เห็น", "เอา", "ใช้", "ทำ", "เล่น",
    "เกม", "สตรีม", "คน", "ตัว", "อันนี้", "ตรงนี้", "ตอนนี้", "เมื่อกี้", "เดี๋ยว",
    "โอเค", "เออ", "อ่า", "จ้า", "นะครับ", "นะคะ", "เลยครับ", "ครับผม",
}


def _collect_known_terms(
    signals_map: Optional[dict],
    glossary: Optional[dict],
) -> Set[str]:
    """Build lowercase set of already-known entities from signals and glossary."""
    known: Set[str] = set()
    for mapping in (signals_map, glossary):
        if isinstance(mapping, dict):
            known.update(str(k).lower() for k in mapping.keys())
    return known


def _iter_tokens(text: str):
    """Yield (token, start_idx, end_idx) from text, using pythainlp for Thai if available."""
    for match in _TOKEN_RE.finditer(text):
        raw = match.group(0)
        if _HAS_PYTHAINLP and _THAI_ONLY_RE.match(raw):
            offset = match.start()
            for sub in _pythai_tokenize(raw, engine="newmm"):
                sub_s = sub.strip()
                if len(sub_s) >= 3:
                    yield sub_s, offset, offset + len(sub)
                offset += len(sub)
        else:
            yield raw.lower(), match.start(), match.end()


def _scan_chunks(chunk_files: Iterable[Path]) -> tuple[Counter, Dict[str, List[str]], Dict[str, str]]:
    """Count token frequencies, chunk appearances, and first-seen snippet."""
    counts: Counter = Counter()
    chunk_hits: Dict[str, Set[str]] = defaultdict(set)
    snippets: Dict[str, str] = {}
    for path in chunk_files:
        text = _TS_RE.sub(" ", path.read_text(encoding="utf-8", errors="ignore"))
        for token, start_i, end_i in _iter_tokens(text):
            counts[token] += 1
            chunk_hits[token].add(path.name)
            if token not in snippets:
                start = max(0, start_i - 30)
                end = min(len(text), end_i + 30)
                snippets[token] = " ".join(text[start:end].split())
    return counts, {k: sorted(v) for k, v in chunk_hits.items()}, snippets


def find_unknown_entities(
    workspace: Path,
    signals_map: Optional[dict] = None,
    glossary: Optional[dict] = None,
    min_count: int = 2,
    max_count: int = 10,
    max_chunks: int = 3,
) -> List[dict]:
    """Return bursty low-frequency tokens not in stopwords or known entities."""
    chunks = sorted((Path(workspace) / "chunks").glob("chunk_*.txt"))
    if not chunks:
        return []
    known = _collect_known_terms(signals_map, glossary) | _STOPWORDS
    if _HAS_PYTHAINLP:
        known |= set(_pythai_words()) | set(_pythai_stopwords())
    counts, chunk_hits, snippets = _scan_chunks(chunks)
    results = [
        {
            "term": term,
            "count": count,
            "chunks": chunk_hits[term],
            "snippet": snippets.get(term, ""),
        }
        for term, count in counts.items()
        if min_count <= count <= max_count
        and 1 <= len(chunk_hits[term]) <= max_chunks
        and term not in known
    ]
    results.sort(key=lambda item: (-item["count"], item["term"]))
    return results


def save_unknown_entities(
    workspace: Path,
    signals_map: Optional[dict] = None,
    glossary: Optional[dict] = None,
) -> Path:
    """Detect unknown bursty entities and write <workspace>/unknown_entities.json."""
    workspace = Path(workspace)
    entries = find_unknown_entities(workspace, signals_map, glossary)
    out_file = workspace / "unknown_entities.json"
    out_file.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_file


def main() -> None:
    import argparse
    import sys

    root = Path(__file__).resolve().parents[2]
    for p in (str(root / "lib"), str(root)):
        if p not in sys.path:
            sys.path.insert(0, p)

    parser = argparse.ArgumentParser(description="Detect bursty unknown entities in workspace chunks.")
    parser.add_argument("workspace", type=Path, help="Path to youtube_<ID>_workspace")
    parser.add_argument("--top", type=int, default=30, help="Number of top terms to print (default: 30)")
    parser.add_argument("--save", action="store_true", help="Write <workspace>/unknown_entities.json")
    args = parser.parse_args()

    entries = find_unknown_entities(args.workspace)
    if args.save:
        out = save_unknown_entities(args.workspace)
        print(f"[*] Saved {len(entries)} entries to {out}")
    else:
        print(f"Total unknown: {len(entries)}")
    for item in entries[: args.top]:
        print(f"{item['term']:<24} count={item['count']:<3} chunks={len(item['chunks']):<2} | {item['snippet'][:60]}")


if __name__ == "__main__":
    main()
