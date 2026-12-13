#!/usr/bin/env python3
"""Audit Visual Signature headers across playable game knowledge files."""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

_LIB_DIR = str(Path(__file__).resolve().parents[3] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from common.resources import plugin_root  # noqa: E402

NON_GAME_EXEMPTIONS: frozenset[str] = frozenset({
    "Anime_Studios.md", "Bleach.md", "Chainsaw_Man.md", "Classroom_of_the_Elite.md", "Date_A_Live.md", "Detective_Conan.md", "Dragon_Ball.md", "FX_Senshi_Kurumi_chan.md", "Gintama.md", "Girls_und_Panzer.md", "Godzilla_Minus_Zero.md", "Golden_Joystick_Awards_2026.md",
    "Hataraku_Maou_Sama.md", "Hunter_x_Hunter.md", "INDEX.md", "Japan_Event_Convention.md", "Japanese_Long_Run_Sitcom_Anime.md", "JoJo_Steel_Ball_Run.md",
    "JoJo_Stone_Ocean.md", "JoJo_The_JOJOLands.md", "MAPPA_Studio.md", "Mahou_Shoujo_Ikusei_Keikaku.md", "Mahou_Shoujo_Madoka_Magica.md", "Mahoutsukai_no_Yoru.md", "Maoyuu_Maou_Yuusha.md", "Mato_Seihei_no_Slave.md", "Paris_ni_Saku_Etoile.md", "One_Piece.md", "One_Punch_Man.md", "Pokemon_Horizons.md",
    "Ramayana_Indian_Cinema.md", "Seitokai_ni_mo_Ana_wa_Aru.md", "Shibou_Yuugi_de_Meshi_wo_Kuu.md", "Shonen_Jump.md", "Shonen_Jump_Plus.md", "Spice_and_Wolf.md", "Studio_A1_Pictures.md", "Studio_Arvo_Animation.md", "Studio_Asahi_Production.md", "Studio_Bones.md", "Studio_CloverWorks.md", "Studio_DEEN.md", "Studio_David_Production.md", "Studio_JC_Staff.md", "Studio_Kyoto_Animation.md", "Studio_Madhouse.md", "Studio_OLM.md", "Studio_PA_Works.md", "Studio_Passione.md", "Studio_Pierrot.md", "Studio_Production_IG.md", "Studio_Science_SARU.md", "Studio_Shaft.md", "Studio_TNK.md", "Studio_Toei_Animation.md", "Studio_Trigger.md", "Studio_WIT_Studio.md", "Studio_Zero_G.md", "Studio_ufotable.md", "Super_no_Ura_de_Yani_Suu_Futari.md", "Thai_Book_Fair_Convention.md",
    "TenSura_Slime.md", "Thailand_Game_Show_2026.md", "The_Apothecary_Diaries.md", "The_Game_Awards_2026.md",
    "Tokusatsu_Project_RED.md", "Umineko_no_Naku_Koro_ni.md", "miHoYo_Connected_Lore.md",
    "Manchester_United_Crisis.md",
    "variety-and-indie-games.md",
})

_FRONTMATTER_RE = re.compile(r"^---\r?\n.*?\r?\n---(?:\r?\n)*", re.DOTALL)
_SIG_RE = re.compile(r"^> \*\*Visual Signature:\*\*\s*(.+)$", re.MULTILINE)
_SLOTS_RE = re.compile(r"^\*\*Art:\*\*\s*\S.*?\|\s*\*\*HUD:\*\*\s*\S.*?\|\s*\*\*Trap:\*\*\s*\S.*$")
_SEP_RE = re.compile(r"\r?\n---(?=[ \t]*(?:\r?\n|$))")


@dataclass(frozen=True)
class VisualSignatureStatus:
    """Validation result for a single knowledge markdown file."""

    path: Path
    ok: bool
    reason: str
    end_offset: int
    header_len: int


def _strip_frontmatter(text: str) -> str:
    """Strip leading YAML frontmatter block if present at start of file."""
    return _FRONTMATTER_RE.sub("", text, count=1) if text.startswith("---") else text


def _check_bounds(path: Path, end_offset: int, sep_idx: int, max_offset: int) -> str:
    """Return error reason for separator or char-budget violations, else empty string."""
    if path.parent.name == "references" and sep_idx == -1:
        return "missing section '---' separator"
    if sep_idx != -1 and end_offset > sep_idx:
        return f"signature ends at {end_offset} after '---' ({sep_idx})"
    if end_offset > max_offset or (sep_idx != -1 and sep_idx > max_offset):
        header_len = sep_idx if sep_idx != -1 else end_offset
        return f"exceeds {max_offset} chars (end={end_offset}, header={header_len})"
    return ""


def validate_visual_signature(path: Path, max_offset: int = 1800) -> VisualSignatureStatus:
    """Validate single-line Visual Signature placement, slots, and budget."""
    body = _strip_frontmatter(path.read_text(encoding="utf-8"))
    matches = list(_SIG_RE.finditer(body))
    if len(matches) != 1:
        msg = "missing '> **Visual Signature:**' line" if not matches else "multiple Visual Signature lines"
        return VisualSignatureStatus(path, False, msg, 0, 0)
    m = matches[0]
    end_offset = m.end()
    sep = _SEP_RE.search(body)
    sep_idx = sep.start() if sep else -1
    header_len = sep_idx if sep_idx != -1 else end_offset
    if not _SLOTS_RE.match(m.group(1).strip()):
        return VisualSignatureStatus(path, False, "must contain single-line **Art:** | **HUD:** | **Trap:** slots", end_offset, header_len)
    err = _check_bounds(path, end_offset, sep_idx, max_offset)
    return VisualSignatureStatus(path, not err, err or "ok", end_offset, header_len)


def _iter_scope_files(root: Path, scope: str) -> list[Path]:
    """Collect non-exempt markdown files for the requested audit scope."""
    targets: list[Path] = []
    dirs = []
    if scope in ("references", "all"):
        dirs.append(root / "skills" / "anibon-world-identity" / "references")
    if scope in ("wiki", "all"):
        dirs.append(root / "anibon_wiki" / "wiki" / "games")
    for d in dirs:
        if d.is_dir():
            targets.extend(p for p in sorted(d.glob("*.md")) if p.name not in NON_GAME_EXEMPTIONS)
    return targets


def audit_all_knowledge_files(root: Path, scope: str = "all") -> list[VisualSignatureStatus]:
    """Audit all playable game knowledge files under root."""
    return [validate_visual_signature(p) for p in _iter_scope_files(root, scope)]


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    p = argparse.ArgumentParser(description="Audit Visual Signatures in game knowledge files.")
    p.add_argument("--files", nargs="+", help="Explicit markdown files to validate.")
    p.add_argument("--scope", choices=("references", "wiki", "all"), default="all")
    p.add_argument("--max-offset", type=int, default=1800)
    p.add_argument("--json", action="store_true", help="Output JSON report.")
    return p.parse_args(argv)


def _format_report(results: list[VisualSignatureStatus], as_json: bool) -> str:
    """Render validation results as JSON or concise human text."""
    if as_json:
        return json.dumps([{**asdict(r), "path": str(r.path)} for r in results], indent=2)
    passed = sum(1 for r in results if r.ok)
    lines = [f"{passed}/{len(results)} PASS"]
    lines.extend(f"FAIL {r.path}: {r.reason}" for r in results if not r.ok)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point returning 0 when all checked files pass."""
    args = _parse_args(argv)
    paths = [Path(f) for f in args.files] if args.files else _iter_scope_files(plugin_root(), args.scope)
    results = [validate_visual_signature(p, args.max_offset) for p in paths]
    print(_format_report(results, args.json))
    return 0 if results and all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
