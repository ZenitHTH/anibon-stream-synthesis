#!/usr/bin/env python3
"""Manage and auto-update the garbled-English replacement dictionary.

Supports the Version 2 Grouped Schema where canonical target words map to
lists of garbled phonetic noise patterns:
{
  "version": 2,
  "description": "Canonical word -> list of garbled phonetic patterns",
  "note": "Compiled with re.IGNORECASE. Specific/longer patterns take precedence.",
  "mappings": {
    "TargetWord": [
      "noise_pattern_1",
      "noise_pattern_2"
    ]
  }
}

Usage:
  # Add single or multiple patterns to a target word
  python3 update_garbled_dictionary.py --add "Roblox" "Rob[oล]อก" "Rock One"

  # Import confirmed rules from garbled_notes.json
  python3 update_garbled_dictionary.py --from-notes ~/workspace/garbled_notes.json

  # Consolidate raw subagent notes from workspace & sync dictionary
  python3 update_garbled_dictionary.py --from-raw-dir ~/workspace/garbled_notes_raw/ --workspace ~/workspace

  # Re-sync and validate dictionary files across plugin locations
  python3 update_garbled_dictionary.py --sync-only
"""
from __future__ import annotations


import os
import sys
import json
import re
import glob
import argparse
from pathlib import Path

# Locate plugin root and target resource files
_SCRIPT_DIR = Path(__file__).resolve().parent
_PLUGIN_ROOT = _SCRIPT_DIR.parents[2]  # from skills/cleaning-auto-transcripts/scripts -> plugin root

TARGET_FILES = [
    _PLUGIN_ROOT / "resources" / "garbled_replacements.json",
]


def load_master_dictionary() -> tuple[dict[str, list[str]], str]:
    """Load existing dictionary, merging from all available copies, supporting v1 and v2 formats."""
    merged_mappings: dict[str, list[str]] = {}
    description = "Canonical word -> list of garbled phonetic patterns"

    for path in TARGET_FILES:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[!] Warning: failed to parse {path}: {e}", file=sys.stderr)
            continue

        description = data.get("description", description)

        # Version 2 schema: "mappings": { "Target": ["pat1", "pat2"] }
        if "mappings" in data and isinstance(data["mappings"], dict):
            for target, patterns in data["mappings"].items():
                target_str = str(target).strip()
                if not target_str:
                    continue
                if target_str not in merged_mappings:
                    merged_mappings[target_str] = []
                pats = patterns if isinstance(patterns, list) else [patterns]
                for p in pats:
                    p_str = str(p).strip()
                    if p_str and p_str not in merged_mappings[target_str]:
                        merged_mappings[target_str].append(p_str)

        # Version 1 schema fallback: "replacements": [ {"pattern": "...", "replacement": "..."} ]
        elif "replacements" in data and isinstance(data["replacements"], list):
            for entry in data["replacements"]:
                rep = str(entry.get("replacement", "")).strip()
                pat = str(entry.get("pattern", "")).strip()
                if not rep or not pat:
                    continue
                if rep not in merged_mappings:
                    merged_mappings[rep] = []
                if pat not in merged_mappings[rep]:
                    merged_mappings[rep].append(pat)

    return merged_mappings, description


# Known real franchise/game titles and common phrases that must never be used as noise replacement patterns
_BLOCKED_SUBSTRINGS = [
    "Marvel Tōkon",
    "Alien: Isolation",
    "TMNT",
    "God of War",
    "Rayman Legends",
    "Velina & Norma",
    "Control: Resonant",
]

_EXACT_BLOCKED_PATTERNS = {
    "rock one",
    "where we meet",
    "where meet",
    "wherein meet",
    "อคังตุกะ",
    "อคาตุกะ",
    "อาคตุกะ",
    "อาคันตุกะ",
    "มีฟา",
}
_PARTICLE_POLLUTION_TOKENS = ("งั้นเหรอ", "งั้นหรอ")


def _starts_thai_combining_mark(text: str) -> bool:
    if not text:
        return False
    ch = text[0]
    return ch == "\u0e31" or "\u0e34" <= ch <= "\u0e3a" or "\u0e47" <= ch <= "\u0e4e"


