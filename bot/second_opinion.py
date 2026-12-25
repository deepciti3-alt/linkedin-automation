"""Optional independent quality review using a configured second model."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile

from .config import env

log = logging.getLogger("bot.second_opinion")
DEFAULT_ENGINES = ["gemini"]
DEFAULT_MODELS = ["gemini-3.5-flash", "gemini-2.5-flash"]  # gemini-2.5-pro returned 404 on this key (22 Dec 2026)


def parse_json(text: str, last: bool = False) -> dict:
    """Extract a JSON object from a model/CLI response containing optional prose."""
    candidates = []
    start = None; depth = 0; quoted = False; escaped = False
    for i, c in enumerate(text or ""):
        if start is None:
            if c == "{": start, depth = i, 1
            continue
        if quoted:
            if escaped: escaped = False
            elif c == "\\": escaped = True
            elif c == '"': quoted = False
        elif c == '"': quoted = True
        elif c == "{": depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    value = json.loads(text[start:i + 1])
                    if isinstance(value, dict): candidates.append(value)
                except json.JSONDecodeError: pass
                start = None
    if candidates:
        return candidates[-1] if last else candidates[0]
    raise ValueError("No JSON object found")


def _prompt(post_text: str, plan: dict, image_spec: dict | None, cfg: dict) -> str:
    profile = cfg.get("profile", {})
    audience = profile.get("audience") or "the intended audience"
    niche = profile.get("niche") or "the author's niche"
    return f"""You are a strict LinkedIn editor for a profile about {niche}, written for {audience}.
Score 1-10: HOOK (first line under 12 words; would this audience stop scrolling? curiosity, tension, a number or a joke; never a date/launch/generic line like 'Most businesses...', 'AI is changing...'), HUMAN (zero AI-sounding language: 'it's not X, it's Y', 'here's why', essay connectors, triplets, buzzwords; reads like a real person typing), plus overall.
Also check exactly 3 hashtags at the end, normal length 600-1300 chars, ends with an easy A-or-B question, and if image_spec is present it is a poster relevant to THIS post: heading 3-7 words (the post's point), subheading/labels use the post's real facts, punchline max 10 words, scene concrete and uncluttered.
Return JSON only: {{\"hook_score\":1,\"human_score\":1,\"overall\":1.0,\"better_hooks\":[\"...\",\"...\",\"...\"],\"must_fix\":[\"...\"],\"verdict\":\"publish\"}}. Each of the 3 better first lines must be under 12 words; up to 4 concrete must_fix items. verdict is publish only if hook_score >= 8, human_score >= 8 and overall >= 7.5, otherwise rewrite.
Do not use any tools.
""" + json.dumps({"plan": plan, "post": post_text, "image_spec": image_spec}, ensure_ascii=False)


def _gemini(prompt: str, cfg: dict) -> dict:
    from google import genai
    from google.genai import types
    key = env("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if not key: raise RuntimeError("Gemini API key is not configured")
    client = genai.Client(api_key=key)
    errors = []
    for model in (cfg.get("quality", {}).get("gemini_models") or DEFAULT_MODELS):
        try:
            response = client.models.generate_content(model=model, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"))
            return parse_json(getattr(response, "text", "") or "")
        except Exception as exc: errors.append(f"{model}: {exc}")
    raise RuntimeError("Gemini models failed: " + "; ".join(errors))


def _cli(engine: str, prompt: str) -> dict:
    if engine == "codex":
        exe = shutil.which("codex") or shutil.which("codex.cmd")
        if not exe: raise RuntimeError("codex CLI not found")
        with tempfile.TemporaryDirectory(prefix="li-review-") as tmp:
            command = [exe, "exec", "--skip-git-repo-check", "-s", "read-only", "-C", tmp, "-"]
            cwd = tmp
            result = subprocess.run(command, input=prompt, text=True, capture_output=True, timeout=300, cwd=cwd,
                                    creationflags=0x08000000 if os.name == "nt" else 0)
    else:
        exe = shutil.which("agy") or shutil.which("agy.exe")
        if not exe: raise RuntimeError("agy CLI not found")
        result = subprocess.run([exe, "--mode", "plan"], input=prompt, text=True, capture_output=True,
                                timeout=300, creationflags=0x08000000 if os.name == "nt" else 0)
    if result.returncode: raise RuntimeError(f"{engine} exited {result.returncode}: {result.stderr[-800:]}")
    return parse_json(result.stdout, last=True)


def _normalise(value: dict, engine: str) -> dict:
    hooks = [str(x).strip() for x in value.get("better_hooks", []) if str(x).strip()][:3]
    fixes = [str(x).strip() for x in value.get("must_fix", []) if str(x).strip()][:4]
    hook = max(1, min(10, int(value.get("hook_score", 1))))
    human = max(1, min(10, int(value.get("human_score", 1))))
    overall = max(1.0, min(10.0, float(value.get("overall", 1))))
    verdict = "publish" if hook >= 8 and human >= 8 and overall >= 7.5 else "rewrite"
    return {"engine": engine, "hook_score": hook, "human_score": human, "overall": overall,
            "better_hooks": hooks, "must_fix": fixes, "verdict": verdict}


def review_post(cfg: dict, post_text: str, plan: dict, image_spec: dict | None) -> dict:
    quality = cfg.get("quality", {})
    if not quality.get("second_opinion_enabled", True): return {}
    prompt = _prompt(post_text, plan, image_spec, cfg)
    for engine in quality.get("second_opinion", DEFAULT_ENGINES):
        if engine == "gemini" and not env("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            continue
        if engine == "codex" and not (shutil.which("codex") or shutil.which("codex.cmd")):
            continue
        if engine == "agy" and not (shutil.which("agy") or shutil.which("agy.exe")):
            continue
        try:
            value = _gemini(prompt, cfg) if engine == "gemini" else _cli(engine, prompt)
            return _normalise(value, engine)
        except Exception as exc:  # Optional quality layer must never stop writing.
            log.warning("Second opinion engine %s failed: %s", engine, exc)
    return {}
