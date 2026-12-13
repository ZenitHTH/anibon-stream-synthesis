from __future__ import annotations

import http.server
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
LAUNCH_SH = SCRIPTS_DIR / "launch_local.sh"
LAUNCH_BAT = SCRIPTS_DIR / "launch_local.bat"
LAUNCH_PS1 = SCRIPTS_DIR / "launch_local.ps1"

_STUB_PYTHON = """#!/usr/bin/env bash
set -euo pipefail
LOG="${TEST_STUB_LOG:?}"
python_real="/usr/bin/python3"
if [[ ! -x "$python_real" ]]; then
  python_real="$(command -v -p python3 2>/dev/null || true)"
fi
# Strip -u / -X utf8 before inspecting target script
args=("$@")
script=""
rest=()
i=0
while [[ $i -lt ${#args[@]} ]]; do
  a="${args[$i]}"
  if [[ "$a" == "-u" ]]; then
    i=$((i + 1))
    continue
  elif [[ "$a" == "-X" ]]; then
    i=$((i + 2))
    continue
  elif [[ -z "$script" ]]; then
    script="$a"
    i=$((i + 1))
  else
    rest+=("$a")
    i=$((i + 1))
  fi
done
{
  printf 'PYTHON_CALL|%s' "$script"
  for r in "${rest[@]}"; do printf '|%s' "$r"; done
  printf '|ENV:PYTHONUTF8=%s,PYTHONIOENCODING=%s,LANG=%s,LC_ALL=%s,USE_AUDIOCPP=%s,WHISPER=%s,AUDIOCPP=%s\\n' \
    "${PYTHONUTF8:-}" "${PYTHONIOENCODING:-}" "${LANG:-}" "${LC_ALL:-}" \
    "${USE_AUDIOCPP:-}" "${WHISPER_ENDPOINT:-}" "${AUDIOCPP_URL:-}"
} >> "$LOG"

case "$script" in
  *prepare_video.py)
    ws=""
    url="${rest[0]:-}"
    j=0
    while [[ $j -lt ${#rest[@]} ]]; do
      if [[ "${rest[$j]}" == "--workspace" ]]; then
        ws="${rest[$((j + 1))]}"
      fi
      j=$((j + 1))
    done
    if [[ -n "$ws" ]]; then
      mkdir -p "$ws/chunks"
      printf '00:00:00 hello\\n' > "$ws/chunks/chunk_00.txt"
      printf '%s\\n' "$url" > "$ws/.video_url"
    fi
    ;;
  *process_chunks_local.py)
    ws="${rest[0]:-}"
    if [[ -n "$ws" ]]; then
      printf '00:00:00 - [Intro] test\\n' > "$ws/all_timestamps.txt"
      printf '00:00:00 - [Intro] test\\n' > "$ws/anibon_timestamps.md"
    fi
    ;;
esac
exit 0
"""

_STUB_YTDLP = """#!/usr/bin/env bash
set -euo pipefail
LOG="${TEST_STUB_LOG:?}"
client="default"
simulate="0"
out_file=""
args=("$@")
i=0
while [[ $i -lt ${#args[@]} ]]; do
  a="${args[$i]}"
  if [[ "$a" == "--extractor-args" ]]; then
    val="${args[$((i + 1))]}"
    client="${val#youtube:player_client=}"
    i=$((i + 2))
    continue
  elif [[ "$a" == "--simulate" || "$a" == "-s" ]]; then
    simulate="1"
  elif [[ "$a" == "-o" ]]; then
    out_file="${args[$((i + 1))]}"
    i=$((i + 2))
    continue
  fi
  i=$((i + 1))
done
printf 'YTDLP_CALL|client=%s|simulate=%s|args=%s\\n' "$client" "$simulate" "$*" >> "$LOG"

good_clients="${TEST_GOOD_CLIENTS:-ios}"
is_good="0"
for gc in $good_clients; do
  if [[ "$client" == "$gc" ]]; then
    is_good="1"
    break
  fi
done
if [[ "$is_good" != "1" ]]; then
  echo "ERROR: [youtube] client '$client' unavailable" >&2
  exit 1
fi
if [[ "$simulate" == "1" ]]; then
  echo "18 360p mp4"
  exit 0
fi
if [[ -n "$out_file" ]]; then
  printf 'FAKE_MP4_DATA' > "$out_file"
fi
exit 0
"""

