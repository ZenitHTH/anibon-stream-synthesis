"""Tests for pre-flight unknown entity detection."""

import json
from pathlib import Path

from lib.process.unknown_entities import find_unknown_entities, save_unknown_entities


def test_find_unknown_entities_filters_known_and_stopwords(tmp_path: Path) -> None:
    chunks_dir = tmp_path / "chunks"
    chunks_dir.mkdir()
    (chunks_dir / "chunk_00.txt").write_text(
        "[00:00:10] the avenger and doom trailer\n[00:00:20] avenger doom hype\n[00:00:30] นะครับ อเวนเจอร์ส นะครับ อเวนเจอร์ส",
        encoding="utf-8",
    )
    (chunks_dir / "chunk_01.txt").write_text(
        "[00:02:30] talking about genshin and avenger",
        encoding="utf-8",
    )
    results = find_unknown_entities(
        tmp_path,
        signals_map={"genshin": {}},
        glossary={},
    )
    terms = [r["term"] for r in results]
    assert "avenger" in terms
    assert "doom" in terms
    assert "อเวนเจอร์ส" in terms
    assert "นะครับ" not in terms
    assert "genshin" not in terms
    assert "the" not in terms


def test_save_unknown_entities_writes_json(tmp_path: Path) -> None:
    chunks_dir = tmp_path / "chunks"
    chunks_dir.mkdir()
    (chunks_dir / "chunk_00.txt").write_text("xbox showcase xbox", encoding="utf-8")
    out = save_unknown_entities(tmp_path)
    assert out.exists()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data[0]["term"] == "xbox"
    assert data[0]["count"] == 2
