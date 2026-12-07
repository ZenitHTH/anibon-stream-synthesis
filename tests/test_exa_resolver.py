"""Tests for 4-part batched Exa resolver and --knowledge-gate CLI wiring."""
import json
from pathlib import Path

from common.lmstudio import CHUNK_GATE_JSON_SCHEMA, build_vision_payload
from process.knowledge.exa_resolver import (
    build_batched_exa_query,
    load_exa_api_key,
    resolve_unknowns_with_exa,
)


def test_chunk_gate_schema_requires_visual_context():
    schema = CHUNK_GATE_JSON_SCHEMA["json_schema"]["schema"]
    assert "visual_context" in schema["properties"]
    assert "visual_context" in schema["required"]
    payload = build_vision_payload("gemma-4", "hi", "data:image/jpeg;base64,AA==", response_format=CHUNK_GATE_JSON_SCHEMA)
    assert payload["response_format"] == CHUNK_GATE_JSON_SCHEMA


def test_load_exa_api_key_reads_zshrc(tmp_path, monkeypatch):
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    rc = tmp_path / ".zshrc"
    rc.write_text('export EXA_API_KEY="exa-test-key-123"\n', encoding="utf-8")
    assert load_exa_api_key(rc) == "exa-test-key-123"


def test_build_batched_exa_query_includes_4_parts():
    q = build_batched_exa_query(
        ["เฮโซู", "ชีชุน"],
        visual_context="Limbus Company - PH Chapter 8.5 | Zilu",
        situation="00:20:58 - [Talk] คุยเนื้อเรื่องบท 8.5",
        transcript_excerpt="เฮโซูกับชีชุนมาแล้ว",
    )
    assert "Limbus Company - PH Chapter 8.5" in q
    assert "00:20:58" in q
    assert "เฮโซู" in q and "ชีชุน" in q
    assert "Do NOT invent" in q


def test_resolve_unknowns_with_exa_partitions_confidence():
    fake_resp = {
        "output": {
            "content": json.dumps({
                "resolutions": [
                    {
                        "words": ["เฮโซู"],
                        "title": "Heishou (Si Branch)",
                        "slug": "Limbus_Company",
                        "summary": "กลุ่มนักฆ่า Heishou",
                        "confidence": "high",
                        "trigger_words": ["เฮโซู", "Heishou"],
                    },
                    {
                        "words": ["คายกีโกะ"],
                        "title": "Kagome Kagome",
                        "slug": "General",
                        "summary": "อาจเพี้ยนจาก Kagome Kagome",
                        "confidence": "medium",
                        "trigger_words": ["คายกีโกะ"],
                    },
                ]
            })
        }
    }
    out = resolve_unknowns_with_exa(
        [{"word": "เฮโซู", "quote": "..."}, {"word": "คายกีโกะ", "quote": "..."}],
        visual_context="Limbus Company",
        search_fn=lambda _q: fake_resp,
    )
    assert len(out["updates"]) == 1
    assert out["updates"][0].title == "Heishou (Si Branch)"
    assert len(out["pending"]) == 1
    assert out["pending"][0]["confidence"] == "medium"
