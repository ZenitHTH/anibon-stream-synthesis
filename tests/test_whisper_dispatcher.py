from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

from process.whisper_dispatcher import (
    _resolve_local_audio_source,
    dispatch_verification,
    filter_unresolved_candidates,
    load_cached_offset,
    save_cached_offset,
)


def test_filter_unresolved_candidates_skips_dict_and_glossary_before_clustering():
    cands = [
        {"garbled": "2SKO", "sec": 10, "ts": "00:00:10", "chunk": "chunk_01"},
        {"garbled": "เมซิอากะ", "sec": 60, "ts": "00:01:00", "chunk": "chunk_01"},
        {"garbled": "ValCodUnknown", "sec": 120, "ts": "00:02:00", "chunk": "chunk_02"},
    ]
    matchers = [(re.compile(r"\b2SKO\b"), "2XKO")]
    glossary = {"Mesiaga-Lade": {"en": "Mesiaga-Lade", "th": "เมซิอากะ"}}
    resolved, pending = filter_unresolved_candidates(cands, matchers, glossary=glossary)
    assert [r["garbled"] for r in resolved] == ["2SKO", "เมซิอากะ"]
    assert resolved[0]["correct"] == "2XKO"
    assert resolved[1]["correct"] == "Mesiaga-Lade"
    assert [p["garbled"] for p in pending] == ["ValCodUnknown"]


def test_cached_offset_roundtrip_preserves_existing_state(tmp_path: Path):
    state_file = tmp_path / "anibon_timestamper_state.json"
    state_file.write_text(json.dumps({"completed_chunks": ["chunk_00"]}), encoding="utf-8")

    assert load_cached_offset(tmp_path) is None
    save_cached_offset(tmp_path, 42.5)
    assert load_cached_offset(tmp_path) == 42.5

    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert saved["completed_chunks"] == ["chunk_00"]
    assert saved["audio_offset_sec"] == 42.5


def test_save_state_preserves_cached_audio_offset(tmp_path: Path):
    from chunk.state import load_state, save_state

    save_cached_offset(tmp_path, 42.5)
    save_state(tmp_path, {"phase": "recursive_loop"})

    saved = load_state(tmp_path)
    assert saved["phase"] == "recursive_loop"
    assert saved["audio_offset_sec"] == 42.5
    assert load_cached_offset(tmp_path) == 42.5


def test_resolve_local_audio_source_prefers_audio_opus_and_m4a_over_video(tmp_path: Path):
    (tmp_path / "video_720p.mp4").write_bytes(b"mp4")
    (tmp_path / "audio.m4a").write_bytes(b"m4a")
    assert _resolve_local_audio_source(str(tmp_path)) == str(tmp_path / "audio.m4a")

    (tmp_path / "audio.opus").write_bytes(b"opus")
    assert _resolve_local_audio_source(str(tmp_path)) == str(tmp_path / "audio.opus")


def test_dispatch_verification_prefilters_and_uses_cached_offset(tmp_path: Path):
    (tmp_path / "audio.opus").write_bytes(b"opus-audio")
    (tmp_path / "anibon_timestamper_state.json").write_text(
        json.dumps({"audio_offset_sec": 12.0}), encoding="utf-8"
    )
    raw_dir = tmp_path / "garbled_notes_raw"
    raw_dir.mkdir()
    (raw_dir / "chunk_00.txt").write_text(
        '- "2SKO" @ 00:00:10 (chunk_00)\n- "ZzzUnknownToken" @ 00:05:00 (chunk_01)\n',
        encoding="utf-8",
    )

    with (
        patch("process.whisper_dispatcher.find_whisper_cli", return_value="whisper-cli"),
        patch("process.whisper_dispatcher.find_whisper_model", return_value="ggml.bin"),
        patch(
            "process.whisper_dispatcher.load_master_dictionary_matcher",
            return_value=[(re.compile(r"\b2SKO\b"), "2XKO")],
        ),
        patch(
            "process.whisper_dispatcher.detect_audio_transcript_offset",
            side_effect=AssertionError("Must not probe when cached offset exists"),
        ),
        patch("process.whisper_dispatcher.slice_audio", return_value=True) as mock_slice,
        patch(
            "process.whisper_dispatcher.run_whisper_slice",
            return_value=("เสียงชัด", [{"text": "เสียงชัด", "offsets": {"from": 0, "to": 2000}}]),
        ) as mock_whisper,
        patch("process.whisper_dispatcher.WhisperServerSession") as mock_session,
    ):
        mock_session.return_value.__enter__.return_value = None
        rc = dispatch_verification(
            workspace=str(tmp_path),
            raw_notes_dir=str(raw_dir),
            workers_override=1,
        )

    assert rc == 0
    assert mock_slice.call_count == 1
    assert mock_whisper.call_count == 1
    out = json.loads((tmp_path / "garbled_notes.json").read_text(encoding="utf-8"))
    by_garbled = {n["garbled"]: n for n in out["notes"]}
    assert by_garbled["2SKO"]["correct"] == "2XKO"
    assert by_garbled["ZzzUnknownToken"]["whisper_segment"] == "เสียงชัด"