_NON_THAI_CHAR_RE = re.compile(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
_THAI_LETTER_RE = re.compile(r"[\u0E00-\u0E7F]")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
_ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
_REGEX_META_RE = re.compile(r"\\b|\\B|\\d|\\w|\\s|[\[\]()^$?*+{|]")


def _destroys_intact_ascii_word(pattern: str, target: str) -> bool:
    """Reject multi-word garbled tokens collapsing to 1 word while dropping an intact ASCII word."""
    g_tokens, t_tokens = pattern.strip().split(), target.strip().split()
    if len(g_tokens) < 2 or len(t_tokens) != 1:
        return False
    t_low = target.lower()
    return any(
        tok.isascii() and tok.isalpha() and len(tok) >= 4 and tok[:3].lower() not in t_low
        for tok in g_tokens
    )


def _has_embedded_canonical(
    target: str,
    p_clean: str,
    canonical_keys: set[str] | frozenset[str] | None,
) -> bool:
    """Return True when pattern glues an unrelated canonical key to adjacent letters."""
    if not canonical_keys:
        return False
    p_low, t_low = p_clean.lower(), target.strip().lower()
    for ck in canonical_keys:
        if (len(ck) >= 6 or " " in ck) and ck in p_low and ck not in t_low:
            if re.search(rf"[a-z\u0e00-\u0e7f]{re.escape(ck)}|{re.escape(ck)}[a-z\u0e00-\u0e7f]", p_low):
                return True
    return False


def _is_unsafe_mixed_or_short(p_clean: str) -> tuple[bool, str]:
    """Reject combining-mark starts, short ASCII, and single-ASCII mixed fragments."""
    if _starts_thai_combining_mark(p_clean):
        return True, f"combining-mark prefix '{p_clean}'"
    if _REGEX_META_RE.search(p_clean):
        return False, ""
    if p_clean.isascii() and len(p_clean) < 5:
        return True, f"pure-ASCII pattern '{p_clean}' is shorter than 5 chars"
    if not p_clean.isascii() and _ASCII_ALNUM_RE.search(p_clean):
        if len(p_clean) < 4 or len(_NON_THAI_CHAR_RE.findall(p_clean)) < 2:
            return True, f"mixed pattern '{p_clean}' lacks >= 4 chars and >= 2 non-Thai chars"
    elif not p_clean.isascii() and len(p_clean) < 4:
        return True, f"non-ASCII pattern '{p_clean}' shorter than 4 chars"
    return False, ""


def _is_strict_import_blocked(
    target: str,
    p_clean: str,
    canonical_keys: set[str] | frozenset[str] | None,
) -> tuple[bool, str]:
    """Enforce stricter auto-import guards against mixed single-letter and pre-corrupted tokens."""
    t_lower = target.strip().lower()
    if _THAI_LETTER_RE.search(target) and _ASCII_LETTER_RE.search(target):
        if not canonical_keys or t_lower not in canonical_keys:
            return True, f"unverified mixed Thai+Latin target '{target}'"
    if _destroys_intact_ascii_word(p_clean, target):
        return True, f"pattern '{p_clean}' drops intact ASCII word in '{target}'"
    return False, ""


def _matches_blocked_substring(target: str, p_lower: str) -> tuple[bool, str]:
    """Check protected game/brand substrings."""
    for bs in _BLOCKED_SUBSTRINGS:
        if bs.lower() in p_lower and bs.lower() not in target.lower():
            return True, f"contains protected game/brand name '{bs}'"
    return False, ""


def _matches_basic_block(target: str, pattern: str) -> tuple[bool, str]:
    """Check blocked exact phrases, target substrings, and particle pollution."""
    p_clean = pattern.strip()
    p_lower = p_clean.lower()
    if p_lower in _EXACT_BLOCKED_PATTERNS or (
        p_lower in target.lower() and len(p_lower) < len(target.strip())
    ):
        return True, "blocked common phrase or target substring"
    if any(tok in p_clean and tok not in target for tok in _PARTICLE_POLLUTION_TOKENS):
        return True, f"particle-polluted compound '{pattern}'"
    return _is_unsafe_mixed_or_short(p_clean)


def is_blocked_pattern(
    target: str,
    pattern: str,
    canonical_keys: set[str] | frozenset[str] | None = None,
    strict_import: bool = False,
) -> tuple[bool, str]:
    """Check if a pattern is unsafe, too short, inverted canonical, or a real brand."""
    p_clean = pattern.strip()
    p_lower = p_clean.lower()
    basic_bad, basic_reason = _matches_basic_block(target, p_clean)
    if basic_bad:
        return True, basic_reason
    if _has_embedded_canonical(target, p_clean, canonical_keys):
        return True, f"pre-corrupted compound embeds canonical in '{p_clean}'"
    if canonical_keys and p_lower in canonical_keys and target.strip().lower() not in canonical_keys:
        return True, f"pattern '{pattern}' is already a canonical key (inverted rule)"
    if strict_import:
        strict_bad, strict_reason = _is_strict_import_blocked(target, p_clean, canonical_keys)
        if strict_bad:
            return True, strict_reason
    return _matches_blocked_substring(target, p_lower)


def _merge_case_variant_targets(mappings: dict[str, list[str]]) -> dict[str, list[str]]:
    """Merge case-variant target keys while dropping combining-mark-initial keys."""
    grouped: dict[str, list[str]] = {}
    for target in mappings:
        t_clean = target.strip()
        if t_clean and not _starts_thai_combining_mark(t_clean):
            grouped.setdefault(t_clean.lower(), []).append(target)
    merged: dict[str, list[str]] = {}
    for keys in grouped.values():
        best = max(keys, key=lambda k: (sum(c.isupper() for c in k), len(mappings[k]), k))
        seen: set[str] = set()
        merged[best] = []
        for k in keys:
            for p in mappings[k]:
                p_clean = p.strip()
                if p_clean and p_clean.lower() not in seen:
                    seen.add(p_clean.lower())
                    merged[best].append(p_clean)
    return merged


def _drop_ambiguous_duplicates(mappings: dict[str, list[str]]) -> dict[str, list[str]]:
    """Drop patterns appearing under multiple distinct targets and sort remaining rules."""
    pat_targets: dict[str, set[str]] = {}
    for target, pats in mappings.items():
        for p in pats:
            pat_targets.setdefault(p.lower(), set()).add(target)
    result: dict[str, list[str]] = {}
    for target in sorted(mappings.keys(), key=lambda s: s.lower()):
        kept = [p for p in mappings[target] if len(pat_targets[p.lower()]) == 1]
        if kept:
            kept.sort(key=len, reverse=True)
            result[target] = kept
    return result


def validate_and_sort_mappings(mappings: dict[str, list[str]]) -> dict[str, list[str]]:
    """Validate all regex patterns, filter false-positives, and sort canonical words & patterns."""
    merged = _merge_case_variant_targets(mappings)
    canon = {k.lower().strip() for k in merged}
    clean_mappings: dict[str, list[str]] = {}
    for target in sorted(merged.keys(), key=lambda s: s.lower()):
        valid_patterns = []
        for p_clean in merged[target]:
            blocked, reason = is_blocked_pattern(target, p_clean, canonical_keys=canon)
            if blocked:
                print(f"[!] Blocked bad pattern for '{target}': '{p_clean}' ({reason}) - Skipping", file=sys.stderr)
                continue
            try:
                re.compile(p_clean, re.IGNORECASE)
                valid_patterns.append(p_clean)
            except re.error as err:
                print(f"[!] Invalid regex pattern for '{target}': '{p_clean}' ({err}) - Skipping", file=sys.stderr)
        if valid_patterns:
            clean_mappings[target] = valid_patterns
    return _drop_ambiguous_duplicates(clean_mappings)



def save_dictionary(mappings: dict[str, list[str]], description: str = "") -> dict[str, list[str]]:
    """Save sorted & validated dictionary to all target files atomically."""
    clean_mappings = validate_and_sort_mappings(mappings)
    total_patterns = sum(len(pats) for pats in clean_mappings.values())

    payload = {
        "version": 2,
        "description": description or "Canonical word -> list of garbled phonetic patterns",
        "note": "First-match wins. Within each word, longer/more specific patterns are tried first.",
        "mappings": clean_mappings
    }

    formatted_json = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    for target_path in TARGET_FILES:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = target_path.with_suffix(".tmp")
        temp_path.write_text(formatted_json, encoding="utf-8")
        temp_path.replace(target_path)
        print(f"[+] Synchronized {target_path} ({len(clean_mappings)} words, {total_patterns} patterns)")
    return clean_mappings


def add_patterns(
    mappings: dict[str, list[str]],
    target: str,
    patterns: list[str],
    canonical_keys: set[str] | frozenset[str] | None = None,
    strict_import: bool = False,
) -> int:
    """Add new patterns to a target canonical word. Returns count of newly added patterns."""
    target = target.strip()
    if not target:
        return 0
    canon = canonical_keys if canonical_keys is not None else {k.lower().strip() for k in mappings}
    added = 0
    for p in patterns:
        p_clean = p.strip()
        if not p_clean:
            continue
        blocked, reason = is_blocked_pattern(
            target, p_clean, canonical_keys=canon, strict_import=strict_import
        )
        if blocked:
            print(f"[!] Blocked unsafe pattern '{p_clean}' -> '{target}' ({reason}) - Skipping", file=sys.stderr)
            continue
        if target not in mappings:
            mappings[target] = []
        if p_clean not in mappings[target]:
            mappings[target].append(p_clean)
            added += 1
    return added


def import_from_notes_json(mappings: dict[str, list[str]], notes_file: Path) -> int:
    """Import confirmed rules from a garbled_notes.json file with anti-poison checks."""
    if not notes_file.is_file():
        print(f"[!] Notes file not found: {notes_file}", file=sys.stderr)
        return 0
    data = json.loads(notes_file.read_text(encoding="utf-8"))
    notes = data.get("notes", [])
    canon = {k.lower().strip() for k in mappings}
    added = 0
    for item in notes:
        if not isinstance(item, dict):
            continue
        correct = item.get("correct")
        garbled = item.get("garbled")
        if correct and garbled:
            added += add_patterns(mappings, correct, [garbled], canonical_keys=canon, strict_import=True)
    return added


def parse_raw_notes_dir(raw_dir: Path) -> tuple[list[dict], dict[str, list[str]]]:
    """Parse raw GARBLED_NOTES text files emitted by subagents."""
    candidates = []
    confirmed_rules: dict[str, list[str]] = {}

    for fpath in sorted(glob.glob(str(raw_dir / "*.txt"))):
        chunk_group = Path(fpath).stem
        with open(fpath, "r", encoding="utf-8") as f:
            lines = f.readlines()

        for line in lines:
            line = line.strip()
            if not line or line.startswith("GARBLED_NOTES"):
                continue

            # Match format: "garbled" -> correct @ ts (chunk_NN)
            # e.g.: "doม day" -> Doomsday @ 00:05:23 (chunk_01)
            # or: "ABORช" -> UNKNOWN @ 03:02:38 (chunk_40)
            m = re.search(r'"([^"]+)"\s*->\s*([^@]+?)(?:\s*@\s*(\d{2}:\d{2}:\d{2}))?(?:\s*\(([^)]+)\))?$', line)
            if m:
                garbled = m.group(1).strip()
                correct_raw = m.group(2).strip()
                ts = m.group(3) or ""
                chunk = m.group(4) or chunk_group

                is_unknown = correct_raw.upper() in ["UNKNOWN", "NULL", "NONE"] or not correct_raw
                correct = None if is_unknown else correct_raw

                candidates.append({
                    "garbled": garbled,
                    "correct": correct,
                    "chunk": chunk,
                    "ts": ts,
                    "context": f"Candidate from {chunk} ({ts})"
                })

                if correct:
                    if correct not in confirmed_rules:
                        confirmed_rules[correct] = []
                    if garbled not in confirmed_rules[correct]:
                        confirmed_rules[correct].append(garbled)

    return candidates, confirmed_rules


def main():
    parser = argparse.ArgumentParser(description="Update and sync garbled English replacement dictionary.")
    parser.add_argument("--add", action="append", nargs="+", metavar=("TARGET", "PATTERN"),
                        help="Repeatable. Add one or more patterns to a target: --add 'Target' 'p1' ['p2' ...]")
    parser.add_argument("--from-notes", type=Path, help="Path to garbled_notes.json to import")
    parser.add_argument("--from-raw-dir", type=Path, help="Path to garbled_notes_raw directory")
    parser.add_argument("--workspace", type=Path, help="Workspace directory to save consolidated garbled_notes.json")
    parser.add_argument("--sync-only", action="store_true", help="Sync, validate, and format existing dictionary files")

    args = parser.parse_args()

    mappings, description = load_master_dictionary()
    initial_patterns = sum(len(pats) for pats in mappings.values())
    print(f"[*] Loaded master dictionary: {len(mappings)} canonical words, {initial_patterns} patterns")

    modified = False

    for group in args.add or []:
        if len(group) < 2:
            print(f"[!] Skipping incomplete --add entry (need TARGET and >=1 PATTERN): {group}", file=sys.stderr)
            continue
        target, patterns = group[0], group[1:]
        added = add_patterns(mappings, target, patterns)
        print(f"[*] Added {added} pattern(s) for target '{target}'")
        modified = True

    if args.from_notes:
        added = import_from_notes_json(mappings, args.from_notes)
        print(f"[*] Imported {added} pattern(s) from {args.from_notes}")
        modified = True

    if args.from_raw_dir:
        candidates, confirmed = parse_raw_notes_dir(args.from_raw_dir)
        print(f"[*] Extracted {len(candidates)} candidate(s) from {args.from_raw_dir}")

        for target, pats in confirmed.items():
            add_patterns(mappings, target, pats)
        modified = True

        if args.workspace:
            out_notes = args.workspace / "garbled_notes.json"
            notes_payload = {
                "version": 1,
                "notes": candidates
            }
            out_notes.write_text(json.dumps(notes_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[+] Wrote consolidated notes to {out_notes}")

    if args.sync_only or modified or not any([args.add, args.from_notes, args.from_raw_dir]):
        mappings = save_dictionary(mappings, description)

    final_patterns = sum(len(pats) for pats in mappings.values())
    print(f"[*] Completed! Master dictionary now has {len(mappings)} canonical words, {final_patterns} patterns.")

    # Apply newly confirmed rules directly to workspace chunks and timestamps
    if args.workspace and args.workspace.is_dir():
        chunks_dir = args.workspace / "chunks"
        if chunks_dir.is_dir():
            cleaner_py = _SCRIPT_DIR / "clean_garbled_english.py"
            if cleaner_py.is_file():
                try:
                    import subprocess
                    res = subprocess.run(
                        [sys.executable, str(cleaner_py), "--chunks", str(chunks_dir)],
                        capture_output=True, text=True, check=True
                    )
                    cleaned_lines = [l for l in res.stdout.strip().splitlines() if "→" in l]
                    print(f"[+] Applied updated dictionary to workspace chunks: {len(cleaned_lines)} replacements made.")
                except Exception as e:
                    print(f"[!] Warning: failed to re-clean workspace chunks: {e}", file=sys.stderr)

        for ts_name in ("all_timestamps.txt", "anibon_timestamps.md", "anibon_timestamps_essential.md", "anibon_timestamps_full.md"):
            ts_file = args.workspace / ts_name
            if ts_file.is_file():
                try:
                    sys.path.insert(0, str(_SCRIPT_DIR))
                    import clean_garbled_english
                    clean_garbled_english._COMPILED = clean_garbled_english.load_replacements()
                    orig_text = ts_file.read_text(encoding="utf-8")
                    cleaned_text = clean_garbled_english.clean_text(orig_text)
                    if cleaned_text != orig_text:
                        ts_file.write_text(cleaned_text, encoding="utf-8")
                        print(f"[+] Cleaned garbled tokens in {ts_file}")
                except Exception as e:
                    print(f"[!] Warning: failed to clean {ts_name}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
