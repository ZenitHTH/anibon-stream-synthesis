from __future__ import annotations

import argparse
import json
from pathlib import Path

from common.lmstudio import CHUNK_GATE_JSON_SCHEMA
from process.knowledge.updater import KnowledgeUpdate
from process.runners.recursive import _execute_and_persist_chunk, _format_chunk_excerpt, resolve_and_retry_unknowns


def test_resolve_and_retry_unknowns_runs_turn2_and_updates_knowledge(tmp_path: Path, monkeypatch):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "INDEX.md").write_text("# Index\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "entity_glossary.json").write_text("{}", encoding="utf-8")

    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "ชีชุน", "quote": "สกิลของชีชุน"}],
        "timestamps": [],
    }
    captured = {}

    def fake_call(endpoint, model, messages, max_tokens=8192, temperature=0.1, response_format=None):
        captured["messages"] = messages
        captured["max_tokens"] = max_tokens
        captured["response_format"] = response_format
        return '{"status": "ok", "unknown_words": [], "timestamps": ["00:22:17 - [Talk] พูดถึงเจียซีชุน"]}'

    monkeypatch.setattr("process.runners.recursive.call_local_messages", fake_call)

    def fake_resolver(unknowns, chunk_idx):
        return [KnowledgeUpdate("Limbus", "Limbus_Company", "เจียซีชุน (Jia Xichun)", ["ชีชุน"], "ชีชุน")]

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions",
        "gemma-4",
        [{"role": "user", "content": "chunk"}],
        t1,
        ws,
        "chunk_09",
        resolver_fn=fake_resolver,
        refs_dir=refs,
    )
    assert res["status"] == "ok"
    assert captured["max_tokens"] >= 8192
    assert captured["response_format"] == CHUNK_GATE_JSON_SCHEMA
    assert len(captured["messages"]) == 3
    assert "RESOLVED UNKNOWN TERMS" in captured["messages"][-1]["content"]
    assert (refs / "Limbus_Company.md").exists()
    log_lines = (ws / "knowledge_gate_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log_lines) == 1
    assert json.loads(log_lines[0])["stage"] == "retried"


def test_resolve_and_retry_unknowns_writes_pending_when_no_resolver(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "ชีชุน", "quote": "สกิลของชีชุน"}],
        "timestamps": [],
    }

    def fail_if_called(*args, **kwargs):
        raise AssertionError("call_local_messages must not be called when resolver_fn is None")

    monkeypatch.setattr("process.runners.recursive.call_local_messages", fail_if_called)

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions",
        "gemma-4",
        [{"role": "user", "content": "chunk"}],
        t1,
        ws,
        "chunk_09",
        resolver_fn=None,
    )
    assert res == t1
    pending_path = ws / "pending_unknowns.json"
    assert pending_path.exists()
    pending = json.loads(pending_path.read_text(encoding="utf-8"))
    assert pending["chunk_09"] == t1["unknown_words"]


def test_resolve_and_retry_unknowns_returns_t1_when_not_rejected(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    t1 = {"status": "ok", "unknown_words": [], "timestamps": ["00:01:00 - [Talk] hello"]}

    def fail_if_called(*args, **kwargs):
        raise AssertionError("call_local_messages must not be called when status is ok")

    monkeypatch.setattr("process.runners.recursive.call_local_messages", fail_if_called)

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions",
        "gemma-4",
        [{"role": "user", "content": "chunk"}],
        t1,
        ws,
        "chunk_09",
    )
    assert res == t1
    assert not (ws / "pending_unknowns.json").exists()


