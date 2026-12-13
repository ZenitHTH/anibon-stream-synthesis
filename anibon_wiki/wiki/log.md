# Anibon Stream & Engineering Wiki — Operation Log

## [2026-11-21] init | Wiki created
- Initialized Heavy-Tier LLM Wiki at `anibon_wiki/` with dual-domain architecture (Stream/Lore + Python Script/Pipeline Engineering).
- Created `CLAUDE.md`, `AGENTS.md`, `wiki/index.md`, `wiki/overview.md`, `infranodus/manifest.json`, and `scripts/wiki_tool.py`.

## [2026-11-21] acquire | Acquired initial stream and git code-change sources into `raw/`
- Acquired `~/youtube_cQlL7DQ35bw_workspace` (`anibon_timestamps.md` + `all_timestamps.txt`) → `raw/streams/stream-cqll7dq35bw.md`.
- Acquired git revision range `3a5a039~1..2dce04d` + implementation plan → `raw/code-changes/code-change-prep-first-48k.md`.

## [2026-11-21] ingest | Processed `stream-cqll7dq35bw` and `code-change-prep-first-48k` into 24 wiki pages
- Created source pages: [[stream-cqll7dq35bw]], [[code-change-prep-first-48k]].
- Created game pages (8): [[zenless-zone-zero]], [[fate-grand-order]], [[honkai-star-rail]], [[azur-promilia]], [[limbus-company]], [[chaotic-plartima]], [[gta-6]], [[wuthering-waves]], [[arknights]].
- Created entity pages (6): [[aoko-aozaki]], [[sen-no-rikyu]], [[sunbringer]], [[kafka]], [[robin]], [[jing-yuan]].
- Created topic pages (2): [[gacha-business-and-endgame-philosophy]], [[thai-politics-and-economy]].
- Created engineering pages (8): [[prep-first-full-context-48k]], [[process-chunks-local-py]], [[chunk-enrichment-py]], [[chunk-storyboard-prep-py]], [[dynamic-chunk-py]], [[webcam-storyboard-py]], [[prompts-py]], [[post-mortem-scrutinize-cqll7dq35bw]].
- Appended initial relations to `infranodus/full-wiki-ontology.md` and ran automated lint check.

## [2026-11-21] acquire & batch-ingest | Full 210-Stream ANIBON Archive + Engineering Suite
- Deduplicated 226 workspace artifacts in `$HOME` (`~/timestamp_workspace/by_video_id/`, `~/youtube_*_workspace*`, `~/youtube_workspaces/backed_up/`) -> excluded 2 unrelated GT7 videos (`DiI0GEBVIxQ`, `lUpikjLTmro`) and 14 variant files (`*_unmasked*`, `_clean`, etc.), yielding **210 canonical ANIBON streams**.
- Acquired 209 remaining snapshots into `raw/streams/` via `acquire_streams.py`.
- Ingested all 209 remaining streams into `wiki/sources/stream-*.md` via `ingest_streams_batch.py` (enforcing `masking-royal-news` safe metaphors and preserving `[[stream-cqll7dq35bw]]`).
- Synthesized **28 Game pages** (`wiki/games/`), **25 Entity pages** (`wiki/entities/`), **6 Topic pages** (`wiki/topics/`), and **14 Python Script engineering pages** (`wiki/engineering/scripts/`).
- Rebuilt `wiki/index.md` via `build_index.py`, updated `wiki/overview.md`, appended full ontology relations to `infranodus/full-wiki-ontology.md`, and verified 0 broken wikilinks, 0 orphan pages, and 0 unindexed pages.

## [2026-11-22] query & file | Synthesized `wiki/games/roblox.md` from user query ("ROBLOX ?")
- Searched 210 streams and filed dedicated game page [[roblox]] synthesizing 22 livestream discussions/gameplay sessions (including the 5-hour Roblox RP marathon in [[stream-vwu3sjkfx6g]], Tsuburaya Ultraman licensing [[stream-ymfjdsqwk6i]], TGA/copyright critiques, and safety/politics coverage).
- Added `"roblox"` rule to `stream_taxonomy.py`, rebuilt `wiki/index.md`, and appended relations to `infranodus/full-wiki-ontology.md`.

## [2026-11-22] query & file | Synthesized `wiki/games/variety-and-indie-games.md` ("เกมจิปาถะ ที่เล่น")
- Cataloged all non-mainline variety, indie, Soulslike, survival, card, MOBA, and event-demo games played by `ปู่โบ๊ต` across 2025–2026 (*Burning Sword: Death Sun*, *Trees Hate You*, *Valor Mortis*, *Beast of Reincarnation*, *Echoes of Aincrad*, *Dinoblade*, *Lost Soul Aside Demo*, *Palworld 1.0*, *One in 8 Billion*, *The Lands*, *Heartopia*, *The Sims 1*, *Eternal Return*, *RoV*, *Arena Breakout: Infinite*, *Yu-Gi-Oh! Master Duel*, *CookieRun: OvenSmash*, *AniGuesser/AMQ*, *LEGO Fortnite*, and TGS 2026 Thai indie booths).
- Rebuilt `wiki/index.md` and ran `wiki_tool.py lint`.

## [2026-11-22] feat | Upgraded `wiki_tool.py search` & migrated `/anibon-search` to `anibon_wiki`
- Added `anibon_wiki/scripts/wiki_search.py` supporting multi-term OR search, tier ranking (`synthesis` > `stream` > `engineering` > optional `--include-raw`), tag/category/date filtering, YouTube `&t=SECs` URL extraction, and `sanitize_wiki_text()` safety enforcement.
- Upgraded `anibon_wiki/scripts/wiki_tool.py search` with `--terms`, `--tags`, `--category`, `--date-from`, `--date-to`, `--limit`, `--include-raw`, `--json`, and `--query-json` flags.
- Rewrote `skills/anibon-search/SKILL.md` to retrieve directly from `anibon_wiki/` instead of `~/timestamp_workspace`, added unit tests in `tests/test_anibon_wiki_search.py`, and updated [[anibon-wiki-tools]].

