"""LM Studio / OpenAI-compatible client module for local text and vision inference.

Supports:
- Model auto-resolution & JIT eviction prevention on Pascal/P100 GPUs
- Text completions with system prompt constraints
- Multi-modal Vision API calls (Base64 data URI image_url) for Gemma 3/4 12B Vision, Qwen-VL
"""
import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Union, Dict, Any
from urllib.parse import urlparse, urlunparse

from common.config import (
    PRIMARY_HOST,
    DEFAULT_PORT as CONFIG_DEFAULT_PORT,
    DEFAULT_MODEL,
    PROBE_TIMEOUT_SEC,
    CHUNK_MAX_TOKENS,
    CHUNK_TIMEOUT_SEC,
    DEFAULT_TEMPERATURE,
    VISION_TEMPERATURE,
    MAX_RETRIES,
)
from common.log import log_info, log_ok, log_warn
from common.lm_think_log import analyze_lm_response, record_lm_response

SYSTEM_PROMPT = """\
You are an expert livestream editor for Thai livestreams by Pu Boat (Anibon Official).
CRITICAL INSTRUCTION: Keep your internal thinking under 2 sentences. \
Do NOT list items or transcribe text in your thinking. \
Proceed immediately to outputting the final decision."""

DEFAULT_PRIMARY_HOST = PRIMARY_HOST
DEFAULT_FALLBACK_HOST = "127.0.0.1"
DEFAULT_PORT = CONFIG_DEFAULT_PORT
DEFAULT_CHAT_PATH = "/v1/chat/completions"


