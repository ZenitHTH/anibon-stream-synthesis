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
