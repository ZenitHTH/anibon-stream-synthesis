---
title: "Behaviors Backfill Queue (จัดเรียงคิวทำ Behaviors)"
category: "topic"
updated: "2026-12-22"
tags: ["anibon", "behaviors", "queue"]
status: "active"
---

# Behaviors Backfill Queue

อัปเดตล่าสุด: `2026-12-22T21:59:34+07:00` (ข้อมูลจาก [behaviors_queue.json](../../raw/behaviors_queue.json))

## สรุปสถานะรวม

| กลุ่ม | จำนวน | หมายเหตุ |
| :--- | ---: | :--- |
| เสร็จแล้ว (cropped-webcam สะอาด) | **60** | `local_webcam_chunk` 29 + `hls_webcam_480p` 31 (`err=0`, `bad_no_webcam=0`) |
| **Phase 1**: Legacy `storyboard_tiles` | **19** | แบ่ง 5 ชุด (ชุดละ 4 ไลฟ์ เลี่ยง YouTube bot-check) |
| **Phase 2**: Unscanned ที่มีไฟล์ในเครื่อง (0-YT) | **0** | เสร็จครบแล้ว (`UXxX1x07eow` 91/91) |
| **Phase 3A**: Unscanned ไม่มีวันที่ (`upload_date: unknown`) | **4** | สตรีมใหม่ช่วงปลายปี 2026 |
| **Phase 3B**: Unscanned มีวันที่ (YouTube HLS) | **185** | แบ่ง 47 ชุด (ชุดละ 4 ไลฟ์ ใหม่→เก่า) |
| **รวมใน `wiki/sources/`** | **268** | `events` ที่บันทึกแล้วทั้งหมด `5,710` |

## Phase 1 — Legacy `storyboard_tiles` (19 ไลฟ์, ชุดละ 4 ไลฟ์ ใหม่ → เก่า)

### L-01 (4 ไลฟ์)

```bash
python3 -X utf8 /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/scripts/backfill_behaviors_archive.py --cookies "$HOME/youtube_cookies.txt" --upgrade-storyboard --only-ids "U-WNHJSc4yc,1M3UoHD8EuM,D0bHZY-zE2o,4wTekZrPkM4" --pause-file /tmp/behavior.pause --write-wiki
```

