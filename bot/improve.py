"""Optional weekly analysis of the creator's own post performance."""
from __future__ import annotations

import json
import logging
import shutil
from datetime import date

from . import paths, second_opinion, store

log = logging.getLogger("bot.improve")


def merge_answers(answers: list[dict]) -> dict:
    rules = {}
    patterns, avoid = [], []
    rank = {"low": 0, "medium": 1, "high": 2}
    for answer in answers:
        for item in answer.get("rules", []):
            text = str(item.get("rule", "")).strip()
            if not text: continue
            key = " ".join(text.lower().split())
            old = rules.get(key)
            if old is None or rank.get(item.get("confidence"), 0) > rank.get(old.get("confidence"), 0): rules[key] = item
        patterns.extend(str(x).strip() for x in answer.get("hook_patterns_that_work", []) if str(x).strip())
        avoid.extend(str(x).strip() for x in answer.get("avoid", []) if str(x).strip())
    return {"rules": list(rules.values())[:15], "hook_patterns_that_work": list(dict.fromkeys(patterns))[:15], "avoid": list(dict.fromkeys(avoid))[:15]}


def _collect() -> dict:
    posts = store.load_history()[-30:]
    feedback = store._read_json(paths.DATA / "feedback.json", [])
    drafts = store.list_drafts()[-10:]
    return {"posts": [{"date": p.get("date"), "topic": p.get("topic"), "pillar": p.get("pillar"),
                       "media": "carousel" if p.get("has_carousel") else "image" if p.get("has_image") else "text",
                       "first_line": (p.get("text") or "").splitlines()[0] if p.get("text") else "",
                       "chars": len(p.get("text") or ""), "hashtags": len([x for x in (p.get("text") or "").split() if x.startswith("#")]),
                       "metrics": p.get("metrics", {}), "owner_vote": p.get("owner_vote")} for p in posts],
            "feedback": feedback[-100:], "draft_notes": [{"review": d.meta.get("review"), "second_opinion": d.meta.get("second_opinion")} for d in drafts],
            "current_improvements": paths.MEMORY.joinpath("improvements.md").read_text(encoding="utf-8") if paths.MEMORY.joinpath("improvements.md").exists() else ""}


def _analyse(engine: str, prompt: str, cfg: dict) -> dict:
    if engine == "gemini": return second_opinion._gemini(prompt, cfg)
    return second_opinion._cli(engine, prompt)


def run_weekly(cfg: dict, progress=None) -> str:
    try:
        engines = cfg.get("quality", {}).get("second_opinion", second_opinion.DEFAULT_ENGINES)
        second = next((x for x in engines if x in ("codex", "agy")), None)
        order = ["gemini", second] if second else ["gemini"]
        prompt = ("You analyse a LinkedIn profile's actual performance. Find what drives impressions and comments for this profile; compare hooks of top vs bottom posts; list max 12 concrete, testable rules for next week's writing (hooks, topics, image headings, length, questions), each with the evidence. Return JSON {rules: [{rule, evidence, confidence: low|medium|high}], hook_patterns_that_work: [..], avoid: [..]}.\n" + json.dumps(_collect(), ensure_ascii=False))
        answers, used = [], []
        for engine in order:
            try: answers.append(_analyse(engine, prompt, cfg)); used.append(engine)
            except Exception as exc: log.warning("Weekly analysis via %s failed: %s", engine, exc)
        if not answers: return "Self-review skipped because the analysis models were unavailable."
        merged = merge_answers(answers)
        path = paths.MEMORY / "improvements.md"
        paths.MEMORY.mkdir(parents=True, exist_ok=True)
        if path.exists():
            paths.ARCHIVE.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, paths.ARCHIVE / f"improvements_{date.today().isoformat()}.md")
        lines = [f"# Weekly improvements (auto, updated {date.today().isoformat()} by {' + '.join(used)})", "## Rules for next week"]
        lines += [f"- {x['rule']} Evidence: {x.get('evidence', '')} Confidence: {x.get('confidence', 'low')}." for x in merged["rules"]]
        lines += ["## Hook patterns that work"] + [f"- {x}" for x in merged["hook_patterns_that_work"]]
        lines += ["## Avoid"] + [f"- {x}" for x in merged["avoid"]]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        msg = f"Self-review: {' + '.join(used)} analysed 30 posts and wrote {len(merged['rules'])} rules for this week"
        if progress: progress.step(msg)
        return msg
    except Exception as exc:  # never block the batch
        log.warning("Weekly self-review failed: %s", exc)
        return "Self-review skipped because of an optional helper error."
