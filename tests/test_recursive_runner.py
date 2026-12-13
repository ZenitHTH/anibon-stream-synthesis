from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(_ROOT / "lib"))

from process.runners.recursive import (
    _chain_rolling_summary,
    _process_single_recursive_chunk,
    _update_topic_flow,
)


class TestRecursiveRollingSummary(unittest.TestCase):
    def test_chain_rolling_summary_preserves_genuine_continuation_and_2arg_compat(self) -> None:
        s1 = _chain_rolling_summary("A -> B", {"is_continuation": True, "updated_summary": "C"})
        self.assertEqual(s1, "A -> B -> C")
        s2 = _chain_rolling_summary(s1, {"is_continuation": True, "updated_summary": "D"})
        self.assertEqual(s2, "B -> C -> D")

    def test_chain_rolling_summary_resets_on_break_and_preserves_continuation_title(self) -> None:
        self.assertEqual(
            _chain_rolling_summary("A -> B", {"is_continuation": False, "chunk_summary": "Fresh"}),
            "Fresh",
        )
        # When is_continuation=True and no signal pivot occurred, new_topic_title alone must NOT reset chain
        self.assertEqual(
            _chain_rolling_summary(
                "A -> B",
                {"is_continuation": True, "new_topic_title": "New Segment", "chunk_summary": "Fresh"},
            ),
            "A -> B -> Fresh",
        )

    def test_chain_rolling_summary_unfreezes_when_updated_summary_repeats_tail(self) -> None:
        chained = _chain_rolling_summary(
            "chunk_53 -> chunk_54 (Starlighter) -> chunk_55",
            {"is_continuation": True, "updated_summary": "chunk_55", "chunk_summary": "chunk_56"},
        )
        self.assertEqual(chained, "chunk_54 (Starlighter) -> chunk_55 -> chunk_56")
        chained_next = _chain_rolling_summary(
            chained,
            {"is_continuation": True, "updated_summary": "chunk_56", "chunk_summary": "chunk_57"},
        )
        self.assertEqual(chained_next, "chunk_55 -> chunk_56 -> chunk_57")

    def test_chain_rolling_summary_resets_on_distinct_best_file_shift(self) -> None:
        prev_sig = {"best_file": "../anibon-world-identity/references/The_Game_Awards_2026.md"}
        curr_sig = {"best_file": "../anibon-world-identity/references/Golden_Joystick_Awards_2026.md"}
        chained = _chain_rolling_summary(
            "War Dogs hackers -> TGA 2026",
            {"is_continuation": True, "updated_summary": "Golden Joystick nominees"},
            signal=curr_sig,
            prev_signal=prev_sig,
        )
        self.assertEqual(chained, "Golden Joystick nominees")

    def test_cleared_best_file_preserves_lull_but_resets_on_clear_pivot(self) -> None:
        prev_sig = {"best_file": "../anibon-world-identity/references/Weiss_Schwarz.md"}
        lull_sig = {"best_file": None, "weighted_files": []}
        lull_res = {
            "is_continuation": True,
            "updated_summary": "Screen: Weiß Schwarz | Topic: waiting room check",
        }
        preserved = _chain_rolling_summary(
            "Screen: Weiß Schwarz | Topic: deck setup -> Screen: Weiß Schwarz | Topic: card revive",
            lull_res,
            signal=lull_sig,
            prev_signal=prev_sig,
        )
        self.assertIn("deck setup", preserved)
        self.assertIn("waiting room check", preserved)

        talk_sig = {
            "best_file": None,
            "weighted_files": [{"file": "references/stream/talk-stream.md", "score": 3.5}],
        }
        reset_talk = _chain_rolling_summary(
            "Screen: Weiß Schwarz | Topic: deck setup",
            {"is_continuation": True, "updated_summary": "Screen: Browser/Talk | Topic: Q&A"},
            signal=talk_sig,
            prev_signal=prev_sig,
        )
        self.assertEqual(reset_talk, "Screen: Browser/Talk | Topic: Q&A")

        screen_pivot = _chain_rolling_summary(
            "Screen: Weiß Schwarz | Topic: deck setup",
            {"is_continuation": True, "updated_summary": "Screen: Talk | Topic: closing chat"},
            signal=lull_sig,
            prev_signal=prev_sig,
        )
        self.assertEqual(screen_pivot, "Screen: Talk | Topic: closing chat")

    def test_update_topic_flow_backward_compat_and_signal_pivot(self) -> None:
        chunk = {"_idx": 54, "start_sec": 7200, "end_sec": 7350, "items": []}
        all_ts: list[str] = []
        res = {"is_continuation": True, "timestamps": [], "chunk_summary": "New game summary"}

        _, is_cont, topic, summary = _update_topic_flow(res, chunk, all_ts, "Old Topic", "Prev1 -> Prev2")
        self.assertTrue(is_cont)
        self.assertEqual(topic, "Old Topic")
        self.assertEqual(summary, "Prev1 -> Prev2 -> New game summary")

        _, _, _, pivoted = _update_topic_flow(
            res,
            chunk,
            all_ts,
            "Old Topic",
            "Prev1 -> Prev2",
            signal={"best_file": "GameB.md"},
            prev_signal={"best_file": "GameA.md"},
        )
        self.assertEqual(pivoted, "New game summary")

    def _run_chunk(
        self,
        ws: Path,
        ch_num: int,
        signals_map: dict,
        rolling_summary: str,
        model_res: dict,
        current_topic: str = "หัวข้อเดิม",
    ) -> tuple[str, str, list[str]]:
        chunks_dir = ws / "chunks"
        out_dir = ws / "recursive_outputs"
        chunks_dir.mkdir(exist_ok=True)
        out_dir.mkdir(exist_ok=True)
        cp = chunks_dir / f"chunk_{ch_num:02d}.txt"
        cp.write_text(
            f"CHUNK {ch_num:02d} | 00:10:00–00:12:30 | cutoff=00:12:15\n"
            "(00:10:05) สวัสดีครับทุกคน วันนี้มาดูเรื่องนี้กันต่อเลยนะครับ\n",
            encoding="utf-8",
        )
        captured_prompts: list[str] = []

        def fake_call_model(endpoint, model, prompt, keyframes, max_tokens, temperature, chunk_idx, args):
            captured_prompts.append(prompt)
            return json.dumps(model_res, ensure_ascii=False)

        with patch("process.runners.recursive._call_chunk_model", side_effect=fake_call_model):
            topic, summary = _process_single_recursive_chunk(
                chunk_path=cp,
                ch_num=ch_num,
                workspace=ws,
                output_dir=out_dir,
                endpoint="http://127.0.0.1:1234",
                model="test-model",
                lang="th",
                max_tokens=512,
                temperature=0.2,
                signals_map=signals_map,
                mappings=None,
                slides_dir=None,
                tiles_dir=ws / "frames",
                is_multimodal=False,
                world_identity_dir=None,
                glossary=None,
                args=None,
                all_timestamps=[],
                current_topic_title=current_topic,
                rolling_summary=rolling_summary,
                total_chunks=10,
            )
        return topic, summary, captured_prompts

    def test_process_single_recursive_chunk_resets_prompt_on_game_shift_and_lookback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            sigs = {
                "chunk_53": {"best_file": "../anibon-world-identity/references/The_Game_Awards_2026.md"},
                "chunk_54": {"best_file": "../anibon-world-identity/references/Golden_Joystick_Awards_2026.md"},
            }
            _, summary, prompts = self._run_chunk(
                ws,
                54,
                sigs,
                "Screen: Browser/Talk | Topic: Star Wars: Starlighter leak",
                {"is_continuation": True, "timestamps": [], "updated_summary": "Screen: Browser/Talk | Topic: Golden Joystick"},
            )
            self.assertNotIn("Starlighter", prompts[0])
            self.assertEqual(summary, "Screen: Browser/Talk | Topic: Golden Joystick")

            # Lookback across a cleared lull chunk_55 -> new game chunk_56
            sigs_lookback = {
                "chunk_54": {"best_file": "Blue_Archive.md"},
                "chunk_55": {"best_file": None, "weighted_files": []},
                "chunk_56": {"best_file": "Pokemon_PvP.md"},
            }
            _, summary2, prompts2 = self._run_chunk(
                ws,
                56,
                sigs_lookback,
                "Screen: Blue Archive | Topic: old BA event",
                {"is_continuation": True, "timestamps": [], "updated_summary": "Screen: Pokemon | Topic: PvP match"},
            )
            self.assertNotIn("old BA event", prompts2[0])
            self.assertEqual(summary2, "Screen: Pokemon | Topic: PvP match")

    def test_process_single_recursive_chunk_preserves_lull_and_resets_talk_pivot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            lull_sigs = {
                "chunk_07": {"best_file": "Blue_Archive.md"},
                "chunk_08": {"best_file": None, "weighted_files": [{"file": "references/stream/gaming-stream.md", "score": 6.0}]},
            }
            _, lull_sum, lull_prompts = self._run_chunk(
                ws,
                8,
                lull_sigs,
                "Screen: Blue Archive | Topic: story analysis",
                {"is_continuation": True, "timestamps": [], "updated_summary": "Screen: Blue Archive | Topic: continued talk"},
            )
            self.assertIn("story analysis", lull_prompts[0])
            self.assertEqual(lull_sum, "Screen: Blue Archive | Topic: story analysis -> Screen: Blue Archive | Topic: continued talk")

            talk_sigs = {
                "chunk_08": {"best_file": "Blue_Archive.md"},
                "chunk_09": {"best_file": None, "weighted_files": [{"file": "references/stream/talk-stream.md", "score": 4.0}]},
            }
            _, talk_sum, talk_prompts = self._run_chunk(
                ws,
                9,
                talk_sigs,
                "Screen: Blue Archive | Topic: story analysis",
                {"is_continuation": True, "timestamps": [], "updated_summary": "Screen: Browser/Talk | Topic: outro chat"},
            )
            self.assertNotIn("story analysis", talk_prompts[0])
            self.assertEqual(talk_sum, "Screen: Browser/Talk | Topic: outro chat")

    def test_signal_pivot_clears_stale_active_topic_and_screen_drift_updates_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            sigs = {
                "chunk_110": {"best_file": "references/stream/fgo-knowledge.md"},
                "chunk_111": {"best_file": "../anibon-world-identity/references/Genshin_Impact.md"},
            }
            topic, summary, prompts = self._run_chunk(
                ws,
                111,
                sigs,
                "Screen: Zenless Zone Zero | Topic: ฟาร์มเพชรใน FGO",
                {
                    "is_continuation": True,
                    "timestamps": [],
                    "chunk_summary": "บ่นเนื้อเรื่อง ZZZ ยาวเทียบกับเกนชิน",
                    "updated_summary": "Screen: Zenless Zone Zero | Topic: บ่นฟาร์มเพชรเทียบเกนชิน",
                },
                current_topic="วิเคราะห์ระบบเกม FGO",
            )
            self.assertNotIn("วิเคราะห์ระบบเกม FGO", prompts[0])
            self.assertNotEqual(topic, "วิเคราะห์ระบบเกม FGO")
            self.assertIn("ZZZ", topic)

            # Screen drift from Nikke -> Zenless Zone Zero even when signal best_file is None
            chunk = {"_idx": 53, "start_sec": 7100, "end_sec": 7250, "items": []}
            _, _, drift_title, drift_sum = _update_topic_flow(
                {
                    "is_continuation": True,
                    "timestamps": [],
                    "chunk_summary": "ลุย Deadly Assault ด้วย Remielle Dan",
                    "updated_summary": "Screen: Zenless Zone Zero | Topic: ลุย Deadly Assault",
                },
                chunk,
                [],
                "ทดสอบสกิล Sunbringer",
                "Screen: Goddess of Victory: Nikke | Topic: ข่าวสกิน Nikke",
                signal={"best_file": None, "weighted_files": []},
                prev_signal={"best_file": None, "weighted_files": []},
            )
            self.assertEqual(drift_title, "ลุย Deadly Assault ด้วย Remielle Dan")
            self.assertEqual(drift_sum, "Screen: Zenless Zone Zero | Topic: ลุย Deadly Assault")


if __name__ == "__main__":
    unittest.main()
