from __future__ import annotations

import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from process.music.lyrics_search import (
    LyricsSearchConfig,
    SearchHit,
    search_lrclib,
    search_lyrics_candidates,
    search_youtube,
)


def _yt_html(videos: list[dict]) -> str:
    items = [{"videoRenderer": v} for v in videos]
    yt_obj = {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [{"itemSectionRenderer": {"contents": items}}]
                    }
                }
            }
        }
    }
    return f"<html><script>var ytInitialData = {json.dumps(yt_obj)};</script></html>"


class TestLyricsSearch(unittest.TestCase):
    def test_parse_lrclib_json_hits(self):
        payload = json.dumps([
            {
                "trackName": "ไม่อยากให้พ่อเหนื่อย",
                "artistName": "พิสุทธิ์",
                "plainLyrics": "พ่อเป็นคำที่ช่างยิ่งใหญ่\nจะเดินตามคำสอนพ่อ",
            }
        ])
        hits = search_lrclib(
            "พ่อเป็นคำที่ช่างยิ่งใหญ่",
            LyricsSearchConfig(delay_sec=0.0),
            fetch_fn=lambda url, t: payload,
        )
        self.assertEqual(len(hits), 1)
        self.assertIsInstance(hits[0], SearchHit)
        self.assertEqual(hits[0].source, "lrclib")
        self.assertEqual(hits[0].title, "ไม่อยากให้พ่อเหนื่อย")
        self.assertEqual(hits[0].artist, "พิสุทธิ์")
        self.assertIn("จะเดินตามคำสอนพ่อ", hits[0].snippet)

    def test_parse_youtube_yt_initial_data_and_handle_malformed_html(self):
        html = _yt_html([
            {
                "videoId": "vid123",
                "title": {"runs": [{"text": "MV ไม่อยากให้พ่อเหนื่อย"}]},
                "ownerText": {"runs": [{"text": "สุริยันต์"}]},
                "detailedMetadataSnippets": [
                    {"snippetText": {"runs": [{"text": "จะเดินตามคำสอนพ่อ"}]}}
                ],
            }
        ])
        hits = search_youtube(
            "ไม่อยากให้พ่อเหนื่อย",
            LyricsSearchConfig(delay_sec=0.0),
            fetch_fn=lambda url, t: html,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].source, "youtube")
        self.assertEqual(hits[0].title, "MV ไม่อยากให้พ่อเหนื่อย")
        self.assertEqual(hits[0].artist, "สุริยันต์")
        self.assertEqual(hits[0].url, "https://www.youtube.com/watch?v=vid123")
        self.assertEqual(
            search_youtube("x", LyricsSearchConfig(delay_sec=0.0), fetch_fn=lambda u, t: "<html>no data</html>"),
            [],
        )
        self.assertEqual(
            search_youtube(
                "x",
                LyricsSearchConfig(delay_sec=0.0),
                fetch_fn=lambda u, t: "<html><script>var ytInitialData = {bad json;</script></html>",
            ),
            [],
        )

    def test_network_and_decode_failures_return_empty_without_raising(self):
        def boom_url(url, timeout):
            raise URLError("offline")

        def boom_timeout(url, timeout):
            raise TimeoutError("timed out")

        def boom_http(url, timeout):
            raise HTTPError(url, 503, "Service Unavailable", {}, None)

        cfg = LyricsSearchConfig(delay_sec=0.0)
        self.assertEqual(search_lyrics_candidates(["ไม่อยากให้พ่อเหนื่อย"], cfg, fetch_fn=boom_url), [])
        self.assertEqual(search_lrclib("q", cfg, fetch_fn=boom_timeout), [])
        self.assertEqual(search_youtube("q", cfg, fetch_fn=boom_http), [])
        self.assertEqual(search_lrclib("q", cfg, fetch_fn=lambda u, t: "{not-json"), [])

    def test_deduplicates_hits_and_sleeps_between_queries(self):
        lrclib_payload = json.dumps([
            {"trackName": " Song Title ", "artistName": "Artist A", "plainLyrics": "line 1"},
            {"trackName": "song title", "artistName": "artist a", "plainLyrics": "dup"},
        ])
        yt_html = _yt_html([
            {
                "videoId": "v1",
                "title": {"runs": [{"text": "song title"}]},
                "ownerText": {"runs": [{"text": "Artist A"}]},
            },
            {
                "videoId": "v2",
                "title": {"runs": [{"text": "Another Song"}]},
                "ownerText": {"runs": [{"text": "Artist B"}]},
            },
        ])

        def fake_fetch(url: str, timeout: float) -> str:
            return lrclib_payload if "lrclib.net" in url else yt_html

        sleeps: list[float] = []
        with patch("process.music.lyrics_search.time.sleep", side_effect=sleeps.append), patch(
            "process.music.lyrics_search._search_ddgs", return_value=[]
        ):
            hits = search_lyrics_candidates(
                ["query one", "query two"],
                LyricsSearchConfig(delay_sec=0.25, max_hits_per_query=5),
                fetch_fn=fake_fetch,
            )

        self.assertEqual([(h.title.strip().lower(), h.artist.strip().lower()) for h in hits], [
            ("song title", "artist a"),
            ("another song", "artist b"),
        ])
        self.assertGreaterEqual(len(sleeps), 1)
        self.assertTrue(all(s == 0.25 for s in sleeps))

    def test_skips_blank_queries_and_caps_hits_per_query(self):
        payload = json.dumps([
            {"trackName": f"Track {i}", "artistName": "A", "plainLyrics": "txt"}
            for i in range(6)
        ])
        cfg = LyricsSearchConfig(delay_sec=0.0, max_hits_per_query=2)
        hits = search_lrclib("valid", cfg, fetch_fn=lambda u, t: payload)
        self.assertEqual(len(hits), 2)
        self.assertEqual(search_lrclib("   ", cfg, fetch_fn=lambda u, t: payload), [])
        self.assertEqual(search_lyrics_candidates(["", "  "], cfg, fetch_fn=lambda u, t: payload), [])

    def test_interleaves_hits_across_queries_and_providers(self):
        yt_q1 = _yt_html([{"videoId": f"q1v{i}", "title": {"runs": [{"text": f"Q1 Hit {i}"}]}, "ownerText": {"runs": [{"text": "A"}]}} for i in range(5)])
        yt_q2 = _yt_html([{"videoId": "q2v0", "title": {"runs": [{"text": "Q2 Exact Match"}]}, "ownerText": {"runs": [{"text": "B"}]}}])

        def fake_fetch(url: str, timeout: float) -> str:
            if "lrclib.net" in url:
                return "[]"
            return yt_q1 if "q1" in url else yt_q2

        with patch("process.music.lyrics_search._search_ddgs", return_value=[]):
            hits = search_lyrics_candidates(["q1", "q2"], LyricsSearchConfig(delay_sec=0.0, max_hits_per_query=5), fetch_fn=fake_fetch)
        top_titles = [h.title for h in hits[:3]]
        self.assertIn("Q1 Hit 0", top_titles)
        self.assertIn("Q2 Exact Match", top_titles)
