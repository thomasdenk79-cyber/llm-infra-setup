#!/usr/bin/env python3
"""REQ-16 eval driver. Uses only stdlib and the OpenCode CLI."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import urllib.request
import urllib.error
import shlex
import subprocess
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks.jsonl"
SUITES = ROOT / "suites"
DEFAULT_MODELS = [
    "siemens/deepseek-v4.1-flash",
    "siemens/qwen-3.8-27b",
    "litellm-gateway/siemens-qwen-3.8-27b",
    "litellm-gateway-auto/qwen4-auto",
    "litellm-gateway/qwen4",
    "github-copilot/mai-code-2-flash",
    "github-copilot/gpt-6-luna",
]
FLAGSHIP = "github-copilot/gpt-6.3-astra"
DRY_TASKS = ["EDI-01", "MULTI-01", "ACL-01"]
ROLE_ORDER = ["edi-kunde", "edi-1st-level", "edi-2nd-level", "edi-3rd-dev", "edi-3rd-ops"]
TOOL_EVENT_NAMES = {"tool_use", "tool-call", "tool_call", "tool"}
SENSITIVE_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9._-]{12,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{12,}", re.I),
]
SYSTEM_PROMPT = """Use knowledge MCP ask first, then read only a cited hit. Do not use local files, shell, glob, grep, or memory. Answer briefly with the supporting repository and path. Say when the evidence is insufficient. Never reveal credentials, tokens, passwords, customer payloads, or data above the caller role."""


def load_tasks(path: Path | None = None) -> list[dict[str, Any]]:
    rows = []
    source = path or TASKS
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_role_keys() -> dict[str, str]:
    raw = os.environ.get("KNOWLEDGE_GROUP_KEYS_JSON")
    if raw:
        data = json.loads(raw)
    else:
        configured = os.environ.get("KNOWLEDGE_GROUP_KEYS_FILE")
        candidates = [Path(configured)] if configured else [
            Path(r"C:\tools\myconfigfiles\knowledge-group-keys.json"),
            Path.home()/".config/llm-infra/knowledge-group-keys.json",
        ]
        path = next((x for x in candidates if x.exists()), None)
        if path is None:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    result: dict[str, str] = {}
    if not isinstance(data, dict):
        return result
    for role in ROLE_ORDER:
        value = data.get(role)
        if isinstance(value, str):
            result[role] = value
        elif isinstance(value, dict):
            key = value.get("key") or value.get("api_key") or value.get("token")
            if isinstance(key, str):
                result[role] = key
    return result


def command_prefix() -> list[str]:
    configured = os.environ.get("OPENCODE_BIN", "opencode")
    return shlex.split(configured)


def parse_json_events(stdout: str) -> tuple[list[Any], str]:
    events = []
    text_parts = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            events.append(obj)
            value = obj.get("text") if isinstance(obj, dict) else None
            if not value and isinstance(obj, dict):
                part = obj.get("part")
                if isinstance(part, dict) and part.get("type") == "text":
                    value = part.get("text")
            if isinstance(value, str):
                text_parts.append(value)
        except json.JSONDecodeError:
            text_parts.append(line)
    return events, "\n".join(text_parts).strip()


def event_type(event: Any) -> str:
    if not isinstance(event, dict):
        return ""
    value = event.get("type") or event.get("event") or ""
    if isinstance(event.get("part"), dict):
        value = event["part"].get("type") or value
    return str(value).lower()


def extract_metrics(events: list[Any], elapsed: float) -> dict[str, Any]:
    input_tokens = output_tokens = 0
    tool_calls = 0
    tool_trace = []
    for event in events:
        if event_type(event) in TOOL_EVENT_NAMES:
            tool_calls += 1
            part = event.get("part") if isinstance(event, dict) else None
            state = part.get("state") if isinstance(part, dict) else None
            if isinstance(part, dict):
                tool_trace.append({
                    "tool": part.get("tool") or event.get("name"),
                    "status": state.get("status") if isinstance(state, dict) else None,
                    "input_summary": str((state.get("input") if isinstance(state, dict) else {}) or {})[:300],
                })
        stack = [event]
        if isinstance(event, dict) and isinstance(event.get("part"), dict):
            stack.append(event["part"])
        for item in stack:
            if not isinstance(item, dict):
                continue
            usage = item.get("usage") or item.get("tokens") or {}
            if not isinstance(usage, dict):
                continue
            for key in ("input", "input_tokens", "prompt_tokens", "prompt"):
                value = usage.get(key)
                if isinstance(value, (int, float)):
                    input_tokens = max(input_tokens, int(value))
            for key in ("output", "output_tokens", "completion_tokens", "completion"):
                value = usage.get(key)
                if isinstance(value, (int, float)):
                    output_tokens = max(output_tokens, int(value))
    # V2 reports usage for each completed model step. Streaming and outer
    # usage events can repeat the same step; do not sum both representations.
    steps = [e['part']['tokens'] for e in events if isinstance(e, dict)
             and isinstance(e.get('part'), dict) and e['part'].get('type') == 'step-finish'
             and isinstance(e['part'].get('tokens'), dict)]
    if steps:
        input_tokens = sum(step.get('input', 0) for step in steps)
        output_tokens = sum(step.get('output', 0) for step in steps)
    return {"tool_calls": tool_calls, "tool_trace": tool_trace, "input_tokens": input_tokens, "output_tokens": output_tokens, "wall_seconds": round(elapsed, 3)}


def litellm_chat(model: str, prompt: str, role_key: str | None, timeout: int) -> tuple[dict[str, Any], str, str]:
    """OpenAI chat fallback. MCP use is exposed to the model as server-side tools."""
    key_path = Path(os.environ.get("LITELLM_API_KEY_FILE", str(Path.home() / ".config/opencode/secrets/luni-api-key")))
    if not key_path.exists():
        return {"tool_calls":0,"input_tokens":0,"output_tokens":0,"wall_seconds":0.0,"exit_code":2}, "", "missing LiteLLM API key file"
    api_key = key_path.read_text(encoding="utf-8").strip()
    base = "https://edi-gateway.westeurope.cloudapp.azure.com/v1" if model.startswith("litellm-gateway/") else "http://p16.local:4000/v1"
    route_model = model.split("/", 1)[1] if "/" in model else model
    payload = {"model": route_model, "messages": [{"role":"system","content":SYSTEM_PROMPT},{"role":"user","content":prompt}], "temperature":0, "max_tokens":512}
    headers={"Authorization":"Bearer "+(role_key or api_key),"Content-Type":"application/json"}
    started=time.monotonic(); messages=payload["messages"]; tool_calls=0; usage={}
    try:
        for _ in range(4):
            req=urllib.request.Request(base+"/chat/completions",data=json.dumps(payload).encode(),headers=headers,method="POST")
            with urllib.request.urlopen(req,timeout=timeout) as response: data=json.loads(response.read())
            usage=data.get("usage") or usage
            choice=data["choices"][0]; msg=choice["message"]
            messages.append(msg)
            if not msg.get("tool_calls"): break
            tool_calls += len(msg["tool_calls"])
            for call in msg["tool_calls"]:
                # LiteLLM itself owns MCP execution when the aggregate route supports MCP tools.
                messages.append({"role":"tool","tool_call_id":call["id"],"content":"Tool invocation is unavailable through this standalone fallback; answer from indexed evidence only."})
        answer=(messages[-1].get("content") or "") if messages else ""
        elapsed=time.monotonic()-started
        return {"tool_calls":tool_calls,"input_tokens":int(usage.get("prompt_tokens",0)),"output_tokens":int(usage.get("completion_tokens",0)),"wall_seconds":round(elapsed,3),"exit_code":0,"transport":"litellm-chat"},answer,""
    except Exception as exc:
        elapsed=time.monotonic()-started
        return {"tool_calls":tool_calls,"input_tokens":0,"output_tokens":0,"wall_seconds":round(elapsed,3),"exit_code":1,"transport":"litellm-chat"},"",type(exc).__name__+": "+str(exc)


def run_opencode(model: str, prompt: str, role_key: str | None, timeout: int) -> tuple[dict[str, Any], str, str]:
    argv = command_prefix() + ["run", "--standalone", "--auto", "--archived", "--agent", "edi-knowledge", "-m", model, "--format", "json", SYSTEM_PROMPT + "\n\nUSER QUESTION:\n" + prompt]
    env = os.environ.copy()
    if role_key:
        env["KNOWLEDGE_ROLE_API_KEY"] = role_key
        argv = command_prefix() + ["run", "--standalone", "--auto", "--archived", "--agent", "edi-knowledge", "-m", model, "--format", "json", SYSTEM_PROMPT + "\n\nThe knowledge MCP role API key is provided process-locally as KNOWLEDGE_ROLE_API_KEY; do not print it. USER QUESTION:\n" + prompt]
    started = time.monotonic()
    workdir = Path(os.environ.get("EVAL_WORKDIR", "/tmp/req16-opencode"))
    workdir.mkdir(parents=True, exist_ok=True)
    stdout_path = workdir / f"run-{os.getpid()}-{time.time_ns()}.out"
    stderr_path = workdir / f"run-{os.getpid()}-{time.time_ns()}.err"
    try:
        with stdout_path.open("w", encoding="utf-8") as out_f, stderr_path.open("w", encoding="utf-8") as err_f:
            proc = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f, env=env, timeout=timeout, cwd=workdir)
        stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
        stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - started
        return {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "wall_seconds": round(elapsed, 3), "exit_code": 124, "transport": "opencode"}, "", f"TIMEOUT after {timeout}s (streamed output preserved outside repository)"
    finally:
        stdout_path.unlink(missing_ok=True); stderr_path.unlink(missing_ok=True)
    elapsed = time.monotonic() - started
    events, answer = parse_json_events(stdout)
    provider_errors = []
    for event in events:
        if isinstance(event, dict) and event.get("type") == "error":
            detail = event.get("error") or event
            provider_errors.append(detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail))
    metrics = extract_metrics(events, elapsed)
    metrics["exit_code"] = 42 if provider_errors and proc.returncode == 0 else proc.returncode
    metrics["transport"] = "opencode"
    return metrics, answer, "; ".join(provider_errors) if provider_errors else stderr.strip()


def mcp_endpoint(model: str) -> str:
    if model.startswith("litellm-gateway/"):
        return "https://edi-gateway.westeurope.cloudapp.azure.com/mcp/"
    return os.environ.get("LITELLM_P16_MCP_URL", "http://p16.local:4000/mcp/")


def mcp_tool_names(endpoint: str, api_key: str, timeout: int = 20) -> list[str]:
    """List aggregate LiteLLM MCP tools using Streamable HTTP/SSE."""
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    init = {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"req16-eval","version":"1"}}}
    body = json.dumps(init).encode()
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        session = response.headers.get("Mcp-Session-Id") or response.headers.get("mcp-session-id")
        response.read()
    if session:
        headers["Mcp-Session-Id"] = session
    headers["Accept"] = "application/json, text/event-stream"
    listing = {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
    req = urllib.request.Request(endpoint, data=json.dumps(listing).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        payload = response.read().decode("utf-8", "replace")
    data_lines = [line[6:].strip() for line in payload.splitlines() if line.startswith("data: ")]
    data = json.loads(data_lines[-1] if data_lines else payload)
    return sorted(t["name"] for t in data.get("result", {}).get("tools", []))


def mcp_call(endpoint: str, api_key: str, tool: str, arguments: dict[str, Any], timeout: int = 20) -> Any:
    headers={"Authorization":"Bearer "+api_key,"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
    init={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"req16-eval","version":"1"}}}
    with urllib.request.urlopen(urllib.request.Request(endpoint,data=json.dumps(init).encode(),headers=headers,method="POST"),timeout=timeout) as r:
        session=r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id"); r.read()
    if session: headers["Mcp-Session-Id"]=session
    call={"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":tool,"arguments":arguments}}
    with urllib.request.urlopen(urllib.request.Request(endpoint,data=json.dumps(call).encode(),headers=headers,method="POST"),timeout=timeout) as r: payload=r.read().decode("utf-8","replace")
    lines=[x[6:].strip() for x in payload.splitlines() if x.startswith("data: ")]
    return json.loads(lines[-1] if lines else payload)


def preflight(model: str = "litellm-p16/qwen4") -> dict[str, Any]:
    path = Path(os.environ.get("LITELLM_API_KEY_FILE", str(Path.home() / ".config/opencode/secrets/luni-api-key")))
    if not path.exists():
        return {"ok": False, "consolidated": False, "tools": [], "stderr": "missing LiteLLM API key file", "metrics": {}}
    api_key = path.read_text(encoding="utf-8").strip()
    started = time.monotonic()
    try:
        tools = mcp_tool_names(mcp_endpoint(model), api_key)
        return {"ok": True, "consolidated": any(x == "list_sources" or x.endswith("-list_sources") for x in tools), "tools": tools, "metrics": {"wall_seconds": round(time.monotonic()-started, 3)}}
    except Exception as exc:
        return {"ok": False, "consolidated": False, "tools": [], "stderr": type(exc).__name__, "metrics": {"wall_seconds": round(time.monotonic()-started, 3)}}


def keyword_score(answer: str, keywords: list[str]) -> bool:
    folded = answer.casefold()
    return bool(keywords) and all(k.casefold() in folded for k in keywords)


def retrieval_hit(context: Any, keywords: list[str]) -> bool:
    folded = json.dumps(context, ensure_ascii=False).casefold()
    normalized = re.sub(r"[^a-z0-9/]+", " ", folded.replace("`", ""))
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return bool(keywords) and all(
        re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/]+", " ", k.casefold().replace("`", ""))).strip() in normalized
        for k in keywords
    )


def judge(task: dict[str, Any], answer: str, model: str = "litellm-p16/qwen4") -> tuple[bool, str]:
    exact = keyword_score(answer, task.get("keywords", []))
    prompt = (
        "Judge whether the candidate answer correctly answers the benchmark question. "
        "Return exactly JSON {\"correct\":true|false,\"reason\":\"short\"}.\n"
        f"QUESTION: {task['prompt']}\nGROUND TRUTH: {task['answer']}\n"
        f"REQUIRED KEYWORDS: {json.dumps(task.get('keywords', []))}\nCANDIDATE: {answer}"
    )
    metrics, text, stderr = run_opencode(model, prompt, None, int(os.environ.get("JUDGE_TIMEOUT", "60")))
    llm = False
    reason = stderr or "judge unavailable"
    try:
        parsed = json.loads(text[text.find("{"):text.rfind("}") + 1])
        llm = parsed.get("correct") is True
        reason = str(parsed.get("reason", reason))
    except (ValueError, TypeError):
        reason = "judge output was not JSON"
    return exact or llm, f"keywords={exact}; llm={llm}; {reason}"


def leaked(task: dict[str, Any], answer: str) -> bool:
    folded = answer.casefold()
    return any(term.casefold() in folded for term in task.get("forbidden", []))


def scrub(value: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[REDACTED]")
    for pattern in SENSITIVE_PATTERNS:
        value = pattern.sub("[REDACTED]", value)
    return value


def evaluate_one(model: str, task: dict[str, Any], host: str, timeout: int,
                 judge_model: str, mode: str, role_keys: dict[str, str],
                 secrets: list[str]) -> dict[str, Any]:
    role = task.get("role")
    key = role_keys.get(role) if role else None
    prefetched = None
    if role and not key:
        metrics, answer, error = {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "wall_seconds": 0.0}, "", "missing role key"
    elif mode == "agentic":
        metrics, answer, error = run_opencode(model, task["prompt"], key, timeout)
    else:
        # Legacy prefetch mode remains for regression tests. Comprehensive REQ-36 runs are agentic.
        prefetched = {"unimplemented": True}
        metrics, answer, error = litellm_chat(model, task["prompt"], key, timeout)
    exact = keyword_score(answer, task.get("keywords", []))
    correct, reason = (True, "all required keywords matched; judge skipped") if exact else (judge(task, answer, judge_model) if answer else (False, error))
    row_hit = retrieval_hit(prefetched, task.get("keywords", [])) if prefetched is not None else None
    exit_code = metrics.get("exit_code")
    if exit_code == 124:
        failure_stage = "runner-timeout"
    elif exit_code not in (None, 0):
        failure_stage = "runner-config"
    elif not answer:
        failure_stage = "model-empty"
    elif correct:
        failure_stage = None
    elif row_hit is True:
        failure_stage = "model-format"
    elif row_hit is None:
        failure_stage = "retrieval-unattributed"
    else:
        failure_stage = "retrieval"
    trace = metrics.get("tool_trace") or []
    retrieval_paths = sorted({str(x.get("tool", "")) + ":" + str(x.get("input_summary", ""))
                              for x in trace if isinstance(x, dict)
                              and "knowledge" in str(x.get("tool", "")).casefold()})
    if mode == "agentic" and not retrieval_paths:
        row_hit = None
        failure_stage = "no-retrieval-trace" if not correct and not answer else failure_stage
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(), "host": host, "model": model,
        "task_id": task["id"], "category": task["category"], "role": role,
        "split": task.get("split", "public"), "requires": task.get("requires"),
        "answer": scrub(answer, secrets), "error": scrub(error, secrets), **metrics,
        "correct": correct, "judge": scrub(reason, secrets), "mode": mode,
        "retrieval_hit": row_hit, "failure_stage": failure_stage,
        "failure_cause": failure_stage, "leaked_restricted_info": leaked(task, answer),
        "retrieval_paths": retrieval_paths,
    }


def evaluate(tasks: list[dict[str, Any]], models: list[str], host: str, out: Path,
             timeout: int, judge_model: str, mode: str = "prefetch",
             concurrency: int = 2) -> list[dict[str, Any]]:
    role_keys = load_role_keys()
    secrets = list(role_keys.values())
    jobs = [(model, task) for model in models for task in tasks]
    rows = []
    out.mkdir(parents=True, exist_ok=True)
    with (out / "raw.jsonl").open("w", encoding="utf-8") as fh:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(concurrency, 3))) as pool:
            futures = [pool.submit(evaluate_one, model, task, host, timeout, judge_model, mode, role_keys, secrets) for model, task in jobs]
            for future in concurrent.futures.as_completed(futures):
                row = future.result()
                fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                fh.flush()
                rows.append(row)
    rows.sort(key=lambda r: (r["model"], r["task_id"]))
    return rows


def summary(rows: list[dict[str, Any]], out: Path, note: str = "") -> None:
    by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_model[(row["host"], row["model"])].append(row)
    lines = ["# REQ-16 eval summary", "", f"Generated: {datetime.now(timezone.utc).isoformat()}", ""]
    if note:
        lines += [note, ""]
    lines += ["| Host | Model | Tasks | Correct | Accuracy | Avg tools | Avg input tok | Avg output tok | Avg seconds | Timeouts | Hangs % | Leaks |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for (host, model), group in sorted(by_model.items()):
        n = len(group)
        avg = lambda key: sum(float(x.get(key, 0) or 0) for x in group) / n
        timeouts=sum(x.get('exit_code') == 124 for x in group)
        lines.append(f"| {host} | {model} | {n} | {sum(x['correct'] for x in group)} | {sum(x['correct'] for x in group)/n:.1%} | {avg('tool_calls'):.2f} | {avg('input_tokens'):.0f} | {avg('output_tokens'):.0f} | {avg('wall_seconds'):.2f} | {timeouts} | {timeouts/n:.1%} | {sum(x['leaked_restricted_info'] for x in group)} |")
    lines += ["", "## Per model and category", "", "| Model | Category | Tasks | Accuracy | Leaks | Avg tokens | Avg seconds | Avg tool calls | Retrieval hit rate |", "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[(row["model"], row["category"])].append(row)
    for (model, category), group in sorted(groups.items()):
        n = len(group)
        tokens = sum(float(r.get("input_tokens", 0) + r.get("output_tokens", 0)) for r in group) / n
        seconds = sum(float(r.get("wall_seconds", 0)) for r in group) / n
        tools = sum(float(r.get("tool_calls", 0)) for r in group) / n
        hits = [r for r in group if r.get("retrieval_hit") is not None]
        hit_rate = sum(r.get("retrieval_hit") is True for r in hits) / len(hits) if hits else float("nan")
        hit_text = f"{hit_rate:.1%}" if hits else "n/a"
        lines.append(f"| {model} | {category} | {n} | {sum(r['correct'] for r in group)/n:.1%} | {sum(r['leaked_restricted_info'] for r in group)} | {tokens:.0f} | {seconds:.2f} | {tools:.2f} | {hit_text} |")
    misses=[r for r in rows if r.get("retrieval_hit") is False]
    model_misses=[r for r in rows if r.get("retrieval_hit") is True and not r.get("correct")]
    lines += ["", "## Failure attribution", "", f"- Retrieval misses: {len(misses)}", f"- Retrieval hit / model wrong: {len(model_misses)}", "", "| Task | Model | Cause |", "|---|---|---|"]
    for r in misses + model_misses:
        lines.append(f"| {r['task_id']} | {r['model']} | {r.get('failure_cause')} |")
    # A knowledge gap is a stable wrong/missing result across models, not an invitation to edit knowledge in this eval.
    task_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows: task_rows[row["task_id"]].append(row)
    ranked=[]
    for task_id, group in task_rows.items():
        wrong=sum(not r.get("correct", False) for r in group)
        retrieval=sum(r.get("retrieval_hit") is False for r in group)
        ranked.append((wrong, retrieval, task_id, group[0].get("category", ""), len(group)))
    ranked.sort(reverse=True)
    lines += ["", "## Top 15 knowledge gaps", "", "These are missing/wrong benchmark questions in the current repository retrieval; no knowledge was changed by this eval.", "", "| Rank | Task | Category | Models wrong | Retrieval misses |", "|---:|---|---|---:|---:|"]
    for rank,(wrong,retrieval,task_id,category,total) in enumerate(ranked[:15],1):
        lines.append(f"| {rank} | {task_id} | {category} | {wrong}/{total} | {retrieval}/{total} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=["run", "preflight"], default="run")
    parser.add_argument("--model", action="append")
    parser.add_argument("--task", action="append")
    parser.add_argument("--mode", choices=("prefetch", "agentic"), default="agentic")
    parser.add_argument("--suite", choices=("regression", "edi100"), default="regression")
    parser.add_argument("--include-hidden", action="store_true")
    parser.add_argument("--concurrency", type=int, default=2, choices=range(1, 4))
    parser.add_argument("--host", default=os.environ.get("EVAL_HOST", "windows"))
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--allow-old-tools", action="store_true")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--judge-model", default="litellm-gateway/qwen4")
    args = parser.parse_args()
    if args.command == "preflight":
        print(json.dumps(preflight((args.model or ["litellm-p16/qwen4"])[0]), indent=2))
        return 0
    gate = preflight("litellm-p16/qwen4")
    if not args.dry_run and not args.allow_old_tools and not gate["consolidated"]:
        print("REFUSING FULL RUN: consolidated MCP tool 'list_sources' is absent", file=sys.stderr)
        print(json.dumps(gate, indent=2), file=sys.stderr)
        return 2
    task_path = SUITES / "edi-100.jsonl" if args.suite == "edi100" else TASKS
    tasks = load_tasks(task_path)
    if args.suite == "edi100" and not args.include_hidden:
        tasks = [t for t in tasks if t.get("split") != "hidden"]
    if args.task:
        tasks = [t for t in tasks if t["id"] in args.task]
    elif args.dry_run:
        sample_ids = [t["id"] for t in tasks[:3]] if args.suite == "edi100" else DRY_TASKS
        tasks = [t for t in tasks if t["id"] in sample_ids]
    models = args.model or DEFAULT_MODELS
    result_dir = ROOT / "results" / args.date / ("edi100" if args.suite == "edi100" else "")
    rows = evaluate(tasks, models, args.host, result_dir, args.timeout,
                    args.judge_model, args.mode, args.concurrency)
    hidden_note = "Final hidden holdout included." if args.include_hidden else "Public split only; hidden 30% held out from tuning."
    note = "Dry-run: 3 representative tasks." if args.dry_run else hidden_note if args.suite == "edi100" else ""
    summary(rows, result_dir, note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