def is_host_reachable(host: str, port: int, timeout: float = PROBE_TIMEOUT_SEC) -> bool:
    """Test TCP connectivity to host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def resolve_endpoint(endpoint: Optional[str] = None, timeout: float = PROBE_TIMEOUT_SEC) -> str:
    """Resolve endpoint URL with automatic fallback from 100.115.25.30 to 127.0.0.1.

    When targeting 100.115.25.30, tests TCP reachability first. If unreachable (e.g.
    running directly on localhost), automatically falls back to 127.0.0.1.
    """
    raw = (endpoint or "").strip()
    if not raw:
        env_host = os.environ.get("LM_STUDIO_HOST", "").strip()
        raw = env_host if env_host else f"http://{DEFAULT_PRIMARY_HOST}:{DEFAULT_PORT}{DEFAULT_CHAT_PATH}"

    if not raw.startswith(("http://", "https://")):
        raw = f"http://{raw}"

    parsed = urlparse(raw)
    scheme = parsed.scheme or "http"
    host = parsed.hostname or DEFAULT_PRIMARY_HOST
    port = parsed.port
    path = parsed.path
    if not path or path == "/":
        path = DEFAULT_CHAT_PATH

    if host == DEFAULT_PRIMARY_HOST:
        target_port = port or DEFAULT_PORT
        if not is_host_reachable(host, target_port, timeout=timeout):
            log_warn("endpoint", f"{host}:{target_port} unreachable -> fallback to {DEFAULT_FALLBACK_HOST}:{DEFAULT_PORT}")
            host = DEFAULT_FALLBACK_HOST
            port = DEFAULT_PORT

    if port:
        netloc = f"{host}:{port}"
    else:
        if scheme == "http" and host in (DEFAULT_PRIMARY_HOST, DEFAULT_FALLBACK_HOST):
            netloc = f"{host}:{DEFAULT_PORT}"
        else:
            netloc = host

    return urlunparse((scheme, netloc, path, "", "", ""))


def get_loaded_models(endpoint: Optional[str] = None, api_key: Optional[str] = None) -> List[str]:
    """Query LM Studio or OpenAI-compatible endpoint for currently loaded models."""
    target = resolve_endpoint(endpoint)
    api_key = api_key or os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        m = re.match(r"(https?://[^/]+)", target)
        base = m.group(1) if m else target
        url = f"{base}/api/v0/models"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models_list = data.get("data", [])
            loading = [m.get("id") for m in models_list if m.get("state") == "loading"]
            if loading:
                log_info("model", f"loading into VRAM: {', '.join(loading)} (waiting for readiness)")
                for _ in range(24):  # Wait up to 120s
                    time.sleep(5)
                    try:
                        with urllib.request.urlopen(req, timeout=3) as r2:
                            d2 = json.loads(r2.read().decode("utf-8"))
                            ready = [m.get("id") for m in d2.get("data", []) if m.get("state") == "loaded"]
                            if ready:
                                log_ok("model", f"loaded in VRAM: {', '.join(ready)}")
                                return ready
                    except Exception:
                        pass
            loaded = [m.get("id") for m in models_list if m.get("state") == "loaded"]
            if loaded:
                return loaded
    except Exception:
        pass

    try:
        m = re.match(r"(https?://[^/]+)", target)
        base = m.group(1) if m else target
        url = f"{base}/v1/models"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models_list = data.get("data", [])
            loaded = [m.get("id") for m in models_list if m.get("id")]
            if loaded:
                return loaded
    except Exception:
        pass

    try:
        res = subprocess.run(
            ["lms", "ps", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=True,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            return [m.get("identifier") for m in data if m.get("identifier")]
    except Exception:
        pass
    return []


def _matches_model_alias(requested: str, candidate: str) -> bool:
    """Check if a requested model alias (e.g., 'gemma4 26b q2') matches a candidate ID."""
    req = requested.lower().strip()
    cand = candidate.lower().strip()
    if req == cand or req in cand or cand in req:
        return True

    # Normalize separators and common variants (e.g. gemma4 -> gemma 4, q2_k_xl -> q2)
    req_norm = re.sub(r"[-_@/]+", " ", req)
    req_norm = re.sub(r"([a-z]+)(\d+)", r"\1 \2", req_norm)
    cand_norm = re.sub(r"[-_@/]+", " ", cand)
    cand_norm = re.sub(r"([a-z]+)(\d+)", r"\1 \2", cand_norm)

    req_tokens = set(req_norm.split())
    cand_tokens = set(cand_norm.split())

    # If all non-empty tokens in requested are present in candidate tokens (or prefixes like 'q2' matching 'q2 k xl')
    matched_tokens = 0
    for rt in req_tokens:
        if rt in cand_tokens or any(ct.startswith(rt) for ct in cand_tokens):
            matched_tokens += 1

    return matched_tokens == len(req_tokens) if req_tokens else False


def resolve_model(requested_model: str, endpoint: str, force: bool = False) -> str:
    """Resolve which model to use, preventing JIT eviction on Tesla P100."""
    preferred_models = (
        "gemma-4-12b-it-qat@q4_k_xl",
        "gemma-4-12b-it-qat",
        "google/gemma-4-12b-qat",
        "unsloth/gemma-4-26b-a4b-it@q2_k_x",
        "gemma-4-26b-a4b-it@q2_k_xl",
        "gemma-4-26b-a4b-it@q2_k_x",
        "google/gemma-3-12b-it",
        "qwen/qwen3.5-9b",
    )
    loaded = get_loaded_models(endpoint)
    if loaded:
        log_info("model", f"loaded in LM Studio: {', '.join(loaded)}")
        if not requested_model or requested_model.lower() == "auto":
            for preferred in preferred_models:
                for lm in loaded:
                    if preferred in lm or lm in preferred:
                        log_info("model", f"auto-selected: {lm}")
                        return lm
            return loaded[0]

        for lm in loaded:
            if _matches_model_alias(requested_model, lm):
                log_info("model", f"matched requested: {lm}")
                return lm

        if force:
            return requested_model

        fallback = loaded[0]
        for preferred in preferred_models:
            for lm in loaded:
                if preferred in lm or lm in preferred:
                    fallback = lm
                    break
        log_warn("model", f"'{requested_model}' not loaded; using '{fallback}' to prevent eviction")
        return fallback

    if not requested_model or requested_model.lower() == "auto":
        return DEFAULT_MODEL

    for preferred in preferred_models:
        if _matches_model_alias(requested_model, preferred):
            return preferred

    return requested_model


def encode_image_base64(image_path: Union[str, Path]) -> str:
    """Read a local image file and encode it as a base64 data URI."""
    p = Path(image_path)
    if not p.exists():
        raise FileNotFoundError(f"Image not found: {p}")
    suffix = p.suffix.lower()
    mime = "image/png" if suffix == ".png" else "image/jpeg"
    b64 = base64.b64encode(p.read_bytes()).decode("utf-8")
    return f"data:{mime};base64,{b64}"


CHUNK_GATE_JSON_SCHEMA: Dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "chunk_gate_response",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["ok", "rejected_unknown"]},
                "visual_context": {"type": "string"},
                "unknown_words": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "word": {"type": "string"},
                            "quote": {"type": "string"},
                        },
                        "required": ["word", "quote"],
                        "additionalProperties": False,
                    },
                },
                "timestamps": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["status", "visual_context", "unknown_words", "timestamps"],
            "additionalProperties": False,
        },
    },
}


def build_chat_payload(
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str = SYSTEM_PROMPT,
    disable_reasoning: bool = False,
    response_format: Optional[Dict[str, Any]] = None,
    messages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Construct standard OpenAI-compatible text chat payload."""
    chat_messages = messages if messages is not None else [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]
    payload: Dict[str, Any] = {
        "model": model,
        "messages": chat_messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if disable_reasoning:
        payload["reasoning_effort"] = "none"
    if response_format is not None:
        payload["response_format"] = response_format
    return payload


def build_vision_payload(
    model: str,
    prompt: str,
    image_url_or_data: str,
    max_tokens: int = CHUNK_MAX_TOKENS,
    temperature: float = VISION_TEMPERATURE,
    system_prompt: str = SYSTEM_PROMPT,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Construct standard OpenAI multi-modal vision payload."""
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": image_url_or_data},
                    },
                ],
            },
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    return payload


def build_native_chat_payload(
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str = SYSTEM_PROMPT,
) -> Dict[str, Any]:
    """Construct LM Studio native /api/v1/chat payload."""
    payload: Dict[str, Any] = {
        "model": model,
        "input": prompt,
        "temperature": temperature,
        "max_output_tokens": max_tokens,
        "reasoning": "off",
        "store": False,
    }
    if system_prompt:
        payload["system_prompt"] = system_prompt
    return payload


def _extract_content_or_reasoning(content: str, reasoning: Optional[str]) -> str:
    """Fallback to reasoning content when message content is empty."""
    if content:
        return content
    if not reasoning:
        return ""
    rc = reasoning.strip()
    if "ส่วนที่" in rc or "════" in rc:
        return rc
    m = re.findall(r"(\d{2}:\d{2}:\d{2}\s*-\s*\[[\w]+\]\s*[^\n]+)", rc)
    if m:
        return "\n".join(m)
    if "CONTINUATION" in rc.upper() or "SKIP" in rc.upper():
        return "CONTINUATION"
    return rc


def extract_chat_response(data: Dict[str, Any]) -> str:
    """Extract content from either OpenAI choices or LM Studio output array."""
    res = analyze_lm_response(data)
    return _extract_content_or_reasoning(res.clean_content, res.think_text)


def _build_json_request(
    endpoint: str, payload: Dict[str, Any], api_key: Optional[str] = None
) -> urllib.request.Request:
    """Build a JSON POST urllib Request with standard headers and optional bearer auth."""
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return urllib.request.Request(
        endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )


def _prepare_request(
    endpoint: str,
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str,
    api_key: Optional[str] = None,
    disable_reasoning: Optional[bool] = None,
) -> urllib.request.Request:
    """Prepare urllib POST request for either native or OpenAI endpoint."""
    if endpoint.rstrip("/").endswith("/api/v1/chat"):
        payload = build_native_chat_payload(model, prompt, max_tokens, temperature, system_prompt)
    else:
        use_disable = ("tokenme" not in endpoint.lower()) if disable_reasoning is None else disable_reasoning
        payload = build_chat_payload(
            model, prompt, max_tokens, temperature, system_prompt,
            disable_reasoning=use_disable,
        )
    return _build_json_request(endpoint, payload, api_key)


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def extract_prompt_meta(payload: Dict[str, Any]) -> Dict[str, str]:
    """Build truncated prompt_preview (<=400) and system_preview (<=200) from payload."""
    sys_txt = str(payload.get("system_prompt") or "")
    usr_txt = str(payload.get("input") or "")
    for msg in payload.get("messages") or ():
        if not isinstance(msg, dict):
            continue
        role, text = msg.get("role"), _message_text(msg.get("content"))
        if role == "system" and not sys_txt:
            sys_txt = text
        elif role == "user" and not usr_txt:
            usr_txt = text
    return {"prompt_preview": usr_txt[:400], "system_preview": sys_txt[:200]}


def _request_payload(req: urllib.request.Request) -> Dict[str, Any]:
    try:
        parsed = json.loads((req.data or b"{}").decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _request_model_name(req: urllib.request.Request) -> str:
    return str(_request_payload(req).get("model") or "")


def _execute_http_call(req: urllib.request.Request, timeout: int) -> str:
    """Execute request, log think/token telemetry, and parse message response."""
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    payload = _request_payload(req)
    res = record_lm_response(
        data, "text", str(payload.get("model") or ""), time.monotonic() - t0,
        prompt_meta=extract_prompt_meta(payload),
    )
    return _extract_content_or_reasoning(res.clean_content, res.think_text)


def _try_fallback_native_chat(
    endpoint: str,
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str,
    timeout: int,
    api_key: Optional[str],
) -> Optional[str]:
    """Fallback to LM Studio native /api/v1/chat if OpenAI endpoint returns error."""
    if "/api/v1/chat" in endpoint or "/v1/chat/completions" not in endpoint:
        return None
    native_endpoint = endpoint.replace("/v1/chat/completions", "/api/v1/chat")
    req = _prepare_request(native_endpoint, model, prompt, max_tokens, temperature, system_prompt, api_key)
    try:
        return _execute_http_call(req, timeout=timeout)
    except Exception:
        return None


def _try_retry_without_reasoning(
    err: Exception,
    endpoint: str,
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str,
    timeout: int,
    api_key: Optional[str],
) -> Optional[str]:
    """Retry OpenAI-compat call without reasoning_effort if server rejects with HTTP 400."""
    if not (isinstance(err, urllib.error.HTTPError) and err.code == 400):
        return None
    if "/api/v1/chat" in endpoint or "tokenme" in endpoint.lower():
        return None
    req = _prepare_request(
        endpoint, model, prompt, max_tokens, temperature, system_prompt, api_key, disable_reasoning=False
    )
    try:
        return _execute_http_call(req, timeout=timeout)
    except Exception:
        return None


def call_local(
    endpoint: str,
    model: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    system_prompt: str = SYSTEM_PROMPT,
    timeout: int = CHUNK_TIMEOUT_SEC,
    retries: int = MAX_RETRIES,
    api_key: Optional[str] = None,
) -> str:
    """Call local OpenAI-compatible or LM Studio native API for text generation."""
    if isinstance(system_prompt, (int, float)):
        timeout = int(system_prompt)
        system_prompt = SYSTEM_PROMPT

    key = api_key or os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    req = _prepare_request(endpoint, model, prompt, max_tokens, temperature, system_prompt, key)

    last_err = None
    for attempt in range(retries + 1):
        try:
            return _execute_http_call(req, timeout=timeout)
        except Exception as e:
            last_err = e
            fallback_res = _try_fallback_native_chat(endpoint, model, prompt, max_tokens, temperature, system_prompt, timeout, key)
            if fallback_res is not None:
                return fallback_res
            no_reason_res = _try_retry_without_reasoning(
                e, endpoint, model, prompt, max_tokens, temperature, system_prompt, timeout, key
            )
            if no_reason_res is not None:
                return no_reason_res
            if attempt < retries:
                time.sleep(2)

    raise last_err or RuntimeError("Failed to call local model endpoint")


def call_local_messages(
    endpoint: str, model: str, messages: List[Dict[str, Any]],
    max_tokens: int = 8192, temperature: float = DEFAULT_TEMPERATURE,
    response_format: Optional[Dict[str, Any]] = None,
    timeout: int = CHUNK_TIMEOUT_SEC, api_key: Optional[str] = None,
) -> str:
    """Call OpenAI-compatible chat endpoint with explicit multi-turn messages."""
    key = api_key or os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    payload = build_chat_payload(
        model, "", max_tokens, temperature, disable_reasoning="tokenme" not in endpoint.lower(),
        response_format=response_format, messages=messages,
    )
    try:
        return _execute_http_call(_build_json_request(endpoint, payload, key), timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 400 and payload.pop("reasoning_effort", None) is not None:
            return _execute_http_call(_build_json_request(endpoint, payload, key), timeout=timeout)
        raise


def call_vision(
    endpoint: str,
    model: str,
    prompt: str,
    image_path: Union[str, Path],
    max_tokens: int = CHUNK_MAX_TOKENS,
    temperature: float = VISION_TEMPERATURE,
    timeout: int = CHUNK_TIMEOUT_SEC,
    api_key: Optional[str] = None,
) -> str:
    """Call local LM Studio vision endpoint with an image file."""
    data_uri = encode_image_base64(image_path)
    payload = build_vision_payload(model, prompt, data_uri, max_tokens, temperature)
    if "tokenme" not in endpoint.lower():
        payload["reasoning_effort"] = "none"
    api_key = api_key or os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    def _send(body: Dict[str, Any]) -> str:
        t0 = time.monotonic()
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        res = record_lm_response(
            data, "vision", model, time.monotonic() - t0, prompt_meta=extract_prompt_meta(body)
        )
        return _extract_content_or_reasoning(res.clean_content, res.think_text)

    try:
        return _send(payload)
    except urllib.error.HTTPError as e:
        if e.code == 400 and "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            return _send(payload)
        raise
