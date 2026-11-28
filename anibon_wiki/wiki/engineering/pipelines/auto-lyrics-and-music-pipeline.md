---
title: "Auto-Lyrics Detection & Boat/Singer Separation Pipeline"
category: "engineering-pipeline"
updated: "2026-11-29"
tags: ["engineering", "pipeline", "music", "lyrics", "audiocpp", "whisper", "mossformer2", "eres2net"]
sources: ["[[code-change-auto-lyrics-and-music-tags-2026-11-29]]", "[[stream-_jqjve5albg]]"]
status: "active"
---

# Auto-Lyrics Detection & Boat/Singer Separation Pipeline

- **Design Plan**: [2026-11-28-auto-lyrics-song-identification.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/docs/superpowers/plans/2026-11-28-auto-lyrics-song-identification.md)
- **Research Benchmark Note**: [2026-11-29-vocal-separation-and-music-timestamping.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/docs/research/2026-11-29-vocal-separation-and-music-timestamping.md)
- **Companion Pipeline**: [[prep-first-full-context-48k]], [[chunk-scanner-py]], [[process-chunks-local-py]], [[prompts-py]], [[assembly-py]]

## 1. Production Auto-Lyrics & `[Music]` Architecture (`b74d399`–`ec09dfd`)

```mermaid
flowchart LR
    A["audio.cpp HTDemucs<br/>inst_rms >= 0.025 -> stem_rms"] --> B["lyrics_blocks.py<br/>Cluster spans + TX + LiveChat"]
    B --> C["lyrics_resolver.py (P100)<br/>Gate + _repeated_hook (15..45 chars)"]
    C --> D["lyrics_search.py<br/>lrclib + ddgs + YouTube interleave"]
    D --> E["lyrics_resolver.py Verify<br/>3-gram lyric rerank + conf >= 0.8"]
    E --> F["music_anchors.json -> song_context.py<br/>[Music] directive in Pass 1"]
    F --> G["timestamps.py & prune.py<br/>10m same-song dedup + milestone guard"]
```

### Core Modules
- [lyrics_blocks.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/music/lyrics_blocks.py) (`191` lines): Clusters unresolved `stem_rms` slices (`min_duration_sec=45`, `max_gap_sec=35`) paired with non-hallucinated transcript lines and overlapping LiveChat.
- [lyrics_search.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/music/lyrics_search.py) (`195` lines): Queries `lrclib`, `ddgs` (`"<query> เนื้อเพลง"`), and YouTube `ytInitialData`, interleaving results round-robin (`_interleave_hits`) so Query 2/3 hits are never starved.
- [lyrics_resolver.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/music/lyrics_resolver.py) (`199` lines) + [resolve_lyrics_anchors.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/scripts/resolve_lyrics_anchors.py) (`56` lines): Extracts `_repeated_hook` not already covered by LM queries, reranks candidates on transcript-only 3-grams (`_rerank_hits` — preventing artist-only LiveChat spam), and verifies at `temperature=0.0` against credits-only/artist-only decoys.
- [song_context.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/music/song_context.py) (`113` lines), [timestamps.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/common/timestamps.py), & [prune.py](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/lib/process/prune.py) (`155` lines): Emits explicit `[Music]` instructions for titled songs, keeps `[Music]` in `TAGS` / `_MILESTONE_TAGS` across `<2m` boundaries (e.g. `00:01:49` in [[stream-_jqjve5albg]]), and collapses duplicate same-song `[Music]` stamps within `600s` (`_has_recent_same_song`).

## 2. Empirical Limitation of `htdemucs` & Separation Benchmark (Scratch Research)
Live measurements on [[stream-_jqjve5albg]] (`00:01:30` and `04:25:30`) established that `audio.cpp` (`htdemucs`) routes **both** `ปู่โบ๊ต`'s microphone speech and backing track lead vocals into `vocals.wav`, while `instrumental.wav` retains accompaniment only (sparse/hallucinated Whisper output such as `"น้องทดเวลา"`).

Two mitigation architectures were benchmarked in scratch (`scratch/spk/`):

| Approach | Scope Tested | Boat Cleanliness | Song/Singer Side | Failure Mode / Cost |
| :--- | :--- | :--- | :--- | :--- |
| **Option B**: `ERes2Net` post-Whisper segment routing (`3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx`, `thr=0.248`) | `24` slices (`32` pure + `24` mixed segments) | `94%` pure prec / `73%` recall; `92%` mixed prec | `90%` pure / `92%` mixed singer recall | Does not remove acoustic overlap; `04:32:30` still hallucinated `7/7` foreign segments (`JENNIFER`, `Xiwi`, `bloodyiller`) |
| **Option A**: Waveform split (`MossFormer2_SS_16K`, 6s windows) + `ERes2Net` selector + 2x Whisper | `5` slices (`21` BOAT + `21` SINGER segments) | **`90.5%` (`19/21`)**, `0%` leaked lyrics, **`0/5` foreign hallucinations at `04:32:30`** | **`20/21` lyrics/music hallucinations captured** (`9/9` intro, `7/7` mid chorus) | `~65–75s` per 30s slice on Mac CPU + 2x Whisper; gate cleanly via `inst_rms >= 0.025` before production wiring |

## 3. Next Engineering Steps (Deferred)
1. Benchmark quantized `model.int8.onnx` (`90.9 MB`) and `CoreMLExecutionProvider` vs FP32 (`218 MB`).
2. Expand labeled validation slices across additional streams and singers beyond *พิสุทธิ์* and *เบิร์ด ธงไชย*.
3. Integrate `inst_rms >= 0.025`-gated Option A into `stem_transcribe.py` / `batch_transcribe_slices.py`.
