"""Learning loop: numbers in -> averages -> Claude rewrites memory/learnings.md and pillar weights."""
from __future__ import annotations

import json
import logging
import shutil
from collections import defaultdict
from datetime import date

from . import paths, prompt_builder, store, writer
from .config import canon_pillar

log = logging.getLogger("bot.learn")

LEARN_SCHEMA = {
    "type": "object",
    "properties": {"learnings_markdown": {"type": "string"}, "summary": {"type": "string"}},
    "required": ["learnings_markdown", "summary"],
}


def engagement(p: dict) -> float | None:
    return prompt_builder._engagement(p)


def compute_stats(history: list[dict]) -> dict:
    groups: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    measured = [(p, e) for p in history if (e := engagement(p)) is not None]
    for p, e in measured:
        n = len(p.get("text", ""))
        bucket = "<700" if n < 700 else "700-900" if n < 900 else "900+"
        hour = (p.get("published_at") or "")[11:13]
        for key, val in (("pillar", canon_pillar(p.get("pillar"))), ("genre", p.get("genre")), ("format", p.get("format")),
                         ("hook_type", p.get("hook_type")), ("weekday", p.get("weekday")), ("length", bucket),
                         ("hour", f"{hour}:00" if hour else None), ("carousel", "yes" if p.get("has_carousel") else "no")):
            if val:
                groups[key][val].append(e)
    overall = sum(e for _, e in measured) / len(measured) if measured else None
    out = {"posts_total": len(history), "posts_with_numbers": len(measured), "overall_engagement_rate": overall, "by": {}}
    for key, vals in groups.items():
        out["by"][key] = {k: {"n": len(v), "avg_rate": round(sum(v) / len(v), 4)} for k, v in vals.items()}
    return out


def update_weights(stats: dict) -> dict:
    """Pillars that perform better get picked a bit more often (bounded 0.75x - 1.35x)."""
    overall = stats.get("overall_engagement_rate")
    weights: dict[str, float] = {}
    if overall:
        for k, v in stats["by"].get("pillar", {}).items():
            if v["n"] >= 2:
                weights[k] = round(max(0.75, min(1.35, v["avg_rate"] / overall)), 2)
    st = store.load_state()
    st["pillar_weights"] = weights
    store.save_state(st)
    return weights


def run_weekly_review(cfg: dict) -> str:
    store.sync_tracker()
    history = store.load_history()
    if not history:
        return "No published posts yet - nothing to learn from."
    stats = compute_stats(history)
    weights = update_weights(stats)
    rows = []
    for p in history[-40:]:
        rows.append({
            "date": p.get("date"), "weekday": p.get("weekday"), "time": (p.get("published_at") or "")[11:16],
            "pillar": p.get("pillar"), "format": p.get("format"), "hook_type": p.get("hook_type"),
            "topic": p.get("topic"), "chars": len(p.get("text", "")), "metrics": p.get("metrics") or {},
            "engagement_rate": engagement(p), "text": p.get("text"),
            "owner_edited_from": p.get("original_text") or None,
        })
    prompt = "\n\n".join([
        (paths.LEARN_PROMPT.read_text(encoding="utf-8") if paths.LEARN_PROMPT.exists() else ""),
        "# Computed stats (engagement rate = (reactions + 3*comments + 4*reposts) / impressions)",
        json.dumps(stats, indent=1),
        "# Posts (newest last)",
        json.dumps(rows, ensure_ascii=False, indent=1),
        "# Current learnings file",
        paths.LEARNINGS_FILE.read_text(encoding="utf-8") if paths.LEARNINGS_FILE.exists() else "(empty)",
    ])
    result, _ = writer.generate(prompt, cfg, schema=LEARN_SCHEMA, research=False)
    new = str(result.get("learnings_markdown", "")).strip()
    if len(new) < 200 or "#" not in new:
        raise writer.WriterError("Weekly review returned an unusable learnings file; kept the old one.")
    paths.ARCHIVE.mkdir(parents=True, exist_ok=True)
    if paths.LEARNINGS_FILE.exists():
        shutil.copy2(paths.LEARNINGS_FILE, paths.ARCHIVE / f"learnings_{date.today().isoformat()}.md")
    header = f"_Updated {date.today().isoformat()} from {stats['posts_total']} posts ({stats['posts_with_numbers']} with numbers)._\n\n"
    if new.startswith("# Learnings"):
        new = new.replace("# Learnings", "# Learnings\n\n" + header.strip(), 1)
    else:
        new = "# Learnings\n\n" + header + new
    paths.LEARNINGS_FILE.write_text(new.rstrip() + "\n", encoding="utf-8")
    summary = str(result.get("summary", "")).strip()
    if weights:
        summary += " Pillar weights: " + ", ".join(f"{k} x{v}" for k, v in weights.items())
    log.info("Weekly review done: %s", summary)
    return summary
