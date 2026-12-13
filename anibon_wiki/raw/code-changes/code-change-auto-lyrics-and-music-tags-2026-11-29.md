# Raw Code Change Snapshot: code-change-auto-lyrics-and-music-tags-2026-11-29
- Revision Range: `2a6c938..HEAD`
- Acquired: 2026-11-29

## Implementation Plan
# Auto Lyrics Song Identification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automatically distinguish real intro/mid-stream songs from loud game-BGM commentary and identify song titles, artists, and themes using separated vocal lyrics + livechat + P100 LM + zero-dependency web/lyrics search before Stage 2/3 timestamping.

**Architecture:**
- **Music Block Clustering (`lib/process/music/lyrics_blocks.py`):** Merges contiguous `stem_rms` anchors in `music_anchors.json` into bounded `MusicBlock` windows paired with overlapping `raw_transcript.json` lines and `livechat/` hints so looped/long songs collapse into a single lookup.
- **Zero-Dependency Search (`lib/process/music/lyrics_search.py`):** Queries open non-CAPTCHA endpoints (`lrclib.net` JSON API + YouTube `ytInitialData` HTML search, plus optional `ddgs` if installed) with polite rate limiting and structured `SearchHit` results.
- **Local LM Gate & Verifier (`lib/process/music/lyrics_resolver.py`) + Pipeline Wiring:** Uses `common.lmstudio.call_local()` once to classify `is_song` vs `BGM+Talk` and extract 2–3 hook/chorus search queries, verifies candidate search hits into `source="lyrics_search"` (or `source="stem_bgm_speech"` when talk-only), wires into `process_chunks_local.py` + `scripts/resolve_lyrics_anchors.py`, and guards `chunk_enrichment.py` against Shazam false positives on stem-derived anchors.

**Tech Stack:** Python 3, stdlib (`urllib.request`, `urllib.parse`, `json`, `re`, `dataclasses`, `unittest`), `common.lmstudio.call_local`, LRCLIB REST API, YouTube search `ytInitialData`.

**Spec:** User-requested design from conversation (intro + mid-stream song detection via vocals transcript + web search, avoiding Shazam false positives on Thai parody/patriotic songs).

## Global Constraints

- Files `< 200` lines; functions `< 20` lines; max `3` parameters per function (bundle via dataclasses); no boolean flag arguments on library functions.
- Every new/edited `.py` module starts with `from __future__ import annotations`.
- Test runner is `.venv/bin/python -m unittest` (`pytest` is not installed).
- Zero new required third-party dependencies (`urllib.request` stdlib; `ddgs` optional only).
- Preserve all existing Shazam unit tests when `SongScanConfig()` is tested standalone with untagged anchors.

## Review Focus

1. **Streamer talking over loud game BGM (`BGM + Talk`)**: Multi-slice `stem_rms >= 0.025` mid-stream with conversational Thai commentary must return `is_song=False`, tag anchors `source="stem_bgm_speech"`, issue zero external HTTP searches, and emit nothing in `load_chunk_songs()`.
2. **Looped/long song + Whisper hallucinations in instrumental gaps**: Contiguous `stem_rms` slices collapse into 1 `MusicBlock`; lines prefixed with `[?]` or matching `process.text.is_hallucinated()` (e.g. `ที่สุดท้าย ที่สุดท้าย...` during intro/interlude silence in `vocals.wav`) MUST be stripped from `transcript_lines` (tracked via `hallucinated_ratio`), and pure-instrumental blocks with `< min_text_chars` of clean lyrics skip web search cleanly. Resolving updates all member anchors and skips already-titled blocks on resume.
3. **Malformed or markdown-fenced LM JSON output**: ` ```json ... ``` ` wrappers, trailing prose, or unparseable output from `call_local()` must degrade gracefully without crashing or corrupting `music_anchors.json`.
4. **Offline / HTTP timeout / HTML layout change on search endpoints**: Network errors or missing `ytInitialData` must return `[]` safely, leaving the fallback P100 lyric theme in `stem_rms.about`.
5. **Stage 2 Shazam guard on stem-derived anchors**: `_maybe_recover_chunk_song()` in `lib/process/chunk_enrichment.py` must NOT invoke Shazam over anchors with `source in {"stem_rms", "stem_bgm_speech", "lyrics_search"}`.

---

### Task 1: Music Block Clustering & Transcript/LiveChat Collector

**Files:**
- Create: `lib/process/music/lyrics_blocks.py`
- Test: `tests/test_lyrics_blocks.py`

**Interfaces:**
- Consumes: `music_anchors.json` schema (`offset_ms`/`start_ms`, `duration_sec`, `source`, `title`, `rms`), `raw_transcript.json` (`start`, `text`), `livechat/livechat_chunk_*.txt`, `process.text.is_hallucinated`.
- Produces:
  - `MusicBlockConfig(min_duration_sec: float = 45.0, max_gap_sec: float = 35.0, min_text_chars: int = 12)`
  - `MusicBlock(start_sec: float, end_sec: float, max_rms: float, anchor_indices: tuple[int, ...], transcript_lines: tuple[str, ...], chat_lines: tuple[str, ...], hallucinated_ratio: float = 0.0)`
  - `collect_music_blocks(workspace: Path, cfg: MusicBlockConfig | None = None) -> list[MusicBlock]`

- [ ] **Step 1: Write failing tests in `tests/test_lyrics_blocks.py`**

```python
import json, tempfile, unittest
from pathlib import Path
from process.music.lyrics_blocks import MusicBlockConfig, collect_music_blocks

class TestLyricsBlocks(unittest.TestCase):
    def test_clusters_contiguous_stem_rms_strips_hallucinations_and_collects_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "stem_rms", "rms": 0.031, "offset_ms": 60000, "duration_sec": 30.0, "title": ""},
                {"source": "stem_rms", "rms": 0.038, "offset_ms": 90000, "duration_sec": 30.0, "title": ""},
                {"source": "stem_rms", "rms": 0.030, "offset_ms": 600000, "duration_sec": 30.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [
                {"start": 62.0, "text": "[?] สวัสดีที่สุดที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"},
                {"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่"},
                {"start": 80.0, "text": "ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย"},
                {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"},
                {"start": 605.0, "text": "เสียงสั้นๆ ก่อนตัด"},
            ]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
            (ws / "livechat").mkdir()
            (ws / "livechat" / "livechat_chunk_00.txt").write_text("[00:01:15] user1: เพลงอะไรครับ\n", encoding="utf-8")

            blocks = collect_music_blocks(ws, MusicBlockConfig(min_duration_sec=45.0, max_gap_sec=35.0))
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0].anchor_indices, (0, 1))
            self.assertAlmostEqual(blocks[0].start_sec, 60.0)
            self.assertAlmostEqual(blocks[0].end_sec, 120.0)
            self.assertEqual(blocks[0].transcript_lines, ("พ่อเป็นคำที่ช่างยิ่งใหญ่", "ไม่อยากให้พ่อเหนื่อย"))
            self.assertGreater(blocks[0].hallucinated_ratio, 0.4)
            self.assertIn("[00:01:15] user1: เพลงอะไรครับ", blocks[0].chat_lines)

    def test_skips_instrumental_only_hallucination_and_titled_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [
                {"source": "lyrics_search", "title": "Known", "offset_ms": 60000, "duration_sec": 60.0},
                {"source": "stem_bgm_speech", "title": "", "offset_ms": 180000, "duration_sec": 60.0},
                {"source": "stem_rms", "rms": 0.032, "offset_ms": 300000, "duration_sec": 60.0, "title": ""},
            ]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            segs = [{"start": 310.0, "text": "[?] ที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"}]
            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
            self.assertEqual(collect_music_blocks(ws), [])
```

- [ ] **Step 2: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_blocks.py`**
  Expected: FAIL with `ModuleNotFoundError: No module named 'process.music.lyrics_blocks'`.

- [ ] **Step 3: Implement `lib/process/music/lyrics_blocks.py`**
  - Keep functions `< 20` lines, file `< 135` lines.
  - Filter unresolved anchors (`source == "stem_rms"` and empty `title`), merge intervals where `next_start - cur_end <= cfg.max_gap_sec`, filter overlapping segments via `[?]` prefix check and `process.text.is_hallucinated(text)` (recording `hallucinated_ratio`), and keep blocks with `(end - start) >= cfg.min_duration_sec` and clean lyric characters `>= cfg.min_text_chars`.
  - Parse `[HH:MM:SS]` prefixes in `livechat/livechat_chunk_*.txt` (via `common.time.parse_ts`) to attach only chat lines overlapping `[start_sec, end_sec]`.

- [ ] **Step 4: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_blocks.py`**
  Expected: PASS (2 tests OK).

- [ ] **Step 5: Commit `lib/process/music/lyrics_blocks.py` and `tests/test_lyrics_blocks.py`**

---

### Task 2: Zero-Dependency Lyrics & YouTube Web Search Client

**Files:**
- Create: `lib/process/music/lyrics_search.py`
- Test: `tests/test_lyrics_search.py`

**Interfaces:**
- Consumes: `queries: tuple[str, ...] | list[str]`
- Produces:
  - `SearchHit(source: str, title: str, artist: str, snippet: str, url: str = "")`
  - `LyricsSearchConfig(timeout_sec: float = 8.0, delay_sec: float = 0.5, max_hits_per_query: int = 5)`
  - `search_lrclib(query: str, cfg: LyricsSearchConfig, fetch_fn=...) -> list[SearchHit]`
  - `search_youtube(query: str, cfg: LyricsSearchConfig, fetch_fn=...) -> list[SearchHit]`
  - `search_lyrics_candidates(queries: Sequence[str], cfg: LyricsSearchConfig | None = None, fetch_fn=None) -> list[SearchHit]`

- [ ] **Step 1: Write failing tests in `tests/test_lyrics_search.py`**

```python
import json, unittest
from urllib.error import URLError
from process.music.lyrics_search import LyricsSearchConfig, search_lrclib, search_lyrics_candidates, search_youtube

class TestLyricsSearch(unittest.TestCase):
    def test_parse_lrclib_json_hits(self):
        payload = json.dumps([
            {"trackName": "ไม่อยากให้พ่อเหนื่อย", "artistName": "พิสุทธิ์", "plainLyrics": "พ่อเป็นคำที่ช่างยิ่งใหญ่\nจะเดินตามคำสอนพ่อ"}
        ])
        hits = search_lrclib("พ่อเป็นคำที่ช่างยิ่งใหญ่", LyricsSearchConfig(delay_sec=0.0), fetch_fn=lambda url, t: payload)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].source, "lrclib")
        self.assertEqual(hits[0].title, "ไม่อยากให้พ่อเหนื่อย")
        self.assertIn("จะเดินตามคำสอนพ่อ", hits[0].snippet)

    def test_parse_youtube_yt_initial_data_and_handle_malformed_html(self):
        yt_obj = {"contents": {"twoColumnSearchResultsRenderer": {"primaryContents": {"sectionListRenderer": {"contents": [
            {"itemSectionRenderer": {"contents": [{"videoRenderer": {
                "videoId": "vid123",
                "title": {"runs": [{"text": "MV ไม่อยากให้พ่อเหนื่อย"}]},
                "ownerText": {"runs": [{"text": "สุริยันต์"}]},
                "detailedMetadataSnippets": [{"snippetText": {"runs": [{"text": "จะเดินตามคำสอนพ่อ"}]}}],
            }}]}}
        ]}}}}}
        html = f"<html><script>var ytInitialData = {json.dumps(yt_obj)};</script></html>"
        hits = search_youtube("ไม่อยากให้พ่อเหนื่อย", LyricsSearchConfig(delay_sec=0.0), fetch_fn=lambda url, t: html)
        self.assertEqual(hits[0].title, "MV ไม่อยากให้พ่อเหนื่อย")
        self.assertEqual(hits[0].artist, "สุริยันต์")
        self.assertEqual(search_youtube("x", LyricsSearchConfig(delay_sec=0.0), fetch_fn=lambda u, t: "<html>no data</html>"), [])

    def test_network_failure_returns_empty_without_raising(self):
        def boom(url, timeout):
            raise URLError("offline")
        hits = search_lyrics_candidates(["ไม่อยากให้พ่อเหนื่อย"], LyricsSearchConfig(delay_sec=0.0), fetch_fn=boom)
        self.assertEqual(hits, [])
```

