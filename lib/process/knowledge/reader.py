"""Domain knowledge reader and entity glossary generator for anibon-timestamper-local.

Parses signals.json to discover relevant domain references (anibon-world-identity/references/*.md),
reads knowledge files, extracts entity mappings (English/Thai, class/role, aliases),
and bootstraps SQLite database lookups (FGO, Pokemon).
"""

import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Set, Any

from common.resources import plugin_root

_ROOT = plugin_root()
DEFAULT_FGO_DB = _ROOT / "skills" / "reference" / "FGO and DATA" / "atlas_fgo.db"
DEFAULT_POKEMON_DB = _ROOT / "skills" / "anibon-world-identity" / "references" / "Pokemon DATA" / "pokemon.db"
DEFAULT_YGO_DB = _ROOT / "skills" / "reference" / "Yu-Gi-Oh DATA" / "ygo_cards.db"

ENTITY_STOPWORDS: Set[str] = {
    "สมาชิก", "กลไก", "เกลือ", "หลุดเรท", "โรล", "ตู้", "การันตี", "เพชร", "เหรียญ",
    "ดาเมจ", "คริ", "บัฟ", "ดีบัฟ", "สเตตัส", "คอมโบ", "สตรีค", "แพตช์", "อัปเดต",
    "เนิร์ฟ", "เนิฟ", "บั๊ก", "แล็ก", "ปิง", "พากย์ไทย", "ซับไทย", "รีวิว",
    "บอส", "solo", "parry", "dodge", "dash", "ultimate", "ult", "สกิล", "ท่าไม้ตาย",
    "normal mode", "hard mode", "abyss", "challenge", "floor", "tier list",
    "guild", "clan", "party", "coop", "pvp", "pve", "event", "banner",
    "visual signature",
}

DUPE_TIER_RE = re.compile(
    r"\b(?:[CEce][0-6]|[Ss][0-6]|[Rr][1-5]|[Mm][0-6])\b|"
    r"(?:ระดับ|ขั้น|ดาว|ก๊อปปี้|ปลด)\s*[0-6]"
)


def _is_entity_stopword(val: str) -> bool:
    if not val:
        return False
    stripped = val.strip().rstrip(":").strip()
    v = stripped.lower()
    if v in ENTITY_STOPWORDS or stripped in ENTITY_STOPWORDS:
        return True
    if DUPE_TIER_RE.fullmatch(val.strip()):
        return True
    return False


def _extract_asr_traps(raw_attr: str) -> List[str]:
    """Extract backtick-quoted ASR trap strings (>=4 chars with letters) from markdown columns."""
    if not raw_attr or "`" not in raw_attr:
        return []
    traps = []
    for tok in re.findall(r"`([^`]+)`", raw_attr):
        cleaned = tok.strip()
        if len(cleaned) >= 4 and re.search(r"[a-zA-Z\u0E00-\u0E7F]{3,}", cleaned):
            traps.append(cleaned)
    return traps


