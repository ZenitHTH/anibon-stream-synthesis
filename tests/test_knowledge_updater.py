import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(_ROOT / "lib"))

from process.knowledge.updater import KnowledgeUpdate, upsert_knowledge_and_triggers


def test_upsert_creates_reference_and_registers_triggers(tmp_path: Path):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "INDEX.md").write_text("# Index\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "entity_glossary.json").write_text("{}", encoding="utf-8")

    upd = KnowledgeUpdate(
        title="Limbus Company - Jia Xichun",
        slug="Limbus_Company",
        summary="เจียซีชุน (Jia Xichun) ตัวละครใน Limbus Company",
        trigger_words=["ชีชุน", "ชี่ชุน", "Jia Xichun"],
        unknown_word="ชีชุน",
    )
    out = upsert_knowledge_and_triggers(upd, refs_dir=refs, workspace=ws)
    assert out.exists()
    assert "เจียซีชุน" in out.read_text(encoding="utf-8")
    idx = (refs / "INDEX.md").read_text(encoding="utf-8")
    assert "ชีชุน" in idx and "Limbus_Company.md" in idx
    glossary = json.loads((ws / "entity_glossary.json").read_text(encoding="utf-8"))
    assert "ชีชุน" in glossary
    assert glossary["Jia Xichun"] == upd.summary


def test_upsert_appends_and_deduplicates_existing_files(tmp_path: Path):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "Limbus_Company.md").write_text("# Limbus Company\n", encoding="utf-8")
    (refs / "INDEX.md").write_text(
        "# Index\n| Limbus_Company.md | ชีชุน |\n", encoding="utf-8"
    )
    ws = tmp_path / "ws"
    ws.mkdir()

    upd = KnowledgeUpdate(
        title="Limbus Company - Jia Xichun",
        slug="Limbus_Company",
        summary="เจียซีชุน (Jia Xichun) ตัวละครใน Limbus Company",
        trigger_words=["ชีชุน", "ชี่ชุน"],
        unknown_word="ชีชุน",
    )
    out = upsert_knowledge_and_triggers(upd, refs_dir=refs, workspace=ws)
    upsert_knowledge_and_triggers(upd, refs_dir=refs, workspace=ws)

    text = out.read_text(encoding="utf-8")
    assert text.count("เจียซีชุน (Jia Xichun)") == 1
    idx = (refs / "INDEX.md").read_text(encoding="utf-8")
    assert idx.count("ชี่ชุน") == 1
    assert (ws / "entity_glossary.json").exists()


def test_upsert_without_workspace_or_index(tmp_path: Path):
    refs = tmp_path / "references"
    upd = KnowledgeUpdate(
        title="Hades II",
        slug="Hades_II",
        summary="Melinoe ตัวเอกของเกม Hades II",
        trigger_words=["เมลิโนเอ"],
        unknown_word="เมลิโนเอ",
    )
    out = upsert_knowledge_and_triggers(upd, refs_dir=refs, workspace=None)
    assert out == refs / "Hades_II.md"
    assert "Melinoe" in out.read_text(encoding="utf-8")
