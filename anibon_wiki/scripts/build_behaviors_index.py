#!/usr/bin/env python3
"""Aggregate raw/behaviors/stream-*.json into wiki/topics/boat-behaviors.md."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_WIKI_ROOT = Path(__file__).resolve().parents[1]
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_FM_RE = re.compile(r'^(?:upload_date|date):\s*"?([^"\n]+)"?\s*$', re.MULTILINE)
_TITLE_FM_RE = re.compile(r'^title:\s*"?(.*?)"?\s*$', re.MULTILINE)
_OBS_SECTION_RE = re.compile(
    r"\n*## Observed Behaviors \(Local Gemma 4\).*?(?=\n## |\Z)", re.DOTALL
)

TRACKED_LABELS = (
    ("shirt_off", "wardrobe", "shirt_off", "ถอดเสื้อ (`shirt_off`)"),
    ("shock", "emotion", "shock", "ช็อก / ตกใจ (`shock`)"),
    ("stunned_freeze", "emotion", "stunned_freeze", "อึ้งค้าง (`stunned_freeze`)"),
    ("angry", "emotion", "angry", "โกรธ / เดือด (`angry`)"),
    ("physical_act", "emotion", "physical_act", "แอ็กชัน/ท่าทางแรง (`physical_act`)"),
    ("empty_chair_afk", "presence", "empty_chair_afk", "ลุกจากเก้าอี้ / AFK (`empty_chair_afk`)"),
    ("lying_on_bed", "presence", "lying_on_bed", "นอนบนเตียง (`lying_on_bed`)"),
)


def fmt_ts(sec: int) -> str:
    h, rem = divmod(max(0, int(sec)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_dur(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{s:02d}s"
    return f"{s}s"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def read_source_meta(sources_dir: Path, slug: str) -> Tuple[str, str]:
    src = sources_dir / f"{slug}.md"
    if not src.is_file():
        return "", ""
    head = src.read_text(encoding="utf-8", errors="replace")[:1200]
    m_date = None
    # Prefer upload_date over date
    m_up = re.search(r'^upload_date:\s*"?([^"\n]+)"?\s*$', head, re.MULTILINE)
    if m_up and _ISO_DATE_RE.match(m_up.group(1).strip()):
        m_date = m_up.group(1).strip()
    else:
        for m in _DATE_FM_RE.finditer(head):
            cand = m.group(1).strip()
            if _ISO_DATE_RE.match(cand):
                m_date = cand
                break
    m_title = _TITLE_FM_RE.search(head)
    title = m_title.group(1).strip() if m_title else ""
    return m_date or "", title


def collapse_spans(events: List[Dict[str, object]], step_sec: int) -> List[Dict[str, object]]:
    ok_events = [e for e in events if isinstance(e, dict) and "error" not in e]
    ok_events.sort(key=lambda e: int(e.get("sec", 0)))
    spans: List[Dict[str, object]] = []
    step = max(1, int(step_sec or 300))

    for ev in ok_events:
        sec = int(ev.get("sec", 0))
        ts = str(ev.get("ts") or fmt_ts(sec))
        pres = str(ev.get("presence") or "unknown").strip()
        ward = str(ev.get("wardrobe") or "unknown").strip()
        emo = str(ev.get("emotion") or "unknown").strip()
        note = str(ev.get("note") or "").strip()
        key = (pres, ward, emo)

        if spans and spans[-1]["_key"] == key:
            cur = spans[-1]
            cur["end_sec"] = sec
            cur["end"] = ts
            cur["frame_count"] += 1
            cur["est_sec"] = (cur["end_sec"] - cur["start_sec"]) + step
            if note and note not in cur["notes"] and len(cur["notes"]) < 3:
                cur["notes"].append(note)
        else:
            spans.append(
                {
                    "_key": key,
                    "presence": pres,
                    "wardrobe": ward,
                    "emotion": emo,
                    "start_sec": sec,
                    "end_sec": sec,
                    "start": ts,
                    "end": ts,
                    "frame_count": 1,
                    "est_sec": step,
                    "notes": [note] if note else [],
                }
            )

    for sp in spans:
        sp.pop("_key", None)
    return spans


def update_source_page(
    sources_dir: Path,
    json_path: Path,
    slug: str,
    summary: Dict[str, object],
    spans: List[Dict[str, object]],
) -> bool:
    src = sources_dir / f"{slug}.md"
    if not src.is_file():
        return False
    pres = ", ".join(f"`{k}`={v}" for k, v in sorted((summary.get("presence") or {}).items()))
    ward = ", ".join(f"`{k}`={v}" for k, v in sorted((summary.get("wardrobe") or {}).items()))
    emo = ", ".join(f"`{k}`={v}" for k, v in sorted((summary.get("emotion") or {}).items()))
    ok_f = int(summary.get("ok_frames", 0))
    tot_f = int(summary.get("sampled_frames", 0))
    err_f = int(summary.get("errors", 0))

    notable_lines: List[str] = []
    for sp in spans:
        if (
            sp["wardrobe"] == "shirt_off"
            or sp["presence"] in ("empty_chair_afk", "lying_on_bed")
            or sp["emotion"] in ("shock", "stunned_freeze", "angry", "physical_act")
        ):
            rng = sp["start"] if sp["start"] == sp["end"] else f"{sp['start']}–{sp['end']}"
            notes_s = "; ".join(sp["notes"]) if sp["notes"] else "-"
            notable_lines.append(
                f"  - `{rng}` ({sp['frame_count']}f, ~{fmt_dur(sp['est_sec'])}) — "
                f"`{sp['presence']}` / `{sp['wardrobe']}` / `{sp['emotion']}`: {notes_s}"
            )

    lines = [
        "## Observed Behaviors (Local Gemma 4)",
        f"- **Raw Log**: [{json_path.name}](file://{json_path.resolve()})",
        f"- **Sampled**: `{ok_f}/{tot_f}` frames (`errors={err_f}`, spans=`{len(spans)}`)",
        f"- **Presence**: {pres or '-'}",
        f"- **Wardrobe**: {ward or '-'}",
        f"- **Emotion**: {emo or '-'}",
    ]
    if notable_lines:
        lines.append("- **Notable Spans**:")
        lines.extend(notable_lines[:20])

    block = "\n".join(lines).strip() + "\n"
    txt = src.read_text(encoding="utf-8", errors="replace")
    if _OBS_SECTION_RE.search(txt):
        new_txt = _OBS_SECTION_RE.sub("\n\n" + block, txt, count=1).rstrip() + "\n"
    else:
        new_txt = txt.rstrip() + "\n\n" + block
    atomic_write(src, new_txt)
    return True


def build_index(behaviors_dir: Path, wiki_root: Path, write_sources: bool = False) -> int:
    sources_dir = wiki_root / "wiki" / "sources"
    topic_path = wiki_root / "wiki" / "topics" / "boat-behaviors.md"

    if not behaviors_dir.is_dir():
        print(f"[SKIP] behaviors dir not found: {behaviors_dir} (no files written)")
        return 0

    json_files = sorted(behaviors_dir.glob("stream-*.json"))
    streams: List[Dict[str, object]] = []
    skipped_corrupt = 0
    skipped_empty = 0

    for jf in json_files:
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            print(f"[WARN] skip unreadable {jf.name}: {exc}")
            skipped_corrupt += 1
            continue
        if not isinstance(data, dict) or not isinstance(data.get("events"), list):
            skipped_corrupt += 1
            continue
        vid = str(data.get("video_id") or jf.stem.removeprefix("stream-")).strip()
        slug = f"stream-{vid.lower()}"
        step_sec = int(data.get("step_sec") or 300)
        events = data["events"]
        ok_count = sum(1 for e in events if isinstance(e, dict) and "error" not in e)
        if ok_count == 0:
            skipped_empty += 1
            continue
        spans = collapse_spans(events, step_sec)
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        if not summary:
            p_cnt: Dict[str, int] = {}
            w_cnt: Dict[str, int] = {}
            e_cnt: Dict[str, int] = {}
            for e in events:
                if isinstance(e, dict) and "error" not in e:
                    for k, d in (("presence", p_cnt), ("wardrobe", w_cnt), ("emotion", e_cnt)):
                        v = str(e.get(k) or "unknown")
                        d[v] = d.get(v, 0) + 1
            summary = {
                "sampled_frames": len(events),
                "ok_frames": ok_count,
                "errors": len(events) - ok_count,
                "presence": p_cnt,
                "wardrobe": w_cnt,
                "emotion": e_cnt,
            }
        upload_date, title = read_source_meta(sources_dir, slug)
        streams.append(
            {
                "json_path": jf,
                "video_id": vid,
                "slug": slug,
                "date": upload_date,
                "title": title,
                "step_sec": step_sec,
                "summary": summary,
                "spans": spans,
            }
        )

    if not streams:
        print(
            f"[SKIP] 0 completed stream-*.json in {behaviors_dir} "
            f"(corrupt={skipped_corrupt}, empty={skipped_empty}); nothing overwritten."
        )
        return 0

    # Sort newest-first with ISO date guard ("unknown" / "" goes last)
    streams.sort(
        key=lambda s: (
            1 if _ISO_DATE_RE.match(str(s["date"])) else 0,
            str(s["date"]) if _ISO_DATE_RE.match(str(s["date"])) else "",
            str(s["slug"]),
        ),
        reverse=True,
    )

    valid_dates = [str(s["date"]) for s in streams if _ISO_DATE_RE.match(str(s["date"]))]
    date_range = f"{min(valid_dates)}..{max(valid_dates)}" if valid_dates else "unknown"
    total_ok = sum(int(s["summary"].get("ok_frames", 0)) for s in streams)
    total_sampled = sum(int(s["summary"].get("sampled_frames", 0)) for s in streams)

    presence_totals: Counter[str] = Counter()
    wardrobe_totals: Counter[str] = Counter()
    emotion_totals: Counter[str] = Counter()
    tracked_spans: Dict[str, List[Dict[str, object]]] = defaultdict(list)

    for s in streams:
        sm = s["summary"]
        presence_totals.update(sm.get("presence") or {})
        wardrobe_totals.update(sm.get("wardrobe") or {})
        emotion_totals.update(sm.get("emotion") or {})
        for sp in s["spans"]:
            for key, field, val, _label in TRACKED_LABELS:
                if sp.get(field) == val:
                    tracked_spans[key].append(
                        {
                            "video_id": s["video_id"],
                            "slug": s["slug"],
                            "date": s["date"] or "unknown",
                            "start": sp["start"],
                            "end": sp["end"],
                            "start_sec": sp["start_sec"],
                            "frame_count": sp["frame_count"],
                            "est_sec": sp["est_sec"],
                            "notes": sp["notes"],
                        }
                    )

    source_slugs = sorted({str(s["slug"]) for s in streams})
    today = date.today().isoformat()

    out: List[str] = [
        "---",
        'title: "พฤติกรรมหน้ากล้องปู่โบ๊ต (Observed Behaviors Index)"',
        'category: "topic"',
        f'updated: "{today}"',
        'tags: ["topic", "behaviors", "gemma4", "webcam", "archive"]',
        "sources:",
    ]
    out.extend(f'  - "[[{sl}]]"' for sl in source_slugs)
    out.extend(
        [
            'status: "active"',
            "---",
            "",
            "# พฤติกรรมหน้ากล้องปู่โบ๊ต (Observed Behaviors Index)",
            "",
            f"- **Scanned Streams**: `{len(streams)}` | **Frames**: `{total_ok}/{total_sampled}` ok",
            f"- **Coverage Date Range**: `{date_range}`",
            f"- **Raw Logs**: `{behaviors_dir}`",
            "",
            "## Summary Counts (Spans & Frames)",
            "| Metric | Spans | Frames | Est. Duration |",
            "|---|---:|---:|---:|",
        ]
    )

    for key, _field, _val, label in TRACKED_LABELS:
        items = tracked_spans.get(key, [])
        fc = sum(int(i["frame_count"]) for i in items)
        dur = sum(int(i["est_sec"]) for i in items)
        out.append(f"| {label} | {len(items)} | {fc} | {fmt_dur(dur)} |")

    out.extend(
        [
            "",
            "## Global Frame Distribution",
            f"- **Presence**: {', '.join(f'`{k}`={v}' for k, v in sorted(presence_totals.items())) or '-'}",
            f"- **Wardrobe**: {', '.join(f'`{k}`={v}' for k, v in sorted(wardrobe_totals.items())) or '-'}",
            f"- **Emotion**: {', '.join(f'`{k}`={v}' for k, v in sorted(emotion_totals.items())) or '-'}",
            "",
            "## Notable Events",
        ]
    )

    any_notable = False
    for key, _field, _val, label in TRACKED_LABELS:
        items = tracked_spans.get(key, [])
        if not items:
            continue
        any_notable = True
        out.append(f"\n### {label} ({len(items)} spans)")
        for it in items:
            yt_url = f"https://www.youtube.com/watch?v={it['video_id']}&t={it['start_sec']}"
            rng = it["start"] if it["start"] == it["end"] else f"{it['start']}–{it['end']}"
            notes_s = f" — {'; '.join(it['notes'])}" if it["notes"] else ""
            out.append(
                f"- **{it['date']}** · [[{it['slug']}]] · [{rng}]({yt_url}) "
                f"(`{it['frame_count']}f`, ~{fmt_dur(int(it['est_sec']))}){notes_s}"
            )
    if not any_notable:
        out.append("- ยังไม่พบเหตุการณ์เด่นในช่วงสตรีมที่สแกนแล้ว")

    out.extend(
        [
            "",
            "## Scanned Streams",
            "| Date | Stream | Sampled | Spans | shirt_off | AFK/Bed |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for s in streams:
        d = str(s["date"] or "unknown")
        sm = s["summary"]
        so_cnt = sum(1 for sp in s["spans"] if sp["wardrobe"] == "shirt_off")
        ab_cnt = sum(1 for sp in s["spans"] if sp["presence"] in ("empty_chair_afk", "lying_on_bed"))
        out.append(
            f"| `{d}` | [[{s['slug']}]] | `{sm.get('ok_frames', 0)}/{sm.get('sampled_frames', 0)}` "
            f"| `{len(s['spans'])}` | `{so_cnt}` | `{ab_cnt}` |"
        )

    atomic_write(topic_path, "\n".join(out).rstrip() + "\n")

    sources_updated = 0
    if write_sources:
        for s in streams:
            if update_source_page(sources_dir, s["json_path"], str(s["slug"]), s["summary"], s["spans"]):
                sources_updated += 1

    print(
        f"[DONE] wrote {topic_path} | streams={len(streams)} frames={total_ok}/{total_sampled} "
        f"date_range={date_range} sources_updated={sources_updated} "
        f"(skipped_corrupt={skipped_corrupt}, skipped_empty={skipped_empty})"
    )
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--behaviors-dir",
        type=Path,
        default=DEFAULT_WIKI_ROOT / "raw" / "behaviors",
        help="Directory containing stream-*.json logs",
    )
    ap.add_argument(
        "--wiki-root",
        type=Path,
        default=DEFAULT_WIKI_ROOT,
        help="Root of anibon_wiki (contains wiki/sources and wiki/topics)",
    )
    ap.add_argument(
        "--write-sources",
        action="store_true",
        help="Idempotently update '## Observed Behaviors (Local Gemma 4)' in each scanned source page",
    )
    args = ap.parse_args()
    raise SystemExit(build_index(args.behaviors_dir, args.wiki_root, write_sources=args.write_sources))


if __name__ == "__main__":
    main()