_STUB_CURL = """#!/usr/bin/env bash
set -euo pipefail
LOG="${TEST_STUB_LOG:?}"
url=""
auth=""
args=("$@")
i=0
while [[ $i -lt ${#args[@]} ]]; do
  a="${args[$i]}"
  if [[ "$a" == "-H" ]]; then
    hdr="${args[$((i + 1))]}"
    if [[ "$hdr" == Authorization:* ]]; then
      auth="$hdr"
    fi
    i=$((i + 2))
    continue
  elif [[ "$a" == "-w" || "$a" == "--max-time" || "$a" == "-m" ]]; then
    i=$((i + 2))
    continue
  elif [[ "$a" == http://* || "$a" == https://* ]]; then
    url="$a"
  fi
  i=$((i + 1))
done
printf 'CURL_CALL|url=%s|auth=%s\\n' "$url" "$auth" >> "$LOG"

if [[ "${TEST_CURL_FAIL:-0}" == "1" ]]; then
  echo "curl: (7) Failed to connect to ${url}: Connection refused" >&2
  exit 7
fi
if [[ "$url" == */api/v1/models ]]; then
  if [[ "${TEST_LMS_MODELS_MODE:-loaded}" == "empty" ]]; then
    printf '{"models":[{"key":"gemma-4","loaded_instances":[]}]}\\n200'
  elif [[ "${TEST_LMS_MODELS_MODE:-loaded}" == "nomodels" ]]; then
    printf '{"models":[]}\\n200'
  elif [[ "${TEST_LMS_MODELS_MODE:-loaded}" == "404" ]]; then
    printf '{"detail":"Not Found"}\\n404'
  else
    printf '{"models":[{"key":"gemma-4","loaded_instances":[{"id":"gemma-4"}]}]}\\n200'
  fi
  exit 0
fi
if [[ "${TEST_MODELS_HTTP_CODE:-200}" != "200" ]]; then
  printf '{"error":"auth failed"}\\n%s' "${TEST_MODELS_HTTP_CODE}"
  exit 0
fi
printf '{"data":[{"id":"gemma-4"}]}\\n200'
exit 0
"""


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IRUSR | stat.S_IWUSR)


