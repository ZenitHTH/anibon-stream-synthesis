# Anibon Wiki Root Log

Historical and ongoing ingest/lint entries live in [wiki/log.md](wiki/log.md). This root log mirrors `nvk/llm-wiki` v1.0.0 compatibility events.

## [2026-12-26] adapt | Added nvk/llm-wiki v1.0.0 compatibility layer
- Added `config.md`, `schema.md`, `_index.md`, `raw/_index.md`, `output/_index.md`, and root `log.md`.
- Preserved custom `anibon_wiki` taxonomy (`raw/streams/`, `raw/code-changes/`, `wiki/games/`, `wiki/entities/`, `wiki/topics/`, `wiki/sources/`, `wiki/engineering/`) and all `scripts/wiki_tool.py` / `scripts/build_index.py` workflows untouched.
- Confirmed Antigravity `llm-wiki` plugin (`wiki` / `wiki-query`) works in Markdown-only mode without InfraNodus.

## [2026-12-26] ingest | Added `stream-lioraevn4ak` (`2026-12-25` Watch Party Harry Potter HBO Ep.1 & 2)
- Acquired `raw/streams/stream-lioraevn4ak.md`, created `wiki/sources/stream-lioraevn4ak.md`, updated `wiki/topics/anime-manga-cinema.md` & `wiki/overview.md` (`273` streams), rebuilt `wiki/index.md`, and enriched `skills/anibon-world-identity/references/Harry_Potter_HBO.md`.

## [2026-12-26] ingest | Added `stream-d9wcofxy35q` (`2026-12-25` โบ๊ต เมื่อไหร่จะเป็นโปร เกม Deadlock จ้ะ ?)
- Acquired `raw/streams/stream-d9wcofxy35q.md`, created `wiki/sources/stream-d9wcofxy35q.md`, updated `wiki/games/deadlock.md` & `wiki/overview.md` (`274` streams), rebuilt `wiki/index.md`, enriched `skills/anibon-world-identity/references/Deadlock.md`, and removed `'Silver Har'` from `Silver Palace` in `resources/garbled_replacements.json`.

## [2026-12-27] ingest | Added `stream-ngrvt9tzuzi` (`2026-12-26` โบ๊ตล็อค)
- Acquired `raw/streams/stream-ngrvt9tzuzi.md`, created `wiki/sources/stream-ngrvt9tzuzi.md`, updated `wiki/games/deadlock.md` (`20 -> 21`), `wiki/overview.md` (`275` streams, `2026-12-26`), rebuilt `wiki/index.md`, enriched `skills/anibon-world-identity/references/Deadlock.md`, and cleaned 4 poisoned rules in `resources/garbled_replacements.json` (`Secretly build` → `Secret Chinese build`, `การ์ด Canon` → `Glass Cannon`, removed `deลอ` and `โate`).

## [2026-12-28] ingest | Added `stream-unec2o95ku8` (`2026-12-27` เปิดฉากองค์ 2 ศึกสามก๊ก ของ GALACTICA MY-TH + Watch Party Tokusatsu)
- Acquired `raw/streams/stream-unec2o95ku8.md`, created `wiki/sources/stream-unec2o95ku8.md`, updated `wiki/topics/tokusatsu-watch-party.md` (`44 -> 45`), `wiki/overview.md` (`276` streams, `2026-12-27`), rebuilt `wiki/index.md`, enriched `skills/anibon-world-identity/references/Tokusatsu_Project_RED.md`, and cleaned 4 poisoned rules in `resources/garbled_replacements.json` (including `"Last Resort": ["อซา ซอร์ธ"]`).

## [2026-12-28] ingest | Added `stream-yf-yvgfk0ww` (`2026-12-28` โบ๊ต เริ่ม GIT GUD (นิดเดียว) ในเกม Deadlock)
- Acquired `raw/streams/stream-yf-yvgfk0ww.md`, created `wiki/sources/stream-yf-yvgfk0ww.md`, updated `wiki/games/deadlock.md` (`21 -> 22`), `wiki/overview.md` (`277` streams, `2026-12-28`), rebuilt `wiki/index.md`, enriched `skills/anibon-world-identity/references/Deadlock.md`, and cleaned 3 poisoned rules in `resources/garbled_replacements.json` (`deadl็อเรา`/`theล็อ`, `Radม`).

## [2026-12-29] ingest & behaviors | Completed `JjPDem5wd4w` & `n2lBaZ3hgzw` + 10 Webcam Behavior Scans (`95` total)
- Added `raw/streams/stream-jjpdem5wd4w.md`, `wiki/sources/stream-jjpdem5wd4w.md`, `wiki/sources/stream-n2lbaz3hgzw.md` (`278/278` parity), updated `wiki/overview.md` (`278` streams).
- Logged `errors=0` webcam behavior JSONs for 10 streams (`lioraevN4ak`, `d9WcOfxy35Q`, `NGRVT9TZUzI`, `UNEC2O95kU8`, `Yf-yVgfk0ww`, `JjPDem5wd4w`, `v43RoT4mIlA`, `x16nPHFLiHs`, `zk0MSVUSevI`, `eSygd9M-cD8`; `n2lBaZ3hgzw` is Private on YouTube), rebuilt `wiki/topics/boat-behaviors.md` + `wiki/index.md`, and verified `wiki_tool.py lint`.

## [2026-12-29] ingest (historical backfill) | Added `stream-xm3qbavjk_g` (`2026-06-04` 1 วิ หลังเวลา - วันที่ 2)
- Acquired `raw/streams/stream-xm3qbavjk_g.md`, created `wiki/sources/stream-xm3qbavjk_g.md`, updated `wiki/games/fate-grand-order.md` (`93 -> 94`), `wiki/overview.md` (`279` streams, kept `2026-12-28` latest), enriched `Fate_Grand_Order.md` nicknames/ASR guards, cleaned 10 poisoned rules in `garbled_replacements.json`, rebuilt `wiki/index.md`, and verified `wiki_tool.py lint`.
