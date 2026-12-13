# Research Note: Auto-Lyrics Detection & Boat vs. Singer Audio Separation (`2026-11-29`)

## 1. Status on `dev` Branch
Commits landed in `/Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis` (branch `dev`, not merged/pushed to `main`):
- `b74d399`: LM-gated lyrics search pipeline (`lyrics_blocks.py`, `lyrics_search.py`, `lyrics_resolver.py`, `song_context.py`, `resolve_lyrics_anchors.py`) + Stage 2 Shazam guard
- `68fc192`: Repeated chorus hook extraction (`_repeated_hook`, `15..45` chars), `ddgs` lyrics snippets, round-robin interleaving, `temperature=0.0`, anti-decoy & anti-artist-only verification
- `9316881`: Added `[Music]` to `TAGS` / `TAG_REMAP`, explicit `[Music]` directive in `song_context.py`, preserved `[Music]` in `prune.py` (`_MILESTONE_TAGS`) and `<2m` `deduplicate_consecutive_timestamps`
- `ec09dfd`: Deduplicate continuous same-song `[Music]` entries within 10 minutes (`_extract_song_sig`, `_has_recent_same_song`)

## 2. Live Validation on `_jQjve5alBg` (`Family Time`, 7h47m09s)
- Workspace: `/Users/zenithth/youtube__jQjve5alBg_workspace`
- Output: `anibon_timestamps.md` (`94` lines, `71` timestamps, 6 parts) and `all_timestamps.txt` (`213` lines, `214` stamps)
- Detected & verified songs:
  - `00:01:49 - [Music] เปิดเพลง ไม่อยากให้พ่อเหนื่อย ของ พิสุทธิ์ ทรัพย์วิจิตร` (`00:01:00–00:07:00`, `13` stem_rms anchors `0.0282..0.0904`)
  - `04:25:34 - [Music] เปิดเพลง ต้นไม้ของพ่อ ของ เบิร์ด ธงไชย` (`04:26:00–04:35:00`, continuous playback with Boat joking about Lo-Fi around `04:33:41`)
- Remaining gate note on `_jQjve5alBg`: `audit_gaps.py` warns on `1` gap (`10m19s` at `04:30:15 -> 04:40:34`) after removing the duplicate `[Music]` at `04:33:41`.

## 3. Core Finding: Why `audio.cpp` (`htdemucs`) Alone Still Leaks Lyrics into Boat's Transcript
- Measured on `_jQjve5alBg` (`00:01:30` & `04:25:30`): `htdemucs` puts **all human voices** (Boat's mic + song lead vocals) into `vocals.wav`, and puts only instruments (`drums`+`bass`+`other`) into `instrumental.wav`.
- Whisper on `instrumental.wav` produces music hallucinations / sparse fragments without usable lyrics (`น้องทดเวลา`), while `vocals.wav` mixes Boat talking and singer lyrics together (`พ่อได้ปลูกต้นไม้ไว้ให้เรา` + `ลงทุนโทรเค้นโดเนท`).

## 4. Separation Benchmark: Option A vs. Option B
Artifacts preserved in `/Users/zenithth/.gemini/antigravity/brain/9ba30939-44cf-408d-bf77-a91c26e5337c/scratch/spk/`:
- Scripts: `stage1_cache.py`, `stage2_eval.py`, `stage3_optionA.py`
- Results: `optionA_out/optionA_results.json`
- Python 3.12 venv: `v312/` (`onnxruntime 1.32.0`, `sherpa-onnx 2.0.3`, `numpy`)
- Downloaded ONNX models (scratch):
  - `mossformer2_ss_16k.onnx` (`218 MB`, from `iazShadow/mossformer2-ss-16k-onnx`, Apache-2.0; `T = 2048*k + 8`, 6s sliding windows w/ 1s overlap used on 8 GB Apple A18 Pro)
  - `3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx` (`38 MB`, best Boat speaker-embedding model; enrollment from `01:00:00` & `01:00:30`, `thr = 0.248`)
  - Also cached for reference: `campplus` (`27 MB`), `nemo_en_titanet_small` (`38 MB`), `wespeaker` `spk.onnx` (`25 MB`)

### Option B — Post-Whisper Speaker-Embedding Routing (`stage2_eval.py`, 24 slices)
- Pure held-out (`n=32`: `22` boat, `10` singer): Boat precision `94%`, recall `73%`; Singer recall `90%` (baseline `69%`).
- Mixed song+Boat (`n=24`: `11` boat, `13` singer): Boat precision `92%`, recall `100%`; Singer recall `92%` (baseline `46%`).
- **Blocker:** Does not fix acoustic bleed when Boat talks directly over loud singing — at `04:32:30–04:32:55`, `vocals.wav` still hallucinated `7/7` foreign/garbled segments (`JENNIFER`, `Xiwi`, `bloodyiller`, `itetamente`, `ods for no`, `Leather لب`).

### Option A — Waveform Separation (`MossFormer2_SS_16K`) + `ERes2Net` Selector (`stage3_optionA.py`, 5 slices)
Slices evaluated: `boat_test_023000`, `singer_pure_000300`, `mixed_042800`, `mixed_043230`, `mixed_043330` (`21` BOAT + `21` SINGER Whisper segments).
- **BOAT track (`boat.wav`):** `19/21` (`90.5%`) genuine Boat speech, `0%` leaked lyrics, and `0/5` foreign hallucinations at `mixed_043230` (restored clean Thai speech: `เอาฟาร์มาสอย่าติดน้ำสิ`, `ไปนอนๆๆ`, `ลูกสนมากเลยมาก`).
- **SINGER track (`singer.wav`):** Captured `9/9` intro lyrics (`singer_pure_000300`), `7/7` `ต้นไม้ของพ่อ` chorus lines (`mixed_042800`), `3/3` background music hallucinations (`mixed_043230`), and `1/1` hook fragment (`mixed_043330`).
- **Speed/Cost:** `~65–75s` per 30s slice on Apple A18 Pro CPU (`CPUExecutionProvider`), plus 2x Whisper calls.

## 5. Recommended Direction When Resuming Later
1. **Gated Option A architecture:** Run `htdemucs` + `detect_instrumental_music` first; trigger `MossFormer2_SS_16K` + `ERes2Net` **only** on slices where `inst_rms >= 0.025` (keeps ~85–95% pure-talk stream untouched at zero overhead).
2. **Next experiments before production wiring:**
   - Benchmark `ipsilondev/MossFormer2-SS-16K-ONNX` (`model.int8.onnx`, `90.9 MB`) and/or `CoreMLExecutionProvider` vs FP32 (`65–75s`/slice).
   - Expand labeled evaluation slices across multiple streams and different singers (Pop, Anime, Rock, English).
   - Compare `singer.wav` + `instrumental.wav` remix vs `vocals.wav` fallback for `lyrics_resolver.py` recall on quiet BGM moments like `04:33:30`.
