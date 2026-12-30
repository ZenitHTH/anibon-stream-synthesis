---
title: "Stream d9WcOfxy35Q (2026-12-25 — โบ๊ต เมื่อไหร่จะเป็นโปร เกม Deadlock จ้ะ ?)"
category: "source"
video_id: "d9WcOfxy35Q"
upload_date: "2026-12-25"
duration: "03:44:02"
updated: "2026-12-26"
tags: ["stream", "deadlock", "gameplay", "mods", "nurse-harrow", "lady-geist", "paradox"]
raw_source: "raw/streams/stream-d9wcofxy35q.md"
status: "active"
---

# Stream d9WcOfxy35Q — `โบ๊ต เมื่อไหร่จะเป็นโปร เกม Deadlock จ้ะ ?` (2026-12-25)

- **YouTube**: https://www.youtube.com/watch?v=d9WcOfxy35Q
- **ความยาว**: `03:44:02` · `45` Timestamps / `5` ส่วน · **Raw Snapshot**: [stream-d9wcofxy35q.md](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/raw/streams/stream-d9wcofxy35q.md)
- **Timestamps เต็ม**: [anibon_timestamps.md](file:///Users/zenithth/youtube_d9WcOfxy35Q_workspace/anibon_timestamps.md)
- **หมายเหตุคุณภาพ**: ใช้ซับไทย YouTube + LiveChat (`459K`) + ล็อก `signals.json` ให้ `Deadlock.md` (ตัด signal bleed 28 chunks จาก `"โซโล"`/`"เล่นโพล"`/`"norma"`) + `enrich_chunks.py` (`100` chunks) + LM Studio `google/gemma-4-26b-a4b-qat` (`13.1 GB`, `103` calls, `errs=none`) + `whisper.cpp` + Stage 5 Visual Audit (ตรวจครบ 4 แมตช์พร้อมแบนเนอร์ Victory/Defeat, แก้ `GAME IS PAUSED`, `The Broker (Ghost of Christmas Present)`, และล้าง rule ผิด `Did Bill make nurse horority` กับ `Silver Har`).

## สรุปประเด็นหลักจากสตรีม
1. **เปิดไลฟ์ ส่อง Mod Manager & ถกเมต้า** (`00:00:00`–`00:49:30`): `ปู่โบ๊ต` เปิดจอ Pre-Roll *Haru Urara* (`00:00:00`) ก่อนเข้าทักทาย (`00:04:56`), ถกเมต้าสโนว์บอล *Seven* (`00:13:31`), แนะนำ *Better Build* Mod (`00:15:18`), เจาะกลไก *Nurse Harrow* (`00:18:13`), เปิด *Mods Store* ใน *Mod Manager* (`00:20:15`), วิเคราะห์ *Deadman Danny* (`00:23:42`), *Venator* (`00:26:31`), *Abrams vs Billy* (`00:31:31`), *Mina* (`00:36:00`), ทึ่งไอเทมคริสต์มาส *The Broker* ระหว่างลอง *Solomon* (`00:43:56`), และอ่านแจ้งเตือนข้อมูล **EasyDonate / EasyShop** รั่วไหลฉุกเฉิน (`00:49:30`).
2. **แมตช์ 1 (*Lady Geist* ชนะ) & แมตช์ 2 (*Paradox* ชนะ)** (`00:51:34`–`02:08:13`): เล่น **Lady Geist** (ม็อด *Silver Wolf*) บนแมพหิมะใหม่ ใส่ไอเทมคริสต์มาส *The Broker* จนคว้าชัย **`HIDDEN KING Victory`** (`01:28:38`); ต่อแมตช์ 2 ด้วย **Paradox** (ม็อด *Agnes Tachyon*), ชม *Paige* แจกโล่ 3 คน (`01:33:16`), แย่งกล่องคริสต์มาสใต้ดินหอระฆัง (`01:47:12`), รับไอเทม *The Broker (Ghost of Christmas Present)* (`02:00:48`), และชนะ **`ARCHMOTHER Victory`** (`02:08:13`).
3. **แมตช์ 3 ประเดิม *Nurse Harrow* ชนะ** (`02:09:27`–`02:55:12`): เทียบกลไก Headshot สกิล 3 กับ *Paradox* (`02:18:14`), เริ่มแมตช์ 3 หลังห้องก่อนหน้าถูกยกเลิก (`02:23:00`), บุก *Mid Boss* (`02:42:04`), เจอจังหวะเกมค้าง (`02:46:30`), ถกน้ำใจนักกีฬาหลัง `GAME IS PAUSED` (`02:50:23`), และปิดจ๊อบ **`ARCHMOTHER Victory`** (`02:55:12`).
4. **บิลด์ `958121` *Nurse Harrow* สายหมัด "Immortal"** (`02:56:21`–`03:11:02`): บ่นเก็บปลิงยาก (`02:56:21`), ส่อง **Build `958121`** แนว Secret Chinese สายต่อย (`02:58:53`), ทดสอบใน Hideout (`03:02:24`), ล้อ "แผนไฮเปอร์" (`03:05:47`), และแซวคู่หูกับ *Viscous* (`03:11:02`).
5. **แมตช์ 4 ปะทะ *Calico*–*Viscous* จบพ่ายแพ้** (`03:20:35`–`03:43:32`): สลับเลนรับส่งกล่องของขวัญท่ามกลางวงไฟต์ *Calico* (`03:20:35`), สะดุ้งโดนล้วงข้างหลัง (`03:28:16`), ฉีกตัวดันป้อมสวน 6 คน (`03:31:04`), รอดตายปาฏิหาริย์ (`03:36:48`), ปิดฉากพ่ายแพ้ **`HIDDEN KING Defeat`** (`03:42:50`), และบอกลาผู้ชม (`03:43:32`).

## หน้าเชื่อมโยงที่เกี่ยวข้อง
- [[deadlock]] · [[overview]]

## Observed Behaviors (Local Gemma 4)
- **Raw Log**: [stream-d9wcofxy35q.json](file:///Users/zenithth/.gemini/config/plugins/anibon-stream-synthesis/anibon_wiki/raw/behaviors/stream-d9wcofxy35q.json)
- **Sampled**: `42/42` frames (`errors=0`, spans=`8`)
- **Presence**: `at_desk`=40, `no_webcam`=2
- **Wardrobe**: `shirt_on`=40, `unknown`=2
- **Emotion**: `calm_talking`=38, `joy_flex`=2, `unknown`=2
