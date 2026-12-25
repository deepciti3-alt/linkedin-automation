"""Stage 3: the editor checklist. A separate Claude call reviews posts like a strict senior editor."""
from __future__ import annotations

import logging

from . import prompt_builder, quality, writer

log = logging.getLogger("bot.review")


def _norm(r: dict) -> dict:
    scores = {k: int(v) for k, v in (r.get("scores") or {}).items() if isinstance(v, (int, float))}
    try:
        overall = round(float(r.get("overall") or (sum(scores.values()) / len(scores) if scores else 0)), 1)
    except (TypeError, ValueError):
        overall = 0.0
    return {
        "overall": overall,
        "verdict": str(r.get("verdict") or "rewrite").lower(),
        "scores": scores,
        "strengths": str(r.get("strengths") or ""),
        "must_fix": [str(x) for x in (r.get("must_fix") or []) if str(x).strip()][:6],
        "factual_concerns": [str(x) for x in (r.get("factual_concerns") or []) if str(x).strip()][:4],
    }


def review(cfg: dict, items: list[dict], history: list[dict]) -> dict[str, dict]:
    """items: [{slot, plan, post, carousel}] -> {slot: review}. Never raises: falls back to the mechanical check."""
    if not items:
        return {}
    try:
        out, _ = writer.generate(prompt_builder.build_review_prompt(cfg, items, history), cfg,
                                 schema=prompt_builder.REVIEW_SCHEMA, research=False)
        got = {str(r.get("slot", "")).strip(): _norm(r) for r in (out.get("reviews") or [])}
    except writer.WriterError as e:
        log.warning("Editor review unavailable (%s) - using the mechanical checklist only", e)
        got = {}
    res = {}
    for it in items:
        r = got.get(it["slot"])
        if r is None and len(items) == 1 and len(got) == 1:
            r = next(iter(got.values()))
        res[it["slot"]] = r or {"overall": None, "verdict": "unreviewed", "scores": {}, "strengths": "",
                                "must_fix": [], "factual_concerns": []}
    return res


def passes(cfg: dict, rev: dict, mech: list) -> bool:
    """The publish gate: editor says publish with a high enough score + no blocking mechanical problems."""
    if not quality.is_publishable(mech):
        return False
    hard_soft = sum(1 for i in mech if i.severity == "soft" and i.code in ("too_long", "hashtags", "no_cta", "ai_phrases", "repeat", "near_repeat",
                                                                       "news_opening", "old_template"))
    if rev.get("verdict") == "unreviewed":
        return hard_soft == 0  # editor offline: be strict on the mechanical side
    need = float(cfg["content"].get("editor_pass_score", 8))
    scores = rev.get("scores") or {}
    return (rev.get("verdict") == "publish" and (rev.get("overall") or 0) >= need
            and (min(scores.values()) if scores else 10) >= 6 and not rev.get("factual_concerns") and hard_soft <= 1)


def feedback(rev: dict, mech: list) -> list[str]:
    fb = list(rev.get("must_fix") or [])
    fb += [f"Fact check: {c}" for c in rev.get("factual_concerns") or []]
    fb += [i.message for i in mech if i.message not in fb]
    return fb[:10]


def summary(rev: dict, passed: bool | None = None) -> str:
    if rev.get("verdict") == "unreviewed":
        base = "editor unavailable, mechanical checks only"
    else:
        base = f"editor {rev.get('overall')}/10"
    if passed is None:
        return base
    return base + (", passed" if passed else ", needs work")