def parse_markdown_entities(text: str) -> Dict[str, Dict[str, Any]]:
    """Extract character, faction, and game entities from markdown tables and bullet lists."""
    entities: Dict[str, Dict[str, Any]] = {}

    # 1. Tables: split lines with '|'
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            continue
        cols = [c.strip() for c in line[1:-1].split("|")]
        if len(cols) < 2 or ":---" in cols[0] or ":---" in cols[1]:
            continue
        c0, c1 = cols[0], cols[1]
        c2 = cols[2] if len(cols) > 2 else ""
        c3 = cols[3] if len(cols) > 3 else ""

        # Check bold in c0 or c1
        m_bold_0 = re.search(r"\*\*([^\*]+)\*\*", c0)
        m_bold_1 = re.search(r"\*\*([^\*]+)\*\*", c1)

        # Detect if c0 is version, chapter, canto, or index rather than a character name
        c0_is_version_or_meta = bool(
            re.search(
                r"^\*?\*?(?:v?\d+(?:\.\d+)*|canto\s+[a-z0-9]+|บทที่\s*\d+|ตอนที่\s*\d+)(?:\s*\([^\)]*\))?\*?\*?$",
                c0.strip(),
                re.I,
            )
        )

        if (c0_is_version_or_meta or not m_bold_0) and m_bold_1:
            raw_name = m_bold_1.group(1).strip()
            role = c2 if (c2 and ":---" not in c2) else c0
            attr = c3 if (c3 and ":---" not in c3) else ""
        elif m_bold_0:
            raw_name = m_bold_0.group(1).strip()
            role = c1 if (c1 and ":---" not in c1) else c2
            attr = c2 if (c2 and ":---" not in c2 and role != c2) else c3
        else:
            continue

        # Check if raw_name is X (Y)
        m_paren = re.search(r"([^\(\)]+)\s*\(([^)]+)\)", raw_name)
        if m_paren:
            part1 = m_paren.group(1).strip()
            part2 = m_paren.group(2).strip()
            # If part1 is Thai and part2 is Eng, check if c1 is canonical Eng (e.g. Pokemon table)
            if re.search(r"[\u0E00-\u0E7F]", part1) and re.search(r"[a-zA-Z\u00C0-\u024F]", part2):
                th = part1
                en = c1 if re.match(r"^[a-zA-Z\u00C0-\u024F0-9\s\-\'\.]+$", c1) else part2
            else:
                en = part1
                th = part2
        else:
            if re.search(r"[\u0E00-\u0E7F]", raw_name):
                th = raw_name
                en = c1 if re.match(r"^[a-zA-Z\u00C0-\u024F0-9\s\-\'\.]+$", c1) else ""
            else:
                en = raw_name
                th = c1 if re.search(r"[\u0E00-\u0E7F]", c1) else ""

        en_clean = re.sub(r"[^a-zA-Z\u00C0-\u024F0-9\s\-\.]", "", en).strip()
        m_th = re.search(r"[\u0E00-\u0E7F\s\-\.]+", th)
        th_clean = m_th.group(0).strip() if m_th else ""

        is_c1_entity = bool(m_bold_1 and raw_name == m_bold_1.group(1).strip())
        if not is_c1_entity and c1 and c1 != en and ":---" not in c1:
            role = c1
            attr = c2 if (c2 and ":---" not in c2) else ""
        else:
            role = c2 if (c2 and ":---" not in c2) else ""
            attr = c3 if (c3 and ":---" not in c3) else ""

        role = re.sub(r"[:\-\|]", "", role).strip()

        key = en_clean or th_clean
        if _is_entity_stopword(key) or _is_entity_stopword(raw_name) or _is_entity_stopword(en_clean) or _is_entity_stopword(th_clean):
            continue
        if key and len(key) >= 3:
            entry: Dict[str, Any] = {
                "en": en_clean,
                "th": th_clean,
                "class": role,
                "role": role,
                "attribute": attr.strip(),
            }
            traps = _extract_asr_traps(attr)
            if traps:
                entry["asr_traps"] = traps
            entities[key] = entry

    # 2. Bullets: - **Name (Alias)** [:—-] desc
    for line in text.splitlines():
        line = line.strip()
        m_b = re.match(r"^[\*\-]\s+\*\*([^\*]+)\*\*\s*[:\-—]?\s*(.*)", line)
        if not m_b:
            continue
        raw_name = m_b.group(1).strip()
        desc = m_b.group(2).strip()

        if _is_entity_stopword(raw_name):
            continue

        m_paren = re.search(r"([^\(\)]+)\s*\(([^)]+)\)", raw_name)
        if m_paren:
            part1 = m_paren.group(1).strip()
            part2 = m_paren.group(2).strip()
            m_en = re.search(r"[a-zA-Z\u00C0-\u024F0-9\s\-\.]+", part1 if re.search(r"[a-zA-Z\u00C0-\u024F]", part1) else part2)
            m_th = re.search(r"[\u0E00-\u0E7F\s\-\.]+", part2 if re.search(r"[\u0E00-\u0E7F]", part2) else part1)
            en = m_en.group(0).strip() if m_en else ""
            th = m_th.group(0).strip() if m_th else ""
        else:
            m_en = re.search(r"[a-zA-Z\u00C0-\u024F0-9\s\-\.]+", raw_name)
            m_th = re.search(r"[\u0E00-\u0E7F\s\-\.]+", raw_name)
            en = m_en.group(0).strip() if m_en and not re.search(r"[\u0E00-\u0E7F]", raw_name) else ""
            th = m_th.group(0).strip() if m_th else ""

        key = en or th
        if _is_entity_stopword(key) or _is_entity_stopword(en) or _is_entity_stopword(th):
            continue
        if key and len(key) >= 3 and key not in entities:
            entities[key] = {
                "en": en,
                "th": th,
                "description": desc[:100],
            }

    return entities


