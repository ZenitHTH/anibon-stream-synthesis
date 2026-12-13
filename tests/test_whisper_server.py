from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

from process.whisper_server import (
    WhisperServerSession,
    build_whisper_initial_prompt,
    query_whisper_server_http,
)


def test_build_whisper_initial_prompt_caps_entities(tmp_path: Path):
    (tmp_path / "info.json").write_text('{"title": "Tokusatsu Watch Party"}', encoding="utf-8")
    (tmp_path / "entity_glossary.json").write_text(
        '{"Mesiaga-Lade": {}, "Metal Cardbot": {}, "Omega Horn": {}}', encoding="utf-8"
    )
    prompt = build_whisper_initial_prompt(tmp_path, limit=2)
    assert "Mesiaga-Lade" in prompt
    assert len(prompt.split(",")) <= 3


def test_whisper_server_session_falls_back_gracefully_when_binary_missing(monkeypatch):
    monkeypatch.setattr("process.whisper_server.find_whisper_server_bin", lambda: None)
    with WhisperServerSession("missing.bin", threads=4) as ep:
        assert ep is None


def test_whisper_server_session_starts_and_terminates_cleanly(monkeypatch):
    proc = MagicMock()
    proc.poll.return_value = None
    monkeypatch.setattr("process.whisper_server.find_whisper_server_bin", lambda: "/usr/bin/whisper-server")
    monkeypatch.setattr("process.whisper_server._pick_free_port", lambda: 18089)
    monkeypatch.setattr("process.whisper_server._wait_until_ready", lambda url, proc, timeout=15.0: True)

    with patch("process.whisper_server.subprocess.Popen", return_value=proc) as popen_mock:
        with WhisperServerSession("ggml.bin", prompt_bias="Metal Cardbot", threads=4) as ep:
            assert ep == "http://127.0.0.1:18089/inference"
            cmd = popen_mock.call_args[0][0]
            assert "--prompt" in cmd and "Metal Cardbot" in cmd
    proc.terminate.assert_called_once()


def test_whisper_server_session_cleans_up_on_failed_readiness(monkeypatch):
    proc = MagicMock()
    proc.poll.return_value = 1
    monkeypatch.setattr("process.whisper_server.find_whisper_server_bin", lambda: "/usr/bin/whisper-server")
    monkeypatch.setattr("process.whisper_server._pick_free_port", lambda: 18090)
    monkeypatch.setattr("process.whisper_server._wait_until_ready", lambda url, proc, timeout=15.0: False)

    with patch("process.whisper_server.subprocess.Popen", return_value=proc):
        with WhisperServerSession("ggml.bin") as ep:
            assert ep is None
    proc.terminate.assert_called_once()


def test_query_whisper_server_http_posts_multipart_and_parses_segments(tmp_path: Path):
    captured = {}

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured["ctype"] = self.headers.get("Content-Type", "")
            captured["body"] = self.rfile.read(length)
            payload = json.dumps({
                "text": "เทกะซอร์ด",
                "segments": [{"start": 0.5, "end": 1.5, "text": "เทกะซอร์ด"}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.handle_request, daemon=True)
    t.start()

    wav = tmp_path / "slice.wav"
    wav.write_bytes(b"RIFF0000WAVE")
    try:
        text, segs = query_whisper_server_http(
            f"http://127.0.0.1:{port}/inference", str(wav), prompt_bias="TegaSword"
        )
    finally:
        server.server_close()

    assert text == "เทกะซอร์ด"
    assert segs == [{
        "text": "เทกะซอร์ด",
        "offsets": {"from": 500, "to": 1500},
        "timestamps": {"from": "500ms", "to": "1500ms"},
    }]
    assert b"multipart/form-data" in captured["ctype"].encode()
    assert b"TegaSword" in captured["body"]
    assert b"RIFF0000WAVE" in captured["body"]


def test_run_whisper_slice_forwards_prompt_bias_to_server_and_cli(tmp_path: Path):
    from process.whisper_dispatcher import run_whisper_slice

    wav = tmp_path / "c.wav"
    wav.write_bytes(b"RIFF")
    with patch("process.whisper_dispatcher._query_whisper_server", return_value=("ok", [])) as srv_mock:
        text, _ = run_whisper_slice(
            "wbin", "mbin", str(wav), prompt_bias="Metal Cardbot", server_endpoint="http://127.0.0.1:9999/inference"
        )
    assert text == "ok"
    assert srv_mock.call_args.kwargs["prompt_bias"] == "Metal Cardbot"

    with patch("process.whisper_dispatcher.subprocess.run") as run_mock:
        run_mock.return_value.stdout = "cli-text"
        run_whisper_slice("wbin", "mbin", str(wav), prompt_bias="Metal Cardbot")
    assert any("--prompt" in call[0][0] and "Metal Cardbot" in call[0][0] for call in run_mock.call_args_list)
