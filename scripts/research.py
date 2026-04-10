#!/usr/bin/env python3
"""Research CLI.

Parallel, citation-aware research workflows via direct Perplexity Sonar API.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


SCRIPT_PATH = Path(__file__).resolve()
SKILL_DIR = SCRIPT_PATH.parents[1]
RUNS_DIR = SKILL_DIR / "data" / "runs"
API_URL = "https://api.perplexity.ai/chat/completions"
CLI_VERSION = "0.1.0"

# Exit codes
EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_GATEWAY = 4
EXIT_API = 5
EXIT_PLAN_FAILED = 6
EXIT_PARTIAL = 7
EXIT_ALL_FAILED = 8
EXIT_IO = 9
EXIT_TIMEOUT = 10

MODEL_ALIASES = {
    "sonar": "sonar",
    "sonar-pro": "sonar-pro",
    "sonar-reasoning-pro": "sonar-reasoning-pro",
}
URL_PATTERN = re.compile(r"https?://[^\s<>\]\"')]+")
_PERPLEXITY_KEY_CACHE: Optional[str] = None
_PERPLEXITY_KEY_SOURCE: str = ""
_LEGACY_KEY_WARNED = False
_TERMINATION_REQUESTED = threading.Event()
_LAST_SIGNAL: Optional[int] = None


class ResearchError(Exception):
    def __init__(self, exit_code: int, message: str) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.message = message


@dataclass
class WorkerResult:
    worker_id: int
    title: str
    question: str
    status: str
    elapsed_seconds: float
    content: str
    citations: List[str]
    search_results: List[Dict[str, Any]]
    output_path: str
    error: Optional[str] = None


class Metrics:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.completed = 0
        self.failed = 0
        self.in_progress = 0
        self.started = 0

    def mark_started(self) -> None:
        with self.lock:
            self.started += 1
            self.in_progress += 1

    def mark_completed(self) -> int:
        with self.lock:
            self.completed += 1
            self.in_progress = max(0, self.in_progress - 1)
            return self.completed

    def mark_failed(self) -> int:
        with self.lock:
            self.failed += 1
            self.in_progress = max(0, self.in_progress - 1)
            return self.failed


def stderr(msg: str) -> None:
    print(msg, file=sys.stderr)


def log(msg: str) -> None:
    stderr(f"[research] {msg}")


def signal_name(signum: Optional[int]) -> str:
    if signum is None:
        return "UNKNOWN"
    try:
        return signal.Signals(signum).name
    except Exception:
        return f"SIGNAL_{signum}"


def handle_termination_signal(signum: int, _frame: Any) -> None:
    global _LAST_SIGNAL
    _LAST_SIGNAL = signum
    _TERMINATION_REQUESTED.set()
    raise KeyboardInterrupt()


def register_signal_handlers() -> None:
    for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
        if sig is None:
            continue
        try:
            signal.signal(sig, handle_termination_signal)
        except Exception:
            continue


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ResearchError(EXIT_IO, f"Failed to create directory: {path} ({exc})")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s[:80] if s else "research"


def normalize_model(model: str) -> str:
    clean = (model or "").strip()
    if not clean:
        return MODEL_ALIASES["sonar-pro"]
    if clean.startswith("perplexity/"):
        clean = clean.split("/", 1)[1].strip()
    if clean in MODEL_ALIASES:
        return MODEL_ALIASES[clean]
    if clean in {"sonar-deep-research"}:
        return clean
    raise ResearchError(EXIT_USAGE, f"Unsupported model '{model}'. Use sonar, sonar-pro, sonar-reasoning-pro, or sonar-deep-research.")


def read_json(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise ResearchError(EXIT_IO, f"File not found: {path}")
    except PermissionError:
        raise ResearchError(EXIT_IO, f"File not readable: {path}")
    except json.JSONDecodeError:
        raise ResearchError(EXIT_IO, f"Invalid JSON: {path}")
    if not isinstance(data, dict):
        raise ResearchError(EXIT_IO, f"Expected JSON object in {path}")
    return data


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    ensure_dir(path.parent)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=True)
        tmp.replace(path)
    except OSError as exc:
        raise ResearchError(EXIT_IO, f"Failed writing JSON file {path}: {exc}")


def write_text(path: Path, content: str) -> None:
    ensure_dir(path.parent)
    try:
        with path.open("w", encoding="utf-8") as handle:
            handle.write(content)
    except OSError as exc:
        raise ResearchError(EXIT_IO, f"Failed writing file {path}: {exc}")


def run_cmd(cmd: List[str], timeout: float = 20.0) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def ensure_op_service_account_token() -> None:
    if (os.environ.get("OP_SERVICE_ACCOUNT_TOKEN") or "").strip():
        return
    home = Path.home()
    candidates = [
        home / ".clawdbot" / ".openclaw" / "openclaw.json",
        home / ".clawdbot" / "clawdbot.json",
    ]
    for cfg in candidates:
        if not cfg.exists():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            token = ((data.get("env") or {}).get("vars") or {}).get("OP_SERVICE_ACCOUNT_TOKEN", "")
            token = (token or "").strip()
            if token:
                os.environ["OP_SERVICE_ACCOUNT_TOKEN"] = token
                return
        except Exception:
            continue


def resolve_api_key() -> Tuple[str, str]:
    global _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE
    if _PERPLEXITY_KEY_CACHE:
        return _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE or "cache"

    env_key = os.environ.get("PERPLEXITY_API_KEY", "").strip()
    if env_key:
        _PERPLEXITY_KEY_CACHE = env_key
        _PERPLEXITY_KEY_SOURCE = "env"
        return _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE

    legacy_key = os.environ.get("AI_GATEWAY_API_KEY", "").strip()
    if legacy_key:
        _PERPLEXITY_KEY_CACHE = legacy_key
        _PERPLEXITY_KEY_SOURCE = "legacy_env"
        return _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE

    ensure_op_service_account_token()

    rc, _, _ = run_cmd(["op", "--version"], timeout=10)
    if rc != 0:
        return "", ""

    secret_paths = [
        "op://Automation/Perplexity API Credentials/credential",
        "op://Automation/Perplexity API Credentials/password",
        "op://Private/Perplexity API Credentials/credential",
        "op://Private/Perplexity API Credentials/password",
    ]
    for secret_path in secret_paths:
        rc, out, _ = run_cmd(["op", "read", secret_path, "--no-newline"], timeout=20)
        if rc == 0 and out:
            _PERPLEXITY_KEY_CACHE = out
            _PERPLEXITY_KEY_SOURCE = f"1password:{secret_path}"
            return _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE

    candidates = [
        ("Perplexity API Credentials", "Automation"),
        ("Perplexity API Credentials", "Private"),
    ]
    fields = ["credential", "password"]
    for item, vault in candidates:
        for field in fields:
            rc, out, _ = run_cmd(
                ["op", "item", "get", item, "--vault", vault, "--fields", field, "--reveal"],
                timeout=20,
            )
            if rc == 0 and out:
                _PERPLEXITY_KEY_CACHE = out
                _PERPLEXITY_KEY_SOURCE = f"1password:item:{vault}/{item}:{field}"
                return _PERPLEXITY_KEY_CACHE, _PERPLEXITY_KEY_SOURCE

    return "", ""


def get_api_key() -> str:
    global _LEGACY_KEY_WARNED
    key, source = resolve_api_key()
    if key:
        if source == "legacy_env" and not _LEGACY_KEY_WARNED:
            _LEGACY_KEY_WARNED = True
            stderr("[research] WARN: AI_GATEWAY_API_KEY is deprecated; please migrate to PERPLEXITY_API_KEY.")
        return key

    raise ResearchError(
        EXIT_AUTH,
        "Missing Perplexity API key. Set PERPLEXITY_API_KEY or authenticate op for op://Automation/Perplexity API Credentials/credential.",
    )


def parse_content_text(message_content: Any) -> str:
    if isinstance(message_content, str):
        return message_content.strip()
    if isinstance(message_content, list):
        text_parts: List[str] = []
        for part in message_content:
            if isinstance(part, dict) and part.get("type") in ("text", "output_text"):
                text_val = part.get("text")
                if isinstance(text_val, str):
                    text_parts.append(text_val)
        return "\n".join(text_parts).strip()
    return ""


def extract_urls_from_text(text: str) -> List[str]:
    if not text:
        return []
    return URL_PATTERN.findall(text)


def extract_urls_from_object(node: Any) -> List[str]:
    urls: List[str] = []
    if isinstance(node, str):
        urls.extend(extract_urls_from_text(node))
    elif isinstance(node, list):
        for item in node:
            urls.extend(extract_urls_from_object(item))
    elif isinstance(node, dict):
        for value in node.values():
            urls.extend(extract_urls_from_object(value))
    return urls


def dedupe_urls(urls: List[str]) -> List[str]:
    deduped: List[str] = []
    seen = set()
    for url in urls:
        if not isinstance(url, str):
            continue
        clean = url.strip()
        if clean.startswith(("http://", "https://")) and clean not in seen:
            seen.add(clean)
            deduped.append(clean)
    return deduped


def parse_citation_urls(payload: Dict[str, Any]) -> List[str]:
    urls: List[str] = []
    citations = payload.get("citations")
    if isinstance(citations, list):
        for item in citations:
            if isinstance(item, str) and item.startswith(("http://", "https://")):
                urls.append(item)
            elif isinstance(item, dict):
                for key in ("url", "link", "source", "source_url"):
                    val = item.get(key)
                    if isinstance(val, str) and val.startswith(("http://", "https://")):
                        urls.append(val)
                        break

    if not urls:
        sources = payload.get("sources")
        if isinstance(sources, list):
            for item in sources:
                if isinstance(item, str) and item.startswith(("http://", "https://")):
                    urls.append(item)
                elif isinstance(item, dict):
                    for key in ("url", "link", "source", "source_url"):
                        val = item.get(key)
                        if isinstance(val, str) and val.startswith(("http://", "https://")):
                            urls.append(val)
                            break

    if not urls:
        urls.extend(extract_urls_from_object(payload))
    return dedupe_urls(urls)


def normalize_search_result(item: Dict[str, Any]) -> Optional[Dict[str, str]]:
    url = str(item.get("url") or item.get("link") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None
    return {
        "title": str(item.get("title") or "").strip(),
        "url": url,
        "date": str(item.get("date") or "").strip(),
        "last_updated": str(item.get("last_updated") or "").strip(),
        "snippet": str(item.get("snippet") or "").strip(),
        "source": str(item.get("source") or "").strip(),
    }


def parse_search_results(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    raw_results = payload.get("search_results")
    if not isinstance(raw_results, list):
        raw_results = []

    parsed: List[Dict[str, str]] = []
    seen = set()
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        normalized = normalize_search_result(item)
        if not normalized:
            continue
        url = normalized["url"]
        if url in seen:
            continue
        seen.add(url)
        parsed.append(normalized)
    return parsed


def api_chat(
    model: str,
    messages: List[Dict[str, str]],
    timeout_seconds: float,
    max_retries: int,
) -> Tuple[str, List[str], List[Dict[str, str]], Dict[str, Any]]:
    if requests is None:
        raise ResearchError(EXIT_RUNTIME, "Missing dependency 'requests'. Run pip install -r requirements.txt.")

    key = get_api_key()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": normalize_model(model),
        "messages": messages,
        "temperature": 0.1,
        "stream": False,
        "web_search_options": {"search_context_size": "high"},
    }

    attempt = 0
    while True:
        try:
            resp = requests.post(API_URL, headers=headers, json=body, timeout=timeout_seconds)
        except requests.Timeout:
            if attempt < max_retries:
                attempt += 1
                time.sleep(min(2**attempt, 12))
                continue
            raise ResearchError(EXIT_TIMEOUT, f"API request timed out after {max_retries + 1} attempts.")
        except requests.RequestException as exc:
            if attempt < max_retries:
                attempt += 1
                time.sleep(min(2**attempt, 12))
                continue
            raise ResearchError(EXIT_GATEWAY, f"API network error: {exc}")

        if resp.status_code in (401, 403):
            raise ResearchError(EXIT_AUTH, f"API authentication failed ({resp.status_code}). Check PERPLEXITY_API_KEY.")
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt < max_retries:
                attempt += 1
                time.sleep(min(2**attempt, 12))
                continue
            raise ResearchError(EXIT_GATEWAY, f"API retry limit reached ({resp.status_code}): {resp.text[:300]}")
        if resp.status_code >= 400:
            raise ResearchError(EXIT_API, f"API returned {resp.status_code}: {resp.text[:300]}")

        try:
            payload = resp.json()
        except ValueError:
            raise ResearchError(EXIT_API, f"API returned non-JSON response: {resp.text[:300]}")

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ResearchError(EXIT_API, "API response missing choices[0].")
        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        if not isinstance(message, dict):
            raise ResearchError(EXIT_API, "API response missing message object.")
        content = parse_content_text(message.get("content"))
        citations = parse_citation_urls(payload)
        search_results = parse_search_results(payload)
        if not citations:
            # Fallback for payload shapes that include URLs inline but not in citations.
            citations = dedupe_urls(extract_urls_from_text(content) + extract_urls_from_object(message))
        if not content:
            raise ResearchError(EXIT_API, "API response returned empty content.")
        return content, citations, search_results, payload


def extract_json_object(raw_text: str) -> Dict[str, Any]:
    text = raw_text.strip()
    fenced_match = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text, flags=re.IGNORECASE)
    if fenced_match:
        text = fenced_match.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ResearchError(EXIT_PLAN_FAILED, f"Could not parse planner JSON: {exc}")
    if not isinstance(data, dict):
        raise ResearchError(EXIT_PLAN_FAILED, "Planner output must be a JSON object.")
    return data


def build_run_dir(topic: str) -> Path:
    ensure_dir(RUNS_DIR)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    run_name = f"{stamp}_{slugify(topic)}"
    run_dir = RUNS_DIR / run_name
    ensure_dir(run_dir)
    return run_dir


def plan_prompt(topic: str, depth: str, subtopics: int) -> str:
    return (
        "You are a research planner.\n"
        f"Topic: {topic}\n"
        f"Depth: {depth}\n"
        f"Target subtopic count: {subtopics}\n\n"
        "Return strict JSON with this schema:\n"
        "{\n"
        '  "topic": "string",\n'
        '  "subtopics": [\n'
        "    {\n"
        '      "title": "string",\n'
        '      "question": "string",\n'
        '      "why_it_matters": "string",\n'
        '      "priority": 1\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "Rules:\n"
        "- Produce exactly the requested number of subtopics.\n"
        "- Questions should be specific and researchable.\n"
        "- No markdown. JSON only."
    )


def generate_plan(topic: str, model: str, depth: str, subtopics: int, timeout: float, retries: int) -> Dict[str, Any]:
    content, citations, _, _ = api_chat(
        model=model,
        timeout_seconds=timeout,
        max_retries=retries,
        messages=[
            {"role": "system", "content": "You produce rigorous research plans in JSON."},
            {"role": "user", "content": plan_prompt(topic, depth, subtopics)},
        ],
    )
    parsed = extract_json_object(content)
    parsed["topic"] = str(parsed.get("topic") or topic).strip()
    items = parsed.get("subtopics")
    if not isinstance(items, list) or not items:
        raise ResearchError(EXIT_PLAN_FAILED, "Planner produced no subtopics.")

    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        question = str(item.get("question") or "").strip()
        why = str(item.get("why_it_matters") or "").strip()
        prio = int(item.get("priority") or idx)
        if not title or not question:
            continue
        normalized.append(
            {
                "id": idx,
                "title": title,
                "question": question,
                "why_it_matters": why,
                "priority": prio,
            }
        )
    if not normalized:
        raise ResearchError(EXIT_PLAN_FAILED, "Planner returned malformed subtopics.")
    parsed["subtopics"] = normalized
    parsed["citations"] = citations
    return parsed


def build_progress_bar(done: int, total: int, width: int = 16) -> str:
    if total <= 0:
        return "[" + ("-" * width) + "]"
    pct = min(max(done / total, 0.0), 1.0)
    filled = int(round(pct * width))
    bar = "=" * filled + " " * (width - filled)
    return f"[{bar}]"


def merge_source_records(base: Dict[str, str], incoming: Dict[str, str]) -> Dict[str, str]:
    merged = dict(base)
    for key in ("title", "date", "last_updated", "snippet", "source"):
        if not merged.get(key) and incoming.get(key):
            merged[key] = incoming[key]
    return merged


def render_source_entry(record: Dict[str, str], include_date: bool = True) -> str:
    url = str(record.get("url") or "").strip()
    title = str(record.get("title") or "").strip()
    date = str(record.get("date") or "").strip() or str(record.get("last_updated") or "").strip()
    label = f"[{title}]({url})" if title else url
    if include_date and date:
        return f"{label} ({date})"
    return label


def compile_report(run_dir: Path) -> Dict[str, Any]:
    manifest_path = run_dir / "manifest.json"
    plan_path = run_dir / "plan.json"
    workers_dir = run_dir / "workers"
    if not manifest_path.exists():
        raise ResearchError(EXIT_IO, f"Missing manifest: {manifest_path}")
    if not plan_path.exists():
        raise ResearchError(EXIT_IO, f"Missing plan: {plan_path}")

    manifest = read_json(manifest_path)
    plan = read_json(plan_path)

    worker_files = sorted(workers_dir.glob("*.json"))
    if not worker_files:
        raise ResearchError(EXIT_IO, f"No worker output files in {workers_dir}")

    worker_records: List[Dict[str, Any]] = []
    for file_path in worker_files:
        data = read_json(file_path)
        worker_records.append(data)

    completed = [w for w in worker_records if w.get("status") == "completed"]
    failed = [w for w in worker_records if w.get("status") != "completed"]

    source_order: List[str] = []
    source_index: Dict[str, Dict[str, str]] = {}

    def upsert_source(record: Dict[str, str]) -> None:
        url = str(record.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            return
        if url not in source_index:
            source_index[url] = {
                "title": "",
                "url": url,
                "date": "",
                "last_updated": "",
                "snippet": "",
                "source": "",
            }
            source_order.append(url)
        source_index[url] = merge_source_records(source_index[url], record)

    topic = str(manifest.get("topic") or plan.get("topic") or "Research")
    model = str(manifest.get("model") or "unknown")
    generated_at = now_iso()

    lines: List[str] = []
    lines.append(f"# Research Report: {topic}")
    lines.append(f"*Generated {generated_at} | {len(completed)} completed subtopics | Model: {model}*")
    lines.append("")
    lines.append("## Executive Summary")
    lines.append("This report compiles all completed worker findings. A synthesis summary can be generated from these sections.")
    lines.append("")

    for idx, item in enumerate(sorted(completed, key=lambda x: int(x.get("worker_id", 9999))), start=1):
        title = str(item.get("title") or f"Subtopic {idx}")
        question = str(item.get("question") or "")
        content = str(item.get("content") or "").strip()
        lines.append(f"## {idx}. {title}")
        if question:
            lines.append(f"**Research question:** {question}")
            lines.append("")
        lines.append(content or "_No findings returned._")
        lines.append("")
        citations = dedupe_urls([c for c in (item.get("citations", []) or []) if isinstance(c, str)])
        worker_source_index: Dict[str, Dict[str, str]] = {}

        for search_result in item.get("search_results", []) or []:
            if not isinstance(search_result, dict):
                continue
            normalized = normalize_search_result(search_result)
            if not normalized:
                continue
            worker_source_index[normalized["url"]] = normalized
            upsert_source(normalized)

        for citation_url in citations:
            if citation_url not in worker_source_index:
                worker_source_index[citation_url] = {
                    "title": "",
                    "url": citation_url,
                    "date": "",
                    "last_updated": "",
                    "snippet": "",
                    "source": "",
                }
            upsert_source(worker_source_index[citation_url])

        ordered_worker_urls = citations if citations else list(worker_source_index.keys())
        if ordered_worker_urls:
            lines.append("**Sources:**")
            for source_url in ordered_worker_urls:
                record = worker_source_index.get(source_url) or source_index.get(source_url) or {
                    "title": "",
                    "url": source_url,
                    "date": "",
                    "last_updated": "",
                    "snippet": "",
                    "source": "",
                }
                lines.append(f"- {render_source_entry(record)}")
            lines.append("")

    if failed:
        lines.append("## Failed Subtopics")
        for item in sorted(failed, key=lambda x: int(x.get("worker_id", 9999))):
            lines.append(f"- {item.get('title', 'Untitled')}: {item.get('error', 'unknown error')}")
        lines.append("")

    source_records = [source_index[url] for url in source_order]
    lines[1] = (
        f"*Generated {generated_at} | {len(completed)} completed subtopics | "
        f"{len(source_records)} sources | Model: {model}*"
    )

    lines.append("## Sources")
    if source_records:
        for i, record in enumerate(source_records, start=1):
            lines.append(f"{i}. {render_source_entry(record)}")
    else:
        lines.append("No sources captured.")
    lines.append("")

    report_text = "\n".join(lines)
    report_path = run_dir / "report.md"
    write_text(report_path, report_text)

    payload = {
        "topic": topic,
        "generated_at": generated_at,
        "completed_subtopics": len(completed),
        "failed_subtopics": len(failed),
        "sources": [record["url"] for record in source_records],
        "search_results": source_records,
        "report_path": str(report_path),
    }
    write_json(run_dir / "report.json", payload)
    return payload


def choose_run_dir(run_dir_arg: Optional[str]) -> Path:
    ensure_dir(RUNS_DIR)
    if run_dir_arg:
        p = Path(run_dir_arg).expanduser().resolve()
        if not p.exists() or not p.is_dir():
            raise ResearchError(EXIT_IO, f"Run directory not found: {p}")
        return p
    candidates = [p for p in RUNS_DIR.iterdir() if p.is_dir()]
    if not candidates:
        raise ResearchError(EXIT_IO, f"No run directories found in {RUNS_DIR}")
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def cmd_plan(args: argparse.Namespace) -> int:
    run_dir = build_run_dir(args.topic)
    plan = generate_plan(
        topic=args.topic,
        model=normalize_model(args.model),
        depth=args.depth,
        subtopics=args.subtopics,
        timeout=args.timeout,
        retries=args.max_retries,
    )
    write_json(run_dir / "plan.json", plan)
    manifest = {
        "topic": args.topic,
        "mode": "plan",
        "model": normalize_model(args.model),
        "depth": args.depth,
        "requested_subtopics": args.subtopics,
        "created_at": now_iso(),
        "run_dir": str(run_dir),
    }
    write_json(run_dir / "manifest.json", manifest)
    log(f"Planning complete: {len(plan.get('subtopics', []))} subtopics")
    log(f"Plan path: {run_dir / 'plan.json'}")
    print(json.dumps(plan, indent=2))
    return EXIT_OK


def worker_prompt(topic: str, title: str, question: str, why: str) -> str:
    return (
        f"Research topic: {topic}\n"
        f"Subtopic: {title}\n"
        f"Question: {question}\n"
        f"Why it matters: {why}\n\n"
        "Return concise but detailed markdown with sections:\n"
        "1) Key findings\n"
        "2) Supporting evidence\n"
        "3) Implications and recommendations\n"
        "4) Open questions\n\n"
        "Ground claims in sources and include factual specificity."
    )


def run_worker(
    worker_id: int,
    topic: str,
    subtopic: Dict[str, Any],
    model: str,
    timeout: float,
    retries: int,
    output_path: Path,
) -> WorkerResult:
    title = str(subtopic.get("title") or f"Subtopic {worker_id}")
    question = str(subtopic.get("question") or "")
    why = str(subtopic.get("why_it_matters") or "")
    started = time.time()
    try:
        content, citations, search_results, _ = api_chat(
            model=model,
            timeout_seconds=timeout,
            max_retries=retries,
            messages=[
                {"role": "system", "content": "You are a meticulous researcher. Cite sources wherever possible."},
                {"role": "user", "content": worker_prompt(topic, title, question, why)},
            ],
        )
        elapsed = max(time.time() - started, 0.001)
        payload = {
            "worker_id": worker_id,
            "title": title,
            "question": question,
            "why_it_matters": why,
            "status": "completed",
            "elapsed_seconds": round(elapsed, 3),
            "model": model,
            "content": content,
            "citations": citations,
            "search_results": search_results,
            "completed_at": now_iso(),
        }
        write_json(output_path, payload)
        return WorkerResult(
            worker_id=worker_id,
            title=title,
            question=question,
            status="completed",
            elapsed_seconds=elapsed,
            content=content,
            citations=citations,
            search_results=search_results,
            output_path=str(output_path),
        )
    except ResearchError as exc:
        elapsed = max(time.time() - started, 0.001)
        payload = {
            "worker_id": worker_id,
            "title": title,
            "question": question,
            "status": "failed",
            "elapsed_seconds": round(elapsed, 3),
            "model": model,
            "error": exc.message,
            "error_code": exc.exit_code,
            "failed_at": now_iso(),
        }
        write_json(output_path, payload)
        return WorkerResult(
            worker_id=worker_id,
            title=title,
            question=question,
            status="failed",
            elapsed_seconds=elapsed,
            content="",
            citations=[],
            search_results=[],
            output_path=str(output_path),
            error=exc.message,
        )


def init_progress(topic: str, model: str, run_dir: Path, subtopics: List[Dict[str, Any]]) -> Dict[str, Any]:
    workers = []
    for idx, item in enumerate(subtopics, start=1):
        workers.append(
            {
                "id": idx,
                "subtopic": str(item.get("title") or f"Subtopic {idx}"),
                "status": "queued",
                "elapsed_seconds": 0.0,
                "output_path": str(run_dir / "workers" / f"{idx:02d}_{slugify(str(item.get('title') or idx))}.json"),
            }
        )
    payload = {
        "status": "running",
        "topic": topic,
        "model": model,
        "run_dir": str(run_dir),
        "start_time": now_iso(),
        "elapsed_seconds": 0.0,
        "total": len(subtopics),
        "completed": 0,
        "failed": 0,
        "in_progress": 0,
        "queued": len(subtopics),
        "workers": workers,
    }
    return payload


def save_progress(progress_path: Path, progress: Dict[str, Any]) -> None:
    write_json(progress_path, progress)


def cmd_run(args: argparse.Namespace) -> int:
    global _LAST_SIGNAL
    _TERMINATION_REQUESTED.clear()
    _LAST_SIGNAL = None
    run_dir: Optional[Path] = None
    if args.plan:
        plan_path = Path(args.plan).expanduser().resolve()
        plan = read_json(plan_path)
        topic = str(plan.get("topic") or args.topic or "").strip()
        if not topic:
            raise ResearchError(EXIT_USAGE, "Topic missing. Provide topic argument or include topic in --plan JSON.")
        plan_parent = plan_path.parent
        if (plan_parent / "manifest.json").exists():
            run_dir = plan_parent
    else:
        if not args.topic:
            raise ResearchError(EXIT_USAGE, "Topic is required when --plan is not provided.")
        topic = args.topic.strip()
        plan = generate_plan(
            topic=topic,
            model=normalize_model(args.plan_model),
            depth=args.depth,
            subtopics=args.subtopics,
            timeout=args.timeout,
            retries=args.max_retries,
        )

    subtopics = plan.get("subtopics")
    if not isinstance(subtopics, list) or not subtopics:
        raise ResearchError(EXIT_PLAN_FAILED, "Plan has no subtopics to run.")

    if run_dir is None:
        run_dir = build_run_dir(topic)
    workers_dir = run_dir / "workers"
    ensure_dir(workers_dir)

    write_json(run_dir / "plan.json", plan)
    manifest = {
        "topic": topic,
        "mode": "run",
        "model": normalize_model(args.model),
        "plan_model": normalize_model(args.plan_model),
        "workers": args.workers,
        "timeout_seconds": args.timeout,
        "max_retries": args.max_retries,
        "created_at": now_iso(),
        "run_dir": str(run_dir),
    }
    write_json(run_dir / "manifest.json", manifest)

    progress = init_progress(topic, normalize_model(args.model), run_dir, subtopics)
    progress_path = run_dir / "progress.json"
    save_progress(progress_path, progress)
    log(f"Run directory: {run_dir}")
    log(f"Progress path: {progress_path}")

    total = len(subtopics)
    if args.workers < 1:
        raise ResearchError(EXIT_USAGE, "--workers must be >= 1")
    if args.max_retries < 0:
        raise ResearchError(EXIT_USAGE, "--max-retries must be >= 0")

    start = time.time()
    metrics = Metrics()
    log(f"Planning ready: {total} subtopics")
    log("Running workers...")

    for worker in progress["workers"]:
        worker["status"] = "queued"
    save_progress(progress_path, progress)

    interrupted = False
    report_payload: Optional[Dict[str, Any]] = None
    future_to_index = {}
    executor: Optional[ThreadPoolExecutor] = None
    try:
        executor = ThreadPoolExecutor(max_workers=args.workers)
        for idx, subtopic in enumerate(subtopics, start=1):
            if _TERMINATION_REQUESTED.is_set():
                interrupted = True
                log("Termination requested while queueing workers; stopping new submissions.")
                break
            output_file = workers_dir / f"{idx:02d}_{slugify(str(subtopic.get('title') or idx))}.json"
            progress["workers"][idx - 1]["status"] = "running"
            metrics.mark_started()
            future = executor.submit(
                run_worker,
                idx,
                topic,
                subtopic if isinstance(subtopic, dict) else {},
                normalize_model(args.model),
                args.timeout,
                args.max_retries,
                output_file,
            )
            future_to_index[future] = idx

        progress["in_progress"] = metrics.in_progress
        progress["queued"] = max(0, total - metrics.started)
        save_progress(progress_path, progress)

        for future in as_completed(future_to_index):
            idx = future_to_index[future]
            result = future.result()
            if result.status == "completed":
                done = metrics.mark_completed()
                progress["workers"][idx - 1]["status"] = "completed"
                progress["workers"][idx - 1]["elapsed_seconds"] = round(result.elapsed_seconds, 3)
                progress["workers"][idx - 1]["sources"] = len(result.citations)
                progress["workers"][idx - 1]["chars"] = len(result.content)
                progress["workers"][idx - 1]["output_path"] = result.output_path
                progress["completed"] = done
            else:
                failed = metrics.mark_failed()
                progress["workers"][idx - 1]["status"] = "failed"
                progress["workers"][idx - 1]["elapsed_seconds"] = round(result.elapsed_seconds, 3)
                progress["workers"][idx - 1]["error"] = result.error
                progress["workers"][idx - 1]["output_path"] = result.output_path
                progress["failed"] = failed

            progress["in_progress"] = metrics.in_progress
            progress["queued"] = max(0, total - (progress["completed"] + progress["failed"] + progress["in_progress"]))
            progress["elapsed_seconds"] = round(max(time.time() - start, 0.001), 3)
            save_progress(progress_path, progress)

            done_total = progress["completed"] + progress["failed"]
            pct = (done_total / total) * 100 if total else 100.0
            bar = build_progress_bar(done_total, total)
            log(
                f"{bar} {done_total}/{total} completed ({pct:.1f}%) | "
                f"{progress['in_progress']} running | {progress['failed']} failed | "
                f"{progress['elapsed_seconds']:.1f}s elapsed"
            )

            if _TERMINATION_REQUESTED.is_set():
                interrupted = True
                log("Termination requested while collecting worker results.")
                break
    except KeyboardInterrupt:
        interrupted = True
        log(f"Termination signal received ({signal_name(_LAST_SIGNAL)}). Recovering artifacts before exit.")
    finally:
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True if interrupted else False)

    if interrupted:
        for worker in progress.get("workers", []):
            if worker.get("status") in {"queued", "running"}:
                worker["status"] = "cancelled"
        progress["in_progress"] = 0
        progress["queued"] = 0
    progress["status"] = "interrupted" if interrupted else "completed"
    progress["end_time"] = now_iso()
    progress["elapsed_seconds"] = round(max(time.time() - start, 0.001), 3)
    save_progress(progress_path, progress)

    if sorted(workers_dir.glob("*.json")):
        report_payload = compile_report(run_dir)
        log(
            f"Report compiled: {report_payload['report_path']} "
            f"({report_payload['completed_subtopics']} completed, {report_payload['failed_subtopics']} failed)"
        )
    else:
        log("No worker artifacts found yet; skipping report compile.")

    if report_payload:
        if args.format == "json":
            print(json.dumps(report_payload, indent=2))
        else:
            print((run_dir / "report.md").read_text(encoding="utf-8"))

    if interrupted:
        if report_payload:
            raise ResearchError(
                EXIT_PARTIAL,
                (
                    f"Run interrupted by {signal_name(_LAST_SIGNAL)}. "
                    f"Recovered artifacts in {run_dir}. Report: {report_payload['report_path']}"
                ),
            )
        raise ResearchError(
            EXIT_RUNTIME,
            f"Run interrupted by {signal_name(_LAST_SIGNAL)} before any worker output. Run dir: {run_dir}",
        )

    if progress["completed"] == 0:
        raise ResearchError(EXIT_ALL_FAILED, "All workers failed. No usable findings were produced.")
    if progress["failed"] > 0:
        raise ResearchError(EXIT_PARTIAL, f"Completed with partial failures ({progress['failed']} worker failures).")
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    run_dir = choose_run_dir(args.run_dir)
    progress_path = run_dir / "progress.json"
    progress = read_json(progress_path)
    if args.json:
        print(json.dumps(progress, indent=2))
        return EXIT_OK

    status = progress.get("status", "unknown")
    total = int(progress.get("total", 0) or 0)
    completed = int(progress.get("completed", 0) or 0)
    failed = int(progress.get("failed", 0) or 0)
    running = int(progress.get("in_progress", 0) or 0)
    queued = int(progress.get("queued", 0) or 0)
    elapsed = float(progress.get("elapsed_seconds", 0.0) or 0.0)
    print(f"Run: {run_dir}")
    print(f"Status: {status}")
    print(f"Topic: {progress.get('topic', '')}")
    print(f"Progress: {completed + failed}/{total} done | {running} running | {queued} queued | {failed} failed")
    print(f"Elapsed: {elapsed:.1f}s")
    return EXIT_OK


def cmd_list(args: argparse.Namespace) -> int:
    ensure_dir(RUNS_DIR)
    runs = [p for p in RUNS_DIR.iterdir() if p.is_dir()]
    runs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if args.limit and args.limit > 0:
        runs = runs[: args.limit]

    if not runs:
        print("No research runs found.")
        return EXIT_OK

    print("Recent research runs:")
    for run in runs:
        progress_path = run / "progress.json"
        manifest_path = run / "manifest.json"
        topic = "unknown"
        status = "unknown"
        total = 0
        done = 0
        if manifest_path.exists():
            manifest = read_json(manifest_path)
            topic = str(manifest.get("topic") or topic)
        if progress_path.exists():
            progress = read_json(progress_path)
            status = str(progress.get("status") or status)
            total = int(progress.get("total") or 0)
            done = int(progress.get("completed") or 0) + int(progress.get("failed") or 0)
        print(f"- {run.name} | {status:9s} | {done}/{total} | {topic}")
    return EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    run_dir = choose_run_dir(args.run_dir)
    if args.rebuild or not (run_dir / "report.md").exists():
        payload = compile_report(run_dir)
    else:
        report_json = run_dir / "report.json"
        payload = read_json(report_json) if report_json.exists() else compile_report(run_dir)

    if args.format == "json":
        out = json.dumps(payload, indent=2)
        if args.output:
            write_text(Path(args.output).expanduser().resolve(), out + "\n")
        else:
            print(out)
        return EXIT_OK

    report_md = (run_dir / "report.md").read_text(encoding="utf-8")
    if args.output:
        write_text(Path(args.output).expanduser().resolve(), report_md)
    else:
        print(report_md)
    return EXIT_OK


def cmd_inspect(args: argparse.Namespace) -> int:
    run_dir = choose_run_dir(args.run_dir)
    workers_dir = run_dir / "workers"
    worker_files = sorted(workers_dir.glob("*.json"))
    if not worker_files:
        raise ResearchError(EXIT_IO, f"No worker output files in {workers_dir}")

    records = [read_json(path) for path in worker_files]
    records.sort(key=lambda x: int(x.get("worker_id", 9999)))

    if args.worker is not None:
        selected = None
        for record in records:
            if int(record.get("worker_id", -1)) == args.worker:
                selected = record
                break
        if selected is None:
            raise ResearchError(EXIT_USAGE, f"Worker {args.worker} not found in {workers_dir}")
        if args.json:
            print(json.dumps(selected, indent=2))
        else:
            print(f"Run: {run_dir}")
            print(f"Worker: {selected.get('worker_id')}")
            print(f"Title: {selected.get('title', '')}")
            print(f"Status: {selected.get('status', '')}")
            print(f"Elapsed: {selected.get('elapsed_seconds', 0)}s")
            print(f"Citations: {len(selected.get('citations', []) or [])}")
            if selected.get("status") == "failed":
                print(f"Error: {selected.get('error', '')}")
            print("")
            content = str(selected.get("content", "")).strip()
            if content:
                print(content)
        return EXIT_OK

    summary = []
    for record in records:
        summary.append(
            {
                "worker_id": int(record.get("worker_id", 0)),
                "title": str(record.get("title", "")),
                "status": str(record.get("status", "unknown")),
                "elapsed_seconds": float(record.get("elapsed_seconds", 0.0) or 0.0),
                "chars": len(str(record.get("content", ""))),
                "sources": len(record.get("citations", []) or []),
                "error": record.get("error"),
            }
        )

    if args.json:
        print(json.dumps({"run_dir": str(run_dir), "workers": summary}, indent=2))
        return EXIT_OK

    print(f"Run: {run_dir}")
    print("Workers:")
    for item in summary:
        error_suffix = f" | error={item['error']}" if item.get("error") else ""
        print(
            f"- #{item['worker_id']:02d} | {item['status']:9s} | "
            f"{item['elapsed_seconds']:.2f}s | chars={item['chars']} | "
            f"sources={item['sources']} | {item['title']}{error_suffix}"
        )
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    checks: List[Tuple[str, str, str]] = []

    # Local checks
    checks.append(("python", "ok", sys.version.split()[0]))
    if requests is None:
        checks.append(("requests", "fail", "Dependency missing. Install requirements.txt"))
    else:
        checks.append(("requests", "ok", f"v{getattr(requests, '__version__', 'unknown')}"))

    ensure_dir(RUNS_DIR)
    checks.append(("runs_dir", "ok", str(RUNS_DIR)))

    key, key_source = resolve_api_key()
    if key:
        if key_source == "legacy_env":
            checks.append(("perplexity_api_key", "warn", "resolved via deprecated AI_GATEWAY_API_KEY"))
        else:
            checks.append(("perplexity_api_key", "ok", f"resolved via {key_source}"))
    else:
        checks.append(
            (
                "perplexity_api_key",
                "fail",
                "missing key (set PERPLEXITY_API_KEY or authenticate op for op://Automation/Perplexity API Credentials/credential)",
            )
        )

    if args.network:
        if not key:
            checks.append(("api_network", "skip", "cannot run without API key"))
        else:
            try:
                content, _, _, _ = api_chat(
                    model=normalize_model(args.model),
                    timeout_seconds=args.timeout,
                    max_retries=args.max_retries,
                    messages=[
                        {"role": "system", "content": "Return exactly: ok"},
                        {"role": "user", "content": "Reply with one word: ok"},
                    ],
                )
                if "ok" in content.lower():
                    checks.append(("api_network", "ok", f"model={normalize_model(args.model)}"))
                else:
                    checks.append(("api_network", "warn", "response received but did not contain expected token"))
            except ResearchError as exc:
                checks.append(("api_network", "fail", f"{exc.message}"))

    has_fail = False
    for name, status, detail in checks:
        marker = {"ok": "[OK]", "warn": "[WARN]", "skip": "[SKIP]", "fail": "[FAIL]"}.get(status, "[INFO]")
        print(f"{marker} {name}: {detail}", file=sys.stderr)
        if status == "fail":
            has_fail = True
    return EXIT_RUNTIME if has_fail else EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="research",
        description="Parallel research CLI powered by direct Perplexity Sonar API.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  research doctor --network\n"
            "  research plan \"future of internal communications\" --depth deep --subtopics 8\n"
            "  research run \"future of internal communications\" --workers 6 --model sonar-pro\n"
            "  research run \"future of internal communications\" --workers 6 --model sonar-pro --format json\n"
            "  research status --json\n"
            "  research inspect --worker 3\n"
            "  research report --format md\n"
            "  research list --limit 10\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {CLI_VERSION}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doctor = sub.add_parser("doctor", help="Validate environment and optional API connectivity.")
    p_doctor.add_argument("--network", action="store_true", help="Include live API/model connectivity check.")
    p_doctor.add_argument("--model", default="sonar", help="Model for network check.")
    p_doctor.add_argument("--timeout", type=float, default=30.0, help="API timeout in seconds.")
    p_doctor.add_argument("--max-retries", type=int, default=1, help="Retries for network doctor.")
    p_doctor.set_defaults(func=cmd_doctor)

    p_plan = sub.add_parser("plan", help="Generate subtopic plan for a research topic.")
    p_plan.add_argument("topic", help="Primary research topic.")
    p_plan.add_argument("--depth", choices=["shallow", "medium", "deep"], default="medium", help="Planning depth.")
    p_plan.add_argument("--subtopics", type=int, default=6, help="Number of subtopics to generate.")
    p_plan.add_argument("--model", default="sonar", help="Planner model (sonar, sonar-pro, sonar-reasoning-pro, sonar-deep-research).")
    p_plan.add_argument("--timeout", type=float, default=90.0, help="API timeout in seconds.")
    p_plan.add_argument("--max-retries", type=int, default=3, help="Retries on API errors.")
    p_plan.set_defaults(func=cmd_plan)

    p_run = sub.add_parser("run", help="Execute full parallel research run and compile final report.")
    p_run.add_argument("topic", nargs="?", help="Primary research topic (optional when --plan is supplied).")
    p_run.add_argument("--plan", help="Path to existing plan.json.")
    p_run.add_argument("--depth", choices=["shallow", "medium", "deep"], default="medium", help="Planning depth when generating plan.")
    p_run.add_argument("--subtopics", type=int, default=6, help="Subtopic count when generating plan.")
    p_run.add_argument("--workers", type=int, default=5, help="Concurrent worker count.")
    p_run.add_argument("--model", default="sonar-pro", help="Worker model (sonar, sonar-pro, sonar-reasoning-pro, sonar-deep-research).")
    p_run.add_argument("--plan-model", default="sonar", help="Planner model (sonar, sonar-pro, sonar-reasoning-pro, sonar-deep-research).")
    p_run.add_argument("--timeout", type=float, default=120.0, help="Per-request timeout in seconds.")
    p_run.add_argument("--max-retries", type=int, default=3, help="Retries for each worker call.")
    p_run.add_argument("--format", choices=["md", "json"], default="md", help="Output format after run completes.")
    p_run.set_defaults(func=cmd_run)

    p_status = sub.add_parser("status", help="Show live status for latest or specified run.")
    p_status.add_argument("--run-dir", help="Specific run directory path.")
    p_status.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    p_status.set_defaults(func=cmd_status)

    p_report = sub.add_parser("report", help="Print or export compiled report for a run.")
    p_report.add_argument("--run-dir", help="Specific run directory path.")
    p_report.add_argument("--format", choices=["md", "json"], default="md", help="Output format.")
    p_report.add_argument("--output", help="Optional output file path.")
    p_report.add_argument("--rebuild", action="store_true", help="Force rebuild from worker artifacts.")
    p_report.set_defaults(func=cmd_report)

    p_inspect = sub.add_parser("inspect", help="Inspect worker outputs for a run.")
    p_inspect.add_argument("--run-dir", help="Specific run directory path.")
    p_inspect.add_argument("--worker", type=int, help="Specific worker ID to inspect.")
    p_inspect.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    p_inspect.set_defaults(func=cmd_inspect)

    p_list = sub.add_parser("list", help="List recent research runs.")
    p_list.add_argument("--limit", type=int, default=20, help="Maximum number of runs to show.")
    p_list.set_defaults(func=cmd_list)
    return parser


def main() -> int:
    register_signal_handlers()
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ResearchError as exc:
        stderr(f"RESEARCH_ERROR[{exc.exit_code}]: {exc.message}")
        raise SystemExit(exc.exit_code)
    except KeyboardInterrupt:
        stderr(f"RESEARCH_ERROR[{EXIT_RUNTIME}]: Interrupted by user.")
        raise SystemExit(EXIT_RUNTIME)
    except Exception as exc:  # pragma: no cover
        stderr(f"RESEARCH_ERROR[{EXIT_RUNTIME}]: Unexpected runtime error: {exc}")
        raise SystemExit(EXIT_RUNTIME)
