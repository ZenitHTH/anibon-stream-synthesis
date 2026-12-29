"""Prompt templates and response parsing for Pass 2 local summarizer."""
from __future__ import annotations

import math
import re
from typing import List, Optional, Tuple

from common.time import parse_ts
from process.caveman import clean_caveman_text


_DANGLING_SUMMARY_TAIL_RE = re.compile(
    r"(?:(?<!เจ้า)(?<!สิ่ง)ของ|และ|กับ|เกี่ยวกับ|ระหว่าง|เพื่อ|โดย)$"
)


def _normalize_summary_connectors(summary: str) -> str:
    """Replace literal ' + ' connectors and strip leaked timestamps or dangling tails."""
    cleaned = re.sub(r"\d{2}:\d{2}:\d{2}\s*-\s*\[[^\]]+\]\s*", "", summary)
    text = clean_caveman_text(" ".join(cleaned.split()))
    if " + " not in text:
        return _DANGLING_SUMMARY_TAIL_RE.sub("", text).strip(" ,") or text
    parts = [p.strip() for p in text.split(" + ") if p.strip()]
    if len(parts) <= 1:
        joined = text.replace(" + ", " ")
    elif len(parts) == 2:
        joined = f"{parts[0]} และ{parts[1]}"
    else:
        joined = ", ".join(parts[:-1]) + f" และ{parts[-1]}"
    return _DANGLING_SUMMARY_TAIL_RE.sub("", joined).strip(" ,") or joined


def build_summarizer_prompt(stamps: List[str], stream_title: str = "") -> str:
    """Construct activity-period-first prompt for local LLM part partitioning."""
    n = len(stamps)
    numbered_list = "\n".join(f"[{i+1:03d}] {s}" for i, s in enumerate(stamps))
    min_parts = 4 if n >= 16 else max(1, min(4, n))
    max_parts = max(6, math.ceil(n / 10)) if n > 0 else 6
    first_ts = stamps[0][:8] if stamps else "00:00:00"
    title_line = f"Stream Title (active context anchor): {stream_title.strip()}\n" if stream_title.strip() else ""
    return f"""\
You are an expert livestream editor for Anibon Official.
{title_line}Below are {n} chronological timestamps (indexed [001] to [{n:03d}]) from a livestream by Pu Boat.

Divide these {n} timestamps into {min_parts} to {max_parts} cohesive macro-thematic Parts grouped by **ACTUAL ACTIVITY PERIOD** (not uniform line count).

ACTIVITY-PERIOD & BOUNDARY RULES (CRITICAL):
1. GROUP BY ACTIVITY PERIOD: Keep one continuous talk topic/drama, one game session (e.g. Limbus Company, Digimon Alysion, Yu-Gi-Oh! Master Duel), or one WatchParty block together in the SAME Part — NEVER split an ongoing game session in half or merge two different games + unrelated chatter just to equalize line counts.
2. HARD BREAKS TO SPLIT A NEW PART: Split ONLY when the stream makes a real activity break (opening/talk -> first major drama block; drama -> game session; Game A -> Game B; variety talk -> closing games/Ending). Keep each Part around **8–15 stamps** (strictly <= 20 lines per part / <= 3,500 UTF-8 bytes so YouTube comment limits never force mid-session splits), and keep closing `[Ending]` remarks (1–2 lines) attached to the final game/talk Part instead of creating a tiny trailing Part.
3. START AT [001] ({first_ts}): Part 1 MUST begin at [001] ({first_ts}). Keep closing wrap-ups of Topic X at the END of Part K, and start Part K+1 at the true opening stamp of Topic Y — a transition line such as `"เตรียมสลับไปเล่น <Game B>"` or `"เตรียมชม <Show B>"` OPENS Part K+1 (never leave it at the tail of Part K).
4. STRICT BOUNDARY FENCE: Part K's `Summary:` MUST describe ONLY timestamps inside Part K's `Range: [start]-[end]` (never peek across Parts, invent unmentioned topics, or append/substitute a game title like `ใน <OtherGame>` that does not literally appear inside Part K's `Range`).
5. Sequential integer numbering ONLY (Part 1, Part 2, Part 3...).

CAVEMAN SUMMARY HEADER RECIPE (8-16 words / <= 95 Thai characters):
- Synthesize ONE crisp thematic headline covering the **2–3 main topics/games** inside `Range` — NEVER copy-paste or truncate raw timestamp lines, and NEVER repeat generic actions (`"วางแผนจัดทีม..., เลือกไอเทม... และวิเคราะห์การจัดทีม"`).
- Example Good: `ติดตั้ง Google Antigravity แก้บั๊ก Vanguard เข้า TFT และช็อกราคาการ์ดจอ RTX 5070 Ti`
- Example Bad: `เล่ารายละเอียดการคอลแลป Fortnite, เฮลั่นเมื่อ AI และ โวยลั่นเมื่อเห็นราคาการ์ดจอ RTX` (truncated & disjointed)
- Start directly with a Thai action verb or exact topic noun (ห้ามขึ้นต้นด้วยคำว่า 'ปู่โบ๊ต'). Keep exact game/character proper nouns and complete Thai spelling (ห้ามตัดคำแหว่งหรือสะกดตกหล่น เช่น 'ส่วนให' -> 'ส่วนใหญ่', 'ขาดแคล' -> 'ขาดแคลน').
- CROSS-PART CANONICALIZATION: If the same game/entity appears across TIMESTAMPS with inconsistent or garbled spellings (e.g. a clipped/typo variant vs. the fuller/verified title or sequel number in TIMESTAMPS/Stream Title), unify all Part summaries to the single fuller/verified canonical spelling.
- PURE THAI SUMMARY TEXT ONLY (no English translations in parentheses, no `- Good.`, no `[Tag]`).

Format strictly as:
Part 1: {first_ts}
Range: [001]-[010]
Summary: [Concise Thai summary covering 2-3 key topics/games inside Range]

Part 2: HH:MM:SS
Range: [011]-[025]
Summary: [Concise Thai summary covering 2-3 key topics/games inside Range]

TIMESTAMPS:
{numbered_list}
"""