def resolve_reference_file(
    target: Any,
    search_dirs: Optional[List[Path]] = None,
) -> Optional[Path]:
    """Resolve target reference markdown file across candidate reference directories."""
    if not target:
        return None
    target_str = str(target).replace("\\", "/")
    target_name = Path(target_str).name
    stem = Path(target_str).stem.lower()

    # Build default candidate search directories if none provided
    candidates: List[Path] = []
    if search_dirs:
        for d in search_dirs:
            if d and Path(d).is_dir() and Path(d) not in candidates:
                candidates.append(Path(d))

    # Standard plugin reference directories
    plugin_dir = plugin_root()
    standard_dirs = [
        plugin_dir / "references" / "stream",
        plugin_dir / "references",
        plugin_dir / "skills" / "anibon-world-identity" / "references",
        plugin_dir / "skills" / "reference",
        plugin_dir / "anibon_wiki" / "wiki" / "games",
        plugin_dir / "anibon_wiki" / "wiki" / "entities",
    ]
    for d in standard_dirs:
        if d.is_dir() and d not in candidates:
            candidates.append(d)

    for d in candidates:
        # 1. Exact file name in directory
        c = d / target_name
        if c.is_file():
            return c
        # 2. Subpath match
        sub_c = d / target_str
        if sub_c.is_file():
            return sub_c
        # 3. Case-insensitive stem match
        for p in d.glob("*.md"):
            if p.stem.lower() == stem:
                return p

    return None


def is_rule_doc(path: Path) -> bool:
    """Return True if path is a stream format/behavior rule doc, not a knowledge/entity doc."""
    return path.parent.name == "stream" and not path.stem.endswith("-knowledge")


