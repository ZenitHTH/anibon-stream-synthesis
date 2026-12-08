"""Persistent whisper-server HTTP session and domain prompt builder."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from process.garbled_grounding import _extract_glossary_case_map, load_domain_hint


def find_whisper_server_bin(custom_path: Optional[str] = None) -> Optional[str]:
    """Locate local whisper-server binary across standard whisper.cpp paths."""
    if custom_path and os.path.isfile(custom_path) and os.access(custom_path, os.X_OK):
        return custom_path
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "whisper.cpp", "build", "bin", "whisper-server"),
        "/opt/homebrew/bin/whisper-server",
        "/usr/local/bin/whisper-server",
        shutil.which("whisper-server") or "",
    ]
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
        if cand and os.name == "nt" and os.path.isfile(cand + ".exe"):
            return cand + ".exe"
    return None


def _extract_title_from_hint(hint: str) -> str:
    for line in hint.splitlines():
        if line.startswith("Stream Title:"):
            return line.split(":", 1)[1].strip()
    return ""


def build_whisper_initial_prompt(workspace: Path, limit: int = 35) -> str:
    """Build compact comma-separated domain prompt from title and glossary entities."""
    ws = Path(workspace)
    title = _extract_title_from_hint(load_domain_hint(ws))
    entities = sorted(_extract_glossary_case_map(ws).values(), key=str.lower)[: max(0, limit)]
    if title and entities:
        return f"{title}: {', '.join(entities)}"
    return ", ".join(entities) if entities else title


def parse_server_segments(raw_segments: List[Dict]) -> List[Dict]:
    """Normalize whisper-server verbose_json segments to internal offsets schema."""
    out: List[Dict] = []
    for seg in raw_segments:
        start_ms = int(float(seg.get("start", 0) or 0) * 1000)
        end_ms = int(float(seg.get("end", 0) or 0) * 1000)
        out.append({
            "text": seg.get("text", ""),
            "offsets": {"from": start_ms, "to": end_ms},
            "timestamps": {"from": f"{start_ms}ms", "to": f"{end_ms}ms"},
        })
    return out


def _build_multipart_body(
    fields: Dict[str, str], file_field: str, wav_path: str
) -> Tuple[bytes, str]:
    boundary = f"----AnibonWhisper{uuid.uuid4().hex}"
    chunks = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        for k, v in fields.items()
    ]
    header = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
        f"filename=\"{os.path.basename(wav_path)}\"\r\nContent-Type: audio/wav\r\n\r\n"
    ).encode("utf-8")
    with open(wav_path, "rb") as fh:
        chunks.extend([header, fh.read(), f"\r\n--{boundary}--\r\n".encode("utf-8")])
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def query_whisper_server_http(
    endpoint: str, slice_wav: str, prompt_bias: str = ""
) -> Tuple[str, List[Dict]]:
    """Send audio slice to whisper-server /inference using stdlib HTTP multipart POST."""
    fields = {"language": "th", "response_format": "verbose_json"}
    if prompt_bias:
        fields["prompt"] = prompt_bias
    try:
        body, content_type = _build_multipart_body(fields, "file", slice_wav)
        parsed = urllib.parse.urlparse(endpoint)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(parsed.hostname or "127.0.0.1", parsed.port, timeout=120)
        path = (parsed.path or "/inference") + (f"?{parsed.query}" if parsed.query else "")
        conn.request("POST", path, body=body, headers={"Content-Type": content_type})
        data = json.loads(conn.getresponse().read().decode("utf-8", errors="replace"))
        conn.close()
        return data.get("text", "").strip(), parse_server_segments(data.get("segments", []))
    except Exception as exc:
        sys.stderr.write(f"[!] Whisper server HTTP query failed: {exc}\n")
        return "", []


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_until_ready(base_url: str, proc: subprocess.Popen, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"{base_url}/", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


class WhisperServerSession:
    """Context manager managing a local whisper-server subprocess lifecycle."""

    def __init__(
        self, model_bin: str, hardware: Optional[Any] = None, prompt_bias: str = "", threads: int = 4
    ):
        self.model_bin = model_bin
        self.hardware = hardware
        self.prompt_bias = prompt_bias
        self.threads = getattr(hardware, "threads_per_worker", threads) if hardware else threads
        self._proc: Optional[subprocess.Popen] = None

    def _build_cmd(self, server_bin: str, port: int) -> List[str]:
        cmd = [
            server_bin, "-m", self.model_bin, "--host", "127.0.0.1", "--port", str(port),
            "-t", str(self.threads), "-l", "th", "-nf", "-bo", "1", "-bs", "1",
        ]
        dev_id = getattr(self.hardware, "device_id", None)
        if dev_id is not None:
            cmd.extend(["-dev", str(dev_id)])
        if self.prompt_bias:
            cmd.extend(["--prompt", self.prompt_bias])
        return cmd

    def __enter__(self) -> Optional[str]:
        if env_ep := os.environ.get("WHISPER_ENDPOINT"):
            return env_ep
        server_bin = find_whisper_server_bin()
        if not server_bin or not self.model_bin:
            return None
        port = _pick_free_port()
        self._proc = subprocess.Popen(
            self._build_cmd(server_bin, port), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        base_url = f"http://127.0.0.1:{port}"
        if not _wait_until_ready(base_url, self._proc):
            self._stop()
            return None
        return f"{base_url}/inference"

    def _stop(self) -> None:
        if self._proc is None:
            return
        try:
            self._proc.terminate()
            self._proc.wait(timeout=3)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        finally:
            self._proc = None

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stop()
