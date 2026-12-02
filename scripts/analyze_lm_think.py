#!/usr/bin/env python3
"""Analyze LM Studio think/reasoning JSONL traces and probe prompts live."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import textwrap
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from common.config import DEFAULT_MODEL  # noqa: E402
from common.lm_think_log import LmThinkAnalysis, _read_trace_rows, analyze_lm_response  # noqa: E402
from common.lmstudio import SYSTEM_PROMPT, build_chat_payload, get_loaded_models, resolve_endpoint  # noqa: E402

_PRIORITY_ERRORS = {"THINK_OVERFLOW", "REPETITION_LOOP", "EMPTY_CONTENT", "TRUNCATED_LENGTH"}
_ERROR_HINTS = {
    "THINK_OVERFLOW": "Cap reasoning in system prompt (<=2 sentences, no lists) or set reasoning_effort='none'.",
    "REPETITION_LOOP": "Add strict output schema + 'Do not repeat phrases', lower max_tokens, keep temperature 0.1-0.2.",
    "EMPTY_CONTENT": "Think block exhausted budget; instruct model to emit final answer immediately with zero preamble.",
    "TRUNCATED_LENGTH": "Raise --max-tokens or trim input context/think budget to avoid finish_reason='length'.",
    "UNCLOSED_THINK_TAG": "Ensure </think> closes before max_tokens or disable inline thinking tags in prompt.",
}

def _load_text(spec: Optional[str], default: str = "") -> str:
    """Return file contents when spec is an existing file, else literal spec."""
    if spec is None:
        return default
    p = Path(spec)
    return p.read_text(encoding="utf-8") if p.is_file() else spec

def _rank_key(row: Dict[str, Any]) -> Tuple[int, int, int]:
    """Rank trace rows by error presence, weighted error severity, and reasoning tokens."""
    errs = row.get("errors") or []
    return (1 if errs else 0, len(errs) + sum(1 for e in errs if e in _PRIORITY_ERRORS), int(row.get("reasoning_tokens") or 0))

def _build_hints(row: Dict[str, Any]) -> List[str]:
    """Derive concrete prompt-fix hints from trace error flags and token counts."""
    hints = list(dict.fromkeys(_ERROR_HINTS[e] for e in (row.get("errors") or []) if e in _ERROR_HINTS))
    if not hints and int(row.get("reasoning_tokens") or 0) > 100:
        hints.append("High reasoning_tokens; add concise few-shot output or disable reasoning.")
    return hints

def _aggregate_by_type(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Aggregate call counts, token totals, elapsed time, and errors by call_type."""
    stats: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        ct = str(row.get("call_type") or "unknown")
        b = stats.setdefault(ct, {"calls": 0, "error_calls": 0, "elapsed_s": 0.0,
                                  "prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "errors": {}})
        b["calls"] += 1
        b["elapsed_s"] = round(b["elapsed_s"] + float(row.get("elapsed_s") or 0.0), 3)
        for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
            b[k] += int(row.get(k) or 0)
        errs = row.get("errors") or []
        b["error_calls"] += int(bool(errs))
        for err in errs:
            b["errors"][err] = b["errors"].get(err, 0) + 1
    return stats

def _worst_entry(row: Dict[str, Any]) -> Dict[str, Any]:
    """Build display/JSON record for a ranked trace call."""
    think = re.sub(r"\s+", " ", str(row.get("think") or "")).strip()
    entry: Dict[str, Any] = {
        "ts": row.get("ts", ""), "call_type": row.get("call_type", ""), "model": row.get("model", ""),
        "elapsed_s": row.get("elapsed_s", 0.0), "finish_reason": row.get("finish_reason", ""),
        "prompt_tokens": int(row.get("prompt_tokens") or 0), "completion_tokens": int(row.get("completion_tokens") or 0),
        "reasoning_tokens": int(row.get("reasoning_tokens") or 0), "errors": list(row.get("errors") or ()),
        "think_excerpt": f"{think[:240]}{'...' if len(think) > 240 else ''}",
        "content_preview": str(row.get("content_preview") or ""), "hints": _build_hints(row),
    }
    return {**entry, "prompt_meta": row["prompt_meta"]} if row.get("prompt_meta") else entry

def _print_summary(stats: Dict[str, Dict[str, Any]]) -> None:
    print("=== Summary by call_type ===")
    for ct, s in sorted(stats.items()):
        errs = ", ".join(f"{k}:{v}" for k, v in sorted(s["errors"].items())) or "none"
        print(f"- {ct}: calls={s['calls']} err_calls={s['error_calls']} tok={s['prompt_tokens']}+"
              f"{s['completion_tokens']}(think={s['reasoning_tokens']}) time={s['elapsed_s']}s errors=[{errs}]")

def _print_worst(worst: List[Dict[str, Any]]) -> None:
    print(f"\n=== Top {len(worst)} Worst Calls ===")
    for idx, item in enumerate(worst, 1):
        errs = ",".join(item["errors"]) or "none"
        print(f"[{idx}] {item['ts']} | {item['call_type']} | {item['model']} | err={errs} | "
              f"think_tok={item['reasoning_tokens']} | comp_tok={item['completion_tokens']} | {item['elapsed_s']}s")
        for label, key in (("think", "think_excerpt"), ("prompt_meta", "prompt_meta")):
            if item.get(key):
                val = json.dumps(item[key], ensure_ascii=False) if key == "prompt_meta" else item[key]
                print(f"    {label}: {val}")
        for hint in item["hints"]:
            print(f"    hint: {hint}")

def _run_analyze(args: argparse.Namespace) -> int:
    """Execute the `analyze` subcommand."""
    if not args.trace.is_file():
        print(f"Trace file not found: {args.trace}", file=sys.stderr)
        return 1
    rows = _read_trace_rows(args.trace)
    if args.call_type:
        rows = [r for r in rows if r.get("call_type") == args.call_type]
    stats = _aggregate_by_type(rows)
    worst = [_worst_entry(r) for r in sorted(rows, key=_rank_key, reverse=True)[:max(0, args.top)]]
    if args.json:
        print(json.dumps({"total_calls": len(rows), "by_call_type": stats, "worst_calls": worst}, ensure_ascii=False, indent=2))
        return 0
    _print_summary(stats)
    _print_worst(worst)
    return 0

def _pick_model(requested: Optional[str], endpoint: str) -> str:
    if requested:
        return requested
    loaded = get_loaded_models(endpoint)
    return loaded[0] if loaded else DEFAULT_MODEL

def _post_chat(endpoint: str, payload: Dict[str, Any], timeout: int = 180) -> Tuple[Dict[str, Any], float]:
    headers = {"Content-Type": "application/json"}
    api_key = os.environ.get("TOKENME_API_KEY") or os.environ.get("LM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8")), round(time.monotonic() - t0, 3)

def _probe_once(ep: str, model: str, prompt: str, sys_p: str, max_tok: int, temp: float) -> Tuple[LmThinkAnalysis, float]:
    data, elapsed = _post_chat(ep, build_chat_payload(model, prompt, max_tok, temp, system_prompt=sys_p))
    return analyze_lm_response(data), elapsed

def _print_probe(label: str, res: LmThinkAnalysis, elapsed: float, model: str, endpoint: str) -> None:
    errs = ",".join(res.errors) or "none"
    print(f"=== {label} ({model} @ {endpoint}) ===\nelapsed={elapsed}s finish={res.finish_reason or '-'} "
          f"prompt_tok={res.prompt_tokens} completion_tok={res.completion_tokens} think_tok={res.reasoning_tokens} errors=[{errs}]")
    print(f"--- think_text ---\n{res.think_text or '(empty)'}\n--- clean_content ---\n{res.clean_content or '(empty)'}")

def _side_by_side(left: str, right: str, width: int = 44) -> str:
    wrap = lambda txt: [ln for seg in (txt or "(empty)").splitlines() for ln in (textwrap.wrap(seg, width) or [""])]
    l_lines, r_lines = wrap(left), wrap(right)
    return "\n".join(f"{(l_lines[i] if i < len(l_lines) else ''):<{width}} | {(r_lines[i] if i < len(r_lines) else ''):<{width}}"
                     for i in range(max(len(l_lines), len(r_lines))))

def _print_compare(a: Tuple[LmThinkAnalysis, float], b: Tuple[LmThinkAnalysis, float], model: str, endpoint: str) -> None:
    ra, ea, rb, eb = a[0], a[1], b[0], b[1]
    print(f"=== Compare ({model} @ {endpoint}) ===\nMetric            | {'Prompt A':<24} | {'Prompt B':<24}")
    for name, va, vb in (("think_tokens", ra.reasoning_tokens, rb.reasoning_tokens),
                         ("completion_tokens", ra.completion_tokens, rb.completion_tokens), ("elapsed_s", ea, eb),
                         ("errors", ",".join(ra.errors) or "none", ",".join(rb.errors) or "none")):
        print(f"{name:<17} | {str(va):<24} | {str(vb):<24}")
    print(f"\n--- think_text (A | B) ---\n{_side_by_side(ra.think_text, rb.think_text)}\n"
          f"\n--- clean_content (A | B) ---\n{_side_by_side(ra.clean_content, rb.clean_content)}")

def _run_probe(args: argparse.Namespace) -> int:
    """Execute the `probe` subcommand (single prompt or A/B comparison)."""
    endpoint = resolve_endpoint(args.endpoint)
    model, sys_p = _pick_model(args.model, endpoint), _load_text(args.system, SYSTEM_PROMPT)
    res_a = _probe_once(endpoint, model, _load_text(args.prompt), sys_p, args.max_tokens, args.temperature)
    if args.compare is None:
        _print_probe("Probe", res_a[0], res_a[1], model, endpoint)
        return 0
    _print_compare(res_a, _probe_once(endpoint, model, _load_text(args.compare), sys_p, args.max_tokens, args.temperature), model, endpoint)
    return 0

def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for trace analysis and live prompt probing."""
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    p_ana = sub.add_parser("analyze", help="Analyze a JSONL lm_think_trace file")
    for flag, kw in (("trace", {"type": Path, "help": "Path to trace.jsonl"}), ("--top", {"type": int, "default": 5}),
                     ("--call-type", {"default": None, "help": "Filter by call_type"}),
                     ("--json", {"action": "store_true", "help": "Emit JSON output"})):
        p_ana.add_argument(flag, **kw)
    p_prb = sub.add_parser("probe", help="Send prompt to LM Studio and inspect thinking/output")
    for flag, kw in (("--prompt", {"required": True, "help": "Prompt file path or text"}),
                     ("--system", {"default": None, "help": "System prompt file path or text"}),
                     ("--compare", {"default": None, "help": "Second prompt file/text for comparison"}),
                     ("--endpoint", {"default": None, "help": "LM Studio endpoint URL"}),
                     ("--model", {"default": None, "help": "Model ID (defaults to loaded model)"}),
                     ("--max-tokens", {"type": int, "default": 1024}), ("--temperature", {"type": float, "default": 0.1})):
        p_prb.add_argument(flag, **kw)
    return ap

def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point."""
    args = build_parser().parse_args(argv)
    return _run_analyze(args) if args.command == "analyze" else _run_probe(args)

if __name__ == "__main__":
    raise SystemExit(main())