| # | วันที่ | Video ID | เฟรมเดิม | หัวข้อ |
| ---: | :--- | :--- | ---: | :--- |
| 1 | `2026-11-08` | [`U-WNHJSc4yc`](https://www.youtube.com/watch?v=U-WNHJSc4yc) | 68 | ไปเรื่อย ไม่มีแผน Ver. อะไรก็ได้ ที่ไม่ใช่ข่าวบุ๋ม \| ANIBON |
| 2 | `2026-10-31` | [`1M3UoHD8EuM`](https://www.youtube.com/watch?v=1M3UoHD8EuM) | 5 | เฟล |
| 3 | `2026-10-30` | [`D0bHZY-zE2o`](https://www.youtube.com/watch?v=D0bHZY-zE2o) | 96 | ไปเรื่อย ไม่มีแผน Ver. นั่งดู (ด่า) รางดาว 4.7 , ลองเล่น Mirrors High ,  |
| 4 | `2026-10-29` | [`4wTekZrPkM4`](https://www.youtube.com/watch?v=4wTekZrPkM4) | 73 | ผมลองกลายเป็น 'นายก' (แบบไทยๆ) ในเกม The Lands \| ANIBON |

### L-02 (4 ไลฟ์)

```bash
python3 -X utf8 /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/scripts/backfill_behaviors_archive.py --cookies "$HOME/youtube_cookies.txt" --upgrade-storyboard --only-ids "1-hkcjk6-2Y,L-IbFdrOBQQ,DhiNViFhKsQ,J9cTwZW-YSk" --pause-file /tmp/behavior.pause --write-wiki
```

| # | วันที่ | Video ID | เฟรมเดิม | หัวข้อ |
| ---: | :--- | :--- | ---: | :--- |
| 1 | `2026-10-26` | [`1-hkcjk6-2Y`](https://www.youtube.com/watch?v=1-hkcjk6-2Y) | 24 | LIVE 🔴 Reaction - ตอนสุดท้าย ของ Bleach: TYBW - The Calamity รายงานอนิเม |
| 2 | `2026-10-23` | [`L-IbFdrOBQQ`](https://www.youtube.com/watch?v=L-IbFdrOBQQ) | 98 | ไปเรื่อย ไม่มีแผน Ver. ปั่นเด็ก 14 ให้เป็น Grand ในเกม FGO , ไลฟ์อัพเดท  |
| 3 | `2026-10-22` | [`DhiNViFhKsQ`](https://www.youtube.com/watch?v=DhiNViFhKsQ) | 105 | ปู่โบ๊ต ลงนรก ที่นรกจริงๆ ใน Minecraft แต่ว่า ... \| ANIBON |
| 4 | `2026-10-19` | [`J9cTwZW-YSk`](https://www.youtube.com/watch?v=J9cTwZW-YSk) | 50 | อู้ ... รอดู BLEACH ตอน 4 ทุ่มครึ่ง \| ANIBON |

### L-03 (4 ไลฟ์)

```bash
python3 -X utf8 /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/scripts/backfill_behaviors_archive.py --cookies "$HOME/youtube_cookies.txt" --upgrade-storyboard --only-ids "9uqJEwRuadw,DsLJwEPE2PA,5Aiamv3nfGw,O8D4bpcvA9s" --pause-file /tmp/behavior.pause --write-wiki
```

| # | วันที่ | Video ID | เฟรมเดิม | หัวข้อ |
| ---: | :--- | :--- | ---: | :--- |
| 1 | `2026-10-19` | [`9uqJEwRuadw`](https://www.youtube.com/watch?v=9uqJEwRuadw) | 17 | LIVE 🔴 Reaction - ตอนที่ 9 ของ Bleach: TYBW - The Calamity รายงานอนิเมะ  |
| 2 | `2026-10-18` | [`DsLJwEPE2PA`](https://www.youtube.com/watch?v=DsLJwEPE2PA) | 50 | ปู่โบ๊ต ติดเกม Minecraft แต่ว่า ... \| ANIBON |
| 3 | `2026-10-17` | [`5Aiamv3nfGw`](https://www.youtube.com/watch?v=5Aiamv3nfGw) | 70 | ไปเรื่อย ไม่มีแผน Ver. ท้าทาย Verity , พูดคุยหนังใหม่ Narnia , เปิดโลก C |
| 4 | `2026-10-16` | [`O8D4bpcvA9s`](https://www.youtube.com/watch?v=O8D4bpcvA9s) | 66 | อู้ ... เพราะมัวแต่เล่น LEGO Fortnite และ เกมหมา \| ANIBON |

### L-04 (4 ไลฟ์)

```bash
python3 -X utf8 /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/scripts/backfill_behaviors_archive.py --cookies "$HOME/youtube_cookies.txt" --upgrade-storyboard --only-ids "McgRhdbJXlU,2ydpC5g-dPY,KGu4F_aZoXE,0gZBSZPmMIA" --pause-file /tmp/behavior.pause --write-wiki
```

| # | วันที่ | Video ID | เฟรมเดิม | หัวข้อ |
| ---: | :--- | :--- | ---: | :--- |
| 1 | `2026-10-12` | [`McgRhdbJXlU`](https://www.youtube.com/watch?v=McgRhdbJXlU) | 78 | ไปเรื่อย ไม่มีแผน Ver. บ่น Lanterns , ชัยชนะ ของ ประกันสังคม , วงการอนิเ |
| 2 | `2026-10-10` | [`2ydpC5g-dPY`](https://www.youtube.com/watch?v=2ydpC5g-dPY) | 65 | ไปเรื่อย ไม่มีแผน Ver. ครบรอบ 1 ปี ของ Chaos Zero Nightmare \| ANIBON |
| 3 | `2026-10-08` | [`KGu4F_aZoXE`](https://www.youtube.com/watch?v=KGu4F_aZoXE) | 51 | ปู่โบ๊ต เลิกเล่น เกมกาชา 😇 แต่ดันกลับมาติด Zelda: Breath of the Wild แทน |
| 4 | `2026-10-06` | [`0gZBSZPmMIA`](https://www.youtube.com/watch?v=0gZBSZPmMIA) | 48 | ...  Endfield  Deadlock  ?! \| ANIBON |

### L-05 (3 ไลฟ์)

```bash
python3 -X utf8 /Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/scripts/backfill_behaviors_archive.py --cookies "$HOME/youtube_cookies.txt" --upgrade-storyboard --only-ids "HXOwYwZiJgU,FfWBG9F4Jww,K3X6bYYCYiU" --pause-file /tmp/behavior.pause --write-wiki
```

| # | วันที่ | Video ID | เฟรมเดิม | หัวข้อ |
| ---: | :--- | :--- | ---: | :--- |
| 1 | `2026-10-05` | [`HXOwYwZiJgU`](https://www.youtube.com/watch?v=HXOwYwZiJgU) | 44 | สัปดาห์แห่งการหวนคืน 🔴 และเปิดตัวอสรพิษ 🐍 + Watch Party - Tokusatsu - ปร |
| 2 | `2026-10-02` | [`FfWBG9F4Jww`](https://www.youtube.com/watch?v=FfWBG9F4Jww) | 47 | อยู่ดีๆ เกิดอะไรขึ้นกับ Deadlock ?! \| ANIBON |
| 3 | `2026-09-27` | [`K3X6bYYCYiU`](https://www.youtube.com/watch?v=K3X6bYYCYiU) | 36 | ปู่โบ๊ต กลับมา GIT GUD ในเกม Pokémon Champions \| ANIBON |

## Phase 3A — Unscanned ไม่มีวันที่ (4 ไลฟ์)

- [`-BSKB3ytPuQ`](https://www.youtube.com/watch?v=-BSKB3ytPuQ) — ไปเรื่อย ดูประกาศเกม Ver. งาน Game Awards 2026 , อัพเดทใหม่ WuWa 4.0 + รางดาว 4.8
- [`HVCutcQ_aS0`](https://www.youtube.com/watch?v=HVCutcQ_aS0) — 
- [`e0E6VqsZUoI`](https://www.youtube.com/watch?v=e0E6VqsZUoI) — ผม เกลียด Wo Long ... แต่เพราะ สามก๊ก เลยเล่นต่อ ...
- [`x16nPHFLiHs`](https://www.youtube.com/watch?v=x16nPHFLiHs) — ปู่โบ๊ต กลับมาทรมาน ใน Hollow Knight: Silksong - Sea of Sorrow

## Phase 3B — สรุป Unscanned มีวันที่ตามเดือน (185 ไลฟ์)

| เดือน | จำนวน |
| :--- | ---: |
| `2026-11` | 5 |
| `2026-10` | 19 |
| `2026-09` | 35 |
| `2026-08` | 40 |
| `2026-07` | 41 |
| `2026-06` | 17 |
| `2026-05` | 1 |
| `2026-04` | 3 |
| `2026-03` | 2 |
| `2026-02` | 3 |
| `2026-01` | 3 |
| `2025-12` | 2 |
| `2025-11` | 3 |
| `2025-10` | 7 |
| `2025-09` | 2 |
| `2025-08` | 1 |
| `2025-01` | 1 |