def extract_entity_glossary(
    signals_map: Dict[str, Any],
    ref_dir: Optional[Path] = None,
    extra_ref_dirs: Optional[List[Path]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Scan signals_map for knowledge references, self-read markdown files, and build entity glossary."""
    glossary: Dict[str, Dict[str, Any]] = {}
    search_dirs: List[Path] = []
    if ref_dir and Path(ref_dir).is_dir():
        search_dirs.append(Path(ref_dir))
    if extra_ref_dirs:
        for ed in extra_ref_dirs:
            if ed and Path(ed).is_dir():
                search_dirs.append(Path(ed))

    # Collect unique target files from all chunk signals
    targets: Set[str] = set()
    for sig in signals_map.values():
        if not isinstance(sig, dict):
            continue
        best_file = sig.get("best_file")
        if best_file:
            targets.add(best_file)
        for wf in sig.get("weighted_files", []):
            f = wf.get("file") if isinstance(wf, dict) else wf
            if f:
                targets.add(f)

    # Resolve and parse each target reference
    for target in targets:
        candidate = resolve_reference_file(target, search_dirs)
        if candidate and candidate.is_file():
            if is_rule_doc(candidate):
                continue
            try:
                content = candidate.read_text(encoding="utf-8")
                parsed = parse_markdown_entities(content)
                for k, v in parsed.items():
                    if k not in glossary:
                        glossary[k] = v
                        glossary[k]["source_file"] = candidate.name
                        glossary[k]["sources"] = [candidate.name]
                    else:
                        existing = glossary[k]
                        existing_sources = existing.setdefault("sources", [existing.get("source_file", "")])
                        if candidate.name not in existing_sources:
                            existing_sources.append(candidate.name)
                        variants = existing.setdefault("variants", {})
                        v_copy = dict(v)
                        v_copy["source_file"] = candidate.name
                        variants[candidate.name] = v_copy
            except Exception:
                continue

    return glossary


def save_entity_glossary(glossary: Dict[str, Any], workspace: Path) -> Path:
    """Save entity glossary to <workspace>/entity_glossary.json."""
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    out_file = workspace / "entity_glossary.json"
    out_file.write_text(json.dumps(glossary, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_file


def _has_keyword_or_signal(signals_map: Dict[str, Any], keys: List[str]) -> bool:
    """Check if any signal in signals_map contains any of the given keywords."""
    keys_lower = [k.lower() for k in keys]
    for sig in signals_map.values():
        if not isinstance(sig, dict):
            continue
        bf = str(sig.get("best_file", "")).lower()
        if any(k in bf for k in keys_lower):
            return True
        for wf in sig.get("weighted_files", []):
            f_str = str(wf.get("file", "") if isinstance(wf, dict) else wf).lower()
            if any(k in f_str for k in keys_lower):
                return True
        mk = sig.get("matched_keywords", {})
        if isinstance(mk, dict):
            for k_term in mk.keys():
                if any(k in str(k_term).lower() for k in keys_lower):
                    return True
    return False


def _enrich_ygo_db(glossary: Dict[str, Any], signals_map: Dict[str, Any], ygo_db: Optional[Path]) -> None:
    """Populate Yu-Gi-Oh! card entries when card-game signals match."""
    actual_ygo = Path(ygo_db) if ygo_db else DEFAULT_YGO_DB
    ygo_keys = ["yugioh", "yu-gi-oh", "yu_gi_oh", "ygo", "ยูกิ", "master duel"]
    if not (actual_ygo.exists() and _has_keyword_or_signal(signals_map, ygo_keys)):
        return
    try:
        conn = sqlite3.connect(actual_ygo)
        for name, card_type, archetype, race in conn.execute("SELECT name, type, archetype, race FROM cards"):
            if name and name not in glossary:
                glossary[name] = {
                    "en": name,
                    "th": "",
                    "class": card_type or "",
                    "archetype": archetype or "",
                    "race": race or "",
                    "source": "ygo_cards.db",
                }
        conn.close()
    except Exception:
        pass


def enrich_with_sqlite_databases(
    glossary: Dict[str, Any],
    signals_map: Dict[str, Any],
    fgo_db: Optional[Path] = None,
    pokemon_db: Optional[Path] = None,
    ygo_db: Optional[Path] = None,
) -> Dict[str, Any]:
    """Enrich glossary with local SQLite database entries if corresponding franchise signals match."""
    # FGO Servant database lookup
    actual_fgo = Path(fgo_db) if fgo_db else DEFAULT_FGO_DB
    if actual_fgo.exists() and _has_keyword_or_signal(signals_map, ["fgo", "fate"]):
        try:
            conn = sqlite3.connect(actual_fgo)
            cursor = conn.cursor()
            cursor.execute("SELECT name, className, rarity FROM basic_servant")
            for row in cursor.fetchall():
                name, class_name, rarity = row[0], row[1], row[2]
                if name and name not in glossary:
                    glossary[name] = {
                        "en": name,
                        "th": "",
                        "class": class_name,
                        "rarity": rarity,
                        "source": "atlas_fgo.db",
                    }
            conn.close()
        except Exception:
            pass

    # Pokemon database lookup
    actual_poke = Path(pokemon_db) if pokemon_db else DEFAULT_POKEMON_DB
    if actual_poke.exists() and _has_keyword_or_signal(signals_map, ["pokemon", "โปเกมอน"]):
        try:
            conn = sqlite3.connect(actual_poke)
            cursor = conn.cursor()
            cursor.execute("SELECT name_en, name_th_official, name_th_english_sound FROM pokemon")
            for row in cursor.fetchall():
                en, th_off, th_snd = row[0], row[1], row[2]
                if en and en not in glossary:
                    glossary[en] = {
                        "en": en,
                        "th": th_off or th_snd or "",
                        "alias_th": th_snd or "",
                        "source": "pokemon.db",
                    }
            conn.close()
        except Exception:
            pass

    _enrich_ygo_db(glossary, signals_map, ygo_db)
    return glossary

