"""The writing brain: runs Claude Code headless (your subscription) or the Anthropic API as a fallback."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import requests

from . import paths
from .config import env

log = logging.getLogger("bot.writer")
IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000


class WriterError(RuntimeError):
    pass


# ---------------------------------------------------------------- helpers


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (handles ```json fences and stray prose)."""
    if not text:
        raise WriterError("Empty reply from the writer.")
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [fenced.group(1)] if fenced else []
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : i + 1])
                    break
        if len(candidates) > 40:
            break
        start = text.find("{", start + 1)
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise WriterError("Could not find valid JSON in the writer's reply:\n" + text[:600])


def _compact_schema(schema: dict) -> dict:
    """Schema without descriptions - keeps the command line short and free of special characters."""
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k != "description"}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o
    return strip(schema)


# ---------------------------------------------------------------- Claude Code CLI


def find_claude_cli(cfg: dict) -> list[str] | None:
    """Locate the Claude Code CLI. Returns the command prefix to run it, or None."""
    custom = (cfg["writer"].get("claude_cli") or "").strip().strip('"')
    found: list[str] = []
    if custom:
        found.append(custom)
    w = shutil.which("claude")
    if w:
        found.append(w)
    home = Path.home()
    if IS_WINDOWS:
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        found += [
            str(home / ".local" / "bin" / "claude.exe"),
            str(local / "Programs" / "claude" / "claude.exe"),
            str(local / "AnthropicClaude" / "claude.exe"),
            str(appdata / "npm" / "claude.cmd"),
        ]
    else:
        found += [str(home / ".local" / "bin" / "claude"), str(home / ".claude" / "local" / "claude"), "/usr/local/bin/claude"]

    for c in found:
        p = Path(c)
        if not p.exists():
            continue
        if p.suffix.lower() in (".cmd", ".bat"):
            # npm shim: run node + cli.js directly to avoid cmd.exe quoting problems
            cli_js = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
            node = shutil.which("node") or str(p.parent / "node.exe")
            if cli_js.exists() and Path(node).exists():
                return [node, str(cli_js)]
            return [str(p)]
        return [str(p)]
    return None


def _child_env() -> dict:
    e = dict(os.environ)
    # Never let a key from .env silently switch Claude Code from your subscription to paid API billing.
    e.pop("ANTHROPIC_API_KEY", None)
    e.setdefault("PYTHONIOENCODING", "utf-8")
    return e


def run_claude_code(prompt: str, cfg: dict, schema: dict | None, tools: str = "WebSearch,WebFetch") -> dict:
    cli = find_claude_cli(cfg)
    if not cli:
        raise WriterError("Claude Code CLI not found. Install it, or set writer.claude_cli in config.yaml to the full path of claude.exe.")
    base = cli + ["-p", "Follow the instructions given on standard input. Reply with the JSON object only.", "--output-format", "json"]
    if tools:
        base += ["--allowedTools", tools]
    # Headless writer only researches and writes - it must never run commands or touch files.
    base += ["--disallowedTools", "Bash,Edit,Write,NotebookEdit"]
    if cfg["writer"].get("claude_model"):
        base += ["--model", str(cfg["writer"]["claude_model"])]
    attempts = []
    if schema:
        attempts.append(base + ["--json-schema", json.dumps(_compact_schema(schema), separators=(",", ":"))])
    attempts.append(base)

    last_err = ""
    for cmd in attempts:
        log.info("Running Claude Code (%s)...", "with schema" if "--json-schema" in cmd else "plain JSON")
        try:
            proc = subprocess.run(
                cmd,
                input=prompt.encode("utf-8"),
                capture_output=True,
                timeout=int(cfg["writer"].get("timeout_seconds", 900)),
                cwd=str(paths.ROOT),
                env=_child_env(),
                creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
            )
        except subprocess.TimeoutExpired:
            raise WriterError("Claude Code took too long and was stopped (raise writer.timeout_seconds if this repeats).")
        out = proc.stdout.decode("utf-8", errors="replace").strip()
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0 and ("json-schema" in err.lower() or "unknown option" in err.lower()):
            last_err = err
            continue  # older Claude Code: retry without --json-schema
        data = None
        for chunk in (out, out.splitlines()[-1] if out else ""):
            try:
                data = json.loads(chunk)
                break
            except (json.JSONDecodeError, IndexError):
                continue
        if data is None:
            if proc.returncode != 0:
                raise WriterError(f"Claude Code failed (exit {proc.returncode}): {(err or out)[:800]}")
            return extract_json(out)
        if isinstance(data, list):  # some versions print a list of messages
            data = next((m for m in reversed(data) if isinstance(m, dict) and m.get("type") == "result"), {})
        if data.get("is_error") or data.get("subtype", "success") not in ("success", None):
            raise WriterError(f"Claude Code returned an error: {str(data.get('result') or data)[:800]}")
        if isinstance(data.get("structured_output"), dict):
            return data["structured_output"]
        return extract_json(str(data.get("result", "")))
    raise WriterError(f"Claude Code could not run: {last_err[:800]}")


# ---------------------------------------------------------------- Anthropic API (fallback)