def test_execute_and_persist_chunk_opt_in_strict_unknown_gate(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    out_path = ws / "chunk_01.json"
    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "ชีชุน", "quote": "สกิลของชีชุน"}],
        "timestamps": [],
        "is_continuation": False,
        "new_topic_title": "Test",
        "chunk_summary": "Summary",
    }
    monkeypatch.setattr("process.runners.recursive._call_chunk_model_with_retry", lambda **kwargs: dict(t1))
    called = []
    monkeypatch.setattr(
        "process.runners.recursive.resolve_and_retry_unknowns",
        lambda *args, **kwargs: (called.append(True) or {**t1, "status": "ok"}),
    )

    _execute_and_persist_chunk(
        "http://localhost:1234/v1/chat/completions", "gemma-4", "prompt", [], 4096, 0.1,
        "chunk_01", argparse.Namespace(strict_unknown_gate=False),
        {"items": [], "start_ts": "00:00:00", "end_ts": "00:01:00"}, [], "", "", ws, out_path,
    )
    assert called == []

    _execute_and_persist_chunk(
        "http://localhost:1234/v1/chat/completions", "gemma-4", "prompt", [], 4096, 0.1,
        "chunk_01", argparse.Namespace(strict_unknown_gate=True),
        {"items": [], "start_ts": "00:00:00", "end_ts": "00:01:00"}, [], "", "", ws, out_path,
    )
    assert called == [True]


def test_resolve_and_retry_unknowns_bypasses_empty_unknown_words(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "  ", "quote": ""}],
        "timestamps": ["00:01:00 - [Talk] hello"],
    }

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Exa or LLM must not be called when unknown_words is empty")

    monkeypatch.setattr("process.runners.recursive.resolve_unknowns_with_exa", fail_if_called)
    monkeypatch.setattr("process.runners.recursive.call_local_messages", fail_if_called)

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_01", exa_enabled=True,
    )
    assert res["status"] == "ok"
    assert not (ws / "pending_unknowns.json").exists()
    row = json.loads((ws / "knowledge_gate_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["stage"] == "empty_unknown_bypass"


def test_resolve_and_retry_unknowns_reuses_exa_cache_and_merges_glossary(tmp_path: Path, monkeypatch):
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "INDEX.md").write_text("# Index\n", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "entity_glossary.json").write_text("{}", encoding="utf-8")

    exa_calls = []

    def fake_exa(unknowns, **kwargs):
        exa_calls.append([u["word"] for u in unknowns])
        return {
            "updates": [KnowledgeUpdate("Pickmos", "Pickmos", "เกม Pickmos", ["Pikmos"], "Pickmos")],
            "pending": [],
            "raw_resolutions": [{"words": ["Pickmos"], "confidence": "high", "title": "Pickmos", "summary": "เกม Pickmos"}],
            "query": "q",
        }

    monkeypatch.setattr("process.runners.recursive.resolve_unknowns_with_exa", fake_exa)
    monkeypatch.setattr(
        "process.runners.recursive.call_local_messages",
        lambda *a, **kw: '{"status": "ok", "unknown_words": [], "timestamps": ["00:05:00 - [Game] Pickmos"]}',
    )

    cache: dict = {}
    glossary: dict = {}
    t1 = {"status": "rejected_unknown", "unknown_words": [{"word": "Pickmos", "quote": "เล่น Pickmos"}], "timestamps": []}

    r1 = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_01",
        refs_dir=refs, exa_enabled=True, exa_cache=cache, glossary=glossary,
    )
    assert r1["status"] == "ok"
    assert len(exa_calls) == 1
    assert glossary.get("Pickmos") == "เกม Pickmos"

    r2 = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_02",
        refs_dir=refs, exa_enabled=True, exa_cache=cache, glossary=glossary,
    )
    assert r2["status"] == "ok"
    assert len(exa_calls) == 1


def test_format_chunk_excerpt_reads_timestamp_and_ts_keys():
    chunk = {"items": [{"timestamp": "00:05:14", "text": "hello"}, {"ts": "00:05:20", "text": "world"}]}
    assert _format_chunk_excerpt(chunk) == "(00:05:14) hello\n(00:05:20) world"


def test_gate_filter_drops_non_essential_and_keeps_real_entities():
    from process.knowledge.gate_filter import filter_gate_unknowns, find_fuzzy_cached_entry

    raw = [
        {"word": "ลาอ"},
        {"word": "แปงเร็วก็แตกเรอีโน"},
        {"word": "บั๊ก"},
        {"word": "already"},
        {"word": "เมชียกาเละ"},
        {"word": "Godave"},
    ]
    kept, dropped = filter_gate_unknowns(raw, glossary={"already": {}})
    assert [x["word"] for x in kept] == ["เมชียกาเละ", "Godave"]
    assert len(dropped) == 4

    cache = {"เมชียกาเละ": {"item": {"word": "เมชียกาเละ", "meaning": "Mesiaga-Lade"}, "snippet": "- Mesiaga-Lade"}}
    assert find_fuzzy_cached_entry("เมเชียกาเลเดะ", cache) is not None