## [2026-11-24] ingest | Acquired & ingested 4 new ANIBON streams (210 -> 214)
- Acquired raw snapshots (`raw/streams/`) and created source pages (`wiki/sources/`) for [[stream-f_p0qclmfzi]] (`2026-11-21`), [[stream-soc6jzfd_j8]] (`2026-11-22`), [[stream-uql-sexvuve]] (`2026-11-22`), and [[stream-7tpofoiphog]] (`2026-11-23`), enforcing `masking-royal-news` on [[stream-7tpofoiphog]].
- Updated 13 category/entity/topic pages: [[arknights]], [[gta-6]], [[variety-and-indie-games]], [[wuthering-waves]], [[roblox]], [[minecraft]], [[blue-archive]], [[reverse-1999]], [[talulah]], [[tokusatsu-watch-party]], [[thai-politics-and-economy]], [[gacha-business-and-endgame-philosophy]], and [[anime-manga-cinema]].
- Updated [[overview]], rebuilt `wiki/index.md` via `build_index.py`, appended relations to `infranodus/full-wiki-ontology.md`, and verified `wiki_tool.py lint` (0 broken links, 0 orphans, 0 unindexed pages).

## [2026-11-25] ingest & improve | Ingested `WZeAJUPt7xw` (Bleach TYBW Ep 47) & enriched `Bleach.md` + timestamps (214 -> 215)
- Improved `~/youtube_WZeAJUPt7xw_workspace/anibon_timestamps.md` (`41` curated stamps) and `all_timestamps.txt` (`85` stamps) after Stage 5 transcript/livechat/wiki cross-check (anchored `00:00:00` pre-roll, `00:04:39` mic entry, `00:37:22` Aizen cliffhanger, `00:54:26` multi-app Ep 47 delay, `01:28:56` OST III release, `02:52:31` Facebook scam story, canonical *Bleach* terminology).
- Updated `skills/anibon-world-identity/references/Bleach.md` with *Shinken Hakkyoken*, *Goryutenmetsu*, *Gremmy*, *Visored* Cero 7 colors, 5 War Potentials, *OST III*, and verified phonetic drifts; fixed 3 poisoned `garbled_replacements.json` entries (*Can't Fear Your Own World*, *Segunda Etapa*, removed *Brachet*).
- Acquired `raw/streams/stream-wzeajupt7xw.md`, created `wiki/sources/stream-wzeajupt7xw.md`, and updated [[anime-manga-cinema]], [[vlogs-hardware-and-personal-life]], [[overview]], `wiki/index.md`, and `infranodus/full-wiki-ontology.md`.

## [2026-11-25] audit & ingest | Synced `dev` working-tree engineering changes vs `origin/main` (`532fdee`)
- Verified `origin/main..dev` has `0` commits; all changes sit in the `dev` working tree (`44` modified tracked files, `17` untracked files), with `215` streams already ingested.
- Snapshotted working-tree engineering diff in `raw/code-changes/code-change-stage5-guards-fgo-np-2026-11-25.md` and [[code-change-stage5-guards-fgo-np-2026-11-25]].
- Added [[domain-db-and-fgo-py]] (`fetch_fgo_db.py --with-np`, `domain_db.py`) and updated [[prompts-py]], [[process-chunks-local-py]], [[audit-gaps-and-check-sections]], [[prep-first-full-context-48k]], and [[overview]] (`16 -> 17` engineering docs).

## [2026-11-25] ingest | Acquired & ingested `LCw3zGMRCHU` (Bleach TYBW Ep 43) & `gKUt2ek_4GY` (Zeztz #49 + Omegahorn #3) (215 -> 217)
- Acquired raw snapshots (`raw/streams/`) and created enriched source pages (`wiki/sources/`) for [[stream-lcw3zgmrchu]] (`2026-08-09`, `31` curated stamps) and [[stream-gkut2ek_4gy]] (`2026-08-24`, `47` curated stamps).
- Updated [[anime-manga-cinema]], [[kamen-rider-zeztz]], [[tokusatsu-watch-party]], [[variety-and-indie-games]], [[vlogs-hardware-and-personal-life]], and [[overview]] (`215 -> 217` streams).
- Rebuilt `wiki/index.md` via `build_index.py`, appended relations to `infranodus/full-wiki-ontology.md`, and verified `wiki_tool.py lint` (0 broken links, 0 orphans, 0 unindexed).

## [2026-11-26] ingest & learn | Ingested `GPN1Xljs72M` (Bleach / Endfield CC / ZZZ / Pokémon Champions) & synced `/learn` hardening (217 -> 218)
- Acquired raw snapshot (`raw/streams/stream-gpn1xljs72m.md`) and created enriched source page [[stream-gpn1xljs72m]] (`2026-06-21`, `62` curated stamps across `6` macro parts after Stage 5 visual & DB verification; added *Pokémon* nicknames to `Pokemon_PvP.md` and `5` phonetic rules to `garbled_replacements.json`).
- Updated `10` stream wiki pages: [[pokemon]], [[zenless-zone-zero]], [[arknights]], [[wuthering-waves]], [[deadlock]], [[variety-and-indie-games]], [[miyabi]], [[hoyoverse]], [[anime-manga-cinema]], and [[gacha-business-and-endgame-philosophy]].
- Documented `/learn` engineering hardening in [[prep-first-full-context-48k]] and [[update-garbled-dictionary-py]] (`--add` append fix, `garbled_collector.py` remote log & `verbose=True`, `context_length <= 65536` guard, Stage 5 even-gap & frame disambiguation rules).
- Updated [[overview]], rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint` in pure Markdown-only mode.

## [2026-11-26] ingest | Acquired & ingested `PnCHj_cBzOo` (MAPPA 15th Anniversary) & updated pipeline ledger (218 -> 219)
- Acquired `~/youtube_PnCHj_cBzOo_workspace` → `raw/streams/stream-pnchj_cbzoo.md` and synthesized [[stream-pnchj_cbzoo]] (`2026-06-19`, `60` curated stamps, Stage 5 audited with 33 visual frames + full dedup transcript).
- Updated [[mappa]], [[anime-manga-cinema]], [[gacha-business-and-endgame-philosophy]], and [[overview]] (`218 -> 219` streams), and recorded `/learn` pipeline fixes (`whisper_dispatcher.py` Pre-Roll anchor offset guard & `prune.py` bullet/timestamp matching) in [[assembly-py]].
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.


## [2026-11-26] ingest | Acquired & ingested `ptXPPnCBRu0` (Limbus Company Intervallo 9.5: Mnestic Experience) (219 -> 220)
- Acquired `~/youtube_ptXPPnCBRu0_workspace` → `raw/streams/stream-ptxppncbru0.md` and created [[stream-ptxppncbru0]] (`2026-06-25`, `88` curated stamps across `7` parts, Stage 5 audited with 31 visual frames + full dedup transcript + livechat).
- Updated [[limbus-company]], [[project-moon]], [[faust]], [[yi-sang]], [[don-quixote]], and [[overview]] (`219 -> 220` streams).
- Updated `skills/anibon-world-identity/references/Limbus_Company.md` with verified Intervallo 9.5 entities/events and reverted `7` broken auto-imported entries in `resources/garbled_replacements.json`.
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.


## [2026-11-27] ingest | Acquired & ingested `R9h_wKty-B8` (Azur Promilia JP Live Play) (220 -> 221)
- Acquired `~/youtube_R9h_wKty-B8_workspace` → `raw/streams/stream-r9h_wkty-b8.md` and created [[stream-r9h_wkty-b8]] (`2026-11-26`, `47` curated stamps across `5` parts covering *Azur Promilia* JP server live play, guaranteed gacha, 3v3 TFT card mode, Parry +150%, farm/Pokedex 200+, and *Limbus Company* KR Schemacraft drama).
- Updated `8` wiki pages: [[azur-promilia]], [[limbus-company]], [[arknights]], [[wuthering-waves]], [[variety-and-indie-games]], [[project-moon]], [[gacha-business-and-endgame-philosophy]], [[vlogs-hardware-and-personal-life]], plus [[overview]] (`220 -> 221` streams).
- Updated `skills/anibon-world-identity/references/Azur_Promilia.md` (with `R9h_wKty-B8` JP live play chronicle, characters *Luluka*/*Lily*/*Tela*/*Luria*, and game-only mechanics) and added `4` phonetic rules (`อซิฟพูีย`, `อาศิฟพรุมีเลีย`, `พอลเวิล`, `อนิimo`) to `resources/garbled_replacements.json`.
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.


## [2026-11-27] ingest | Acquired & ingested `ALK-CfK3Sbw` (Limbus Company Schemacraft Beta) (221 -> 222)
- Acquired `~/youtube_ALK-CfK3Sbw_workspace` → `raw/streams/stream-alk-cfk3sbw.md` and created [[stream-alk-cfk3sbw]] (`2026-11-26`, `41` curated stamps across `4` parts after full TX/LC sweep + `9`-frame verification).
- Updated `5` wiki pages: [[limbus-company]], [[project-moon]], [[faust]], [[yi-sang]], [[gacha-business-and-endgame-philosophy]], plus [[overview]] (`221 -> 222` streams).
- Updated `skills/anibon-world-identity/references/Limbus_Company.md` (with `ALK-CfK3Sbw` 5-dimension play chronicle + ASR phonetics) and added `6` verified phonetic drifts (`Contempt, Awe`, `Smoke War`, `Heishou`, `Lei Heng`, `Rodion` ×2) to `resources/garbled_replacements.json`.
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.


## [2026-11-28] ingest | Acquired & ingested `VryPQgcdRjE`, `Yo0JhFJQvNA` & `z_trtD0BUDk` (222 -> 225)
- Acquired `~/youtube_{VryPQgcdRjE,Yo0JhFJQvNA,z_trtD0BUDk}_workspace` → `raw/streams/stream-{vrypqgcdrje,yo0jhfjqvna,z_trtd0budk}.md` and created [[stream-vrypqgcdrje]] (`2026-06-17`, `69` curated stamps across `6` parts), [[stream-yo0jhfjqvna]] (`2026-06-19`, `32` curated stamps across `4` parts), and [[stream-z_trtd0budk]] (`2026-06-23`, `86` curated stamps across `7` parts).
- Updated `9` wiki pages: [[pokemon]], [[honkai-star-rail]], [[zenless-zone-zero]], [[genshin-impact]], [[wuthering-waves]], [[gacha-business-and-endgame-philosophy]], [[thai-politics-and-economy]], [[vlogs-hardware-and-personal-life]], [[anime-manga-cinema]], plus [[overview]] (`222 -> 225` streams, updated Pokémon/HSR/ZZZ/Genshin/WuWa counts).
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.

## [2026-11-29] ingest | Stream `_jQjve5alBg` (Family Time) & Auto-Lyrics / Vocal Separation Pipeline (225 -> 226)
- Acquired `~/youtube__jQjve5alBg_workspace` → `raw/streams/stream-_jqjve5albg.md` and git range `2a6c938..HEAD` → `raw/code-changes/code-change-auto-lyrics-and-music-tags-2026-11-29.md`.
- Created [[stream-_jqjve5albg]], [[code-change-auto-lyrics-and-music-tags-2026-11-29]], and [[auto-lyrics-and-music-pipeline]] (documenting `b74d399`–`5196233`, `[Music]` milestone handling, and Option A `MossFormer2_SS_16K` vs. Option B `ERes2Net` separation benchmarks).
- Updated [[variety-and-indie-games]], [[vlogs-hardware-and-personal-life]], [[prep-first-full-context-48k]], and [[overview]] (`225 -> 226` streams, `17 -> 18` engineering docs).
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.

## [2026-11-30] ingest | Stream `dUsUsLKj_Ws` (PC Store Together, น้าต๋อย, GTA VI AI) (226 -> 227)
- Acquired `~/youtube_dUsUsLKj_Ws_workspace` → `raw/streams/stream-dususlkj_ws.md` and created [[stream-dususlkj_ws]] (`2026-11-28`, `82` curated stamps across `7` parts).
- Scaffolded `skills/anibon-world-identity/references/PC_Store_Together.md` (+ `INDEX.md`) and cleaned `resources/garbled_replacements.json` (`Mega Clever`, `Nozomi`).
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` clean.

## [2026-11-30] ingest | Stream `SxLnD2ovV0k` (Digimon Alysion) (227 -> 228)
- Acquired `~/youtube_SxLnD2ovV0k_workspace` → `raw/streams/stream-sxlnd2ovv0k.md` and created [[stream-sxlnd2ovv0k]] (`2026-11-29`, `56` curated stamps across `5` parts) and [[digimon-alysion]].
- Scaffolded `skills/anibon-world-identity/references/Digimon_Alysion.md` (+ `INDEX.md`); updated [[variety-and-indie-games]] and [[overview]] (`226 -> 228` streams; overview was one behind after `dUsUsLKj_Ws`).
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint`.

## [2026-12-01] ingest | Stream `AsM-Lj9yDL8` (ไปเรื่อย ไม่มีแผน Ver. เซเลบี และ ลิมบัส) (228 -> 229)
- Acquired `~/youtube_AsM-Lj9yDL8_workspace` → `raw/streams/stream-asm-lj9ydl8.md` and created [[stream-asm-lj9ydl8]] (`2026-11-30`, `67` curated stamps across `6` parts covering Thai Pokémon influencer *Celebi/Shaymin* drama, Limbus Company *Schemacraft / E.G.O Synergy* & *The Head / The City* lore, *Digimon Alysion*, and *Yu-Gi-Oh! Master Duel*).
- Updated `15` wiki pages: [[pokemon]], [[limbus-company]], [[digimon-alysion]], [[arknights]], [[deadlock]], [[roblox]], [[variety-and-indie-games]], [[fate-grand-order]], [[honkai-star-rail]], [[gta-6]], [[project-moon]], [[gacha-business-and-endgame-philosophy]], [[anime-manga-cinema]], [[vlogs-hardware-and-personal-life]], [[thai-politics-and-economy]], plus [[overview]] (`228 -> 229` streams); enforced `masking-royal-news` on `06:10:46` in `raw/streams/stream-asm-lj9ydl8.md`.
- Updated knowledge base: `skills/anibon-world-identity/references/Limbus_Company.md` (`AsM-Lj9yDL8` Schemacraft E.G.O Synergy & The Head theories), `Digimon_Alysion.md` (`Daemon` / `AsM-Lj9yDL8`), `Pokemon_Names.md` (`Celebi` / `Shaymin` + `AsM-Lj9yDL8` drama), `The_Game_Awards_2026.md` (`Players' Voice`), `Heaven_Burns_Red.md` (`Heaven Ber` / `พี่เวบ` + `INDEX.md`), `resources/knowledge.json` (`1,018` entries), `resources/garbled_replacements.json` (`2,410` mappings), and hardened `lib/process/prompts.py` (`มาโฮโย` vs `miHoYo/HSR`, `Heaven Burns Red` vs `FGO`).
- Fixed ASR-misattributed lines in `~/youtube_AsM-Lj9yDL8_workspace/{anibon_timestamps.md,all_timestamps.txt}`, re-acquired `raw/streams/stream-asm-lj9ydl8.md`, and aligned `[[stream-asm-lj9ydl8]]`, `[[fate-grand-order]]`, `[[honkai-star-rail]]`, `[[gta-6]]`, `[[limbus-company]]`, `[[variety-and-indie-games]]`, and `[[anime-manga-cinema]]`.
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint`.

## [2026-12-02] ingest & sync | Visual Signatures (`72/72`), Stream `ui9qXpEtNaA` (`229 -> 230`), and Pipeline Ledger (`9a58460..deb1790`)
- Acquired `~/youtube_ui9qXpEtNaA_workspace` → `raw/streams/stream-ui9qxpetnaa.md` (`2026-11-29`, `68` curated stamps across `5` parts: *Ultraman Teo* EP 20 + *Teo The Movie* / *Menessias*, *Omegahorn* EP 16, *Kamen Rider My-Th*, *Project R.E.D.* vs MCU, *Heroes Cartoon Club*, *KFC Doomsday*, *Beyblade*, and *Bilibili*); excluded 2-line stub `YJlJrzR2FfY` in `acquire_streams.py`.
- Created [[stream-ui9qxpetnaa]], updated [[tokusatsu-watch-party]], [[anime-manga-cinema]], [[vlogs-hardware-and-personal-life]], and `skills/anibon-world-identity/references/Tokusatsu_Project_RED.md`; aligned [[stream-asm-lj9ydl8]] *Digimon Alysion* span to `06:31:10–06:45:10`.
- Added single-line `> **Visual Signature:**` across all playable game files (`41` `references/*.md` + `30` `wiki/games/*.md` in `4f01492`/`c6b704a`, expanded to `72/72` with `Weiss_Schwarz.md`) verified via `audit_visual_signatures.py`, wired `ygo_cards.db`, purged `"norma"` ZZZ collision, and documented the full Gemma 4 debugging & summary overhaul story (`AsM-Lj9yDL8`) across `raw/code-changes/code-change-visual-signatures-summary-2026-12-02.md`, [[code-change-visual-signatures-summary-2026-12-02]], [[post-mortem-gemma4-prompt-and-summary-asm-lj9ydl8]], [[prep-first-full-context-48k]], [[prompts-py]], [[process-chunks-local-py]], [[assembly-py]], and [[overview]] (`229 -> 230` streams, `18 -> 19` engineering docs).
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint`.

## [2026-12-02] fix | `YJlJrzR2FfY` Pipeline, Prompt & Garbled Auto-Import Hardening
- **Summarizer Byte Cap, Header Compaction & `[Ending]` Sync (`FORMAT_RULE`)**: Defaulted `enforce_byte_limit=True` / `byte_cap=True` in `lib/process/summarizer.py` and `lib/process/assembly.py` (`<= 3,500B` per Part); fixed `lib/process/byte_cap.py` (`_compact_topic_clause`, `_find_thai_cut_index`) and `lib/process/summarizer_prompt.py` (`_normalize_summary_connectors`) to eliminate mid-word Thai slicing and dangling prepositions; fixed `lib/process/world_sanitizer.py` numeric chunk ordering (`chunk_sort_key` so `chunk_220.txt` beats `chunk_99.txt`), expanded `FAREWELL_PATTERNS`, and synced `[Ending]` into `all_timestamps.txt` before pruning/assembly (`_sync_raw_outro`).
- **Prompt Tag Routing & Rolling Override (`FORMAT_RULE`)**: Added `[Donation]` and `[Ending]` routing to `TAG ROUTING` and `PRIORITY OVERRIDE` / `GROUNDING` rules in `lib/process/prompts.py` so current-chunk transcript/frames override conflicting `Rolling Context Chain` text.
- **Garbled Auto-Import Guards (`WRONG_CONTEXT`)**: Fixed `lib/process/garbled_rules.py`, `lib/process/garbled_grounding.py`, and `skills/cleaning-auto-transcripts/scripts/update_garbled_dictionary.py` to block single-ASCII mixed tokens (`"Hโนทรัน"`), pre-corrupted embedded-canonical compounds (`"PriigChiikawal"`), and ungrounded pure-Thai dictionary targets.
- Updated [[assembly-py]], [[prompts-py]], and [[update-garbled-dictionary-py]], rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-03] fix & ingest | Signal Carryover, Thai Word Boundary & Rolling-Summary Pivot Fixes (`YJlJrzR2FfY`)
- **Signal Carryover & Thai Boundary (`WRONG_CONTEXT`)**: Updated `lib/process/signals/detector.py` (`_thai_short_pattern`, `_count_keyword_hits`, `_has_gaming_continuity_signal`, `_update_chained_weights`, `_evaluate_single_chunk_signal`) and `tests/test_detect_signals.py` to cap/decay non-continuity game carryover and add leading Thai word boundaries (blocking `'ริโอ'` inside `'รสโอริโอ'` on `chunk_66` and ghost game signals on `chunk_45`, `chunk_220`).
- **Rolling-Summary Signal Pivot (`WRONG_CONTEXT`)**: Updated `lib/process/runners/recursive.py` (`_should_reset_rolling_summary_pre`, `_resolve_signal_reset_and_prev`, `_is_clear_response_pivot`, `_chain_rolling_summary`) and `tests/test_recursive_runner.py` to reset stale rolling summaries on cross-game shifts or non-gaming pivots while preserving `is_continuation=True` title locking.
- **Verification**: Ran `tests/test_detect_signals.py` + `tests/test_recursive_runner.py` (`19` passed), `tests/` (`240` ran, OK, `1` skipped), `skills/anibon-timestamper-local/tests/` (`357` passed), and `Step 4.2` rendered prompt check on `YJlJrzR2FfY` (`chunk_45`, `chunk_55`, `chunk_66`, `chunk_212`, `chunk_220`).
- Created [[post-mortem-signal-and-chain-drift-yjlrzr2ffy]] and [[signal-detector-py]], updated [[process-chunks-local-py]], [[prep-first-full-context-48k]], and [[overview]] (`19 -> 21` engineering docs), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-03] ingest & knowledge | Stream `YJlJrzR2FfY` (Nexon vs Dynamis One, Kim Ji-hoon 94.4%, Weiß Schwarz) & World Identity (`230 -> 231`)
- Updated `skills/anibon-world-identity/references/`: updated `Blue_Archive.md` (*GAMER OMTEEN* OneNote evidence, AGF 2026, NCSoft stripping Dynamis One from *Astrae Oratio*), `Limbus_Company.md` (`1 ธ.ค. 2026 — YJlJrzR2FfY`: Kim Ji-hoon `94.4%` equity, `1.25` แสนล้านวอน revenue, 2016 apology cycle, post-Canto XIII buy-to-play *Deltarune* model), `Weiss_Schwarz.md` (live test notes & *Dear Days* pricing), `The_Game_Awards_2026.md` (*Mina the Hollower*, *Trails in the Sky*), and `thai_phonetic_bridge.json` (`7` phonetic entries).
- Removed `"YJlJrzR2FfY"` from `EXCLUDED_IDS` in `anibon_wiki/scripts/acquire_streams.py` and generated `raw/streams/stream-yjljrzr2ffy.md` (`79` curated + `249` exhaustive timestamps).
- Created [[stream-yjljrzr2ffy]] and [[weiss-schwarz]] (`Visual Signature` verified), updated `15` category/entity/topic pages ([[blue-archive]], [[limbus-company]], [[pokemon]], [[variety-and-indie-games]], [[fate-grand-order]], [[nikke]], [[genshin-impact]], [[monster-hunter]], [[gta-6]], [[project-moon]], [[hoyoverse]], [[mappa]], [[gacha-business-and-endgame-philosophy]], [[anime-manga-cinema]], [[vlogs-hardware-and-personal-life]]), updated [[overview]] (`230 -> 231` streams, `31 -> 32` games), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint` + `audit_visual_signatures.py`.

## [2026-12-05] ingest & engineering | Stream `PNo1MZ_QD3I` (Google Antigravity Vanguard Fix & TFT Marathon) + Pre-Flight `unknown_entities.py` (`231 -> 232`)
- Acquired `~/youtube_PNo1MZ_QD3I_workspace` → `raw/streams/stream-pno1mz_qd3i.md` (`2026-12-03`, `79` curated stamps across `8` parts after Stage 5 fixes for *Google Antigravity* QR login & AI Vanguard Registry fix).
- Created [[stream-pno1mz_qd3i]] and [[teamfight-tactics]] (`Visual Signature` verified); updated [[gacha-business-and-endgame-philosophy]], [[vlogs-hardware-and-personal-life]], [[wuthering-waves]], [[blue-archive]], [[limbus-company]], [[prepare-video-py]], [[process-chunks-local-py]], and [[overview]] (`231 -> 232` streams, `32 -> 33` games).
- Expanded `skills/anibon-world-identity/references/` (+10 reference files across `oXJvq_28098` & `PNo1MZ_QD3I`: `Slap_Them_Up.md`, `Avengers_Doomsday.md`, `Silver_Palace.md`, `The_Battle_Cats.md`, `LINE_Rangers.md`, `Mobile_Legends_Bang_Bang.md`, `Sensor_Tower.md`, `Teamfight_Tactics.md`, `Duet_Night_Abyss.md`, `Helldivers_2.md`, `Antigravity.md`) and `resources/knowledge.json`.
- Documented `unknown_entities.py` pre-flight CLI + `launch_local.sh` Stage 1c + `process_chunks_local.py` import fix + `ytdlp.py` `player_client=android` throttling fix; rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint`.

## [2026-12-05] ingest & fix | Stream `xX8xcjNUFyI` (`232 -> 233`), `Petit Planet`, `launch_local.sh` 720p & `prune.py` Context Wrapping
- Acquired `~/youtube_xX8xcjNUFyI_workspace` → `raw/streams/stream-xx8xcjnufyi.md` (`2026-12-04`, `86` curated stamps across `7` parts after re-running Pass 2 with context-driven pruning and updated summarizer headers).
- Created [[stream-xx8xcjnufyi]] and [[petit-planet]] (`Visual Signature` verified); updated [[genshin-impact]], [[limbus-company]], [[nikke]], [[arknights]], [[gacha-business-and-endgame-philosophy]], and [[overview]] (`232 -> 233` streams, `33 -> 34` games).
- Updated knowledge base: enriched `skills/anibon-world-identity/references/Petit_Planet.md` with launch gameplay details (MBTI, Thai font, AI NPC café/band, house loan/furniture combo, no auto/controller) and added `"Pettit Planet"` → `"Petit Planet"` to `resources/garbled_replacements.json`.
- Pipeline fixes: updated `skills/anibon-timestamper-local/scripts/launch_local.sh` to scan all clients for 480p–720p (`FMT_720`) before 360p fallback; updated `lib/process/prune.py` (`prune_essential`, `_build_prune_prompt`) to curate by context & same-situation neighbor wrapping (`x-1, x, x+1`) instead of a forced `len // 4` math cap; updated `lib/process/summarizer_prompt.py` and `lib/process/byte_cap.py` for cohesive 8–15 stamp Part headers.
- Rebuilt `wiki/index.md` via `build_index.py` and verified `wiki_tool.py lint` + `audit_visual_signatures.py`.

## [2026-12-07] ingest | Added `stream-uygk08wrczc` (Arknights: Endfield 1.7, Pickmos, ZZZ, WuWa)
- Ran `acquire_streams.py` -> acquired `raw/streams/stream-uygk08wrczc.md` (`236` unique raw streams).
- Created source page [[stream-uygk08wrczc]] (`2026-12-06` — `ทำนา 🧑🏻‍🌾 เพื่อแมวรัสเซีย 🐈‍⬛💥`).
- Updated [[arknights]], [[overview]], rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-07] engineering | Documented Knowledge-Gated Local LM & Batched Exa Search
- Created [[knowledge-gated-local-lm-and-exa-search]] covering `CHUNK_GATE_JSON_SCHEMA`, `CLOSED_WORLD_GATE_RULE`, `exa_resolver.py`, `knowledge_gate_log.jsonl`/`.pretty.json`, and `[[stream-uygk08wrczc]]` benchmark.
- Updated [[overview]] (`22` engineering pages), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-07] ingest & engineering | Added `stream-7bmvdkj2os0` & Watch Party / Exa Cache Upgrades
- Backed up `~/youtube_7BmVDKJ2os0_workspace` (`39` audited stamps) to `~/timestamp_workspace` & `~/youtube_workspaces/backed_up/`; ran `acquire_streams.py` (`237` unique raw streams).
- Created [[stream-7bmvdkj2os0]] (`2026-12-06` — Project R.E.D. #3 *Tekka Superchef Mesiaga-Lade*, *Omegahorn* EP 17, *My-Th* EP 13, *Vanguard* Thai *Magiranger*, *52TOYS Iron Frontier*).
- Updated [[tokusatsu-watch-party]], [[knowledge-gated-local-lm-and-exa-search]], [[overview]] (`235` streams), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.
- Updated `Tokusatsu_Project_RED.md`, `INDEX.md`, `resources/garbled_replacements.json` (`+12` ASR patterns), `lib/process/signals/constants.py`, `resources/knowledge.json` (`+23` Tokusatsu signals), `lib/process/runners/recursive.py` (`exa_cache`, live `glossary`, `empty_unknown_bypass`, `_format_chunk_excerpt`), and `lib/process/prompts.py` (Watch Party rules, `tokusatsu-stream.md` fallback, `HEADLINE-BLOCKING TEST`).

## [2026-12-08] ingest | Added `stream-grsoaqopaeq` (ZZZ E.O.L., Endfield, Limbus Schemacraft, Drunken Goddess Reflux)
- Updated knowledge base: created `skills/anibon-world-identity/references/Drunken_Goddess_Reflux.md`, linked in `INDEX.md`, updated `Limbus_Company.md`, `Zenless_Zone_Zero.md`, and `Arknights_Endfield.md` (with top-1800-char Visual Signature budget preserved), added `+9` ASR patterns to `resources/garbled_replacements.json` (`2148` words, `3195` patterns), and `+11` terms to `resources/knowledge.json` (`1499` entries).
- Ran `acquire_streams.py` -> acquired `raw/streams/stream-grsoaqopaeq.md` (`238` unique raw streams).
- Created source page [[stream-grsoaqopaeq]] (`2026-12-07` — `อู้ ... เพราะ โบ๊ตกลับมาติด เกมกาชา อีกครั้ง`).
- Updated [[limbus-company]], [[zenless-zone-zero]], [[arknights]], [[digimon-alysion]], [[variety-and-indie-games]], [[overview]] (`236` streams), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-09] ingest | Backfilled `stream-gktr_gli-mg` (`2026-06-24` Pokémon Champions)
- Updated knowledge base: added `นกโควิด = อาเมอร์การ์ (Corviknight)` and `ช้าง / แมมอ = แมมมู (Mamoswine)` to `skills/anibon-world-identity/references/Pokemon_PvP.md` (historical 2026-06-24 stream context, preserving current patch data), and added `Ultra Battler` <- `Ultra Balltier` to `resources/garbled_replacements.json` (`2149` words, `3196` patterns).
- Ran `acquire_streams.py` -> acquired `raw/streams/stream-gktr_gli-mg.md` (`239` unique raw streams).
- Created source page [[stream-gktr_gli-mg]] (`2026-06-24` — `ทำไม ผมถึงเลิกเล่น Pokémon Champions ไม่ได้ ?!`).
- Updated [[pokemon]] (`63` streams, inserted chronologically between `2026-06-23` and `2026-06-29`), [[overview]] (`237` streams), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-09] ingest | Added `stream-dyi7al3krxw` (Drunken Goddess Reflux, Jun Maeda, Racinfinity, LIMIT ZERO BREAKERS, Fourteen Years of Flames, Harry Potter HBO)
- Updated knowledge base: created `skills/anibon-world-identity/references/Limit_Zero_Breakers.md` and `Racinfinity.md`, linked in `INDEX.md`, updated `Drunken_Goddess_Reflux.md` (`2026-12-08` playthrough) and `Fourteen_Years_of_Flames.md`, and added `Alliance Arts` <- `Arian Art` & `LIMIT ZERO BREAKERS` <- `Limit Zero Breaker` to `resources/garbled_replacements.json` (`2151` words, `3198` patterns).
- Ran `acquire_streams.py` -> acquired `raw/streams/stream-dyi7al3krxw.md` (`240` unique raw streams).
- Created source page [[stream-dyi7al3krxw]] (`2026-12-08` — `ไปเรื่อย ไม่มีแผน Ver. ข่าวก็เยอะ เกมก็แยะ เทพก็เมา 🥴🍷`).
- Updated [[variety-and-indie-games]], [[gacha-business-and-endgame-philosophy]], [[anime-manga-cinema]], [[overview]] (`238` streams), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-09] ingest | Backfilled `stream-cjyxhzxxuke` (`2026-06-16` Minecraft Wynncraft & NightfallCraft)
- Updated knowledge base: created `skills/anibon-world-identity/references/Minecraft_Casket_of_Reveries.md`, linked in `INDEX.md`, updated `Minecraft.md` (Wynncraft + NightfallCraft), registered `+6` terms in `resources/knowledge.json` (`1505` entries), and added `+8` ASR patterns to `resources/garbled_replacements.json` (`2156` words, `3205` patterns).
- Ran `acquire_streams.py` -> acquired `raw/streams/stream-cjyxhzxxuke.md` (`241` unique raw streams).
- Created source page [[stream-cjyxhzxxuke]] (`2026-06-16` — `ปู่โบ๊ต ลองเปิดโลก Souls-Like RPG เกม Minecraft`).
- Updated [[minecraft]] (`23` streams, inserted chronologically between `2026-03-11` and `2026-08-07`), [[overview]] (`239` streams, preserving `2026-12-08` latest), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-10] ingest | Backfilled `stream-aiir6utpgu4` (`2026-06-15` Kamen Rider Zeztz Ep 38-39 Watch Party)
- Updated knowledge base: created `skills/anibon-world-identity/references/Kamen_Rider_Zeztz.md`, linked in `INDEX.md`, registered `+13` terms in `resources/knowledge.json`, and added ASR patterns (`Blokees`, `Figure-rise Standard`, `Honor of Kings`, `Omegahorn`, `Kamen Rider Valen`, `Breaking Bad`) to `resources/garbled_replacements.json` (`2160` words, `3210` patterns).
- Ran `wiki_tool.py acquire-stream` -> acquired `raw/streams/stream-aiir6utpgu4.md`.
- Created source page [[stream-aiir6utpgu4]] (`2026-06-15` — `เพราะว่าเขาคือ นาง (นาย) เอกที่แท้จริง ของซีรีย์นี้ 🌑 + Watch Party : Kamen Rider Zeztz ตอนที่ 38-39`).
- Updated [[kamen-rider-zeztz]] (inserted chronologically between `2026-04-23` and `2026-06-22`), [[tokusatsu-watch-party]] (`42` streams), [[overview]] (`240` streams, preserving `2026-12-08` latest), rebuilt `wiki/index.md` via `build_index.py`, and verified `wiki_tool.py lint`.

## [2026-12-11] ingest | Backfilled `stream-t9ffmkufmwk` (`2026-12-09`) and `stream-e0e6vqszuoi` (`2026-06-14` Wo Long)
- Archived `t9FFmKUfmWk` and `e0E6VqsZUoI` into `~/timestamp_workspace` (`6dd0fce`) and moved raw workspaces to `~/youtube_workspaces/backed_up/`.
- Updated knowledge base: created `skills/anibon-world-identity/references/Wo_Long_Fallen_Dynasty.md`, linked in `INDEX.md`, promoted `24` `_discovered` entries + added Wo Long / Three Kingdoms terms in `resources/knowledge.json`.
- Added `wo-long` rule to `anibon_wiki/scripts/stream_taxonomy.py`, ran `wiki_tool.py acquire-stream` + `ingest_streams_batch.py`, created `wiki/games/wo-long.md`, updated `wiki/games/wuthering-waves.md`, rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-11] ingest | Backfilled `stream-hvcutcq_as0` (`2026-06-13` Wo Long Day 1)
- Archived `HVCutcQ_aS0` into `~/timestamp_workspace` (`d4ef57c`) and moved raw workspace to `~/youtube_workspaces/backed_up/`.
- Updated `skills/anibon-world-identity/references/Wo_Long_Fallen_Dynasty.md` with Day 1 bosses (`Zhang Liang`, `Zhang Bao`, `Zhang Jiao`, `Zhang Rang`), updated `resources/knowledge.json` (`+8` terms), and added ASR garbles to `resources/garbled_replacements.json`.
- Ran `wiki_tool.py acquire-stream` + `ingest_streams_batch.py`, updated [[wo-long]] chronologically, rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-11] ingest | Added `stream-09pxncszzki` (`2026-12-11` *ใจฟูววว์ 💙* — Thai Politics, Social Security, Arsenic Crisis)
- Archived `09PxNCsZzkI` (`31` timestamps, `4553` transcript segments) into `~/timestamp_workspace` (`bb146e3`) and moved raw workspace to `~/youtube_workspaces/backed_up/`.
- Ran `wiki_tool.py acquire-stream` + `ingest_streams_batch.py` -> acquired `raw/streams/stream-09pxncszzki.md` and created [[stream-09pxncszzki]].
- Updated [[thai-politics-and-economy]] and [[overview]] (`2026-12-11`), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-12] ingest | Backfilled `stream-okuwdfrgbce` (`2026-06-12` *⚪⚫* — ZZZ, NTE, Arknights: Endfield & Thai Politics)
- Updated knowledge base: created `skills/anibon-world-identity/references/Neverness_to_Everness.md`, linked in `INDEX.md`, added `NTE`/`Neverness to Everness`/`Hethereau`/`Mnestic Experience` + `Sword Art Online: Echoes of Aincrad` + `Mi Fu` in `resources/knowledge.json`, and added ASR garbles (`Amnestic Experience`/`MNTIC`, `SAO Exodus of Rebirth`/`SEO E of CL`) to `resources/garbled_replacements.json`.
- Ran `wiki_tool.py acquire-stream` + `ingest_streams_batch.py` -> acquired `raw/streams/stream-okuwdfrgbce.md` and created [[stream-okuwdfrgbce]].
- Chronologically inserted `[[stream-okuwdfrgbce]]` (`2026-06-12`) into [[zenless-zone-zero]], [[arknights]], [[variety-and-indie-games]], and [[thai-politics-and-economy]] (enforcing `masking-royal-news`), updated [[overview]] (`247` streams, preserving `2026-12-11` end date), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.


## [2026-12-12] ingest | Added `stream--bskb3ytpuq` (`2026-12-11` TGA 2026, WuWa 4.0, HSR 4.8, Silksong DLC, PoE 2)
- Updated knowledge base: added WuWa 4.0 (`Anna`, `Lucielle`, `New Federation`) to `skills/anibon-world-identity/references/Wuthering_Waves.md`, Dec 10 TGA 2026 winners/announcements to `The_Game_Awards_2026.md`, registered `+8` terms in `resources/knowledge.json` (`1611` entries), cleaned poisoned `Blokees=บอกี้,Bอกี้` key and added `-BSKB3ytPuQ` ASR drifts (`Cygames`, `เหยากวง`, `The Duskbloods`, `Where Winds Meet`, `Mercy for the Scoured`, `Wish Promised`, `Squib Jigs`) in `resources/garbled_replacements.json` (`2184` words).
- Ran `wiki_tool.py acquire-stream` + `ingest_streams_batch.py` -> acquired `raw/streams/stream--bskb3ytpuq.md` (`248` raw streams) and created [[stream--bskb3ytpuq]].
- Updated [[wuthering-waves]], [[honkai-star-rail]], [[variety-and-indie-games]], and [[overview]] (`248` streams), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-13] ingest | Backfilled `stream-zk0msvusevi` (`2026-06-11` HSR Currency Wars, ZZZ Sanby Deadly Assault, Thai Politics & NTE)
- Updated knowledge base: added `+9` terms (`manato`, `norma`, `serino`, `sanby`, `soldier 0 - anby`, `blade sp`, `neverness to everness`, `blood-c`, `red data girl`) to `resources/knowledge.json` (`1620` entries) and added ASR drifts (`Blood-C`, `ไนตริก`) to `resources/garbled_replacements.json` (`2186` words).
- Ran `acquire_streams.py` + `ingest_streams_batch.py` -> acquired `raw/streams/stream-zk0msvusevi.md` (`249` raw streams) and created [[stream-zk0msvusevi]].
- Chronologically inserted `[[stream-zk0msvusevi]]` (`2026-06-11`) into [[honkai-star-rail]] and [[zenless-zone-zero]], updated [[overview]] (`249` streams, preserving `2026-12-11` end date), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-13] ingest | Added `stream-x16nphflihs` (`2026-12-12` Hollow Knight: Silksong - Sea of Sorrow DLC & Path of Exile 2)
- Updated knowledge base: created `skills/anibon-world-identity/references/Hollow_Knight_Silksong.md`, linked in `INDEX.md`, registered `+34` Silksong/*Sea of Sorrow*/PoE2 terms in `resources/knowledge.json` (`1654` entries), and added ASR drifts (`Sea of Sorrow`, `Gamorga`, `Scourer's Fort`, `Sharpshoal Reef`, `Drowned Depths`, `Hatchery Rock`, `Kai Cenat`, `Pain Offering`) to `resources/garbled_replacements.json` (`2194` words).
- Ran `acquire_streams.py` + `ingest_streams_batch.py` -> acquired `raw/streams/stream-x16nphflihs.md` (`250` raw streams) and created [[stream-x16nphflihs]].
- Updated [[variety-and-indie-games]] and [[overview]] (`250` streams, `2026-12-12`), rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.