class TestLaunchLocalSh(unittest.TestCase):
    """Subprocess behavioral tests for launch_local.sh."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.log_file = self.root / "calls.log"
        _write_exec(self.bin_dir / "python3", _STUB_PYTHON)
        _write_exec(self.bin_dir / "yt-dlp", _STUB_YTDLP)
        _write_exec(self.bin_dir / "curl", _STUB_CURL)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_sh(self, args: list[str], extra_env: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["TEST_STUB_LOG"] = str(self.log_file)
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            ["bash", str(LAUNCH_SH), *args],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        lines = self.log_file.read_text(encoding="utf-8").splitlines() if self.log_file.exists() else []
        return proc, lines

    def test_video_id_runs_full_pipeline_and_scans_ytdlp_clients(self) -> None:
        proc, lines = self._run_sh(
            ["dQw4w9WgXcQ", "10.0.0.5:8080", "auto", "th"],
            {"TEST_GOOD_CLIENTS": "ios"},
        )
        self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}\nstdout={proc.stdout}")
        ws = self.home / "youtube_dQw4w9WgXcQ_workspace"
        self.assertTrue((ws / "video_720p.mp4").is_file())
        self.assertGreater((ws / "video_720p.mp4").stat().st_size, 0)

        yt_calls = [ln for ln in lines if ln.startswith("YTDLP_CALL|")]
        self.assertGreaterEqual(len(yt_calls), 3)
        self.assertIn("client=android|simulate=1", yt_calls[0])
        self.assertIn("client=ios|simulate=1", yt_calls[1])
        self.assertIn("client=ios|simulate=0", yt_calls[2])
        self.assertIn("--merge-output-format mp4", yt_calls[2])

        py_calls = [ln for ln in lines if ln.startswith("PYTHON_CALL|")]
        scripts = [ln.split("|")[1] for ln in py_calls]
        self.assertTrue(any(s.endswith("prepare_video.py") for s in scripts), scripts)
        self.assertTrue(any(s.endswith("process_chunks_local.py") for s in scripts), scripts)
        self.assertTrue(any(s.endswith("audit_gaps.py") for s in scripts), scripts)
        self.assertTrue(any(s.endswith("check_sections.py") for s in scripts), scripts)

        prep_line = next(ln for ln in py_calls if "prepare_video.py" in ln)
        self.assertIn("https://www.youtube.com/watch?v=dQw4w9WgXcQ", prep_line)
        self.assertIn("--format|txt", prep_line)
        self.assertIn("--live-chat", prep_line)
        self.assertIn("--whisper-fallback", prep_line)

        proc_line = next(ln for ln in py_calls if "process_chunks_local.py" in ln)
        self.assertIn("--endpoint|http://10.0.0.5:8080/v1/chat/completions", proc_line)
        self.assertIn("--reaction-verify", proc_line)
        self.assertIn(f"--video-file|{ws}/video_720p.mp4", proc_line)
        self.assertIn("--video-url|https://www.youtube.com/watch?v=dQw4w9WgXcQ", proc_line)
        self.assertIn("USE_AUDIOCPP=1", proc_line)

    def test_url_variants_and_existing_workspace_resolution(self) -> None:
        proc, _ = self._run_sh(["https://youtu.be/AbCdEf12345?si=xyz"], {"TEST_GOOD_CLIENTS": "default"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.home / "youtube_AbCdEf12345_workspace").is_dir())

        self.log_file.unlink()
        ws = self.home / "youtube_AbCdEf12345_workspace"
        proc2, lines2 = self._run_sh([str(ws)], {"TEST_GOOD_CLIENTS": "default"})
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertFalse(any("prepare_video.py" in ln for ln in lines2), lines2)
        self.assertFalse(any("YTDLP_CALL|" in ln for ln in lines2), lines2)
        self.assertTrue(any("process_chunks_local.py" in ln for ln in lines2), lines2)

    def test_endpoint_normalization_and_no_127_fallback(self) -> None:
        proc, lines = self._run_sh(
            ["dQw4w9WgXcQ", "https://api.tokenme.limited/api/v1/chat/completions"],
            {"TOKENME_API_KEY": "sk-test-123", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        curl_lines = [ln for ln in lines if ln.startswith("CURL_CALL|")]
        self.assertTrue(any("url=https://api.tokenme.limited/api/v1/models|auth=Authorization: Bearer sk-test-123" in ln for ln in curl_lines), curl_lines)
        proc_line = next(ln for ln in lines if "process_chunks_local.py" in ln)
        self.assertIn("--endpoint|https://api.tokenme.limited/api/v1/chat/completions", proc_line)

        self.log_file.unlink()
        fail_proc, fail_lines = self._run_sh(
            ["dQw4w9WgXcQ", "100.115.25.30"],
            {"TEST_CURL_FAIL": "1", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertNotEqual(fail_proc.returncode, 0)
        combined = fail_proc.stdout + fail_proc.stderr
        self.assertIn("100.115.25.30", combined)
        self.assertNotIn("127.0.0.1", "\n".join(fail_lines))
        self.assertFalse(any("process_chunks_local.py" in ln for ln in fail_lines))

    def test_loaded_model_zero_exits_without_autolaunch(self) -> None:
        proc, lines = self._run_sh(
            ["dQw4w9WgXcQ", "100.115.25.30"],
            {"TEST_LMS_MODELS_MODE": "empty", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("No model", proc.stdout + proc.stderr)
        self.assertFalse(any("process_chunks_local.py" in ln for ln in lines))
        self.assertFalse(any("/models/load" in ln for ln in lines))

    def test_all_ytdlp_clients_fail_exits_nonzero_with_summary(self) -> None:
        proc, lines = self._run_sh(["dQw4w9WgXcQ"], {"TEST_GOOD_CLIENTS": "none"})
        self.assertNotEqual(proc.returncode, 0)
        ws = self.home / "youtube_dQw4w9WgXcQ_workspace"
        self.assertFalse((ws / "video_720p.mp4").exists())
        self.assertTrue(any("YTDLP_CALL|" in ln for ln in lines), lines)
        combined = proc.stdout + proc.stderr
        self.assertIn("android", combined)
        self.assertIn("default", combined)
        self.assertFalse(any("process_chunks_local.py" in ln for ln in lines))

    def test_live_pid_prevents_duplicate_run(self) -> None:
        ws = self.home / "youtube_dQw4w9WgXcQ_workspace"
        ws.mkdir(parents=True)
        (ws / "timestamper.pid").write_text(str(os.getpid()), encoding="utf-8")
        proc, lines = self._run_sh([str(ws)])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("already running", proc.stdout + proc.stderr)
        self.assertFalse(any("process_chunks_local.py" in ln for ln in lines))

    def test_preserves_thai_utf8_locale_without_forcing_en_us(self) -> None:
        proc, lines = self._run_sh(
            ["dQw4w9WgXcQ"],
            {"LANG": "th_TH.UTF-8", "LC_ALL": "th_TH.UTF-8", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc_line = next(ln for ln in lines if "process_chunks_local.py" in ln)
        self.assertIn("PYTHONUTF8=1", proc_line)
        self.assertIn("PYTHONIOENCODING=utf-8", proc_line)
        self.assertIn("LANG=th_TH.UTF-8", proc_line)
        self.assertIn("LC_ALL=th_TH.UTF-8", proc_line)

    def test_stage1_receives_audiocpp_env_and_redownloads_zero_byte_video(self) -> None:
        ws = self.home / "youtube_-9tzwgn1g8g_workspace"
        ws.mkdir(parents=True)
        (ws / "video_720p.mp4").write_bytes(b"")
        proc, lines = self._run_sh(
            ["https://www.youtube.com/live/-9tzwgn1g8g?t=60"],
            {"TEST_GOOD_CLIENTS": "android"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        prep_line = next(ln for ln in lines if "prepare_video.py" in ln)
        self.assertIn("USE_AUDIOCPP=1", prep_line)
        self.assertTrue(any("YTDLP_CALL|client=android|simulate=0" in ln for ln in lines), lines)
        self.assertGreater((ws / "video_720p.mp4").stat().st_size, 0)

    def test_more_url_and_workspace_variants_without_video_url_file(self) -> None:
        proc, _ = self._run_sh(
            ["https://www.youtube.com/watch?v=-9tzwgn1g8g&t=60"],
            {"TEST_GOOD_CLIENTS": "android"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ws = self.home / "youtube_-9tzwgn1g8g_workspace"
        (ws / ".video_url").unlink()
        self.log_file.unlink()
        proc2, lines2 = self._run_sh([str(ws)], {"TEST_GOOD_CLIENTS": "android"})
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        proc_line = next(ln for ln in lines2 if "process_chunks_local.py" in ln)
        self.assertIn("--video-url|https://www.youtube.com/watch?v=-9tzwgn1g8g", proc_line)

        custom_ws = self.root / "custom_ws"
        (custom_ws / "chunks").mkdir(parents=True)
        (custom_ws / "chunks" / "chunk_00.txt").write_text("00:00:00 hi\n", encoding="utf-8")
        (custom_ws / "video_360p.mp4").write_bytes(b"DATA")
        self.log_file.unlink()
        proc3, lines3 = self._run_sh([str(custom_ws)], {"TEST_GOOD_CLIENTS": "android"})
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertTrue(any("process_chunks_local.py" in ln for ln in lines3))
        proc3_line = next(ln for ln in lines3 if "process_chunks_local.py" in ln)
        self.assertIn(f"--video-file|{custom_ws}/video_360p.mp4", proc3_line)

    def test_openai_url_normalization_http_port80_base_and_v1_paths(self) -> None:
        cases = [
            ("http://api.example.com/v1/chat/completions", "http://api.example.com/v1/chat/completions", "http://api.example.com/v1/models"),
            ("https://api.example.com", "https://api.example.com/v1/chat/completions", "https://api.example.com/v1/models"),
            ("https://api.example.com/v1/", "https://api.example.com/v1/chat/completions", "https://api.example.com/v1/models"),
        ]
        for raw_ep, exp_ep, exp_models in cases:
            self.log_file.unlink(missing_ok=True)
            proc, lines = self._run_sh(
                ["dQw4w9WgXcQ", raw_ep],
                {"TEST_LMS_MODELS_MODE": "404", "TEST_GOOD_CLIENTS": "android"},
            )
            self.assertEqual(proc.returncode, 0, f"{raw_ep}: {proc.stderr}")
            self.assertTrue(any(f"CURL_CALL|url={exp_models}|" in ln for ln in lines), (raw_ep, lines))
            proc_line = next(ln for ln in lines if "process_chunks_local.py" in ln)
            self.assertIn(f"--endpoint|{exp_ep}", proc_line)

    def test_models_http_errors_and_empty_lms_models_array_fail(self) -> None:
        for code in ("401", "403", "500"):
            self.log_file.unlink(missing_ok=True)
            proc, lines = self._run_sh(
                ["dQw4w9WgXcQ", "https://api.example.com/v1"],
                {"TEST_MODELS_HTTP_CODE": code, "TEST_GOOD_CLIENTS": "android"},
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(f"HTTP {code}", proc.stdout + proc.stderr)
            self.assertFalse(any("process_chunks_local.py" in ln for ln in lines))

        self.log_file.unlink(missing_ok=True)
        proc2, lines2 = self._run_sh(
            ["dQw4w9WgXcQ", "100.115.25.30"],
            {"TEST_LMS_MODELS_MODE": "nomodels", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertNotEqual(proc2.returncode, 0)
        self.assertIn("No model", proc2.stdout + proc2.stderr)
        self.assertFalse(any("process_chunks_local.py" in ln for ln in lines2))

    def test_non_utf8_lc_all_is_upgraded_to_utf8(self) -> None:
        proc, lines = self._run_sh(
            ["dQw4w9WgXcQ"],
            {"LC_ALL": "C", "LANG": "C", "TEST_GOOD_CLIENTS": "android"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc_line = next(ln for ln in lines if "process_chunks_local.py" in ln)
        self.assertNotIn("LC_ALL=C,", proc_line)


class TestLaunchLocalCrossPlatformContracts(unittest.TestCase):
    """Static parity contract tests for Windows batch and PowerShell launchers."""

    def test_ps1_and_bat_contain_required_stages_and_guards(self) -> None:
        required = (
            "prepare_video.py",
            "youtube:player_client",
            "android",
            "ios",
            "mweb",
            "tv",
            "web",
            "--merge-output-format",
            "process_chunks_local.py",
            "audit_gaps.py",
            "check_sections.py",
            "-X utf8",
            "PYTHONUTF8",
            "PYTHONIOENCODING",
            "WHISPER_ENDPOINT",
            "AUDIOCPP_URL",
            "USE_AUDIOCPP",
            "timestamper.pid",
            "User-Agent",
        )
        forbidden = (
            "127.0.0.1",
            "/models/load",
            "en_US.UTF-8",
        )
        for script_path in (LAUNCH_PS1, LAUNCH_BAT):
            text = script_path.read_text(encoding="utf-8")
            for tok in required:
                self.assertIn(tok, text, f"{script_path.name} missing required token: {tok}")
            for bad in forbidden:
                self.assertNotIn(bad, text, f"{script_path.name} must not contain: {bad}")
        ps1_text = LAUNCH_PS1.read_text(encoding="utf-8")
        self.assertIn("Tls12", ps1_text)
        self.assertIn('[string](Get-Content', ps1_text)
        self.assertIn('$ErrorActionPreference = "Continue"', ps1_text)
        bat_text = LAUNCH_BAT.read_text(encoding="utf-8")
        self.assertNotIn("for /f \"usebackq delims=\" %%E in (`python", bat_text)

    def test_bat_embedded_python_id_and_endpoint_checks_execute(self) -> None:
        bat_text = LAUNCH_BAT.read_text(encoding="utf-8")
        snippets = re.findall(r'python -X utf8 -c "([^"]+)"', bat_text)
        self.assertEqual(len(snippets), 3, "Expected 3 inline python checks in launch_local.bat")
        ws_id_code, raw_id_code, ep_code = snippets

        r1 = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", ws_id_code, "", "/tmp/youtube_-9tzwgn1g8g_workspace"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(r1.stdout.splitlines(), ["VID=-9tzwgn1g8g", "URL=https://www.youtube.com/watch?v=-9tzwgn1g8g"])

        r2 = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", raw_id_code, "https://example.com/bad"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(r2.stdout.splitlines(), ["VID=NONE", "URL=NONE"])

        state = {"lms_body": '{"models":[{"key":"g4","loaded_instances":[{"id":"g4"}]}]}', "models_code": 200}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/api/v1/models":
                    body = state["lms_body"].encode("utf-8")
                    self.send_response(200)
                else:
                    body = b'{"data":[{"id":"g4"}]}'
                    self.send_response(state["models_code"])
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            ok = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", ep_code, f"http://localhost:{port}/v1"],
                capture_output=True, text=True,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(ok.stdout.strip(), f"http://localhost:{port}/v1/chat/completions")

            state["lms_body"] = '{"models":[]}'
            empty = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", ep_code, f"http://localhost:{port}/v1"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(empty.returncode, 0)
            self.assertIn("No model loaded", empty.stderr)

            state["models_code"] = 401
            unauth = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", ep_code, f"http://localhost:{port}/v1"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(unauth.returncode, 0)
            self.assertIn("401", unauth.stderr)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
