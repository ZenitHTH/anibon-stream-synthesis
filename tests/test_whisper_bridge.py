from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from process.knowledge.whisper_bridge import _transcribe_audio_window


def test_transcribe_audio_window_applies_cached_offset(tmp_path: Path):
    (tmp_path / "audio.opus").write_bytes(b"opus-audio")
    (tmp_path / "anibon_timestamper_state.json").write_text(
        json.dumps({"audio_offset_sec": 30.0}),
        encoding="utf-8",
    )

    with (
        patch("process.knowledge.whisper_bridge.slice_audio", return_value=True) as mock_slice,
        patch("process.knowledge.whisper_bridge.build_whisper_initial_prompt", return_value="prompt"),
        patch(
            "process.knowledge.whisper_bridge.query_whisper_server_http",
            return_value=("เสียงชัด", []),
        ) as mock_query,
    ):
        text = _transcribe_audio_window(tmp_path, 100, "http://127.0.0.1:8080")

    assert text == "เสียงชัด"
    assert mock_slice.call_count == 1
    _, start_sec, duration, _ = mock_slice.call_args[0]
    assert start_sec == 126
    assert duration == 8
    mock_query.assert_called_once()


def test_transcribe_audio_window_defaults_to_zero_offset(tmp_path: Path):
    (tmp_path / "audio.opus").write_bytes(b"opus-audio")

    with (
        patch("process.knowledge.whisper_bridge.slice_audio", return_value=True) as mock_slice,
        patch("process.knowledge.whisper_bridge.build_whisper_initial_prompt", return_value=""),
        patch(
            "process.knowledge.whisper_bridge.query_whisper_server_http",
            return_value=("ok", []),
        ),
    ):
        text = _transcribe_audio_window(tmp_path, 100, "http://127.0.0.1:8080")

    assert text == "ok"
    _, start_sec, duration, _ = mock_slice.call_args[0]
    assert start_sec == 96
    assert duration == 8
