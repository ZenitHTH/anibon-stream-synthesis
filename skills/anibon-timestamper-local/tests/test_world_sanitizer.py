import unittest
from process.world_sanitizer import (
    sanitize_pokemon_names,
    clean_token_stutters,
    ensure_outro_timestamp,
    diversify_repetitive_stamps,
)
from process.prompts import _extract_recent_opening_verbs


class TestWorldSanitizer(unittest.TestCase):
    def test_sanitize_pokemon_names_and_stutter(self):
        raw = "01:15:00 - [Gameplay] ใช้ การ์โชมป์ สู้ใน Zelda: Breath of the Wildild"
        step1 = sanitize_pokemon_names(raw)
        self.assertIn("การ์โชมป์ (Garchomp)", step1)

        step2 = clean_token_stutters(step1)
        self.assertNotIn("Wildild", step2)
        self.assertIn("Wild", step2)

    def test_ensure_outro_timestamp(self):
        existing = "07:00:00 - [Gameplay] สำรวจโซนภูเขาไฟ\n"
        last_chunk = "(07:23:15) ขอบคุณทุกคนมากครับ ราตรีสวัสดิ์เจอกันใหม่ไลฟ์หน้า บ๊ายบายครับ"

        updated = ensure_outro_timestamp(existing, last_chunk)
        self.assertIn("07:23:15 - [Ending]", updated)
        self.assertIn("ขอบคุณทุกคน", updated)

    def test_ensure_outro_not_duplicated(self):
        existing = "07:23:15 - [Ending] ปู่โบ๊ตกล่าวขอบคุณผู้ชมและปิดสตรีม\n"
        last_chunk = "(07:23:15) ขอบคุณทุกคนมากครับ ราตรีสวัสดิ์"

        # Should not duplicate if [Ending] stamp is already present in last minutes
        updated = ensure_outro_timestamp(existing, last_chunk)
        self.assertEqual(updated.count("[Ending]"), 1)

    def test_ensure_outro_upgrades_eof_talk_farewell_without_duplicate(self):
        existing = "03:56:16 - [Talk] กล่าวลาผู้ชมก่อนจบสตรีม\n"
        last_chunk = "(03:56:16) เจอกันครับโชคดีฮะ"

        updated = ensure_outro_timestamp(existing, last_chunk)
        non_empty = [l for l in updated.splitlines() if l.strip()]
        self.assertEqual(len(non_empty), 1)
        self.assertEqual(non_empty[0], "03:56:16 - [Ending] กล่าวลาผู้ชมก่อนจบสตรีม")

    def test_diversify_repetitive_stamps(self):
        raw = (
            "00:10:00 - [Talk] วิเคราะห์เนื้อเรื่องตอนที่ 1 ใน Bleach\n"
            "00:15:00 - [Talk] วิเคราะห์พลังของจูฮาบัช ใน Bleach\n"
            "00:20:00 - [Talk] วิเคราะห์บังไคของชินจิ ใน Bleach\n"
        )
        cleaned = diversify_repetitive_stamps(raw)
        lines = [l for l in cleaned.splitlines() if l.strip()]
        self.assertEqual(sum(1 for l in lines if "วิเคราะห์" in l), 1)
        self.assertIn("เจาะลึกพลังของจูฮาบัช", lines[1])
        self.assertNotIn("ใน Bleach", lines[1])
        self.assertIn("ชำแหละบังไคของชินจิ", lines[2])

    def test_extract_recent_opening_verbs(self):
        stamps = [
            "00:10:00 - [Talk] วิเคราะห์เนื้อเรื่อง Bleach",
            "00:15:00 - [Reaction] อึ้ง! บทกลอนตอนที่ 50",
        ]
        verbs = _extract_recent_opening_verbs(stamps)
        self.assertEqual(verbs, ["วิเคราะห์", "อึ้ง!"])

    def test_audit_uses_numeric_last_chunk_and_detects_goodnight_farewell(self):
        import tempfile
        from pathlib import Path
        from process.world_sanitizer import audit_and_sanitize_final_markdown, ensure_workspace_outro

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            chunks_dir = ws / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "chunk_99.txt").write_text("(03:45:00) เล่าเรื่องเกมต่อ", encoding="utf-8")
            (chunks_dir / "chunk_220.txt").write_text(
                "(08:16:13) ฝันดีครับผมเจอกันครับ\n(08:16:17) โชคดีครับเจอกันครับ",
                encoding="utf-8",
            )
            lines = ["08:15:41 - [Talk] แจ้งเปลี่ยนหัวข้อไลฟ์เพื่อสรุปประเด็นย้อนหลัง"]
            raw_updated = ensure_workspace_outro(lines, ws)
            self.assertTrue(any("08:16:17 - [Ending]" in line for line in raw_updated))

            cleaned, _ = audit_and_sanitize_final_markdown("\n".join(lines), ws)
            self.assertIn("08:16:17 - [Ending]", cleaned)

    def test_sanitize_ending_timestamps_downgrades_premature_and_drops_post_outro_talk(self):
        from process.world_sanitizer import sanitize_ending_timestamps
        lines = [
            "07:04:42 - [Ending] ขอบคุณโดเนทและกล่าวลาผู้ชม",
            "07:08:12 - [Talk] ส่องระบบ Operation Claw Break ใน CZN",
            "07:50:06 - [Ending] กล่าวลาผู้ชมพร้อมบอกฝันดีก่อนปิดไลฟ์",
            "07:50:24 - [Talk] วางแผนการเล่นเกมและยอมรับความผิดพลาด",
        ]
        out = sanitize_ending_timestamps(lines)
        self.assertEqual(len(out), 3)
        self.assertIn("07:04:42 - [Donation]", out[0])
        self.assertIn("07:08:12 - [Talk]", out[1])
        self.assertTrue(out[-1].startswith("07:50:06 - [Ending]"))

    def test_diversify_phut_thueng_uses_neutral_synonyms_only(self):
        raw = (
            "00:10:00 - [Talk] พูดถึงหนังเรื่อง A\n"
            "00:20:00 - [Talk] พูดถึงหนังเรื่อง B\n"
            "00:30:00 - [Talk] พูดถึงหนังเรื่อง C\n"
            "00:40:00 - [Talk] พูดถึงหนังเรื่อง D\n"
            "00:50:00 - [Talk] พูดถึงหนังเรื่อง E\n"
        )
        cleaned = diversify_repetitive_stamps(raw)
        for forbidden in ("เล่าเบื้องหลัง", "อัปเดต", "รำลึก"):
            self.assertNotIn(forbidden, cleaned)
        self.assertNotIn("00:20:00 - [Talk] พูดถึง", cleaned)


if __name__ == "__main__":
    unittest.main()