def test_resolve_and_retry_unknowns_bypasses_non_essential_without_exa(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "ลาอ", "quote": "ลาอ"}, {"word": "แปงเร็วก็แตกเรอีโน", "quote": "แปงเร็วก็แตกเรอีโน"}],
        "timestamps": ["01:55:19 - [Talk] เล่าทฤษฎีการต่อสู้ของ Mesiaga-Lade"],
    }

    def fail_resolver(*args, **kwargs):
        raise AssertionError("resolver must not be called for non-essential words")

    monkeypatch.setattr("process.runners.recursive.call_local_messages", fail_resolver)
    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_51",
        resolver_fn=fail_resolver,
    )
    assert res["status"] == "ok"
    assert res["timestamps"] == t1["timestamps"]
    log_entry = json.loads((ws / "knowledge_gate_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert log_entry["stage"] == "filtered_unknown_bypass"


def test_gate_filter_detects_franken_tokens_short_mixed_and_seeded_title():
    from process.knowledge.gate_filter import (
        filter_gate_unknowns,
        find_fuzzy_cached_entry,
        is_franken_token,
        seed_active_title_cache,
    )

    assert is_franken_token("pontiชียล") is True
    assert is_franken_token("เทกะSuper Chatฟช") is True
    assert is_franken_token("Godave") is False
    assert is_franken_token("เล่น Arknights") is False

    raw = [{"word": "Gฟ"}, {"word": "Vy"}, {"word": "pontiชียล"}, {"word": "สายเลเพีย"}, {"word": "เมชียกาเละ"}]
    kept, dropped = filter_gate_unknowns(raw, glossary={})
    assert [x["word"] for x in kept] == ["เมชียกาเละ"]
    assert len(dropped) == 4

    cache = {}
    seed_active_title_cache(cache, {"chunk_02": {"best_file": "../references/Arknights_Endfield.md"}}, {})
    assert find_fuzzy_cached_entry("Enfield", cache) is not None
    assert find_fuzzy_cached_entry("Infield", cache) is not None


def test_has_grounded_headline_bypass_and_runner_hook(tmp_path: Path, monkeypatch):
    from process.knowledge.gate_filter import has_grounded_headline_bypass

    glossary = {"Arknights: Endfield": {"en": "Arknights: Endfield", "th": "อาร์กไนต์ เอนด์ฟิลด์"}}
    t1_grounded = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "เรพิดัส", "quote": "เรพิดัส"}],
        "timestamps": ["00:12:34 - [Game] ระบบโรงงานใน Arknights Endfield"],
    }
    assert has_grounded_headline_bypass(t1_grounded, t1_grounded["unknown_words"], glossary) is True
    assert has_grounded_headline_bypass(t1_grounded, [{"word": "Endfield"}], glossary) is False
    assert has_grounded_headline_bypass({**t1_grounded, "timestamps": []}, t1_grounded["unknown_words"], glossary) is False
    assert has_grounded_headline_bypass(t1_grounded, [{"word": "ก"}, {"word": "ข"}], glossary) is False

    ws = tmp_path / "ws"
    ws.mkdir()

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Exa or LLM must not be called on grounded headline bypass")

    monkeypatch.setattr("process.runners.recursive.resolve_unknowns_with_exa", fail_if_called)
    monkeypatch.setattr("process.runners.recursive.call_local_messages", fail_if_called)

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1_grounded, ws, "chunk_03",
        exa_enabled=True, glossary=glossary,
    )
    assert res["status"] == "ok"
    assert res["timestamps"] == t1_grounded["timestamps"]
    row = json.loads((ws / "knowledge_gate_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["stage"] == "grounded_headline_bypass"


def test_whisper_bridge_resolves_franken_token_from_glossary_without_exa(tmp_path: Path):
    from process.knowledge.whisper_bridge import try_resolve_unknowns_via_whisper

    (tmp_path / "audio.opus").write_bytes(b"fake")
    chunk = {"items": [{"timestamp": "00:09:41", "text": "เทกะSuper Chatฟช"}]}
    glossary = {"TegaSword": {"en": "TegaSword", "th": "เทกะซอร์ด"}}
    resolved, rem = try_resolve_unknowns_via_whisper(
        [{"word": "เทกะSuper Chatฟช", "quote": "00:09:41"}],
        chunk, tmp_path, glossary, server_endpoint="http://127.0.0.1:8080/inference",
        transcribe_fn=lambda ws, sec, ep: "เทกะซอร์ด",
    )
    assert resolved == [{"word": "เทกะSuper Chatฟช", "meaning": "TegaSword (เทกะซอร์ด)"}]
    assert rem == []


def test_resolve_and_retry_unknowns_uses_whisper_bridge_before_exa(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "audio.opus").write_bytes(b"fake")
    chunk = {"items": [{"timestamp": "00:09:41", "text": "เทกะSuper Chatฟช"}]}
    glossary = {"TegaSword": {"en": "TegaSword", "th": "เทกะซอร์ด"}}
    t1 = {
        "status": "rejected_unknown",
        "unknown_words": [{"word": "เทกะSuper Chatฟช", "quote": "00:09:41"}],
        "timestamps": [],
    }
    captured = {}

    def fail_exa(*args, **kwargs):
        raise AssertionError("Exa must not be called when Whisper bridge resolves Franken-token")

    def fake_call(endpoint, model, messages, max_tokens=8192, temperature=0.1, response_format=None):
        captured["messages"] = messages
        return '{"status": "ok", "unknown_words": [], "timestamps": ["00:09:41 - [Talk] พูดถึง TegaSword"]}'

    monkeypatch.setattr("process.runners.recursive.resolve_unknowns_with_exa", fail_exa)
    monkeypatch.setattr("process.runners.recursive.call_local_messages", fake_call)

    res = resolve_and_retry_unknowns(
        "http://localhost:1234/v1/chat/completions", "gemma-4",
        [{"role": "user", "content": "chunk"}], t1, ws, "chunk_01",
        exa_enabled=True, glossary=glossary, chunk=chunk,
        whisper_endpoint="http://127.0.0.1:8080/inference",
        whisper_transcribe_fn=lambda w, sec, ep: "เทกะซอร์ด",
    )
    assert res["status"] == "ok"
    assert "TegaSword (เทกะซอร์ด)" in captured["messages"][-1]["content"]


def test_whisper_bridge_slices_and_queries_http_server(tmp_path: Path, monkeypatch):
    from process.knowledge.whisper_bridge import try_resolve_unknowns_via_whisper

    (tmp_path / "audio.opus").write_bytes(b"fake")
    (tmp_path / "entity_glossary.json").write_text('{"TegaSword": {"en": "TegaSword", "th": "เทกะซอร์ด"}}', encoding="utf-8")
    calls = {}

    def fake_slice(audio_file, start_sec, duration, output_wav):
        calls["slice"] = (start_sec, duration)
        Path(output_wav).write_bytes(b"RIFFfake")
        return True

    def fake_query(endpoint, slice_wav, prompt_bias=""):
        calls["query"] = (endpoint, prompt_bias)
        return "เทกะซอร์ด", []

    monkeypatch.setattr("process.knowledge.whisper_bridge.slice_audio", fake_slice)
    monkeypatch.setattr("process.knowledge.whisper_bridge.query_whisper_server_http", fake_query)

    chunk = {"items": [{"timestamp": "00:09:41", "text": "เทกะSuper Chatฟช"}]}
    glossary = {"TegaSword": {"en": "TegaSword", "th": "เทกะซอร์ด"}}
    resolved, rem = try_resolve_unknowns_via_whisper(
        [{"word": "เทกะSuper Chatฟช", "quote": "00:09:41"}],
        chunk, tmp_path, glossary, server_endpoint="http://127.0.0.1:8080/inference",
    )
    assert calls["slice"] == (577, 8)
    assert calls["query"][0] == "http://127.0.0.1:8080/inference"
    assert "TegaSword" in calls["query"][1]
    assert resolved == [{"word": "เทกะSuper Chatฟช", "meaning": "TegaSword (เทกะซอร์ด)"}]
    assert rem == []