def test_dispatch_verification_saves_offset_on_miss_and_skips_whisper_if_all_resolved(tmp_path: Path):
    (tmp_path / "audio.opus").write_bytes(b"opus")
    raw_dir = tmp_path / "garbled_notes_raw"
    raw_dir.mkdir()
    (raw_dir / "chunk_00.txt").write_text('- "2SKO" @ 00:00:10 (chunk_00)\n', encoding="utf-8")

    with (
        patch("process.whisper_dispatcher.find_whisper_cli", return_value="whisper-cli"),
        patch("process.whisper_dispatcher.find_whisper_model", return_value="ggml.bin"),
        patch(
            "process.whisper_dispatcher.load_master_dictionary_matcher",
            return_value=[(re.compile(r"\b2SKO\b"), "2XKO")],
        ),
        patch("process.whisper_dispatcher.slice_audio", side_effect=AssertionError("Must not slice")),
        patch("process.whisper_dispatcher.WhisperServerSession", side_effect=AssertionError("Must not start server")),
    ):
        rc = dispatch_verification(workspace=str(tmp_path), raw_notes_dir=str(raw_dir), workers_override=1)

    assert rc == 0
    out = json.loads((tmp_path / "garbled_notes.json").read_text(encoding="utf-8"))
    assert out["total_clusters"] == 0
    assert out["notes"][0]["correct"] == "2XKO"


def test_detect_audio_offset_direct_sync_tolerates_thai_phonetic_drift(tmp_path: Path):
    from process.whisper_dispatcher import detect_audio_transcript_offset

    tr_path = tmp_path / "raw_transcript.json"
    tr_path.write_text(
        json.dumps({"events": [{"tStartMs": 10000, "segs": [{"utf8": "ข่าวศาสนาภาระสำคัญณคุณราชาและศาลาญาณ"}]}]}),
        encoding="utf-8",
    )
    drifted_whisper = "ค่าวสาสนาพาละสำคัยนคุนลาชาและสาลายาน"
    with (
        patch("process.whisper_dispatcher.slice_audio", return_value=True),
        patch("process.whisper_dispatcher.run_whisper_slice", return_value=(drifted_whisper, [])),
        patch("process.whisper_dispatcher.subprocess.run") as sub_mock,
    ):
        sub_mock.return_value.stderr = ""
        offset = detect_audio_transcript_offset("dummy.opus", str(tr_path), "wbin", "mbin")
    assert offset == 0.0
    assert sub_mock.call_count == 0


def test_detect_audio_offset_standby_alignment_uses_phonetic_match(tmp_path: Path):
    from process.whisper_dispatcher import detect_audio_transcript_offset

    tr_path = tmp_path / "raw_transcript.json"
    tr_path.write_text(
        json.dumps({"events": [{"tStartMs": 5000, "segs": [{"utf8": "ข่าวศาสนาภาระสำคัญณคุณราชาและศาลาญาณ"}]}]}),
        encoding="utf-8",
    )
    drifted = "ค่าวสาสนาพาละสำคัยนคุนลาชาและสาลายาน"

    def fake_whisper(wbin, mbin, wav, threads=4, device_id=None, **kwargs):
        if "_sync_probe_0" in wav:
            return ("เสียงเพลง", [])
        if "_cand_probe_120" in wav:
            return (drifted, [])
        if "_fine_align_slice" in wav:
            return (drifted, [{"text": drifted, "offsets": {"from": 15000, "to": 20000}}])
        return ("", [])

    with (
        patch("process.whisper_dispatcher.slice_audio", return_value=True),
        patch("process.whisper_dispatcher.run_whisper_slice", side_effect=fake_whisper),
        patch("process.whisper_dispatcher.subprocess.run") as sub_mock,
    ):
        sub_mock.return_value.stderr = ""
        offset = detect_audio_transcript_offset("dummy.opus", str(tr_path), "wbin", "mbin")
    assert offset == 120.0
