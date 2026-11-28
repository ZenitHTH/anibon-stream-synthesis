---
title: "Code Change: Auto-Lyrics Identification, [Music] Preservation & Vocal Separation Research"
category: "source"
updated: "2026-11-29"
commits: "2a6c938..5196233 (b74d399, 68fc192, 9316881, ec09dfd, 5196233)"
tags: ["engineering", "music", "lyrics", "audiocpp", "mossformer2", "eres2net", "dev-branch"]
sources: []
status: "active"
---

# Code Change: Auto-Lyrics Identification, `[Music]` Preservation & Vocal Separation Research (`2026-11-29`)

- **Commits on `dev`**: `b74d399`, `68fc192`, `9316881`, `ec09dfd`, `5196233`
- **Design & Research Notes**: [Auto-Lyrics Plan](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/docs/superpowers/plans/2026-11-28-auto-lyrics-song-identification.md) · [Vocal Separation Research Note](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/docs/research/2026-11-29-vocal-separation-and-music-timestamping.md)
- **Raw Snapshot**: [code-change-auto-lyrics-and-music-tags-2026-11-29.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/raw/code-changes/code-change-auto-lyrics-and-music-tags-2026-11-29.md)
- **Pipeline Docs**: [[auto-lyrics-and-music-pipeline]], [[prep-first-full-context-48k]], [[chunk-scanner-py]], [[process-chunks-local-py]], [[prompts-py]], [[assembly-py]]

## Summary of Changes (`2a6c938..HEAD`)
1. **LM-Gated Automated Lyrics Identification (`b74d399`, `68fc192`)**:
   - Replaces Shazam false positives on Thai covers, parody, and lo-fi tracks by clustering unresolved `stem_rms` slices (`>= 0.025`), extracting repeated chorus hooks (`_repeated_hook`, `15..45` chars), searching `lrclib` + `ddgs` (`"<q> เนื้อเพลง"`) + YouTube with round-robin interleaving, reranking strictly by transcript 3-gram overlap (`_rerank_hits`), and verifying (`temperature=0.0`, `min_confidence=0.8`) against credits-only/artist-only decoys.
2. **`[Music]` Milestone Propagation & Same-Song Deduplication (`9316881`, `ec09dfd`)**:
   - Whitelisted `[Music]` (`TAGS`, `TAG_REMAP`, `_MILESTONE_TAGS`, `deduplicate_consecutive_timestamps`) so `<2m` post-intro songs (e.g. `00:01:49`) survive Pass 2 assembly, added explicit `[Music]` emission guidance in `song_context.py`, and deduplicated continuous same-song `[Music]` stamps within `max_dedup_gap_sec=600s` (`_has_recent_same_song`).
   - Verified end-to-end on [[stream-_jqjve5albg]] (`68` unit tests OK, `94` lines in `anibon_timestamps.md` keeping `00:01:49` and `04:25:34` `[Music]` entries without duplicate Lo-Fi stamp).
3. **Boat vs. Singer Separation Research Benchmark (`5196233`)**:
   - Benchmarked Option B (`ERes2Net` post-Whisper segment routing, `24` slices) vs. Option A (`MossFormer2_SS_16K` waveform separation + `ERes2Net` selector, `5` slices); Option A reached `19/21` (`90.5%`) clean Boat segments and eliminated `04:32:30` foreign Whisper hallucinations (`JENNIFER`, `Xiwi`, `bloodyiller`).