- [ ] **Step 2: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_search.py`**
  Expected: FAIL with `ModuleNotFoundError: No module named 'process.music.lyrics_search'`.

- [ ] **Step 3: Implement `lib/process/music/lyrics_search.py`**
  - Default `fetch_fn` wraps `urllib.request.urlopen` with browser `User-Agent` and `Accept-Language: th-TH,th;q=0.9,en;q=0.8`.
  - Support LRCLIB (`https://lrclib.net/api/search?q=...`), YouTube `ytInitialData`, and optional `ddgs` (`importlib` / `try: from ddgs import DDGS`).
  - Deduplicate `SearchHit`s by normalized `(title.lower(), artist.lower())` and enforce `cfg.delay_sec` between external calls.

- [ ] **Step 4: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_search.py`**
  Expected: PASS (3 tests OK).

- [ ] **Step 5: Commit `lib/process/music/lyrics_search.py` and `tests/test_lyrics_search.py`**

---

### Task 3: Local LM Gate, Verification & Anchor Persistence

**Files:**
- Create: `lib/process/music/lyrics_resolver.py`
- Modify: `lib/process/music/song_context.py:86-93` (include `about` when `source == "stem_rms"` carries fallback theme)
- Test: `tests/test_lyrics_resolver.py`

**Interfaces:**
- Consumes: `collect_music_blocks()`, `search_lyrics_candidates()`, `common.lmstudio.call_local()`, `process.stem_transcribe.save_shazam_anchors()`
- Produces:
  - `LyricsResolveConfig(endpoint: str, model: str, api_key: str | None = None, delay_sec: float = 0.5, min_confidence: float = 0.7)`
  - `resolve_workspace_lyrics(workspace: Path, cfg: LyricsResolveConfig, search_fn=..., lm_fn=...) -> dict` returning `{"blocks": int, "resolved": int, "speech_bgm": int, "unresolved": int}`

- [ ] **Step 1: Write failing tests in `tests/test_lyrics_resolver.py`**

```python
import json, tempfile, unittest
from pathlib import Path
from process.music.lyrics_resolver import LyricsResolveConfig, resolve_workspace_lyrics
from process.music.lyrics_search import SearchHit
from process.music.song_context import format_song_prompt_section, load_chunk_songs

