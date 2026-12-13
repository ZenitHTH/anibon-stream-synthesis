import unittest
from unittest.mock import patch
from process.summarizer import (
    generate_part_summary,
    assemble_parts,
    find_best_boundary,
)


class TestSummarizer(unittest.TestCase):

    def test_generate_part_summary(self):
        stamps = [
            "00:00:10 - [Greeting] เริ่มต้นสตรีม",
            "00:05:00 - [Talk] อัปเดตประเด็นข่าวเกม",
            "00:15:30 - [Gameplay] เริ่มเล่นเควสต์หลัก",
        ]
        summary = generate_part_summary(stamps)
        self.assertIn("เริ่มต้นสตรีม", summary)
        self.assertIn("เริ่มเล่นเควสต์หลัก", summary)

    def test_assemble_parts_borders(self):
        stamps = [
            f"00:{i:02d}:00 - [Talk] ประเด็นที่ {i} รายละเอียดสตรีมประจำวัน"
            for i in range(15)
        ]
        assembled = assemble_parts(stamps, deduplicate=False)
        self.assertIn("ส่วนที่ 1:", assembled)
        self.assertIn("ส่วนที่ 2:", assembled)
        self.assertIn("═" * 57, assembled)


    def test_find_best_boundary_snaps_to_transition(self):
        stamps = [
            f"00:{i:02d}:00 - [Talk] ประเด็นการเมืองข้อที่ {i}"
            for i in range(11)
        ] + [
            "00:11:00 - [Talk] ปู่โบ๊ตสรุปการพูดคุยเรื่องการเมืองและเตรียมเปลี่ยนไปคุยเรื่องความบันเทิง",
            "00:12:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 1",
            "00:13:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 2",
            "00:14:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 3",
            "00:15:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 4",
        ]
        # target_idx is 14, but stamp 11 has the transition marker.
        # Boundary should snap to 12 (ending block after stamp 11).
        best = find_best_boundary(stamps, target_idx=14, window=4)
        self.assertEqual(best, 12)

    def test_find_best_boundary_picks_closest_transition(self):
        stamps = [
            f"00:{i:02d}:00 - [Talk] ประเด็นการเมืองข้อที่ {i}"
            for i in range(11)
        ] + [
            "00:11:00 - [Talk] เข้าสู่ช่วงการพูดคุยย่อย",
            "00:12:00 - [Talk] ประเด็นการเมืองข้อที่ 11",
            "00:13:00 - [Talk] ปู่โบ๊ตสรุปการพูดคุยเรื่องการเมืองและเตรียมเปลี่ยนไปคุยเรื่องความบันเทิง",
            "00:14:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 1",
            "00:15:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 2",
        ]
        # target_idx is 14. Markers exist at 11 and 13.
        # Marker 13 (dist 1) is closer than marker 11 (dist 3).
        # Best boundary should snap to 14 (after stamp 13).
        best = find_best_boundary(stamps, target_idx=14, window=4)
        self.assertEqual(best, 14)

    def test_find_best_boundary_at_end_of_list(self):
        stamps = [f"00:{i:02d}:00 - [Talk] หัวข้อ {i}" for i in range(15)] + [
            "00:15:00 - [Talk] สรุปการพูดคุยเรื่องการเมืองและเตรียมเปลี่ยนไปคุยเรื่องความบันเทิง",
        ]
        # target_idx is 14. Last stamp (15) has the marker and must not be excluded.
        best = find_best_boundary(stamps, target_idx=14, window=4)
        self.assertEqual(best, 16)

    def test_assemble_parts_snaps_series_to_next_part(self):
        stamps = [
            f"00:{i:02d}:00 - [Talk] ประเด็นการเมืองข้อที่ {i}"
            for i in range(11)
        ] + [
            "00:11:00 - [Talk] ปู่โบ๊ตสรุปการพูดคุยเรื่องการเมืองและเตรียมเปลี่ยนไปคุยเรื่องความบันเทิง",
            "00:12:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 1",
            "00:13:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 2",
            "00:14:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 3",
            "00:15:00 - [Talk] รีวิวซีรีส์ Lanterns ตอนที่ 4",
        ]
        assembled = assemble_parts(stamps, deduplicate=False)
        parts = assembled.split("\n\n")
        self.assertEqual(len(parts), 2)
        # Part 1 ends with politics transition cue
        self.assertIn("สรุปการพูดคุยเรื่องการเมืองและเตรียมเปลี่ยนไปคุยเรื่องความบันเทิง", parts[0])
        self.assertNotIn("รีวิวซีรีส์ Lanterns", parts[0])
        # Part 2 starts with series discussion
        self.assertIn("รีวิวซีรีส์ Lanterns ตอนที่ 1", parts[1])

    def test_enforce_byte_cap_splits_and_renumbers(self):
        from process.summarizer import enforce_byte_cap
        b = "═" * 57
        big = "\n".join(f"00:{i:02d}:00 - [Talk] " + "ก" * 120 for i in range(20))
        md = f"{b}\n ส่วนที่ 1: หัวข้อ (⏱ เริ่ม: 00:00:00)\n{b}\n{big}\n\n{b}\n ส่วนที่ 2: ท้าย (⏱ เริ่ม: 00:30:00)\n{b}\n00:30:00 - [Chat] ปิดไลฟ์"
        out = enforce_byte_cap(md, limit=3500)
        parts = out.split("\n\n")
        self.assertGreater(len(parts), 2)
        for i, p in enumerate(parts, 1):
            self.assertLessEqual(len(p.encode("utf-8")), 3500)
            self.assertIn(f"ส่วนที่ {i}:", p)
        self.assertEqual(out.count("[Talk]"), 20)

    def test_enforce_byte_cap_multiline_header(self):
        from process.summarizer import enforce_byte_cap
        b = "═" * 57
        big = "\n".join(f"00:{i:02d}:00 - [Talk] " + "ก" * 120 for i in range(20))
        # 2-line header between borders
        md = f"{b}\n📌 ส่วนที่ 1: หัวข้อการวิเคราะห์\n(⏱ เริ่ม: 00:00:00)\n{b}\n{big}"
        out = enforce_byte_cap(md, limit=3500)
        parts = out.split("\n\n")
        self.assertGreater(len(parts), 1)
        for p in parts:
            # Check that borders are not duplicated (exactly 2 borders per part)
            self.assertEqual(p.count(b), 2)
            self.assertLessEqual(len(p.encode("utf-8")), 3500)

    def test_assemble_parts_macro_grouping_avoids_over_splitting(self):
        # 200 timestamps should NOT be chopped into 15+ micro parts
        stamps = [
            f"0{i//60}:{i%60:02d}:00 - [Talk] ประเด็นที่ {i} ในการสนทนา"
            for i in range(200)
        ]
        assembled = assemble_parts(stamps, deduplicate=False, enforce_byte_limit=False)
        parts = assembled.split("\n\n")
        # Macro grouping must produce 4 to 6 parts when byte splitting is disabled
        self.assertGreaterEqual(len(parts), 4)
        self.assertLessEqual(len(parts), 6)

    def test_assemble_parts_enforces_byte_cap_by_default(self):
        stamps = [
            f"0{i//60}:{i%60:02d}:00 - [Talk] ประเด็นที่ {i} ในการสนทนา"
            for i in range(200)
        ]
        assembled = assemble_parts(stamps, deduplicate=False)
        parts = assembled.split("\n\n")
        self.assertLess(len(parts), 15)
        for part in parts:
            self.assertLessEqual(len(part.encode("utf-8")), 3500)

    def test_run_local_summarizer_pass_enforces_byte_cap_by_default(self):
        from unittest.mock import patch
        from process.summarizer import run_local_summarizer_pass

        stamps = [f"{i * 5 // 60:02d}:{i * 5 % 60:02d}:00 - [Talk] หัวข้อ {i} " + ("ก" * 120) for i in range(25)]
        fake_llm_output = (
            "Part 1: 00:00:00\nSummary: เปิดสตรีมคุยข่าวใหญ่\n\n"
            "Part 2: 00:20:00\nSummary: ปิดท้ายสตรีม\n"
        )
        with patch("process.summarizer.call_local", return_value=fake_llm_output):
            md = run_local_summarizer_pass("http://127.0.0.1:1234", "test-model", stamps)

        self.assertIsNotNone(md)
        parts = md.split("\n\n")
        self.assertGreater(len(parts), 2)
        for part in parts:
            self.assertLessEqual(len(part.encode("utf-8")), 3500)

    @patch("process.summarizer.call_local")
    def test_prune_drops_non_verbatim(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)] + ["01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม"]
        reply_lines = stamps[10:50] + ["00:05:00 - [Talk] แต่งเอง"]
        mock_call.return_value = "\n".join(reply_lines)
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertNotIn("00:05:00 - [Talk] แต่งเอง", out)
        self.assertTrue(set(out) <= set(stamps))

    @patch("process.summarizer.call_local")
    def test_prune_falls_back_when_too_few(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)] + ["01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม"]
        mock_call.return_value = "\n".join(stamps[:3])
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertEqual(out, stamps)

    @patch("process.summarizer.call_local")
    def test_prune_falls_back_on_error(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)] + ["01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม"]
        mock_call.side_effect = RuntimeError("endpoint timeout")
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertEqual(out, stamps)

    @patch("process.summarizer.call_local")
    def test_prune_keeps_first_and_ending(self, mock_call):
        from process.summarizer import prune_essential
        from common.time import parse_ts
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)] + ["01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม"]
        mock_call.return_value = "\n".join(stamps[10:50])
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertIn(stamps[0], out)
        self.assertIn(stamps[-1], out)
        self.assertEqual(out, sorted(out, key=lambda l: parse_ts(l[:8])))

    @patch("process.summarizer.call_local")
    def test_prune_retains_boss_and_victory_milestones(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(98)] + [
            "01:38:00 - [Boss] ปะทะบอส Slaughtermill",
            "01:42:00 - [Victory] ปราบ Slaughtermill สำเร็จ",
            "01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม",
        ]
        mock_call.return_value = "\n".join(stamps[10:40])
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertIn("01:38:00 - [Boss] ปะทะบอส Slaughtermill", out)
        self.assertIn("01:42:00 - [Victory] ปราบ Slaughtermill สำเร็จ", out)
        self.assertIn("01:45:00 - [Ending] ปู่โบ๊ตขอบคุณผู้ชมและกล่าวปิดสตรีม", out)

    @patch("process.summarizer.call_local")
    def test_prune_skips_short_input(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"00:{i:02d}:00 - [Talk] หัวข้อ {i}" for i in range(30)]
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        mock_call.assert_not_called()
        self.assertEqual(out, stamps)

    def test_fill_pruned_gaps_eliminates_gaps_over_threshold(self):
        from process.summarizer import fill_pruned_gaps
        from common.time import parse_ts
        all_stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(0, 120, 2)]
        kept_stamps = [
            "00:00:00 - [Talk] หัวข้อ 0",
            "00:30:00 - [Talk] หัวข้อ 30",
            "01:20:00 - [Talk] หัวข้อ 80",
        ]
        filled = fill_pruned_gaps(kept_stamps, all_stamps, max_gap_sec=600)
        filled_ts = [parse_ts(s[:8]) for s in filled]
        for i in range(len(filled_ts) - 1):
            self.assertLessEqual(filled_ts[i + 1] - filled_ts[i], 600)
        self.assertTrue(set(filled) <= set(all_stamps))

    @patch("process.summarizer.call_local")
    def test_run_local_summarizer_pass_preserves_full_multiline_summary(self, mock_call):
        from process.summarizer import run_local_summarizer_pass
        stamps = [
            "00:00:00 - [Talk] วิเคราะห์การเมืองไทยเรื่องประกันสังคม",
            "00:10:00 - [Talk] เจาะลึกซีรีส์ Lanterns ของ James Gunn",
        ]
        fake_llm_output = (
            "Part 1: 00:00:00\n"
            "Summary: วิเคราะห์การเมืองไทยอย่างเข้มข้นเรื่องกองทุนประกันสังคมและการบริหารจัดการงบประมาณ.\n"
            "ชำแหละกลยุทธ์ของพรรคการเมืองและผลกระทบต่อผู้ประกันตนอย่างครบถ้วน.\n\n"
            "Part 2: 00:10:00\n"
            "Summary: เจาะลึกซีรีส์ Lanterns ของ James Gunn วิเคราะห์งานสร้าง CG และทิศทางจักรวาล DC.\n"
            "ถกประเด็นความสมจริงของซูเปอร์ฮีโร่เทียบกับคอมมิคต้นฉบับ.\n"
        )
        mock_call.return_value = fake_llm_output
        md = run_local_summarizer_pass("http://127.0.0.1:1234", "test-model", stamps)
        self.assertIsNotNone(md)
        self.assertIn("ชำแหละกลยุทธ์ของพรรคการเมืองและผลกระทบต่อผู้ประกันตนอย่างครบถ้วน.", md)
        self.assertIn("ถกประเด็นความสมจริงของซูเปอร์ฮีโร่เทียบกับคอมมิคต้นฉบับ.", md)

    def test_clean_caveman_text_strips_leading_streamer(self):
        from process.summarizer import clean_caveman_text
        stamp = "00:04:12 - [Greeting] ปู่โบ๊ตทักทายผู้ชมและแจ้งข่าว"
        self.assertEqual(clean_caveman_text(stamp), "00:04:12 - [Greeting] ทักทายผู้ชมและแจ้งข่าว")

    def test_clean_caveman_text_strips_filler_prefixes(self):
        from process.summarizer import clean_caveman_text
        stamp1 = "02:45:12 - [Talk] ปู่โบ๊ตพูดถึงเรื่องการแยกทางกันของ Blue Archive"
        self.assertEqual(clean_caveman_text(stamp1), "02:45:12 - [Talk] การแยกทางกันของ Blue Archive")
        stamp2 = "03:00:00 - [Talk] กล่าวถึงประเด็นลิขสิทธิ์เกม"
        self.assertEqual(clean_caveman_text(stamp2), "03:00:00 - [Talk] ประเด็นลิขสิทธิ์เกม")

    def test_clean_caveman_text_on_headers(self):
        from process.summarizer import clean_caveman_text
        header = "ปู่โบ๊ตวิเคราะห์อัปเดต Wuthering Waves และ Blue Archive"
        self.assertEqual(clean_caveman_text(header), "วิเคราะห์อัปเดต Wuthering Waves และ Blue Archive")

    def test_clean_caveman_text_strips_dual_track_prefix(self):
        from process.summarizer import clean_caveman_text
        stamp = "02:35:08 - [Talk] เฝ้าสำรวจ Phantom Blade Zero พร้อมวิจารณ์ระบบ AI ศัตรู"
        self.assertEqual(
            clean_caveman_text(stamp),
            "02:35:08 - [Talk] วิจารณ์ระบบ AI ศัตรู",
        )

    def test_build_summarizer_prompt_uses_numbered_index_and_range_slot(self):
        from process.summarizer_prompt import build_summarizer_prompt
        stamps = [f"{i * 4 // 60:02d}:{i * 4 % 60:02d}:00 - [Talk] ประเด็นที่ {i}" for i in range(120)]
        prompt = build_summarizer_prompt(stamps)
        self.assertIn("[001] 00:00:00", prompt)
        self.assertIn("[120]", prompt)
        self.assertIn("Range: [001]-", prompt)
        self.assertIn("<= 20 lines per part", prompt)

    def test_parse_summarizer_matches_handles_optional_range_line(self):
        from process.summarizer_prompt import parse_summarizer_matches
        raw = (
            "Part 1: 00:00:00\n"
            "Range: [001]-[010]\n"
            "Summary: ทักทายผู้ชม + อัปเดต Master Duel + วิเคราะห์ดราม่าข้อมูลหลุด FGO\n\n"
            "Part 2: 00:30:40\n"
            "Range: [011]-[025]\n"
            "Summary: แนะนำตัวละคร FGO และเจาะลึก Roadmap\n"
        )
        matches = parse_summarizer_matches(raw)
        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[0][0], "1")
        self.assertEqual(matches[0][1], "00:00:00")
        self.assertNotIn(" + ", matches[0][2])
        self.assertIn("Master Duel", matches[0][2])

    def test_generate_part_summary_caps_clause_length(self):
        stamps = [
            "05:50:00 - [Gameplay] ส่องประสิทธิภาพดาบแดงและเทคนิคการปัดป้องใน Phantom Blade Zero",
            "06:30:38 - [Story] รับชมคัทซีนเนื้อเรื่องการย้ายวิญญาณและแผนการร้ายใน Phantom Blade Zero",
            "09:20:00 - [Death] พ่ายแพ้บอสใหญ่ Phantom Blade Zero พร้อมระบายความหงุดหงิดเรื่อง Memory Leak ของเกม",
        ]
        summary = generate_part_summary(stamps)
        self.assertLessEqual(len(summary), 110)

    def test_clean_caveman_text_preserves_kard_and_strips_self_eval(self):
        from process.summarizer import clean_caveman_text
        stamp = "02:40:14 - [Talk] พูดถึงการ์ด TCG และการขายของที่เกี่ยวข้องกับอุลตร้าแมน"
        self.assertEqual(
            clean_caveman_text(stamp),
            "02:40:14 - [Talk] พูดถึงการ์ด TCG และการขายของที่เกี่ยวข้องกับอุลตร้าแมน",
        )
        header = "วิเคราะห์เนื้อเรื่องโอเมก้าฮอร์นและประเด็นราชันอสูรผงาด (Analyze Omega Horn story and Rajan issues) - Good."
        self.assertEqual(
            clean_caveman_text(header),
            "วิเคราะห์เนื้อเรื่องโอเมก้าฮอร์นและประเด็นราชันอสูรผงาด",
        )
        stutter = "00:08:50 - [Talk] รีวิวถังป๊อปคอร์นและโปรโมโมชั่นของ SF"
        self.assertIn("โปรโมชั่น", clean_caveman_text(stutter))
        self.assertNotIn("โปรโมโมชั่น", clean_caveman_text(stutter))

    def test_parse_summarizer_matches_does_not_bridge_across_parts(self):
        from process.summarizer_prompt import parse_summarizer_matches
        raw = (
            "Part 1: 00:01:32\n"
            "Range: [001]-[010]\n\n"
            "Part 2: 01:03:31\n"
            "Range: [011]-[020]\n"
            "Summary: วิเคราะห์เนื้อเรื่องโอเมก้าฮอร์น (Analyze Omega Horn story) - Good.\n"
        )
        matches = parse_summarizer_matches(raw)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0][0], "2")
        self.assertEqual(matches[0][1], "01:03:31")
        self.assertEqual(matches[0][2], "วิเคราะห์เนื้อเรื่องโอเมก้าฮอร์น")

    def test_parse_summarizer_matches_recovers_corrupted_hour_from_range(self):
        from process.summarizer_prompt import parse_summarizer_matches
        stamps = [
            "00:01:32 - [Intro] เปิดไลฟ์เตรียมความพร้อม",
            "01:12:01 - [Talk] วิพากษ์วงการโทกุซัตสึ",
            "02:25:16 - [WatchParty] เตรียมรับชมอุลตร้าแมนเทโอ",
        ]
        raw = (
            "Part 1: 00:01:32\nRange: [001]-[001]\nSummary: เปิดไลฟ์เตรียมความพร้อม\n\n"
            "Part 2: 00:12:01\nRange: [002]-[002]\nSummary: วิเคราะห์วงการโทกุซัตสึ\n\n"
            "Part 3: 00:25:16\nRange: [003]-[003]\nSummary: รับชมอุลตร้าแมนเทโอ\n"
        )
        matches = parse_summarizer_matches(raw, stamps=stamps)
        self.assertEqual([m[1] for m in matches], ["00:01:32", "01:12:01", "02:25:16"])

    def test_generate_part_summary_avoids_thai_mid_word_chopping(self):
        stamps = [
            "01:43:46 - [WatchParty] วิพากษ์ฉากต่อสู้และเทคนิคการถ่ายทำในหนังสั้น",
            "02:46:30 - [WatchParty] วิพากษ์การปรากฏตัวของไคจูและทฤษฎีการจำศีลใต้ดิน",
            "04:34:32 - [WatchParty] รับชมฉากการต่อสู้และวิพากษ์วิจารณ์การใช้พลัง",
        ]
        summary = generate_part_summary(stamps)
        self.assertLessEqual(len(summary), 110)
        for broken in ("เทคนิคการถ่", "ไคจูและทฤ", "วิพากษ์วิจ", "และเทคนิค", "และทฤษ"):
            self.assertNotIn(broken, summary)

    @patch("process.summarizer.call_local")
    def test_prune_accepts_bullet_prefixed_and_minor_trimmed_stamps(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อทดสอบยาวๆ หมายเลข {i}" for i in range(100)] + [
            "01:45:00 - [Ending] ขอบคุณผู้ชมและกล่าวปิดสตรีม"
        ]
        # Model prepends "- " / "1. " bullets and slightly shortens a few lines (~20 valid anchors)
        reply = [f"- {s}" for s in stamps[5:20]] + [
            f"1. {s[:28]} หมายเลข {i}" for i, s in zip(range(25, 31), stamps[25:31])
        ]
        mock_call.return_value = "\n".join(reply)
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertLess(len(out), len(stamps))
        self.assertIn(stamps[5], out)
        self.assertIn(stamps[-1], out)

    @patch("process.summarizer.call_local")
    def test_prune_accepts_bracket_index_selection_fast(self, mock_call):
        from process.summarizer import prune_essential
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)] + [
            "01:45:00 - [Ending] ขอบคุณผู้ชมและกล่าวปิดสตรีม"
        ]
        mock_call.return_value = ", ".join(f"[{i:03d}]" for i in range(1, 76, 3))
        out = prune_essential("http://127.0.0.1:1234", "test-model", stamps)
        self.assertIn(stamps[0], out)
        self.assertIn(stamps[3], out)
        self.assertIn(stamps[-1], out)

    def test_fill_pruned_gaps_prefers_gameplay_gacha_over_reaction(self):
        from process.summarizer import fill_pruned_gaps
        all_stamps = [
            "00:00:00 - [Intro] เปิดไลฟ์",
            "00:07:00 - [Gameplay] สลับมาเล่น Digimon Alysion",
            "00:07:30 - [Reaction] หัวเราะ",
            "00:15:00 - [Ending] ปิดสตรีม",
        ]
        filled = fill_pruned_gaps([all_stamps[0], all_stamps[-1]], all_stamps, max_gap_sec=600)
        self.assertIn("00:07:00 - [Gameplay] สลับมาเล่น Digimon Alysion", filled)

    def test_render_summarized_parts_includes_leading_intro_before_part1_ts(self):
        from process.summarizer import _render_summarized_parts
        stamps = [
            "00:00:00 - [Intro] เปิดไลฟ์รอผู้ชม",
            "00:05:00 - [Talk] คุยข่าวเกม",
            "00:20:00 - [Gameplay] เล่นเกมหลัก",
        ]
        matches = [("1", "00:05:00", "เปิดไลฟ์คุยข่าวเกม"), ("2", "00:20:00", "เล่นเกมหลัก")]
        md = _render_summarized_parts(matches, stamps)
        self.assertIsNotNone(md)
        self.assertIn("00:00:00 - [Intro] เปิดไลฟ์รอผู้ชม", md)
        self.assertIn("⏱ เริ่ม: 00:00:00", md)

    def test_generate_part_summary_avoids_dangling_preposition_and_midword_chop(self):
        from process.summarizer_prompt import _normalize_summary_connectors
        stamps = [
            "04:38:17 - [Reaction] ชะงักนิ่งเมื่อเปรียบเทียบความต่างระหว่างคนในและคนนอกที่มองการทำงานของบริษัท Project Moon",
            "05:28:30 - [Talk] ส่องตารางรายได้เกมระดับโลกและวิเคราะห์ความสำเร็จของ Monster Hunter Outlanders",
            "06:00:58 - [Talk] เล่ารายละเอียดการรวมร่างของ Voltron ในเวอร์ชั่น Prime Video พร้อมวิเคราะห์ดีไซน์หุ่นและชุดตัวละคร",
        ]
        summary = generate_part_summary(stamps)
        self.assertLessEqual(len(summary), 110)
        self.assertNotIn("เมื่อเปรียบ", summary)
        self.assertNotIn("รวมร่างของ", summary)
        self.assertFalse(summary.endswith(("ของ", "และ", "กับ", "เพื่อ")))

        cleaned = _normalize_summary_connectors("ส่องตารางรายได้ + เล่ารายละเอียดการรวมร่างของ")
        self.assertFalse(cleaned.endswith("ของ"))


    def test_render_summarized_parts_strips_ungrounded_game_bleed_and_keeps_acronym(self):
        from process.summarizer import _render_summarized_parts
        from process.summarizer_prompt import build_summarizer_prompt
        stamps = [
            "00:19:45 - [Talk] ส่องคลิปเกมแต่งบ้าน Petit Planet",
            "00:24:47 - [Talk] สับแหลก Digimon Alysion",
            "01:02:08 - [Gameplay] จัดทีม Agent ลงลุยโหมด Hollow ใน ZZZ",
            "01:20:40 - [Gacha] สุ่มตู้ Sunbringer ได้ 1 S",
            "01:25:00 - [Gameplay] ลุยโหมด Hollow ใน ZZZ ต่อ",
        ]
        matches = [
            ("1", "00:19:45", "สำรวจ Petit Planet วิเคราะห์ Digimon Alysion และวางแผนเล่น Hollow ใน Wuthering Waves"),
            ("2", "01:20:40", "สุ่มกาชาใน Zenless Zone Zero และทดสอบ Sunbringer"),
        ]
        md = _render_summarized_parts(matches, stamps)
        self.assertIsNotNone(md)
        part1, part2 = md.split("\n\n")
        self.assertNotIn("Wuthering Waves", part1)
        self.assertIn("วางแผนเล่น Hollow", part1)
        self.assertIn("Zenless Zone Zero", part2)

        prompt = build_summarizer_prompt(stamps, stream_title="ทำนา เพื่อเหล่า Sunbringer")
        self.assertIn("Stream Title (active context anchor): ทำนา เพื่อเหล่า Sunbringer", prompt)

    def test_prune_prompt_uses_context_wrapping_without_forced_math_cap(self):
        from process.prune import _build_prune_prompt
        stamps = [f"{i//60:02d}:{i%60:02d}:00 - [Talk] หัวข้อ {i}" for i in range(100)]
        prompt = _build_prune_prompt(stamps)
        self.assertNotIn("AT MOST", prompt)
        self.assertIn("CONTEXT AND SITUATION", prompt)
        self.assertIn("WRAP SAME-SITUATION NEIGHBORS", prompt)


if __name__ == "__main__":
    unittest.main()



