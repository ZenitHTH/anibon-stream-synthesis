"""Knowledge file and trigger-word updater for unknown-word resolution."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Dict, List, Optional


@dataclass(frozen=True)
class KnowledgeUpdate:
    """Resolved knowledge entry for an unknown term."""

    title: str
    slug: str
    summary: str
    trigger_words: List[str]
    unknown_word: str


def _collect_triggers(update: KnowledgeUpdate) -> List[str]:
    """Return deduplicated, non-empty trigger words preserving order."""
    seen: set[str] = set()
    ordered: List[str] = []
    for raw in [update.unknown_word, *update.trigger_words]:
        word = raw.strip()
        if word and word not in seen:
            seen.add(word)
            ordered.append(word)
    return ordered


def _upsert_reference_file(
    update: KnowledgeUpdate, refs_dir: Path, triggers: List[str]
) -> Path:
    """Create or update references/<slug>.md with a deduplicated entity note."""
    refs_dir.mkdir(parents=True, exist_ok=True)
    ref_path = refs_dir / f"{update.slug}.md"
    bullet = f"- **{update.unknown_word}** ({', '.join(triggers)}): {update.summary}"
    if not ref_path.exists():
        content = f"# {update.title}\n\n## Trigger & Entity Notes\n\n{bullet}\n"
        ref_path.write_text(content, encoding="utf-8")
        return ref_path

    existing = ref_path.read_text(encoding="utf-8")
    if update.summary in existing:
        return ref_path
    section = "## Trigger & Entity Notes"
    addition = f"{bullet}\n" if section in existing else f"{section}\n\n{bullet}\n"
    sep = "" if existing.endswith("\n") else "\n"
    ref_path.write_text(f"{existing}{sep}{addition}", encoding="utf-8")
    return ref_path


def _merge_index_row(line: str, triggers: List[str]) -> str:
    """Merge new triggers into an existing markdown table row."""
    parts = [part.strip() for part in line.strip().strip("|").split("|")]
    existing = [t.strip() for t in parts[1].split(",") if t.strip()] if len(parts) > 1 else []
    merged = list(dict.fromkeys([*existing, *triggers]))
    return f"| {parts[0]} | {', '.join(merged)} |"


def _update_index_md(refs_dir: Path, slug: str, triggers: List[str]) -> None:
    """Register deduplicated trigger words for <slug>.md in INDEX.md."""
    index_path = refs_dir / "INDEX.md"
    if not index_path.exists() or not triggers:
        return
    target = f"{slug}.md"
    lines = index_path.read_text(encoding="utf-8").splitlines()
    updated = False
    for i, line in enumerate(lines):
        if target in line and line.lstrip().startswith("|"):
            lines[i] = _merge_index_row(line, triggers)
            updated = True
            break
    if not updated:
        lines.append(f"| {target} | {', '.join(triggers)} |")
    index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _update_entity_glossary(
    workspace: Optional[Path], summary: str, triggers: List[str]
) -> None:
    """Upsert trigger words into <workspace>/entity_glossary.json."""
    if workspace is None or not triggers:
        return
    glossary_path = workspace / "entity_glossary.json"
    glossary: Dict[str, str] = {}
    if glossary_path.exists():
        raw = glossary_path.read_text(encoding="utf-8").strip()
        if raw:
            glossary = json.loads(raw)
    for trigger in triggers:
        glossary[trigger] = summary
    glossary_path.write_text(
        json.dumps(glossary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def upsert_knowledge_and_triggers(
    update: KnowledgeUpdate, refs_dir: Path, workspace: Optional[Path] = None
) -> Path:
    """Create or update reference markdown, INDEX.md triggers, and entity glossary."""
    triggers = _collect_triggers(update)
    ref_path = _upsert_reference_file(update, refs_dir, triggers)
    _update_index_md(refs_dir, update.slug, triggers)
    _update_entity_glossary(workspace, update.summary, triggers)
    return ref_path