class TestLyricsResolver(unittest.TestCase):
    def _seed_workspace(self, ws: Path) -> None:
        anchors = [
            {"source": "stem_rms", "type": "music_bgm", "rms": 0.035, "offset_ms": 60000, "duration_sec": 30.0, "title": "", "artist": ""},
            {"source": "stem_rms", "type": "music_bgm", "rms": 0.037, "offset_ms": 90000, "duration_sec": 30.0, "title": "", "artist": ""},
        ]
        (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
        segs = [{"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่"}, {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"}]
        (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")

    def test_resolves_song_and_updates_all_cluster_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            lm_replies = iter([
                '```json\n{"is_song": true, "queries": ["ไม่อยากให้พ่อเหนื่อย"], "theme": "เพลงรักพ่อ"}\n```',
                '{"matched": true, "confidence": 0.92, "title": "ไม่อยากให้พ่อเหนื่อย", "artist": "พิสุทธิ์ ทรัพย์วิจิตร", "genre": "Thai Pop", "about": "เพลงเฉลิมพระเกียรติ"}',
            ])
            hits = [SearchHit("youtube", "MV ไม่อยากให้พ่อเหนื่อย", "พิสุทธิ์ ทรัพย์วิจิตร", "จะเดินตามคำสอนพ่อ")]
            stats = resolve_workspace_lyrics(ws, LyricsResolveConfig("http://local", "gemma"), search_fn=lambda q: hits, lm_fn=lambda **kw: next(lm_replies))
            self.assertEqual(stats, {"blocks": 1, "resolved": 1, "speech_bgm": 0, "unresolved": 0})
            saved = json.loads((ws / "music_anchors.json").read_text(encoding="utf-8"))
            self.assertTrue(all(a["source"] == "lyrics_search" and a["title"] == "ไม่อยากให้พ่อเหนื่อย" for a in saved))

    def test_marks_bgm_plus_talk_without_calling_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            called = []
            stats = resolve_workspace_lyrics(
                ws, LyricsResolveConfig("http://local", "gemma"),
                search_fn=lambda q: called.append(q) or [],
                lm_fn=lambda **kw: '{"is_song": false, "queries": [], "theme": ""}',
            )
            self.assertEqual(called, [])
            self.assertEqual(stats["speech_bgm"], 1)
            self.assertEqual(load_chunk_songs(ws, 60.0, 120.0), [])

    def test_malformed_lm_json_falls_back_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self._seed_workspace(ws)
            stats = resolve_workspace_lyrics(ws, LyricsResolveConfig("http://local", "gemma"), search_fn=lambda q: [], lm_fn=lambda **kw: "not json at all")
            self.assertEqual(stats["unresolved"], 1)

    def test_unresolved_stem_rms_theme_appears_in_song_context(self):
        sec = format_song_prompt_section([{"source": "stem_rms", "title": "", "rms": 0.035, "about": "เพลงเฉลิมพระเกียรติ/รักพ่อ"}])
        self.assertIn("เพลงเฉลิมพระเกียรติ/รักพ่อ", sec)
```

- [ ] **Step 2: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_resolver.py`**
  Expected: FAIL with `ModuleNotFoundError: No module named 'process.music.lyrics_resolver'`.

- [ ] **Step 3: Implement `lib/process/music/lyrics_resolver.py` and update `lib/process/music/song_context.py`**
  - Extract strict JSON from fenced/bare LM responses (`_parse_json_object`).
  - Gate pass: ask `call_local()` for `{"is_song": bool, "queries": [...], "theme": "..."}` using transcript + chat lines (max 2 queries when `is_song=True`).
  - Verification pass: if hits returned, ask `call_local()` to match against transcript/chat; accept when `matched` and `confidence >= cfg.min_confidence`. Otherwise store `theme` into `about` on existing `stem_rms` anchors.
  - Keep all updates saved atomically via `save_music_anchors()`.

- [ ] **Step 4: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_resolver.py tests/test_song_context.py`**
  Expected: PASS.

- [ ] **Step 5: Commit Task 3 files**

---

### Task 4: Stage 2 Shazam Guard, Pipeline Wiring & Backfill CLI

**Files:**
- Modify: `lib/process/chunk_enrichment.py:192-204` (`_maybe_recover_chunk_song`)
- Modify: `skills/anibon-timestamper-local/scripts/process_chunks_local.py:195-203,460-480`
- Create: `scripts/resolve_lyrics_anchors.py` (< 60 lines CLI for manual/backfill runs)
- Test: `tests/test_lyrics_pipeline_wiring.py`

**Interfaces:**
- Consumes: `resolve_workspace_lyrics()` + `LyricsResolveConfig`
- Produces:
  - `--no-lyrics-search` flag on `process_chunks_local.py` (default enabled when `music_anchors.json` has unresolved `stem_rms` entries)
  - Standalone `scripts/resolve_lyrics_anchors.py <workspace>` CLI

- [ ] **Step 1: Write failing tests in `tests/test_lyrics_pipeline_wiring.py`**

```python
import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from process.chunk_enrichment import ChunkEnrichConfig, _maybe_recover_chunk_song

class TestLyricsPipelineWiring(unittest.TestCase):
    def test_stage2_skips_shazam_when_stem_derived_anchor_overlaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [{"source": "stem_rms", "offset_ms": 60000, "duration_sec": 30.0, "title": ""}]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            chunk = {"start_sec": 0, "end_sec": 150, "items": []}
            cfg = ChunkEnrichConfig(workspace=ws, audio_source=ws / "audio.wav")
            with patch("process.music.chunk_scanner._run_shazam_with_timeout") as mock_shazam, \
                 patch("process.music.chunk_scanner._probe_spectral_music", return_value=False):
                _maybe_recover_chunk_song(chunk, "chunk_00", cfg)
                mock_shazam.assert_not_called()

    def test_stage2_returns_resolved_lyrics_search_song_without_shazam(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            anchors = [{"source": "lyrics_search", "offset_ms": 60000, "duration_sec": 30.0, "title": "ไม่อยากให้พ่อเหนื่อย", "artist": "พิสุทธิ์"}]
            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
            chunk = {"start_sec": 0, "end_sec": 150, "items": []}
            cfg = ChunkEnrichConfig(workspace=ws, audio_source=ws / "audio.wav")
            with patch("process.music.chunk_scanner._run_shazam_with_timeout") as mock_shazam:
                res = _maybe_recover_chunk_song(chunk, "chunk_00", cfg)
                mock_shazam.assert_not_called()
                self.assertEqual(res.title, "ไม่อยากให้พ่อเหนื่อย")
```

- [ ] **Step 2: Run `PYTHONPATH="lib" .venv/bin/python -m unittest tests/test_lyrics_pipeline_wiring.py`**
  Expected: FAIL (`AssertionError: Expected '_run_shazam_with_timeout' to not have been called` / `res` is `None`).

- [ ] **Step 3: Implement wiring changes**
  - In `lib/process/chunk_enrichment.py` (`_maybe_recover_chunk_song`), extract helper `_find_resolved_stem_anchor(anchors, lo, hi)`:
    - If an overlapping anchor has `source == "lyrics_search"` with non-empty `title`: return `SongRecoveryResult(title, artist, ())` immediately without Shazam.
    - Filter out anchors with `source in {"stem_rms", "stem_bgm_speech", "lyrics_search"}` before passing to `should_scan_chunk_for_song(...)` (and if any stem-derived anchor covers the window, skip Stage 2 spectral Shazam re-probe cleanly).
  - Add helper `_run_lyrics_resolution(workspace, model, args)` in `skills/anibon-timestamper-local/scripts/process_chunks_local.py` invoked inside `_run_active_pipeline()` before `_run_prep_stage()`, gated by `not getattr(args, "no_lyrics_search", False)` and `(workspace / "music_anchors.json").is_file()`.
  - Create `scripts/resolve_lyrics_anchors.py` accepting `<workspace>`, `--endpoint`, `--model`, `--delay`, `--dry-run`.

- [ ] **Step 4: Run full relevant test suite**
  Run:
  ```bash
  PYTHONPATH="lib:scripts:skills/anibon-timestamper-local/scripts" .venv/bin/python -m unittest \
    tests/test_lyrics_blocks.py tests/test_lyrics_search.py tests/test_lyrics_resolver.py \
    tests/test_lyrics_pipeline_wiring.py tests/test_chunk_song_scanner.py \
    tests/test_chunk_enrichment.py tests/test_stem_transcribe.py tests/test_song_context.py
  ```
  Expected: PASS (0 failures).

- [ ] **Step 5: Live smoke test against `_jQjve5alBg` slices (`00:01:00–00:07:06`) & commit**
  - Run `scripts/resolve_lyrics_anchors.py` against a non-destructive temp copy of `_jQjve5alBg`'s intro slices (`raw_transcript.json` + synthetic `stem_rms` anchors) once P100 is idle (after `task-923` finishes) to verify `"ไม่อยากให้พ่อเหนื่อย"` is resolved end-to-end automatically.
  - Commit all files cleanly to `dev` branch.


## Git Log & Diff
```diff
commit 51962336b7e890352469670920e14e9aa1ed9264
Author: Settawat Boriruklert <zenithth@Settawats-MacBook-Neo.local>
Date:   Sun Nov 29 01:30:09 2026 +0700

    docs(research): record lyrics detection & Boat/singer separation experiment notes
---
 ...1-29-vocal-separation-and-music-timestamping.md | 48 ++++++++++++++++++++++
 1 file changed, 48 insertions(+)

diff --git a/docs/research/2026-11-29-vocal-separation-and-music-timestamping.md b/docs/research/2026-11-29-vocal-separation-and-music-timestamping.md
new file mode 100644
index 0000000..d2ca328
--- /dev/null
+++ b/docs/research/2026-11-29-vocal-separation-and-music-timestamping.md
@@ -0,0 +1,48 @@
+# Research Note: Auto-Lyrics Detection & Boat vs. Singer Audio Separation (`2026-11-29`)
+
+## 1. Status on `dev` Branch
+Commits landed in `/Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis` (branch `dev`, not merged/pushed to `main`):
+- `b74d399`: LM-gated lyrics search pipeline (`lyrics_blocks.py`, `lyrics_search.py`, `lyrics_resolver.py`, `song_context.py`, `resolve_lyrics_anchors.py`) + Stage 2 Shazam guard
+- `68fc192`: Repeated chorus hook extraction (`_repeated_hook`, `15..45` chars), `ddgs` lyrics snippets, round-robin interleaving, `temperature=0.0`, anti-decoy & anti-artist-only verification
+- `9316881`: Added `[Music]` to `TAGS` / `TAG_REMAP`, explicit `[Music]` directive in `song_context.py`, preserved `[Music]` in `prune.py` (`_MILESTONE_TAGS`) and `<2m` `deduplicate_consecutive_timestamps`
+- `ec09dfd`: Deduplicate continuous same-song `[Music]` entries within 10 minutes (`_extract_song_sig`, `_has_recent_same_song`)
+
+## 2. Live Validation on `_jQjve5alBg` (`Family Time`, 7h47m09s)
+- Workspace: `/Users/zenithth/youtube__jQjve5alBg_workspace`
+- Output: `anibon_timestamps.md` (`94` lines, `71` timestamps, 6 parts) and `all_timestamps.txt` (`213` lines, `214` stamps)
+- Detected & verified songs:
+  - `00:01:49 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย ของ พิสุทธิ์ ทรัพย์วิจิตร` (`00:01:00–00:07:00`, `13` stem_rms anchors `0.0282..0.0904`)
+  - `04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย` (`04:26:00–04:35:00`, continuous playback with Boat joking about Lo-Fi around `04:33:41`)
+- Remaining gate note on `_jQjve5alBg`: `audit_gaps.py` warns on `1` gap (`10m19s` at `04:30:15 -> 04:40:34`) after removing the duplicate `[Music]` at `04:33:41`.
+
+## 3. Core Finding: Why `audio.cpp` (`htdemucs`) Alone Still Leaks Lyrics into Boat's Transcript
+- Measured on `_jQjve5alBg` (`00:01:30` & `04:25:30`): `htdemucs` puts **all human voices** (Boat's mic + song lead vocals) into `vocals.wav`, and puts only instruments (`drums`+`bass`+`other`) into `instrumental.wav`.
+- Whisper on `instrumental.wav` produces music hallucinations / sparse fragments without usable lyrics (`น้องทดเวลา`), while `vocals.wav` mixes Boat talking and singer lyrics together (`พ่อได้ปลูกต้นไม้ไว้ให้เรา` + `ลงทุนโทรเค้นโดเนท`).
+
+## 4. Separation Benchmark: Option A vs. Option B
+Artifacts preserved in `/Users/zenithth/.gemini/antigravity/brain/9ba30939-44cf-408d-bf77-a91c26e5337c/scratch/spk/`:
+- Scripts: `stage1_cache.py`, `stage2_eval.py`, `stage3_optionA.py`
+- Results: `optionA_out/optionA_results.json`
+- Python 3.12 venv: `v312/` (`onnxruntime 1.32.0`, `sherpa-onnx 2.0.3`, `numpy`)
+- Downloaded ONNX models (scratch):
+  - `mossformer2_ss_16k.onnx` (`218 MB`, from `iazShadow/mossformer2-ss-16k-onnx`, Apache-2.0; `T = 2048*k + 8`, 6s sliding windows w/ 1s overlap used on 8 GB Apple A18 Pro)
+  - `3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx` (`38 MB`, best Boat speaker-embedding model; enrollment from `01:00:00` & `01:00:30`, `thr = 0.248`)
+  - Also cached for reference: `campplus` (`27 MB`), `nemo_en_titanet_small` (`38 MB`), `wespeaker` `spk.onnx` (`25 MB`)
+
+### Option B — Post-Whisper Speaker-Embedding Routing (`stage2_eval.py`, 24 slices)
+- Pure held-out (`n=32`: `22` boat, `10` singer): Boat precision `94%`, recall `73%`; Singer recall `90%` (baseline `69%`).
+- Mixed song+Boat (`n=24`: `11` boat, `13` singer): Boat precision `92%`, recall `100%`; Singer recall `92%` (baseline `46%`).
+- **Blocker:** Does not fix acoustic bleed when Boat talks directly over loud singing — at `04:32:30–04:32:55`, `vocals.wav` still hallucinated `7/7` foreign/garbled segments (`JENNIFER`, `Xiwi`, `bloodyiller`, `itetamente`, `ods for no`, `Leather لب`).
+
+### Option A — Waveform Separation (`MossFormer2_SS_16K`) + `ERes2Net` Selector (`stage3_optionA.py`, 5 slices)
+Slices evaluated: `boat_test_023000`, `singer_pure_000300`, `mixed_042800`, `mixed_043230`, `mixed_043330` (`21` BOAT + `21` SINGER Whisper segments).
+- **BOAT track (`boat.wav`):** `19/21` (`90.5%`) genuine Boat speech, `0%` leaked lyrics, and `0/5` foreign hallucinations at `mixed_043230` (restored clean Thai speech: `เอาฟาร์มาสอย่าติดน้ำสิ`, `ไปนอนๆๆ`, `ลูกสนมากเลยมาก`).
+- **SINGER track (`singer.wav`):** Captured `9/9` intro lyrics (`singer_pure_000300`), `7/7` `ต้นไม้ของพ่อ` chorus lines (`mixed_042800`), `3/3` background music hallucinations (`mixed_043230`), and `1/1` hook fragment (`mixed_043330`).
+- **Speed/Cost:** `~65–75s` per 30s slice on Apple A18 Pro CPU (`CPUExecutionProvider`), plus 2x Whisper calls.
+
+## 5. Recommended Direction When Resuming Later
+1. **Gated Option A architecture:** Run `htdemucs` + `detect_instrumental_music` first; trigger `MossFormer2_SS_16K` + `ERes2Net` **only** on slices where `inst_rms >= 0.025` (keeps ~85–95% pure-talk stream untouched at zero overhead).
+2. **Next experiments before production wiring:**
+   - Benchmark `ipsilondev/MossFormer2-SS-16K-ONNX` (`model.int8.onnx`, `90.9 MB`) and/or `CoreMLExecutionProvider` vs FP32 (`65–75s`/slice).
+   - Expand labeled evaluation slices across multiple streams and different singers (Pop, Anime, Rock, English).
+   - Compare `singer.wav` + `instrumental.wav` remix vs `vocals.wav` fallback for `lyrics_resolver.py` recall on quiet BGM moments like `04:33:30`.

commit ec09dfd7d768e9a98de461f692256438bdb14b9c
Author: Settawat Boriruklert <zenithth@Settawats-MacBook-Neo.local>
Date:   Sun Nov 29 00:19:22 2026 +0700

    fix(timestamps): deduplicate continuous same-song [Music] entries within 10m
---
 lib/common/timestamps.py   | 31 +++++++++++++++++++++++++++++++
 tests/test_song_context.py | 19 +++++++++++++++++++
 2 files changed, 50 insertions(+)

diff --git a/lib/common/timestamps.py b/lib/common/timestamps.py
index 152beef..48a6cc1 100644
--- a/lib/common/timestamps.py
+++ b/lib/common/timestamps.py
@@ -203,6 +203,34 @@ def _should_keep_distinct_reaction(curr_stamp: str, overlap: ReactionOverlap) ->
     return not _has_high_reaction_overlap(overlap)
 
 
+_MUSIC_PREFIX_RE = re.compile(r"^\d{2}:\d{2}:\d{2}\s*-\s*\[Music\]\s*(?:เปิดเพลง|ร้องเพลง|ฟังเพลง)?\s*")
+_MUSIC_STOPWORDS = {"ของ", "และ", "เวอร์ชัน", "โลฟิ", "เพลง"}
+
+
+def _extract_song_sig(stamp: str) -> tuple[set[str], set[str]]:
+    body = _MUSIC_PREFIX_RE.sub("", stamp).strip()
+    tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9]+|[\u0E00-\u0E7F]{3,}", body)} - _MUSIC_STOPWORDS
+    return tokens, _char_ngrams(body)
+
+
+def _has_recent_same_song(result: List[str], curr_stamp: str, curr_sec: int, max_gap: int) -> bool:
+    """Return True if [Music] curr_stamp repeats a song stamped within max_gap seconds."""
+    if "[Music]" not in curr_stamp:
+        return False
+    curr_tok, curr_grams = _extract_song_sig(curr_stamp)
+    for prev in reversed(result):
+        prev_sec = parse_ts(prev[:8])
+        if prev_sec is None or (curr_sec - prev_sec) > max_gap:
+            break
+        if "[Music]" not in prev:
+            continue
+        prev_tok, prev_grams = _extract_song_sig(prev)
+        denom = min(len(prev_grams), len(curr_grams))
+        if len(curr_tok & prev_tok) >= 2 or (denom > 0 and len(prev_grams & curr_grams) / denom >= 0.55):
+            return True
+    return False
+
+
 def deduplicate_consecutive_timestamps(
     stamps: List[str],
     min_gap_sec: int = DEDUP_MIN_GAP_SEC,
@@ -289,6 +317,9 @@ def deduplicate_consecutive_timestamps(
         if clean_prev and clean_curr and clean_prev == clean_curr:
             continue
 
+        if _has_recent_same_song(result, curr_stamp, curr_sec, max_dedup_gap_sec):
+            continue
+
         # Exception: Don't drop Boss / Victory / Gacha / Donation / Highlight / Ending milestones unless < 2 mins apart
         # Note: Death is excluded to prevent boss fight retry loops
         is_milestone = bool(re.search(r"\[(Boss|Victory|Gacha|Donation|Highlight|Ending|Music)\]", curr_stamp))
diff --git a/tests/test_song_context.py b/tests/test_song_context.py
index 22528da..5743749 100644
--- a/tests/test_song_context.py
+++ b/tests/test_song_context.py
@@ -166,6 +166,25 @@ class TestSongMetadataAndContext(unittest.TestCase):
         deduped = deduplicate_consecutive_timestamps(stamps, ensure_no_gaps=True)
         self.assertEqual(deduped, stamps)
 
+    def test_deduplicate_merges_continuous_same_song_but_keeps_different_song(self) -> None:
+        from common.timestamps import deduplicate_consecutive_timestamps
+
+        stamps = [
+            "04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย",
+            "04:28:36 - [Talk] ทดสอบระบบโดเนทผ่าน TrueMoney",
+            "04:33:41 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของเบิร์ด ธงไชย เวอร์ชันโลฟิ",
+            "04:38:00 - [Music] เปิดเพลง ลมหนาว ของ Tea For Three",
+        ]
+        deduped = deduplicate_consecutive_timestamps(stamps, ensure_no_gaps=True)
+        self.assertEqual(
+            deduped,
+            [
+                "04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย",
+                "04:28:36 - [Talk] ทดสอบระบบโดเนทผ่าน TrueMoney",
+                "04:38:00 - [Music] เปิดเพลง ลมหนาว ของ Tea For Three",
+            ],
+        )
+
 
 if __name__ == "__main__":
     unittest.main()

commit 9316881411d0fcde974e09feda942f2f4dd0a7cc
Author: Settawat Boriruklert <zenithth@Settawats-MacBook-Neo.local>
Date:   Sun Nov 29 00:02:03 2026 +0700

    fix(music): allow and preserve [Music] timestamps across song_context, dedup, and prune
---
 lib/common/timestamps.py          |   7 +-
 lib/process/music/song_context.py |  10 ++-
 lib/process/prune.py              |  67 +++++++++++----
 tests/test_song_context.py        | 171 ++++++++++++++++++++++++++++++++++++++
 4 files changed, 235 insertions(+), 20 deletions(-)

diff --git a/lib/common/timestamps.py b/lib/common/timestamps.py
index 1f19e70..152beef 100644
--- a/lib/common/timestamps.py
+++ b/lib/common/timestamps.py
@@ -21,7 +21,7 @@ from common.config import (
 TAGS = (
     "[Intro]", "[Greeting]", "[Ending]", "[Talk]", "[News]", "[Chat]", "[Donation]",
     "[Gameplay]", "[Gacha]", "[Boss]", "[Death]", "[Victory]",
-    "[WatchParty]", "[Reaction]", "[Story]", "[Lore]", "[Review]", "[Tierlist]",
+    "[WatchParty]", "[Reaction]", "[Story]", "[Lore]", "[Review]", "[Tierlist]", "[Music]",
 )
 
 _ALLOWED_TAGS = {t.strip("[]") for t in TAGS} | {"Highlight"}
@@ -67,6 +67,9 @@ TAG_REMAP = {
     "กาชา": "Gacha",
     "เปิดกาชา": "Gacha",
     "สู้บอส": "Boss",
+    "เพลง": "Music",
+    "เปิดเพลง": "Music",
+    "ร้องเพลง": "Music",
 }
 
 
@@ -288,7 +291,7 @@ def deduplicate_consecutive_timestamps(
 
         # Exception: Don't drop Boss / Victory / Gacha / Donation / Highlight / Ending milestones unless < 2 mins apart
         # Note: Death is excluded to prevent boss fight retry loops
-        is_milestone = bool(re.search(r"\[(Boss|Victory|Gacha|Donation|Highlight|Ending)\]", curr_stamp))
+        is_milestone = bool(re.search(r"\[(Boss|Victory|Gacha|Donation|Highlight|Ending|Music)\]", curr_stamp))
 
         # Filter out superficial reactions/off-hand micro-stamps (< 2.5 min apart from previous talk)
         # unless it is a distinct reaction beat >= REACTION_MIN_GAP_SEC with low overlap.
diff --git a/lib/process/music/song_context.py b/lib/process/music/song_context.py
index 27eed11..af1b511 100644
--- a/lib/process/music/song_context.py
+++ b/lib/process/music/song_context.py
@@ -97,12 +97,16 @@ def format_song_prompt_section(songs: list[dict]) -> str:
     """Format overlapping songs into a concise Thai/English prompt block."""
     if not songs:
         return ""
+    has_titled = any(str(s.get("title", "") or "").strip() for s in songs)
     lines = ["## เพลงที่ตรวจพบในช่วงนี้ (Detected Songs / BGM)"]
     lines.extend(_format_song_entry(s) for s in songs)
-    lines.append(
-        "คำแนะนำ: หากเพลงเกี่ยวข้องกับบรรยากาศช่วงนี้ให้ระบุชื่อเพลง/แนวเพลง/ธีมสั้นๆ "
-        "และอย่าสับสนเนื้อร้องกับคำพูดของสตรีมเมอร์ (do not confuse lyrics with streamer speech)."
+    guidance = (
+        "คำแนะนำ: เมื่อมีเพลงที่ระบุชื่อได้ในช่วงนี้ ให้ออก 1 timestamp แท็ก [Music] ที่จังหวะเริ่มเปิดหรือพูดถึงเพลง "
+        "(เช่น เปิดเพลง <ชื่อเพลง> ของ <ศิลปิน>) และอย่าสับสนเนื้อร้องกับคำพูดของสตรีมเมอร์หรือเกม (do not confuse lyrics with streamer speech)."
+        if has_titled
+        else "คำแนะนำ: หากเพลงเกี่ยวข้องกับบรรยากาศช่วงนี้ให้ระบุแนวเพลง/ธีมสั้นๆ และอย่าสับสนเนื้อร้องกับคำพูดของสตรีมเมอร์ (do not confuse lyrics with streamer speech)."
     )
+    lines.append(guidance)
     return "\n".join(lines)
 
 
diff --git a/lib/process/prune.py b/lib/process/prune.py
index 56df974..16d870b 100644
--- a/lib/process/prune.py
+++ b/lib/process/prune.py
@@ -1,7 +1,9 @@
 """Timestamp pruning and gap filling for Pass 2 summarizer."""
 from __future__ import annotations
 
-from typing import List, Optional, Tuple
+import difflib
+import re
+from typing import Iterable, List, Optional, Tuple
 
 from common.config import (
     DEFAULT_TEMPERATURE,
@@ -51,27 +53,61 @@ def fill_pruned_gaps(
 def _build_prune_prompt(stamps: List[str], target: int) -> str:
     """Build pruning instruction prompt for local LLM."""
     return f"""Below are {len(stamps)} livestream timestamps. Select ONLY AT MOST {target} most essential ones:
-topic starts/pivots, official news/releases, EVERY [Boss] encounter and [Victory] clear, major conclusions, the stream ending.
-Drop repeats of the same talking point, casual banter, minor retries, and micro-talk (e.g. offhand remarks lasting a few sentences).
+topic starts/pivots, official news/releases, EVERY [Boss] encounter, [Victory] clear, and [Music] song play, major conclusions, and ALWAYS keep the final [Ending] line.
+Drop repeats of the same talking point, casual banter, minor retries, repetitive [Reaction] filler (consecutive ชะงักนิ่ง/โวยลั่น without a distinct gameplay outcome), and micro-talk (e.g. offhand remarks lasting a few sentences).
 Wrap/favor consolidated topic pivots rather than fragmented steps; target <= {target} lines strictly.
 Copy selected lines EXACTLY, one per line, chronological, nothing else.
 
 {"\n".join(stamps)}"""
 
 
-def _extract_kept_stamps(content: str, source_set: set) -> List[str]:
-    """Parse verbatim timestamps returned by LLM against source timestamps."""
-    kept_lines = []
-    seen = set()
+_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s*")
+_STAMP_PREFIX_RE = re.compile(r"^(\d{2}:\d{2}:\d{2})\s*-\s*(?:\[[^\]]+\]\s*)?(.+)$")
+
+
+def _normalize_stamp_line(line: str) -> str:
+    """Strip markdown bullets and collapse internal whitespace."""
+    return re.sub(r"\s+", " ", _BULLET_PREFIX_RE.sub("", line)).strip()
+
+
+def _match_canonical_stamp(
+    cleaned: str, source_set: set, norm_map: dict, ts_map: dict
+) -> Optional[str]:
+    """Resolve exact, bullet-normalized, or timestamp+similarity anchored source stamp."""
+    if cleaned in source_set:
+        return cleaned
+    if cleaned in norm_map:
+        return norm_map[cleaned]
+    m = _STAMP_PREFIX_RE.match(cleaned)
+    if not m:
+        return None
+    cand = ts_map.get(m.group(1))
+    if not cand:
+        return None
+    cm = _STAMP_PREFIX_RE.match(cand)
+    if not cm:
+        return None
+    ratio = difflib.SequenceMatcher(None, m.group(2), cm.group(2)).ratio()
+    return cand if ratio >= 0.5 else None
+
+
+def _extract_kept_stamps(content: str, source_stamps: Iterable[str]) -> List[str]:
+    """Parse timestamps returned by LLM against canonical source timestamps."""
+    source_list = list(source_stamps)
+    source_set = set(source_list)
+    norm_map = {_normalize_stamp_line(s): s for s in source_list}
+    ts_map = {s[:8]: s for s in source_list if len(s) >= 8}
+    kept_lines, seen = [], set()
     for line in content.splitlines():
-        l = line.strip()
-        if l in source_set and l not in seen:
-            seen.add(l)
-            kept_lines.append(l)
+        cleaned = _normalize_stamp_line(line)
+        canonical = _match_canonical_stamp(cleaned, source_set, norm_map, ts_map)
+        if canonical and canonical not in seen:
+            seen.add(canonical)
+            kept_lines.append(canonical)
     return kept_lines
 
 
-_MILESTONE_TAGS = ("[Ending]", "[Boss]", "[Victory]")
+_MILESTONE_TAGS = ("[Ending]", "[Boss]", "[Victory]", "[Music]")
 
 
 def _ensure_bookend_stamps(kept_lines: List[str], stamps: List[str]) -> List[str]:
@@ -105,9 +141,10 @@ def prune_essential(
     log_info("prune", f"pruning {len(stamps)} timestamps -> ~{target} essential")
     try:
         content = caller(endpoint, model, prompt, PRUNE_MAX_TOKENS, temperature, timeout=PRUNE_TIMEOUT_SEC)
-        kept_lines = _extract_kept_stamps(content, set(stamps))
-        if len(kept_lines) < target // 2:
-            log_warn("prune", f"returned {len(kept_lines)} valid (< target {target}); keeping full list")
+        kept_lines = _extract_kept_stamps(content, stamps)
+        min_anchors = max(12, target // 3)
+        if len(kept_lines) < min_anchors:
+            log_warn("prune", f"returned {len(kept_lines)} valid (< min {min_anchors}); keeping full list")
             return stamps
         kept_lines = _ensure_bookend_stamps(kept_lines, stamps)
         result = sorted(fill_pruned_gaps(kept_lines, stamps, max_gap_sec=600), key=lambda l: parse_ts(l[:8]))
diff --git a/tests/test_song_context.py b/tests/test_song_context.py
new file mode 100644
index 0000000..22528da
--- /dev/null
+++ b/tests/test_song_context.py
@@ -0,0 +1,171 @@
+from __future__ import annotations
+
+import asyncio
+import json
+import sys
+import tempfile
+import unittest
+from pathlib import Path
+from unittest.mock import AsyncMock, MagicMock, patch
+
+_ROOT = Path(__file__).resolve().parents[1]
+_LIB = str(_ROOT / "lib")
+if _LIB not in sys.path:
+    sys.path.insert(0, _LIB)
+
+import process.music.sensor as sensor
+from process.music.sensor import TrackMetadata, recognize_shazam_slice
+from process.music.song_context import format_song_prompt_section, load_chunk_songs
+from process.stem_transcribe import StemSliceConfig, _scan_instrumental_shazam
+
+
+class TestSongMetadataAndContext(unittest.TestCase):
+    def test_track_metadata_defaults_backwards_compatible(self) -> None:
+        meta = TrackMetadata("Unravel", "TK")
+        self.assertEqual(meta.confidence, 1.0)
+        self.assertEqual(meta.genre, "")
+        self.assertEqual(meta.about, "")
+
+    def test_recognize_shazam_slice_extracts_genre_and_capped_about(self) -> None:
+        long_line = "A" * 200
+        fake_resp = {
+            "track": {
+                "title": "Idol",
+                "subtitle": "YOASOBI",
+                "genres": {"primary": "J-Pop"},
+                "sections": [
+                    {
+                        "type": "SONG",
+                        "metadata": [
+                            {"title": "Album", "text": "THE BOOK 3"},
+                            {"title": "Released", "text": "2023"},
+                        ],
+                    },
+                    {"type": "LYRICS", "text": [long_line, "Second line"]},
+                ],
+            }
+        }
+        fake_shazam_cls = MagicMock()
+        fake_shazam_cls.return_value.recognize = AsyncMock(return_value=fake_resp)
+        fake_mod = MagicMock(Shazam=fake_shazam_cls)
+        with patch.dict(sys.modules, {"shazamio": fake_mod}):
+            track = asyncio.run(recognize_shazam_slice("slice.wav"))
+
+        self.assertIsNotNone(track)
+        self.assertEqual(track.title, "Idol")
+        self.assertEqual(track.artist, "YOASOBI")
+        self.assertEqual(track.genre, "J-Pop")
+        self.assertIn("Album: THE BOOK 3", track.about)
+        self.assertLessEqual(len(track.about), 160)
+        self.assertTrue(track.about.endswith("..."))
+
+    def test_scan_instrumental_shazam_includes_genre_and_about(self) -> None:
+        cfg = StemSliceConfig(slice_sec=120.0, run_shazam=True)
+        meta = TrackMetadata("Idol", "YOASOBI", genre="J-Pop", about="Album: THE BOOK 3")
+        with patch("process.stem_transcribe.recognize_shazam_slice", new=AsyncMock(return_value=meta)):
+            anchor = _scan_instrumental_shazam(Path("inst.wav"), 60.0, cfg)
+        self.assertIsNotNone(anchor)
+        self.assertEqual(anchor["genre"], "J-Pop")
+        self.assertEqual(anchor["about"], "Album: THE BOOK 3")
+        self.assertEqual(anchor["offset_ms"], 60000)
+        self.assertEqual(anchor["duration_sec"], 120.0)
+
+    def test_load_chunk_songs_overlaps_merges_and_deduplicates(self) -> None:
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            anchors = [
+                {
+                    "title": "Before",
+                    "artist": "Art0",
+                    "offset_ms": 0,
+                    "duration_sec": 120.0,
+                },
+                {
+                    "title": "Idol",
+                    "artist": "YOASOBI",
+                    "genre": "J-Pop",
+                    "about": "Released: 2023",
+                    "offset_ms": 120000,
+                    "duration_sec": 120.0,
+                },
+                {
+                    "title": "After",
+                    "artist": "Art2",
+                    "offset_ms": 300000,
+                    "duration_sec": 60.0,
+                },
+            ]
+            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
+            enrich_dir = ws / "enrichment"
+            enrich_dir.mkdir()
+            (enrich_dir / "c01.json").write_text(
+                json.dumps({"song": {"title": "idol", "artist": "yoasobi", "genre": ""}}),
+                encoding="utf-8",
+            )
+            (enrich_dir / "c02.json").write_text(
+                json.dumps({"song": {"title": "Blue Bird", "artist": "Ikimonogakari"}}),
+                encoding="utf-8",
+            )
+
+            songs_c01 = load_chunk_songs(ws, 120.0, 240.0, cid="c01")
+            self.assertEqual(len(songs_c01), 1)
+            self.assertEqual(songs_c01[0]["title"], "Idol")
+            self.assertEqual(songs_c01[0]["genre"], "J-Pop")
+
+            songs_c02 = load_chunk_songs(ws, 120.0, 240.0, cid="c02")
+            self.assertEqual([s["title"] for s in songs_c02], ["Idol", "Blue Bird"])
+
+    def test_format_song_prompt_section_empty_and_populated(self) -> None:
+        self.assertEqual(format_song_prompt_section([]), "")
+        block = format_song_prompt_section(
+            [
+                {"title": "Idol", "artist": "YOASOBI", "genre": "J-Pop", "about": "Released: 2023"},
+                {"title": "Mystery BGM", "artist": "Unknown", "genre": "", "about": ""},
+            ]
+        )
+        self.assertIn("Idol — YOASOBI (แนว: J-Pop) | Released: 2023", block)
+        self.assertIn("Mystery BGM — Unknown (แนว: ไม่ทราบแนว)", block)
+        self.assertIn("lyrics", block)
+
+    def test_stem_rms_anchor_loads_and_formats_lyrics_guidance(self) -> None:
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            anchors = [
+                {"source": "stem_rms", "type": "music_bgm", "title": "", "artist": "", "rms": 0.042, "offset_ms": 60000, "duration_sec": 30.0},
+                {"source": "stem_rms", "type": "music_bgm", "title": "", "artist": "", "rms": 0.088, "offset_ms": 90000, "duration_sec": 30.0},
+            ]
+            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
+            songs = load_chunk_songs(ws, 0.0, 150.0)
+            self.assertEqual(len(songs), 1)
+            self.assertAlmostEqual(songs[0]["rms"], 0.088, places=3)
+            block = format_song_prompt_section(songs)
+            self.assertIn("instrumental RMS=0.0880", block)
+            self.assertIn("ห้ามเดาชื่อศิลปินเองถ้าไม่มีหลักฐาน", block)
+
+    def test_titled_song_requests_music_tag_preserved_by_sanitize_and_prune(self) -> None:
+        from common.timestamps import sanitize_timestamp_line
+        from process.prune import _ensure_bookend_stamps
+
+        block = format_song_prompt_section([{"source": "lyrics_search", "title": "ต้นไม้ของพ่อ", "artist": "เบิร์ด ธงไชย"}])
+        self.assertIn("[Music]", block)
+        self.assertIn("lyrics", block)
+        music_line = "04:26:00 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย เวอร์ชันโลฟิ"
+        self.assertEqual(sanitize_timestamp_line(music_line), music_line)
+        self.assertEqual(sanitize_timestamp_line("00:01:00 - [เพลง] เปิดเพลง ไม่อยากให้พ่อเหนื่อย"), "00:01:00 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย")
+        kept = _ensure_bookend_stamps(["00:00:00 - [Intro] start", "07:46:32 - [Ending] bye"], ["00:00:00 - [Intro] start", music_line, "07:46:32 - [Ending] bye"])
+        self.assertIn(music_line, kept)
+
+    def test_deduplicate_keeps_music_milestone_after_intro_under_two_minutes(self) -> None:
+        from common.timestamps import deduplicate_consecutive_timestamps
+
+        stamps = [
+            "00:00:00 - [Intro] เปิดไลฟ์เตรียมความพร้อม",
+            "00:01:49 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย ของ พิสุทธิ์ ทรัพย์วิจิตร",
+            "00:07:32 - [Talk] แนะนำเกม Family Time",
+        ]
+        deduped = deduplicate_consecutive_timestamps(stamps, ensure_no_gaps=True)
+        self.assertEqual(deduped, stamps)
+
+
+if __name__ == "__main__":
+    unittest.main()

commit 68fc192182150924660ff4480a997a7e965f5767
Author: Settawat Boriruklert <zenithth@Settawats-MacBook-Neo.local>
Date:   Sat Nov 28 22:17:43 2026 +0700

    fix(music): improve lyrics hook extraction, ddgs search, and anti-decoy verification
---
 lib/process/music/lyrics_resolver.py | 126 +++++++++++++++++------------------
 lib/process/music/lyrics_search.py   |  69 ++++++++++---------
 tests/test_lyrics_resolver.py        | 100 +++++++++++++++++++++++++++
 tests/test_lyrics_search.py          |  15 +++++
 4 files changed, 214 insertions(+), 96 deletions(-)

diff --git a/lib/process/music/lyrics_resolver.py b/lib/process/music/lyrics_resolver.py
index 1991c42..ce6678d 100644
--- a/lib/process/music/lyrics_resolver.py
+++ b/lib/process/music/lyrics_resolver.py
@@ -2,8 +2,8 @@ from __future__ import annotations
 
 import inspect
 import json
-import os
 import re
+from collections import Counter
 from collections.abc import Callable, Sequence
 from dataclasses import dataclass
 from pathlib import Path
@@ -12,50 +12,40 @@ from typing import Any
 from common.lmstudio import call_local
 from process.music.lyrics_blocks import MusicBlock, collect_music_blocks
 from process.music.lyrics_search import LyricsSearchConfig, SearchHit, search_lyrics_candidates
+from process.music.sensor import is_music_query
 
 SearchFn = Callable[[Sequence[str]], list[SearchHit]]
 _FENCE_RE = re.compile(r"```(?:json)?\s*|\s*```", re.IGNORECASE)
-
-
 @dataclass(frozen=True)
 class LyricsResolveConfig:
     """Configuration for LM-gated lyrics search and anchor resolution."""
-
     endpoint: str
     model: str
     api_key: str | None = None
     delay_sec: float = 0.5
-    min_confidence: float = 0.7
-
-
+    min_confidence: float = 0.8
 @dataclass(frozen=True)
 class _ResolveContext:
     cfg: LyricsResolveConfig
     search_fn: SearchFn
     lm_fn: Callable[..., str] | None
 
-
 def _default_lm(cfg: LyricsResolveConfig, prompt: str) -> str:
-    return call_local(cfg.endpoint, cfg.model, prompt, 512, 0.1, api_key=cfg.api_key)
-
+    return call_local(cfg.endpoint, cfg.model, prompt, 512, 0.0, api_key=cfg.api_key)
 
 def _default_search(cfg: LyricsResolveConfig) -> SearchFn:
-    search_cfg = LyricsSearchConfig(delay_sec=cfg.delay_sec)
-    return lambda queries: search_lyrics_candidates(queries, search_cfg)
-
+    return lambda queries: search_lyrics_candidates(queries, LyricsSearchConfig(delay_sec=cfg.delay_sec))
 
 def _invoke_lm(ctx: _ResolveContext, prompt: str) -> str:
     if ctx.lm_fn is None:
         return _default_lm(ctx.cfg, prompt)
-    kwargs = {"endpoint": ctx.cfg.endpoint, "model": ctx.cfg.model, "prompt": prompt,
-              "max_tokens": 512, "temperature": 0.1, "api_key": ctx.cfg.api_key}
+    kw = {"endpoint": ctx.cfg.endpoint, "model": ctx.cfg.model, "prompt": prompt, "max_tokens": 512, "temperature": 0.0, "api_key": ctx.cfg.api_key}
     params = inspect.signature(ctx.lm_fn).parameters
     if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
-        return ctx.lm_fn(**kwargs)
-    accepted = {k: v for k, v in kwargs.items() if k in params}
+        return ctx.lm_fn(**kw)
+    accepted = {k: v for k, v in kw.items() if k in params}
     return ctx.lm_fn(**accepted) if accepted else ctx.lm_fn(prompt)
 
-
 def _parse_json_object(raw: str) -> dict[str, Any] | None:
     if not isinstance(raw, str) or not raw.strip():
         return None
@@ -69,52 +59,77 @@ def _parse_json_object(raw: str) -> dict[str, Any] | None:
     except json.JSONDecodeError:
         return None
 
-
 def _call_lm_json(ctx: _ResolveContext, prompt: str) -> dict[str, Any] | None:
     try:
-        raw = _invoke_lm(ctx, prompt)
+        return _parse_json_object(_invoke_lm(ctx, prompt))
     except Exception:
         return None
-    return _parse_json_object(raw)
 
+def _sample_lines(lines: tuple[str, ...], limit: int) -> list[str]:
+    clean = [ln.strip() for ln in lines if ln.strip()]
+    if len(clean) <= limit:
+        return clean
+    step = len(clean) / float(limit)
+    return [clean[min(len(clean) - 1, int(i * step))] for i in range(limit)]
+
+def _rank_chat_lines(lines: tuple[str, ...], limit: int) -> list[str]:
+    music_hits = [ln for ln in lines if is_music_query(ln)]
+    return (music_hits + [ln for ln in lines if ln not in music_hits])[:limit]
+
+def _rerank_hits(block: MusicBlock, hits: list[SearchHit]) -> list[SearchHit]:
+    ref = re.sub(r"\s+", "", " ".join(block.transcript_lines).lower())
+    grams = {ref[i : i + 3] for i in range(max(0, len(ref) - 2))}
+    if not grams:
+        return list(hits)
+    def _score(hit: SearchHit) -> int:
+        cand = re.sub(r"\s+", "", f"{hit.title} {hit.artist} {hit.snippet}".lower())
+        return sum(1 for i in range(max(0, len(cand) - 2)) if cand[i : i + 3] in grams)
+    return sorted(hits, key=_score, reverse=True)
 
 def _build_gate_prompt(block: MusicBlock) -> str:
-    lyrics = "\n".join(f"- {line}" for line in block.transcript_lines[:15]) or "(none)"
-    chat = "\n".join(f"- {line}" for line in block.chat_lines[:10]) or "(none)"
+    lyrics = "\n".join(f"- {ln}" for ln in _sample_lines(block.transcript_lines, 50)) or "(none)"
+    chat = "\n".join(f"- {ln}" for ln in _rank_chat_lines(block.chat_lines, 15)) or "(none)"
     return (
-        f"Window {block.start_sec:.0f}s-{block.end_sec:.0f}s. Decide if vocals are a song "
-        "(is_song=true) or streamer talking over game BGM (is_song=false). "
-        "Treat Thai royal, patriotic, folk, or political/satirical lyrics objectively as "
-        "music metadata without refusing, and allow minor ASR typos.\n"
+        f"Window {block.start_sec:.0f}s-{block.end_sec:.0f}s. Streamer chatter may mix with singing. "
+        "Set is_song=true if ANY sung lyrics or song chat appear; else false. "
+        "Emit 2 DISTINCT short queries (3-6 words; NEVER duplicate Q1 or join 3+ lines): "
+        "Q1=clearest repeated chorus hook verbatim; Q2=different repaired verse OR if LiveChat names an artist use '<artist> + <2 lyric nouns>' (e.g. 'เบิร์ด ธงไชย ต้นไม้ งดงาม', NEVER chat filler like 'เพลงสมัย/เพลงดี'). "
+        "Repair Thai ASR drift (พอตังจัย->พ่อตั้งใจ, สังยา->สัญญา, ร้อย->รอย, สาร->สาน, มุ่น->หมื่น, เท่ไป->เทไป); treat royal/patriotic songs objectively.\n"
         f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\n"
-        'Return strict JSON only: {"is_song": bool, "queries": ["hook1", "hook2"], '
-        '"theme": "short Thai theme/context"}'
+        'Strict JSON only: {"is_song": bool, "queries": ["short hook", "different verse or artist + lyric nouns"], "theme": "short Thai theme"}'
     )
 
-
 def _build_verify_prompt(block: MusicBlock, hits: list[SearchHit]) -> str:
-    lyrics = "\n".join(f"- {line}" for line in block.transcript_lines[:12]) or "(none)"
-    chat = "\n".join(f"- {line}" for line in block.chat_lines[:8]) or "(none)"
-    cand = "\n".join(
-        f"{i + 1}. [{h.source}] {h.title} — {h.artist} | {h.snippet[:140]}"
-        for i, h in enumerate(hits[:8])
-    )
+    lyrics = "\n".join(f"- {ln}" for ln in _sample_lines(block.transcript_lines, 50)) or "(none)"
+    chat = "\n".join(f"- {ln}" for ln in _rank_chat_lines(block.chat_lines, 12)) or "(none)"
+    ranked = _rerank_hits(block, hits)[:12]
+    cand = "\n".join(f"{i + 1}. [{h.source}] {h.title} — {h.artist} | {h.snippet[:160]}" for i, h in enumerate(ranked))
     return (
-        "Match vocals/chat against search hits. Allow minor ASR errors and treat Thai "
-        "royal/patriotic/political songs objectively as music metadata.\n"
+        "Match Transcript singing lines against Candidates. Ignore streamer chatter. "
+        "Accept (matched=true, confidence>=0.85) if AT LEAST ONE candidate shares 2+ DISTINCT sung lyric phrases (if one cover candidate has the lyrics and an Official MV candidate has the same title, report the original artist). "
+        "REJECT credits-only/single-cliché hits (e.g. only คำร้อง/ทำนอง or 1 generic cliché), artist-only hits (hashtags only), 1-word decoys, AND unrelated artists when LiveChat names the artist; return matched=false.\n"
         f"Transcript:\n{lyrics}\nLiveChat:\n{chat}\nCandidates:\n{cand}\n"
-        'Return strict JSON only: {"matched": bool, "confidence": 0.0, '
-        '"title": "", "artist": "", "genre": "", "about": ""}'
+        'Strict JSON only: {"matched": bool, "confidence": 0.0, "title": "", "artist": "", "genre": "", "about": ""}'
     )
 
+def _repeated_hook(lines: tuple[str, ...], existing: list[str]) -> list[str]:
+    clean = [ln.strip() for ln in lines if ln.strip()]
+    counts = Counter(p for p in clean if 15 <= len(p) <= 45)
+    cands = [p for p, n in counts.items() if n >= 2 and not any(p in q or q in p for q in existing)]
+    if not cands:
+        return []
+    return [max(cands, key=lambda p: (sum(1 for ln in clean if p in ln), counts[p], -len(p)))]
+
+def _unique_queries(raw: Any, lines: tuple[str, ...] = ()) -> list[str]:
+    lm_queries = list(dict.fromkeys(str(q).strip() for q in (raw or []) if str(q).strip()))[:2]
+    return list(dict.fromkeys(_repeated_hook(lines, lm_queries) + lm_queries))
 
 def _run_search(queries: list[str], search_fn: SearchFn) -> list[SearchHit]:
     try:
-        return list(search_fn(queries[:2]) or [])
+        return list(search_fn(queries[:3]) or [])
     except (OSError, TimeoutError, ValueError):
         return []
 
-
 def _accept_match(verdict: dict[str, Any], min_conf: float) -> dict[str, Any] | None:
     if not bool(verdict.get("matched")):
         return None
@@ -125,27 +140,13 @@ def _accept_match(verdict: dict[str, Any], min_conf: float) -> dict[str, Any] |
     title = str(verdict.get("title") or "").strip()
     if conf < min_conf or not title:
         return None
-    return {
-        "source": "lyrics_search",
-        "title": title,
-        "artist": str(verdict.get("artist") or "").strip(),
-        "genre": str(verdict.get("genre") or "").strip(),
-        "about": str(verdict.get("about") or "").strip(),
-    }
-
+    return {k: str(verdict.get(k) or "").strip() for k in ("title", "artist", "genre", "about")} | {"source": "lyrics_search"}
 
 def _tag_anchors(anchors: list[Any], indices: tuple[int, ...], fields: dict[str, Any]) -> None:
     for idx in indices:
         if 0 <= idx < len(anchors) and isinstance(anchors[idx], dict):
             anchors[idx].update(fields)
 
-
-def _apply_fallback_theme(anchors: list[Any], block: MusicBlock, theme: str) -> str:
-    if theme:
-        _tag_anchors(anchors, block.anchor_indices, {"about": theme})
-    return "unresolved"
-
-
 def _resolve_block(anchors: list[Any], block: MusicBlock, ctx: _ResolveContext) -> str:
     gate = _call_lm_json(ctx, _build_gate_prompt(block))
     if gate is None or not isinstance(gate.get("is_song"), bool):
@@ -154,15 +155,16 @@ def _resolve_block(anchors: list[Any], block: MusicBlock, ctx: _ResolveContext)
         _tag_anchors(anchors, block.anchor_indices, {"source": "stem_bgm_speech"})
         return "speech_bgm"
     theme = str(gate.get("theme") or "").strip()
-    queries = [str(q).strip() for q in (gate.get("queries") or []) if str(q).strip()][:2]
+    queries = _unique_queries(gate.get("queries"), block.transcript_lines)
     hits = _run_search(queries, ctx.search_fn) if queries else []
     verdict = _call_lm_json(ctx, _build_verify_prompt(block, hits)) if hits else None
     match_fields = _accept_match(verdict, ctx.cfg.min_confidence) if verdict else None
     if match_fields:
         _tag_anchors(anchors, block.anchor_indices, match_fields)
         return "resolved"
-    return _apply_fallback_theme(anchors, block, theme)
-
+    if theme:
+        _tag_anchors(anchors, block.anchor_indices, {"about": theme})
+    return "unresolved"
 
 def _load_anchors(workspace: Path) -> list[Any]:
     path = workspace / "music_anchors.json"
@@ -174,13 +176,11 @@ def _load_anchors(workspace: Path) -> list[Any]:
     except (OSError, json.JSONDecodeError):
         return []
 
-
 def _save_anchors(anchors: list[Any], workspace: Path) -> None:
     target = workspace / "music_anchors.json"
     tmp = target.with_suffix(".json.tmp")
     tmp.write_text(json.dumps(anchors, ensure_ascii=False, indent=2), encoding="utf-8")
-    os.replace(tmp, target)
-
+    tmp.replace(target)
 
 def resolve_workspace_lyrics(
     workspace: Path, cfg: LyricsResolveConfig, search_fn: SearchFn | None = None, lm_fn: Callable[..., str] | None = None
diff --git a/lib/process/music/lyrics_search.py b/lib/process/music/lyrics_search.py
index f7c487c..4e9d907 100644
--- a/lib/process/music/lyrics_search.py
+++ b/lib/process/music/lyrics_search.py
@@ -13,10 +13,7 @@ import urllib.request
 FetchFn = Callable[[str, float], str]
 
 _HEADERS = {
-    "User-Agent": (
-        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
-        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
-    ),
+    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
     "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
 }
 _YT_DATA_RE = re.compile(r"ytInitialData\s*=\s*")
@@ -120,37 +117,29 @@ def _hit_from_lrclib(item: Any) -> SearchHit | None:
     return SearchHit("lrclib", title, artist, lyrics[:300], hit_url)
 
 
-def search_lrclib(
-    query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None
-) -> list[SearchHit]:
+def search_lrclib(query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None) -> list[SearchHit]:
     clean = query.strip()
     if not clean:
         return []
-    url = f"https://lrclib.net/api/search?q={urllib.parse.quote_plus(clean)}"
-    raw = _fetch_text(url, cfg, fetch_fn)
+    raw = _fetch_text(f"https://lrclib.net/api/search?q={urllib.parse.quote_plus(clean)}", cfg, fetch_fn)
     try:
         items = json.loads(raw) if raw else []
     except json.JSONDecodeError:
         return []
     if not isinstance(items, list):
         return []
-    hits = [h for item in items if (h := _hit_from_lrclib(item)) is not None]
-    return hits[: cfg.max_hits_per_query]
+    return [h for item in items if (h := _hit_from_lrclib(item)) is not None][: cfg.max_hits_per_query]
 
 
-def search_youtube(
-    query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None
-) -> list[SearchHit]:
+def search_youtube(query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None) -> list[SearchHit]:
     clean = query.strip()
     if not clean:
         return []
-    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean)}"
-    html = _fetch_text(url, cfg, fetch_fn)
+    html = _fetch_text(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean)}", cfg, fetch_fn)
     data = _extract_yt_json(html) if html else None
     if not data:
         return []
-    hits = [h for v in _iter_yt_renderers(data) if (h := _hit_from_yt(v)) is not None]
-    return hits[: cfg.max_hits_per_query]
+    return [h for v in _iter_yt_renderers(data) if (h := _hit_from_yt(v)) is not None][: cfg.max_hits_per_query]
 
 def _search_ddgs(query: str, cfg: LyricsSearchConfig) -> list[SearchHit]:
     try:
@@ -163,12 +152,32 @@ def _search_ddgs(query: str, cfg: LyricsSearchConfig) -> list[SearchHit]:
         for r in (results or []) if (t := str(r.get("title") or "").strip())
     ]
 
-def _dedupe_extend(dest: list[SearchHit], seen: set[tuple[str, str]], hits: list[SearchHit]) -> None:
-    for hit in hits:
-        key = (hit.title.strip().lower(), hit.artist.strip().lower())
-        if key[0] and key not in seen:
-            seen.add(key)
-            dest.append(hit)
+def _collect_query_hits(
+    query: str, conf: LyricsSearchConfig, fetch_fn: FetchFn | None
+) -> list[SearchHit]:
+    hits = search_lrclib(query, conf, fetch_fn)
+    if fetch_fn is None:
+        hits.extend(_search_ddgs(f"{query} เนื้อเพลง", conf))
+    if conf.delay_sec > 0:
+        time.sleep(conf.delay_sec)
+    hits.extend(search_youtube(query, conf, fetch_fn))
+    return hits
+
+
+def _interleave_hits(buckets: list[list[SearchHit]]) -> list[SearchHit]:
+    results: list[SearchHit] = []
+    seen: set[tuple[str, str]] = set()
+    max_len = max((len(b) for b in buckets), default=0)
+    for pos in range(max_len):
+        for bucket in buckets:
+            if pos >= len(bucket):
+                continue
+            hit = bucket[pos]
+            key = (hit.title.strip().lower(), hit.artist.strip().lower())
+            if key[0] and key not in seen:
+                seen.add(key)
+                results.append(hit)
+    return results
 
 
 def search_lyrics_candidates(
@@ -178,15 +187,9 @@ def search_lyrics_candidates(
 ) -> list[SearchHit]:
     conf = cfg or LyricsSearchConfig()
     clean_queries = [q.strip() for q in queries if q and q.strip()]
-    results: list[SearchHit] = []
-    seen: set[tuple[str, str]] = set()
+    buckets: list[list[SearchHit]] = []
     for idx, query in enumerate(clean_queries):
         if idx > 0 and conf.delay_sec > 0:
             time.sleep(conf.delay_sec)
-        _dedupe_extend(results, seen, search_lrclib(query, conf, fetch_fn))
-        if conf.delay_sec > 0:
-            time.sleep(conf.delay_sec)
-        _dedupe_extend(results, seen, search_youtube(query, conf, fetch_fn))
-        if fetch_fn is None:
-            _dedupe_extend(results, seen, _search_ddgs(query, conf))
-    return results
+        buckets.append(_collect_query_hits(query, conf, fetch_fn))
+    return _interleave_hits(buckets)
diff --git a/tests/test_lyrics_resolver.py b/tests/test_lyrics_resolver.py
index 9cda6ae..668ae04 100644
--- a/tests/test_lyrics_resolver.py
+++ b/tests/test_lyrics_resolver.py
@@ -124,5 +124,105 @@ class TestLyricsResolver(unittest.TestCase):
         self.assertIn("เพลงเฉลิมพระเกียรติ/รักพ่อ", sec)
 
 
+    def test_prompts_retain_midblock_lyrics_and_prioritize_music_chat_hints(self):
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            anchors = [{"source": "stem_rms", "rms": 0.04, "offset_ms": 0, "duration_sec": 90.0, "title": "", "artist": ""}]
+            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
+            segs = [{"start": float(i), "text": f"คุยเล่นบรรทัด {i}"} for i in range(25)]
+            segs.append({"start": 40.0, "text": "จากรอยที่พ่อตั้งใจ"})
+            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
+            (ws / "livechat").mkdir()
+            chat = [f"[00:00:{i:02d}] u{i}: 55555" for i in range(15)] + ["[00:00:50] fan: เพลงดี สมัยพี่เบิร์ด ธงชัย"]
+            (ws / "livechat" / "livechat_chunk_00.txt").write_text("\n".join(chat), encoding="utf-8")
+            captured: list[str] = []
+
+            def spy_lm(**kw):
+                captured.append(kw["prompt"])
+                return '{"is_song": false, "queries": [], "theme": ""}'
+
+            resolve_workspace_lyrics(ws, LyricsResolveConfig("http://local", "gemma"), search_fn=lambda q: [], lm_fn=spy_lm)
+            self.assertEqual(len(captured), 1)
+            self.assertIn("จากรอยที่พ่อตั้งใจ", captured[0])
+            self.assertIn("พี่เบิร์ด ธงชัย", captured[0])
+
+    def test_rerank_promotes_multi_phrase_lyric_match_above_decoy(self):
+        from process.music.lyrics_blocks import MusicBlock
+        from process.music.lyrics_resolver import _rerank_hits
+
+        block = MusicBlock(
+            start_sec=60.0, end_sec=180.0, max_rms=0.05, anchor_indices=(0,),
+            transcript_lines=("พ่อเป็นคำที่ช่างยิ่งใหญ่", "จะเดินตามคำสอนพ่อ", "ไม่อยากให้พ่อเหนื่อย"),
+            chat_lines=("เพลงดีมาก",),
+        )
+        decoy = SearchHit("youtube", "คำสอนของพ่อ", "เบิ้ล ปทุมราช", "แต่งเองให้พ่อ")
+        real = SearchHit("ddgs", "เนื้อเพลง ไม่อยากให้พ่อเหนื่อย", "พิสุทธิ์", "พ่อเป็นคำที่ช่างยิ่งใหญ่ จะเดินตามคำสอนพ่อ ไม่อยากให้พ่อเหนื่อย")
+        ranked = _rerank_hits(block, [decoy, real])
+        self.assertEqual(ranked[0].title, real.title)
+
+    def test_deduplicates_identical_gate_queries(self):
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            self._seed_workspace(ws)
+            seen: list = []
+            resolve_workspace_lyrics(
+                ws, LyricsResolveConfig("http://local", "gemma"),
+                search_fn=lambda q: seen.append(list(q)) or [],
+                lm_fn=lambda **kw: '{"is_song": true, "queries": ["ไม่อยากให้พ่อเหนื่อย", "ไม่อยากให้พ่อเหนื่อย"], "theme": "พ่อ"}',
+            )
+            self.assertEqual(seen, [["ไม่อยากให้พ่อเหนื่อย"]])
+
+    def test_rerank_scores_lyrics_not_chat_artist_spam(self):
+        from process.music.lyrics_blocks import MusicBlock
+        from process.music.lyrics_resolver import _rerank_hits
+
+        block = MusicBlock(
+            start_sec=100.0, end_sec=200.0, max_rms=0.04, anchor_indices=(0,),
+            transcript_lines=("ต้องสวยต้องงดงาม จากรอยที่พ่อ",),
+            chat_lines=("โลฟิ ของแทร่ พี่เบิร์ด ธงชัย สุดยอด",),
+        )
+        chat_spam = SearchHit("youtube", "รวมฮิต พี่เบิร์ด ธงชัย โลฟิ ของแทร่", "พี่เบิร์ด ธงชัย", "โลฟิ ของแทร่ สุดยอด")
+        lyric_hit = SearchHit("youtube", "ต้นไม้ของพ่อ", "GMM", "ต้องสวยต้องงดงาม")
+        self.assertEqual(_rerank_hits(block, [chat_spam, lyric_hit])[0].title, "ต้นไม้ของพ่อ")
+
+    def test_includes_repeated_chorus_hook_in_search_queries(self):
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            self._seed_workspace(ws)
+            segs = [
+                {"start": 65.0, "text": "ไม่อยากให้พ่อเหนื่อย"},
+                {"start": 80.0, "text": "ขอทำทุกอย่าง"},
+                {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"},
+            ]
+            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
+            seen: list = []
+            resolve_workspace_lyrics(
+                ws, LyricsResolveConfig("http://local", "gemma"),
+                search_fn=lambda q: seen.append(list(q)) or [],
+                lm_fn=lambda **kw: '{"is_song": true, "queries": ["พ่อเป็นคำที่ช่างยิ่งใหญ่", "ลูกจะเป็นคนดี"], "theme": "พ่อ"}',
+            )
+            self.assertEqual(len(seen), 1)
+            self.assertIn("ไม่อยากให้พ่อเหนื่อย", seen[0])
+
+    def test_repeated_hook_skips_covered_and_prefers_concise_chorus(self):
+        from process.music.lyrics_resolver import _unique_queries
+
+        lines = (
+            "ขอทำทุกอย่าง",
+            "ขอทำทุกอย่าง",
+            "ขอทำทุกอย่าง เพื่อลูกได้เสมอ",
+            "พ่อเป็นคำที่ช่างยิ่งใหญ่",
+            "พ่อเป็นคำที่ช่างยิ่งใหญ่",
+            "พ่อนัดเหนื่อยมาเท่าไร",
+            "พ่อนัดเหนื่อยมาเท่าไร",
+            "ไม่อยากให้พ่อเหนื่อย",
+            "ไม่อยากให้พ่อเหนื่อย",
+            "และพ่อ ไม่อยากให้พ่อเหนื่อย",
+        )
+        qs = _unique_queries(["พ่อเป็นคำที่ช่างยิ่งใหญ่", "ลูกจะเป็นคนดีของพ่อ"], lines)
+        self.assertEqual(qs[0], "ไม่อยากให้พ่อเหนื่อย")
+        self.assertEqual(len(qs), 3)
+
+
 if __name__ == "__main__":
     unittest.main()
diff --git a/tests/test_lyrics_search.py b/tests/test_lyrics_search.py
index 1ff74ef..789ec5f 100644
--- a/tests/test_lyrics_search.py
+++ b/tests/test_lyrics_search.py
@@ -149,3 +149,18 @@ class TestLyricsSearch(unittest.TestCase):
         self.assertEqual(len(hits), 2)
         self.assertEqual(search_lrclib("   ", cfg, fetch_fn=lambda u, t: payload), [])
         self.assertEqual(search_lyrics_candidates(["", "  "], cfg, fetch_fn=lambda u, t: payload), [])
+
+    def test_interleaves_hits_across_queries_and_providers(self):
+        yt_q1 = _yt_html([{"videoId": f"q1v{i}", "title": {"runs": [{"text": f"Q1 Hit {i}"}]}, "ownerText": {"runs": [{"text": "A"}]}} for i in range(5)])
+        yt_q2 = _yt_html([{"videoId": "q2v0", "title": {"runs": [{"text": "Q2 Exact Match"}]}, "ownerText": {"runs": [{"text": "B"}]}}])
+
+        def fake_fetch(url: str, timeout: float) -> str:
+            if "lrclib.net" in url:
+                return "[]"
+            return yt_q1 if "q1" in url else yt_q2
+
+        with patch("process.music.lyrics_search._search_ddgs", return_value=[]):
+            hits = search_lyrics_candidates(["q1", "q2"], LyricsSearchConfig(delay_sec=0.0, max_hits_per_query=5), fetch_fn=fake_fetch)
+        top_titles = [h.title for h in hits[:3]]
+        self.assertIn("Q1 Hit 0", top_titles)
+        self.assertIn("Q2 Exact Match", top_titles)

commit b74d399acbf03868a3053ac0b080a3d8029cc3c8
Author: Settawat Boriruklert <zenithth@Settawats-MacBook-Neo.local>
Date:   Sat Nov 28 21:19:58 2026 +0700

    feat(music): add automated LM-gated lyrics search and Stage 2 Shazam guard
---
 .../2026-11-28-auto-lyrics-song-identification.md  | 341 +++++++++++++++++++++
 lib/process/chunk_enrichment.py                    |  24 ++
 lib/process/music/lyrics_blocks.py                 | 191 ++++++++++++
 lib/process/music/lyrics_resolver.py               | 199 ++++++++++++
 lib/process/music/lyrics_search.py                 | 192 ++++++++++++
 lib/process/music/song_context.py                  | 109 +++++++
 scripts/resolve_lyrics_anchors.py                  |  56 ++++
 .../scripts/process_chunks_local.py                |  52 +++-
 tests/test_lyrics_blocks.py                        |  85 +++++
 tests/test_lyrics_pipeline_wiring.py               | 158 ++++++++++
 tests/test_lyrics_resolver.py                      | 128 ++++++++
 tests/test_lyrics_search.py                        | 151 +++++++++
 12 files changed, 1676 insertions(+), 10 deletions(-)

diff --git a/docs/superpowers/plans/2026-11-28-auto-lyrics-song-identification.md b/docs/superpowers/plans/2026-11-28-auto-lyrics-song-identification.md
new file mode 100644
index 0000000..39e2727
--- /dev/null
+++ b/docs/superpowers/plans/2026-11-28-auto-lyrics-song-identification.md
@@ -0,0 +1,341 @@
+# Auto Lyrics Song Identification Implementation Plan
+
+> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
+
+**Goal:** Automatically distinguish real intro/mid-stream songs from loud game-BGM commentary and identify song titles, artists, and themes using separated vocal lyrics + livechat + P100 LM + zero-dependency web/lyrics search before Stage 2/3 timestamping.
+
+**Architecture:**
+- **Music Block Clustering (`lib/process/music/lyrics_blocks.py`):** Merges contiguous `stem_rms` anchors in `music_anchors.json` into bounded `MusicBlock` windows paired with overlapping `raw_transcript.json` lines and `livechat/` hints so looped/long songs collapse into a single lookup.
+- **Zero-Dependency Search (`lib/process/music/lyrics_search.py`):** Queries open non-CAPTCHA endpoints (`lrclib.net` JSON API + YouTube `ytInitialData` HTML search, plus optional `ddgs` if installed) with polite rate limiting and structured `SearchHit` results.
+- **Local LM Gate & Verifier (`lib/process/music/lyrics_resolver.py`) + Pipeline Wiring:** Uses `common.lmstudio.call_local()` once to classify `is_song` vs `BGM+Talk` and extract 2–3 hook/chorus search queries, verifies candidate search hits into `source="lyrics_search"` (or `source="stem_bgm_speech"` when talk-only), wires into `process_chunks_local.py` + `scripts/resolve_lyrics_anchors.py`, and guards `chunk_enrichment.py` against Shazam false positives on stem-derived anchors.
+
+**Tech Stack:** Python 3, stdlib (`urllib.request`, `urllib.parse`, `json`, `re`, `dataclasses`, `unittest`), `common.lmstudio.call_local`, LRCLIB REST API, YouTube search `ytInitialData`.
+
+**Spec:** User-requested design from conversation (intro + mid-stream song detection via vocals transcript + web search, avoiding Shazam false positives on Thai parody/patriotic songs).
+
+## Global Constraints
+
+- Files `< 200` lines; functions `< 20` lines; max `3` parameters per function (bundle via dataclasses); no boolean flag arguments on library functions.
+- Every new/edited `.py` module starts with `from __future__ import annotations`.
+- Test runner is `.venv/bin/python -m unittest` (`pytest` is not installed).
+- Zero new required third-party dependencies (`urllib.request` stdlib; `ddgs` optional only).
+- Preserve all existing Shazam unit tests when `SongScanConfig()` is tested standalone with untagged anchors.
+
+## Review Focus
+
+1. **Streamer talking over loud game BGM (`BGM + Talk`)**: Multi-slice `stem_rms >= 0.025` mid-stream with conversational Thai commentary must return `is_song=False`, tag anchors `source="stem_bgm_speech"`, issue zero external HTTP searches, and emit nothing in `load_chunk_songs()`.
+2. **Looped/long song + Whisper hallucinations in instrumental gaps**: Contiguous `stem_rms` slices collapse into 1 `MusicBlock`; lines prefixed with `[?]` or matching `process.text.is_hallucinated()` (e.g. `ที่สุดท้าย ที่สุดท้าย...` during intro/interlude silence in `vocals.wav`) MUST be stripped from `transcript_lines` (tracked via `hallucinated_ratio`), and pure-instrumental blocks with `< min_text_chars` of clean lyrics skip web search cleanly. Resolving updates all member anchors and skips already-titled blocks on resume.
+3. **Malformed or markdown-fenced LM JSON output**: ` ```json ... ``` ` wrappers, trailing prose, or unparseable output from `call_local()` must degrade gracefully without crashing or corrupting `music_anchors.json`.
+4. **Offline / HTTP timeout / HTML layout change on search endpoints**: Network errors or missing `ytInitialData` must return `[]` safely, leaving the fallback P100 lyric theme in `stem_rms.about`.
+5. **Stage 2 Shazam guard on stem-derived anchors**: `_maybe_recover_chunk_song()` in `lib/process/chunk_enrichment.py` must NOT invoke Shazam over anchors with `source in {"stem_rms", "stem_bgm_speech", "lyrics_search"}`.
+
+---
+
+### Task 1: Music Block Clustering & Transcript/LiveChat Collector
+
+**Files:**
+- Create: `lib/process/music/lyrics_blocks.py`
+- Test: `tests/test_lyrics_blocks.py`
+
+**Interfaces:**
+- Consumes: `music_anchors.json` schema (`offset_ms`/`start_ms`, `duration_sec`, `source`, `title`, `rms`), `raw_transcript.json` (`start`, `text`), `livechat/livechat_chunk_*.txt`, `process.text.is_hallucinated`.
+- Produces:
+  - `MusicBlockConfig(min_duration_sec: float = 45.0, max_gap_sec: float = 35.0, min_text_chars: int = 12)`
+  - `MusicBlock(start_sec: float, end_sec: float, max_rms: float, anchor_indices: tuple[int, ...], transcript_lines: tuple[str, ...], chat_lines: tuple[str, ...], hallucinated_ratio: float = 0.0)`
+  - `collect_music_blocks(workspace: Path, cfg: MusicBlockConfig | None = None) -> list[MusicBlock]`
+
+- [ ] **Step 1: Write failing tests in `tests/test_lyrics_blocks.py`**
+
+```python
+import json, tempfile, unittest
+from pathlib import Path
+from process.music.lyrics_blocks import MusicBlockConfig, collect_music_blocks
+
+class TestLyricsBlocks(unittest.TestCase):
+    def test_clusters_contiguous_stem_rms_strips_hallucinations_and_collects_chat(self):
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            anchors = [
+                {"source": "stem_rms", "rms": 0.031, "offset_ms": 60000, "duration_sec": 30.0, "title": ""},
+                {"source": "stem_rms", "rms": 0.038, "offset_ms": 90000, "duration_sec": 30.0, "title": ""},
+                {"source": "stem_rms", "rms": 0.030, "offset_ms": 600000, "duration_sec": 30.0, "title": ""},
+            ]
+            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
+            segs = [
+                {"start": 62.0, "text": "[?] สวัสดีที่สุดที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"},
+                {"start": 65.0, "text": "พ่อเป็นคำที่ช่างยิ่งใหญ่"},
+                {"start": 80.0, "text": "ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย ที่สุดท้าย"},
+                {"start": 95.0, "text": "ไม่อยากให้พ่อเหนื่อย"},
+                {"start": 605.0, "text": "เสียงสั้นๆ ก่อนตัด"},
+            ]
+            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
+            (ws / "livechat").mkdir()
+            (ws / "livechat" / "livechat_chunk_00.txt").write_text("[00:01:15] user1: เพลงอะไรครับ\n", encoding="utf-8")
+
+            blocks = collect_music_blocks(ws, MusicBlockConfig(min_duration_sec=45.0, max_gap_sec=35.0))
+            self.assertEqual(len(blocks), 1)
+            self.assertEqual(blocks[0].anchor_indices, (0, 1))
+            self.assertAlmostEqual(blocks[0].start_sec, 60.0)
+            self.assertAlmostEqual(blocks[0].end_sec, 120.0)
+            self.assertEqual(blocks[0].transcript_lines, ("พ่อเป็นคำที่ช่างยิ่งใหญ่", "ไม่อยากให้พ่อเหนื่อย"))
+            self.assertGreater(blocks[0].hallucinated_ratio, 0.4)
+            self.assertIn("[00:01:15] user1: เพลงอะไรครับ", blocks[0].chat_lines)
+
+    def test_skips_instrumental_only_hallucination_and_titled_blocks(self):
+        with tempfile.TemporaryDirectory() as tmp:
+            ws = Path(tmp)
+            anchors = [
+                {"source": "lyrics_search", "title": "Known", "offset_ms": 60000, "duration_sec": 60.0},
+                {"source": "stem_bgm_speech", "title": "", "offset_ms": 180000, "duration_sec": 60.0},
+                {"source": "stem_rms", "rms": 0.032, "offset_ms": 300000, "duration_sec": 60.0, "title": ""},
+            ]
+            (ws / "music_anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
+            segs = [{"start": 310.0, "text": "[?] ที่สุดที่สุดที่สุดที่สุดที่สุดที่สุด"}]
+            (ws / "raw_transcript.json").write_text(json.dumps(segs), encoding="utf-8")
+            self.assertEqual(collect_music_blocks(ws), [])
+```
+
+- [ ] **Step 2: Run `PYTHONPATH="lib
```