_PART_BLOCK_RE = re.compile(
    r"Part\s+(\d+)[:\s]+(\d{2}:\d{2}:\d{2})"
    r"((?:(?!\n\s*Part\s+\d+).)*?)"
    r"Summary[:\s]+(.+?)(?=\n\s*\n|\n\s*Part\s+\d+|\Z)",
    flags=re.DOTALL,
)
_RANGE_INDEX_RE = re.compile(r"Range[:\s]+\[?(\d+)\]?\s*[-–]\s*\[?(\d+)\]?")
_HHMMSS_RE = re.compile(r"^\d{2}:\d{2}:\d{2}$")


def _resolve_part_start(p_start: str, middle_block: str, stamps: Optional[List[str]]) -> str:
    """Authoritatively recover start timestamp from Range index when available."""
    if not stamps:
        return p_start
    rm = _RANGE_INDEX_RE.search(middle_block)
    if not rm:
        return p_start
    start_idx = int(rm.group(1))
    if 1 <= start_idx <= len(stamps):
        candidate = stamps[start_idx - 1][:8]
        if _HHMMSS_RE.match(candidate):
            return candidate
    return p_start


def parse_summarizer_matches(
    content: str, stamps: Optional[List[str]] = None
) -> List[Tuple[str, str, str]]:
    """Extract valid ordered (part_num, start_ts, summary) tuples from LLM output."""
    raw_matches = _PART_BLOCK_RE.findall(content)
    seen_nums, prev_sec, matches = set(), -1, []
    for p_num, p_start, middle_block, p_sum in raw_matches:
        resolved_start = _resolve_part_start(p_start, middle_block, stamps)
        sec = parse_ts(resolved_start)
        if p_num in seen_nums or sec <= prev_sec:
            continue
        seen_nums.add(p_num)
        prev_sec = sec
        matches.append((p_num, resolved_start, _normalize_summary_connectors(p_sum)))
    return matches

