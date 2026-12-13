from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import json
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
import urllib.parse
import urllib.request

FetchFn = Callable[[str, float], str]

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
}
_YT_DATA_RE = re.compile(r"ytInitialData\s*=\s*")


@dataclass(frozen=True)
class SearchHit:
    source: str
    title: str
    artist: str
    snippet: str
    url: str = ""


@dataclass(frozen=True)
class LyricsSearchConfig:
    timeout_sec: float = 8.0
    delay_sec: float = 0.5
    max_hits_per_query: int = 5


def _default_fetch(url: str, timeout: float) -> str:
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_text(url: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None) -> str:
    reader = fetch_fn or _default_fetch
    try:
        return reader(url, cfg.timeout_sec) or ""
    except HTTPError as exc:
        exc.close()
        return ""
    except (OSError, URLError, TimeoutError, ValueError):
        return ""


def _yt_text(node: Any) -> str:
    if isinstance(node, str):
        return node.strip()
    if not isinstance(node, dict):
        return ""
    if "simpleText" in node:
        return str(node["simpleText"]).strip()
    runs = node.get("runs")
    if isinstance(runs, list):
        return "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict)).strip()
    return ""


def _extract_yt_json(html: str) -> dict[str, Any] | None:
    match = _YT_DATA_RE.search(html)
    if not match:
        return None
    brace_idx = html.find("{", match.end())
    if brace_idx < 0:
        return None
    try:
        parsed, _ = json.JSONDecoder().raw_decode(html, brace_idx)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _iter_yt_renderers(data: dict[str, Any]) -> list[dict[str, Any]]:
    contents = data.get("contents", {}).get("twoColumnSearchResultsRenderer", {})
    sections = contents.get("primaryContents", {}).get("sectionListRenderer", {}).get("contents", [])
    videos: list[dict[str, Any]] = []
    for section in sections if isinstance(sections, list) else []:
        items = section.get("itemSectionRenderer", {}).get("contents", [])
        for entry in items if isinstance(items, list) else []:
            video = entry.get("videoRenderer") if isinstance(entry, dict) else None
            if isinstance(video, dict):
                videos.append(video)
    return videos


def _hit_from_yt(video: dict[str, Any]) -> SearchHit | None:
    title = _yt_text(video.get("title"))
    if not title:
        return None
    artist = _yt_text(video.get("ownerText") or video.get("longBylineText"))
    snippets = video.get("detailedMetadataSnippets")
    first = snippets[0].get("snippetText") if isinstance(snippets, list) and snippets else None
    snippet = _yt_text(first or video.get("descriptionSnippet"))
    vid = str(video.get("videoId", "") or "").strip()
    url = f"https://www.youtube.com/watch?v={vid}" if vid else ""
    return SearchHit("youtube", title, artist, snippet[:300], url)


def _hit_from_lrclib(item: Any) -> SearchHit | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("trackName") or item.get("name") or "").strip()
    if not title:
        return None
    artist = str(item.get("artistName") or "").strip()
    lyrics = str(item.get("plainLyrics") or item.get("syncedLyrics") or "").strip()
    hit_url = f"https://lrclib.net/api/get/{item['id']}" if item.get("id") else ""
    return SearchHit("lrclib", title, artist, lyrics[:300], hit_url)


def search_lrclib(query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None) -> list[SearchHit]:
    clean = query.strip()
    if not clean:
        return []
    raw = _fetch_text(f"https://lrclib.net/api/search?q={urllib.parse.quote_plus(clean)}", cfg, fetch_fn)
    try:
        items = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        return []
    if not isinstance(items, list):
        return []
    return [h for item in items if (h := _hit_from_lrclib(item)) is not None][: cfg.max_hits_per_query]


def search_youtube(query: str, cfg: LyricsSearchConfig, fetch_fn: FetchFn | None = None) -> list[SearchHit]:
    clean = query.strip()
    if not clean:
        return []
    html = _fetch_text(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(clean)}", cfg, fetch_fn)
    data = _extract_yt_json(html) if html else None
    if not data:
        return []
    return [h for v in _iter_yt_renderers(data) if (h := _hit_from_yt(v)) is not None][: cfg.max_hits_per_query]

def _search_ddgs(query: str, cfg: LyricsSearchConfig) -> list[SearchHit]:
    try:
        from ddgs import DDGS  # type: ignore[import-not-found]
        results = DDGS().text(query, max_results=cfg.max_hits_per_query)
    except Exception:
        return []
    return [
        SearchHit("ddgs", t, "", str(r.get("body") or "")[:300], str(r.get("href") or ""))
        for r in (results or []) if (t := str(r.get("title") or "").strip())
    ]

def _collect_query_hits(
    query: str, conf: LyricsSearchConfig, fetch_fn: FetchFn | None
) -> list[SearchHit]:
    hits = search_lrclib(query, conf, fetch_fn)
    if fetch_fn is None:
        hits.extend(_search_ddgs(f"{query} เนื้อเพลง", conf))
    if conf.delay_sec > 0:
        time.sleep(conf.delay_sec)
    hits.extend(search_youtube(query, conf, fetch_fn))
    return hits


def _interleave_hits(buckets: list[list[SearchHit]]) -> list[SearchHit]:
    results: list[SearchHit] = []
    seen: set[tuple[str, str]] = set()
    max_len = max((len(b) for b in buckets), default=0)
    for pos in range(max_len):
        for bucket in buckets:
            if pos >= len(bucket):
                continue
            hit = bucket[pos]
            key = (hit.title.strip().lower(), hit.artist.strip().lower())
            if key[0] and key not in seen:
                seen.add(key)
                results.append(hit)
    return results


def search_lyrics_candidates(
    queries: Sequence[str],
    cfg: LyricsSearchConfig | None = None,
    fetch_fn: FetchFn | None = None,
) -> list[SearchHit]:
    conf = cfg or LyricsSearchConfig()
    clean_queries = [q.strip() for q in queries if q and q.strip()]
    buckets: list[list[SearchHit]] = []
    for idx, query in enumerate(clean_queries):
        if idx > 0 and conf.delay_sec > 0:
            time.sleep(conf.delay_sec)
        buckets.append(_collect_query_hits(query, conf, fetch_fn))
    return _interleave_hits(buckets)
