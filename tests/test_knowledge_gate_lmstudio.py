"""Tests for structured schema and multi-turn messages support in common.lmstudio."""
import json
from common.lmstudio import CHUNK_GATE_JSON_SCHEMA, build_chat_payload, call_local_messages


def test_build_chat_payload_supports_schema_and_messages():
    msgs = [{"role": "user", "content": "hi"}]
    payload = build_chat_payload(
        model="gemma-4",
        prompt="",
        max_tokens=8192,
        temperature=0.1,
        response_format=CHUNK_GATE_JSON_SCHEMA,
        messages=msgs,
    )
    assert payload["messages"] == msgs
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["strict"] is True
    props = payload["response_format"]["json_schema"]["schema"]["properties"]
    assert "rejected_unknown" in props["status"]["enum"]
    assert "ok" in props["status"]["enum"]


def test_build_chat_payload_default_backward_compatible():
    payload = build_chat_payload(
        model="gemma-4",
        prompt="hello",
        max_tokens=1024,
        temperature=0.2,
    )
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1] == {"role": "user", "content": "hello"}
    assert "response_format" not in payload


def test_call_local_messages_sends_messages_and_schema(monkeypatch):
    captured = {}

    def fake_execute(req, timeout):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return '{"status": "ok", "unknown_words": [], "timestamps": []}'

    monkeypatch.setattr("common.lmstudio._execute_http_call", fake_execute)

    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "turn1"},
        {"role": "assistant", "content": '{"status":"rejected_unknown"}'},
        {"role": "user", "content": "turn2"},
    ]
    out = call_local_messages(
        endpoint="http://127.0.0.1:1234/v1/chat/completions",
        model="gemma-4",
        messages=msgs,
        max_tokens=8192,
        temperature=0.1,
        response_format=CHUNK_GATE_JSON_SCHEMA,
    )
    assert '"status": "ok"' in out
    assert captured["body"]["messages"] == msgs
    assert captured["body"]["max_tokens"] == 8192
    assert captured["body"]["response_format"] == CHUNK_GATE_JSON_SCHEMA
