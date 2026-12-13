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
