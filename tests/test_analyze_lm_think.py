"""Unit tests for scripts/analyze_lm_think.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "scripts"))
import analyze_lm_think  # noqa: E402


def _make_trace_file(path: Path) -> None:
    rows = [
        {"ts": "2026-11-27T10:00:00", "call_type": "text", "model": "gemma-4", "elapsed_s": 1.2,
         "prompt_tokens": 100, "completion_tokens": 20, "reasoning_tokens": 10, "errors": [],
         "think": "short ok", "content_preview": "00:01:00 - [Talk] Hi"},
        {"ts": "2026-11-27T10:01:00", "call_type": "text", "model": "gemma-4", "elapsed_s": 4.5,
         "finish_reason": "length", "prompt_tokens": 200, "completion_tokens": 400, "reasoning_tokens": 350,
         "errors": ["THINK_OVERFLOW", "TRUNCATED_LENGTH"], "think": "long reasoning loop...",
         "content_preview": "", "prompt_meta": {"system_preview": "sys", "prompt_preview": "user prompt"}},
        {"ts": "2026-11-27T10:02:00", "call_type": "vision", "model": "gemma-4-v", "elapsed_s": 2.0,
         "prompt_tokens": 300, "completion_tokens": 30, "reasoning_tokens": 50,
         "errors": ["EMPTY_CONTENT"], "think": "vision thought", "content_preview": ""},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _mock_resp(content: str, rsn: str, p_tok: int, c_tok: int, r_tok: int, finish: str = "stop") -> BytesIO:
    payload = {
        "choices": [{"finish_reason": finish, "message": {"content": content, "reasoning_content": rsn}}],
        "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "completion_tokens_details": {"reasoning_tokens": r_tok}},
    }
    return BytesIO(json.dumps(payload).encode("utf-8"))


class TestAnalyzeLmThink(unittest.TestCase):
    """Test analyze and probe CLI subcommands."""

    def test_analyze_json_aggregates_ranks_and_includes_prompt_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "trace.jsonl"
            _make_trace_file(trace)
            buf = StringIO()
            with redirect_stdout(buf):
                rc = analyze_lm_think.main(["analyze", str(trace), "--top", "2", "--json"])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["by_call_type"]["text"]["calls"], 2)
            self.assertEqual(out["by_call_type"]["vision"]["error_calls"], 1)
            self.assertEqual(out["worst_calls"][0]["errors"], ["THINK_OVERFLOW", "TRUNCATED_LENGTH"])
            self.assertEqual(out["worst_calls"][0]["prompt_meta"]["prompt_preview"], "user prompt")
            self.assertTrue(out["worst_calls"][0]["hints"])

    def test_analyze_call_type_filter_text_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "trace.jsonl"
            _make_trace_file(trace)
            buf = StringIO()
            with redirect_stdout(buf):
                rc = analyze_lm_think.main(["analyze", str(trace), "--call-type", "vision"])
            self.assertEqual(rc, 0)
            txt = buf.getvalue()
            self.assertIn("vision: calls=1 err_calls=1", txt)
            self.assertNotIn("- text:", txt)
            self.assertIn("EMPTY_CONTENT", txt)

    def test_probe_with_file_and_mocked_http(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pfile = Path(tmp) / "p.txt"
            pfile.write_text("Summarize chunk", encoding="utf-8")
            resp = _mock_resp("<think>inline</think>Final answer", "api rsn", 80, 25, 12)
            with patch("analyze_lm_think.resolve_endpoint", return_value="http://100.115.25.30:1234/v1/chat/completions"), \
                 patch("analyze_lm_think.get_loaded_models", return_value=["gemma-4-12b-it-qat@q4_k_xl"]), \
                 patch("urllib.request.urlopen", return_value=resp) as mock_open:
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = analyze_lm_think.main(["probe", "--prompt", str(pfile), "--system", "Be brief"])
            self.assertEqual(rc, 0)
            sent = json.loads(mock_open.call_args[0][0].data.decode("utf-8"))
            self.assertEqual(sent["messages"][1]["content"], "Summarize chunk")
            out = buf.getvalue()
            self.assertIn("api rsn", out)
            self.assertIn("Final answer", out)
            self.assertIn("think_tok=12", out)

    def test_probe_compare_side_by_side(self) -> None:
        r1 = _mock_resp("", "too much thinking", 50, 200, 180, finish="length")
        r2 = _mock_resp("Concise output", "short", 50, 15, 5, finish="stop")
        with patch("analyze_lm_think.resolve_endpoint", return_value="http://127.0.0.1:1234/v1/chat/completions"), \
             patch("analyze_lm_think.get_loaded_models", return_value=["qwen3"]), \
             patch("urllib.request.urlopen", side_effect=[r1, r2]):
            buf = StringIO()
            with redirect_stdout(buf):
                rc = analyze_lm_think.main(["probe", "--prompt", "A", "--compare", "B"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("think_tokens", out)
        self.assertIn("THINK_OVERFLOW", out)
        self.assertIn("Concise output", out)

    def test_cli_help_from_repo_root(self) -> None:
        res = subprocess.run(
            [sys.executable, "scripts/analyze_lm_think.py", "--help"],
            capture_output=True, text=True, cwd=str(_ROOT),
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("analyze", res.stdout)
        self.assertIn("probe", res.stdout)


if __name__ == "__main__":
    unittest.main()