def run_api(prompt: str, cfg: dict, web_search: bool = True) -> dict:
    key = env("ANTHROPIC_API_KEY")
    if not key:
        raise WriterError("ANTHROPIC_API_KEY is not set in .env.")
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    messages = [{"role": "user", "content": prompt}]
    body = {"model": cfg["writer"].get("api_model", "claude-sonnet-5-5"), "max_tokens": 4000, "messages": messages}
    if web_search:
        body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 6}]
    data = {}
    for _ in range(5):
        r = requests.post("https://api.anthropic.com/v1/messages", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
            raise WriterError(f"Anthropic API error {r.status_code}: {r.text[:500]}")
        data = r.json()
        if data.get("stop_reason") == "pause_turn":
            messages.append({"role": "assistant", "content": data["content"]})
            continue
        break
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return extract_json(text)


def has_gemini_key() -> bool:
    return bool(env("GEMINI_API_KEY", "GOOGLE_API_KEY"))


def run_gemini(prompt: str, cfg: dict, research: bool = True) -> dict:
    key = env("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if not key:
        raise WriterError("Add a Gemini key in the app under Step 1: Connect your AI writer.")
    try:
        from google import genai
        from google.genai import types
    except ImportError as e:
        raise WriterError("Gemini support is missing. Reinstall the app packages.") from e
    client = genai.Client(api_key=key)
    models = cfg.get("writer", {}).get("gemini_models") or ["gemini-3.5-flash", "gemini-2.5-flash"]
    errors = []
    for model in models:
        try:
            options = {"temperature": 0.7}
            if research:
                options["tools"] = [types.Tool(google_search=types.GoogleSearch())]
            else:
                options["response_mime_type"] = "application/json"
            response = client.models.generate_content(model=model, contents=prompt + "\n\nReturn one JSON object only.",
                                                       config=types.GenerateContentConfig(**options))
            return extract_json(getattr(response, "text", "") or "")
        except Exception as e:  # Google SDK error types vary by release
            msg = str(e).replace(key, "***")
            low = msg.lower()
            if "402" in low or "credits are depleted" in low or "billing" in low:
                raise WriterError("Your Gemini key has no credits left. Check billing at https://aistudio.google.com or use a different key.") from e
            if "429" in low or "resource_exhausted" in low or "quota" in low:
                errors.append(f"{model}: free limit reached")
                continue  # another model may still have free quota
            if any(x in low for x in ("404", "not found", "not_found")):
                errors.append(f"{model}: {msg[:180]}")
                continue
            raise WriterError(f"Gemini could not write this: {msg[:350]}") from e
    if errors and all("free limit" in e for e in errors):
        raise WriterError("Gemini free limit reached for now, try again in a minute.")
    raise WriterError("Gemini models were unavailable. " + " | ".join(errors))


def selected_engine(cfg: dict) -> tuple[str | None, str]:
    requested = (cfg.get("writer") or {}).get("engine", "auto")
    cli = find_claude_cli(cfg)
    if requested == "auto":
        if cli: return "claude_code", "Claude Code was found."
        if has_gemini_key(): return "gemini", "Using the Gemini key saved on this computer."
        if env("ANTHROPIC_API_KEY"): return "api", "Using the Anthropic key saved on this computer."
        return None, "Open the app and finish Step 1: Connect your AI."
    if requested == "claude_code": return ("claude_code", "Claude Code was found.") if cli else (None, "Claude Code was not found.")
    if requested == "gemini": return ("gemini", "Gemini key is saved.") if has_gemini_key() else (None, "Add a Gemini key in Step 1.")
    if requested == "api": return ("api", "Anthropic key is saved.") if env("ANTHROPIC_API_KEY") else (None, "Add an Anthropic key in Step 1.")
    return None, f"Unknown writer engine: {requested}"


# ---------------------------------------------------------------- public


def generate(prompt: str, cfg: dict, schema: dict | None = None, research: bool = True) -> tuple[dict, str]:
    """Returns (json_result, engine_used)."""
    engine = cfg["writer"].get("engine", "auto")
    cli = find_claude_cli(cfg)
    if engine == "auto":
        api_ok = env("ANTHROPIC_API_KEY") and (cfg["writer"].get("fallback_to_api", True) or not (cli or has_gemini_key()))
        order = (["claude_code"] if cli else []) + (["gemini"] if has_gemini_key() else []) + (["api"] if api_ok else [])
        if not order: raise WriterError("Open the app and finish Step 1: Connect your AI.")
    else:
        order = [engine]
        if engine == "claude_code" and has_gemini_key(): order.append("gemini")
        if engine in ("claude_code", "gemini") and cfg["writer"].get("fallback_to_api", True) and env("ANTHROPIC_API_KEY"): order.append("api")
    errors = []
    for eng in order:
        try:
            if eng == "api":
                return run_api(prompt, cfg, web_search=research), "api"
            if eng == "gemini": return run_gemini(prompt, cfg, research), "gemini"
            return run_claude_code(prompt, cfg, schema, tools="WebSearch,WebFetch" if research else ""), "claude_code"
        except WriterError as e:
            log.warning("Writer engine %s failed: %s", eng, e)
            errors.append(f"{eng}: {e}")
    raise WriterError(" | ".join(errors))


def cli_version(cfg: dict) -> str | None:
    cli = find_claude_cli(cfg)
    if not cli:
        return None
    try:
        p = subprocess.run(cli + ["--version"], capture_output=True, timeout=60, env=_child_env(),
                           creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0)
        return (p.stdout or p.stderr).decode("utf-8", errors="replace").strip() or "found"
    except Exception as e:  # noqa: BLE001
        return f"found but failed to run: {e}"


if __name__ == "__main__":  # pragma: no cover
    print(find_claude_cli({"writer": {"claude_cli": ""}}), file=sys.stderr)
