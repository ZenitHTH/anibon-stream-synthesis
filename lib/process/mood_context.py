"""Chat atmosphere / validate_mood prompt formatting for chunk enrichment."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_FALLBACK_TONE: Dict[str, Any] = {
    "tone": "เขียนตามอารมณ์ของเหตุการณ์",
    "verbs": ["แซว", "วิเคราะห์", "สรุป"],
}

_VERDICT_TONES: Dict[str, Dict[str, Any]] = {
    "RAGE_QUIT_PULSE": {
        "tone": "ปู่โบ๊ตฟิวส์ขาด/อารมณ์เสียจัดจนประกาศเลิกเล่น ห้ามใช้คำว่าแซว/ขำ/ถกประเด็น",
        "verbs": ["ฟิวส์ขาด", "เทเกม", "สับแหลก", "เดือดจัด", "โวย", "บ่นยับ"],
    },
    "ANGRY_TILT_PULSE": {
        "tone": "ปู่โบ๊ตหัวร้อน/หงุดหงิดระบบเกมจริงจัง ห้ามใช้คำว่าแซว/ขำ/ถกประเด็น/เจาะลึก",
        "verbs": ["หัวร้อน", "เดือดจัด", "โวย", "สับแหลก", "บ่นยับ", "หงุดหงิด"],
    },
    "SICK_AFK_PULSE": {
        "tone": "ปู่โบ๊ตมีอาการปวดท้อง/พักเบรกเข้าห้องน้ำ",
        "verbs": ["แจ้งอาการ", "พักเบรก", "อัปเดตอาการ", "ชี้แจง"],
    },
    "PANIC_SHOCK_PULSE": {
        "tone": "ปู่โบ๊ตสะดุ้งตกใจ/ลนลาน/งานงอก/ของหายกะทันหัน",
        "verbs": ["สะดุ้ง", "ตกใจ", "ลนลาน", "งานงอก", "โวย", "หัวจะปวด"],
    },
    "HYPE_CLUTCH_PULSE": {
        "tone": "ปู่โบ๊ตสะใจ/ดีใจสุดขีดหลังเอาตัวรอดหวุดหวิดหรือได้ของแรร์",
        "verbs": ["สะใจ", "เฮลั่น", "เอาตัวรอด", "คว้าชัย", "ชุบมือเปิบ"],
    },
    "SLEEPY_DRAIN_PULSE": {
        "tone": "ปู่โบ๊ตเริ่มง่วงนอน/ล้าจากการเล่นต่อเนื่องดึกดื่น",
        "verbs": ["บ่นง่วง", "ฝืนเล่น", "สำรวจ", "ประคองสติ"],
    },
    "MEME_PULSE": {"tone": "ตลกปั่น ๆ แซวขำ ๆ", "verbs": ["แซว", "ล้อ", "ขำ", "ปั่น"]},
    "WARM": {"tone": "บรรยากาศเป็นกันเอง คุยเพลิน ๆ", "verbs": ["แซว", "เม้าท์", "เล่า"]},
    "HOT": {"tone": "บรรยากาศคึกคัก", "verbs": ["กระตุ้น", "ปั่น"]},
    "QUIET": {"tone": "คุยสบาย ๆ เลือกคำอิสระ", "verbs": ["พูดคุย", "วิเคราะห์"]},
}


def _normalize_cid(cid: str) -> str:
    """Normalize a chunk identifier to 'chunk_XX' form."""
    cleaned = str(cid).strip()
    if not cleaned:
        return ""
    return cleaned if cleaned.startswith("chunk_") else f"chunk_{cleaned}"


def _read_mood_data(workspace: Path) -> Optional[Dict[str, Any]]:
    """Load mood_555.json from workspace, returning None if absent or invalid."""
    mood_path = Path(workspace) / "mood_555.json"
    if not mood_path.is_file():
        return None
    try:
        data = json.loads(mood_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _resolve_tone(rec: Dict[str, Any], verdict: str) -> Tuple[str, List[str]]:
    """Resolve tone guidance and suggested verbs from record or verdict fallback."""
    fallback = _VERDICT_TONES.get(verdict, _FALLBACK_TONE)
    tone_field = rec.get("tone")
    if isinstance(tone_field, dict) and tone_field.get("tone"):
        verbs = tone_field.get("verbs")
        return str(tone_field["tone"]), list(verbs) if isinstance(verbs, list) else list(fallback["verbs"])
    if isinstance(tone_field, str) and tone_field.strip():
        verbs = rec.get("verbs")
        return tone_field.strip(), list(verbs) if isinstance(verbs, list) else list(fallback["verbs"])
    return str(fallback["tone"]), list(fallback["verbs"])


def _format_segments(rec: Dict[str, Any]) -> str:
    """Format non-natural pulse segments if present in the mood record."""
    segs = rec.get("segments")
    if not isinstance(segs, list):
        return ""
    spans = [
        f"{s.get('start', '?')}-{s.get('end', '?')} ({s.get('mood', 'pulse')})"
        for s in segs
        if isinstance(s, dict) and s.get("mood") != "natural"
    ]
    return ", ".join(spans[:4])


def _format_top_emotes(rec: Dict[str, Any]) -> str:
    """Format up to 3 active channel/global emotes observed in this chunk."""
    items = rec.get("top_emotes")
    if not isinstance(items, list):
        return ""
    parts = []
    for item in items[:3]:
        if not isinstance(item, dict) or not item.get("code"):
            continue
        meaning = str(item.get("meaning") or "").strip()
        suffix = f" ({meaning})" if meaning else ""
        parts.append(f"{item['code']} x{item.get('count', 1)}{suffix}")
    return ", ".join(parts)


def load_chunk_mood_context(workspace: Path, cid: str) -> str:
    """Return a concise chat-atmosphere prompt block for cid from mood_555.json."""
    data = _read_mood_data(workspace)
    if not data:
        return ""
    norm = _normalize_cid(cid)
    rec = data.get(norm) if norm in data else data.get(str(cid).strip())
    if not isinstance(rec, dict):
        return ""
    verdict = str(rec.get("verdict") or "QUIET").strip()
    tone, verbs = _resolve_tone(rec, verdict)
    verbs_str = " / ".join(verbs) if verbs else "(free choice)"
    lines = [
        "💬 CHAT ATMOSPHERE (validate_mood):",
        f"- Verdict: {verdict}",
        f"- Tone: {tone}",
        f"- Suggested Thai verbs: {verbs_str}",
    ]
    emote_mood = str(rec.get("emote_mood") or "").strip()
    if emote_mood:
        lines.append(f"- Dominant emote mood: {emote_mood}")
    if top_emotes := _format_top_emotes(rec):
        lines.append(f"- Active chat emotes: {top_emotes}")
    if rec.get("masking_required"):
        lines.append("- ⚠️ Safety: political/sensitive emotes detected — apply masking-royal-news metaphor rules.")
    seg_str = _format_segments(rec)
    if seg_str:
        lines.append(f"- Pulse spans: {seg_str}")
    return "\n".join(lines)
