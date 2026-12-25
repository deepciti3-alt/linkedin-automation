"""Builds every prompt the writer sees: single post, weekly plan, weekly write, and fixes."""
from __future__ import annotations

import json
import re
from datetime import datetime

from . import paths, planner, quality, store

# ---------------------------------------------------------------- JSON schemas (structured output)

_STR = {"type": "string"}
_STRS = {"type": "array", "items": {"type": "string"}}

CAROUSEL_SCHEMA = {
    "type": "object",
    "properties": {
        "title": _STR, "subtitle": _STR, "image_query": _STR,
        "slides": {"type": "array", "items": {"type": "object", "properties": {
            "layout": _STR, "heading": _STR, "body": _STR, "items": _STRS, "stat": _STR, "stat_label": _STR,
            "left_title": _STR, "left_items": _STRS, "right_title": _STR, "right_items": _STRS,
            "chat": {"type": "array", "items": {"type": "object", "properties": {"who": _STR, "text": _STR}}},
        }, "required": ["layout", "heading"]}},
    },
    "required": ["title", "slides"],
}

IMAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "layout": _STR, "kicker": _STR, "heading": _STR, "body": _STR, "items": _STRS, "stat": _STR, "stat_label": _STR,
        "scene": _STR, "caption": _STR, "style_notes": _STR,
        "subheading": _STR, "left_label": _STR, "right_label": _STR, "labels": _STRS, "punchline": _STR,
        "left_title": _STR, "left_items": _STRS, "right_title": _STR, "right_items": _STRS,
        "chat": {"type": "array", "items": {"type": "object", "properties": {"who": _STR, "text": _STR}}},
        "alt_text": _STR,
    },
    "required": [],
}

POST_SCHEMA = {
    "type": "object",
    "properties": {
        "topic": _STR, "angle": _STR, "why_now": _STR, "sources": _STRS, "post": _STR,
        "hook_alternatives": _STRS, "self_score": {"type": "integer"}, "carousel": CAROUSEL_SCHEMA,
        "image": IMAGE_SCHEMA,
    },
    "required": ["topic", "angle", "post", "sources"],
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "learnings_markdown": _STR,
        "week_summary": _STR,
        "posts": {"type": "array", "items": {"type": "object", "properties": {
            "slot": _STR, "pillar": _STR, "genre": _STR, "format": _STR, "hook_type": _STR, "topic": _STR,
            "angle": _STR, "why_now": _STR, "hook_idea": _STR, "key_facts": _STRS, "sources": _STRS,
            "carousel": {"type": "boolean"}, "image": {"type": "boolean"}, "length": _STR,
        }, "required": ["slot", "pillar", "topic", "angle"]}},
    },
    "required": ["posts"],
}

WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "posts": {"type": "array", "items": {"type": "object", "properties": {
            "slot": _STR, "post": _STR, "hook_alternatives": _STRS, "self_score": {"type": "integer"},
            "carousel": CAROUSEL_SCHEMA, "image": IMAGE_SCHEMA,
        }, "required": ["slot", "post"]}},
    },
    "required": ["posts"],
}

_SCORE_KEYS = ("hook", "rehook", "value", "specificity", "voice", "format", "ending", "hashtags", "audience_fit", "freshness")
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "reviews": {"type": "array", "items": {"type": "object", "properties": {
            "slot": _STR,
            "scores": {"type": "object", "properties": {k: {"type": "integer"} for k in _SCORE_KEYS}},
            "overall": {"type": "number"}, "verdict": _STR, "strengths": _STR,
            "must_fix": _STRS, "factual_concerns": _STRS,
        }, "required": ["slot", "overall", "verdict"]}},
    },
    "required": ["reviews"],
}


# ---------------------------------------------------------------- shared context


def _read(p) -> str:
    try:
        return p.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def voice_samples(max_chars: int = 3500) -> str:
    txt = re.sub(r"<!--.*?-->", "", _read(paths.VOICE_FILE), flags=re.S)
    txt = re.sub(r"^# Voice samples\s*", "", txt).strip()
    return txt[-max_chars:] if len(txt) > 40 else ""


def _engagement(p: dict) -> float | None:
    m = p.get("metrics") or {}
    imp = m.get("impressions") or 0
    if not imp:
        return None
    return (m.get("reactions", 0) + 3 * m.get("comments", 0) + 4 * m.get("reposts", 0)) / imp


def top_posts(history: list[dict], n: int = 3) -> list[dict]:
    scored = [(e, p) for p in history if (e := _engagement(p)) is not None]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in scored[:n]]


def recent_list(history: list[dict], n: int = 40, exclude_dates: set[str] | None = None) -> str:
    rows = []
    for p in reversed(sorted(history, key=lambda p: p.get("date") or "")[-n:]):
        rows.append(f"- {p.get('date', '?')} | {p.get('pillar', '?')}/{p.get('genre', '-')} | {p.get('topic', '?')} | opens: \"{quality.first_line(p.get('text', ''))[:90]}\"")
    for d in store.list_drafts():
        if exclude_dates and d.date in exclude_dates:
            continue
        rows.insert(0, f"- {d.date} (scheduled) | {d.meta.get('pillar', '?')}/{d.meta.get('genre', '-')} | {d.meta.get('topic', '?')} | opens: \"{quality.first_line(d.text)[:90]}\"")
    for p in store.past_post_texts()[:20]:
        rows.append(f"- (old post) | {p['topic']} | opens: \"{quality.first_line(p['text'])[:90]}\"")
    return "\n".join(rows) if rows else "- (no posts yet)"


def rejected_list(n: int = 25) -> str:
    items = store.load_rejected()[-n:]
    if not items:
        return ""
    return "\n".join(f"- {r.get('date', '')} | {r.get('pillar', '')} | {r.get('topic', '')}" + (f" | reason: {r['reason']}" if r.get("reason") else "") for r in reversed(items))


def owner_edits(history: list[dict], n: int = 8) -> str:
    out = []
    for p in [p for p in history if p.get("original_text")][-n:]:
        out.append(f"BEFORE:\n{p['original_text']}\nAFTER (what the owner published):\n{p['text']}")
    return "\n\n---\n\n".join(out)


def profile_block(cfg: dict) -> str:
    prof = cfg["profile"]
    return (
        "# The author (who you are writing for)\n"
        + (f"- Name: {prof.get('name')}" + (f" ({prof.get('handle')})" if prof.get('handle') else "") + "\n" if prof.get('name') else "")
        + f"- Niche: {prof.get('niche') or 'not set yet; infer it from the past posts, else write useful general career/business posts'}\n"
        f"- Audience: {prof.get('audience') or 'professionals on LinkedIn'}\n"
        f"- About the author (context only, never brag): {prof.get('about_me') or '-'}\n- Language: {prof.get('language') or 'Simple, clear English'}\n"
        f"- Country: {prof.get('country') or 'not set; keep examples global'}\n"
        + (f"- Avoid (topics/styles the author does not want): {prof.get('avoid')}\n" if prof.get('avoid') else "")
    )


def length_rules(cfg: dict) -> str:
    c = cfg["content"]
    return ("- Length (vary it across the week, the plan's `length` decides): short = 500-700 characters; "
            "medium = 700-1000 (default for most posts, including image posts); "
            "long = 1000-1250 (guides). "
            f"Carousel posts up to {c['max_chars']}. Hard limit {c['max_chars']}. All counts include hashtags.\n"
            f"- Hashtags: {c['hashtags_min']}-{c['hashtags_max']} on the final line. Max emojis: {c['max_emojis']}.")


def stories_block() -> str:
    txt = re.sub(r"<!--.*?-->", "", _read(paths.STORIES_FILE), flags=re.S).strip()
    if len(txt) < 80:
        return ""
    return ("# The owner's REAL experiences (the only personal stories you may tell, in first person; "
            "use at most one per post, only when it fits naturally; never add details that aren't written here)\n" + txt[-4000:])


def memory_blocks(history: list[dict], include_voice: bool = True) -> list[str]:
    parts = []
    try:
        from .taste import taste_block
        taste = taste_block()
        if taste:
            parts.append(taste)
    except Exception:
        pass
    learn = _read(paths.LEARNINGS_FILE)
    if learn:
        parts.append("# What we've learned from past posts (follow this)\n" + learn)
    improvements = _read(paths.MEMORY / "improvements.md")
    if improvements:
        parts.append("# This week's improvement rules (from analysing your numbers with Gemini + Codex/agy - follow them)\n" + improvements)
    stories = stories_block()
    if stories:
        parts.append(stories)
    if include_voice:
        voice = voice_samples()
        if voice:
            parts.append("# The owner's real voice and edits (match the tone and rhythm, never copy)\n" + voice)
        tops = top_posts(history)
        if tops:
            parts.append("# Best-performing past posts (study why they worked, don't reuse their topics)\n"
                         + "\n\n---\n\n".join(p.get("text", "") for p in tops))
    rej = rejected_list()
    if rej:
        parts.append("# Topics the owner REJECTED (avoid anything similar)\n" + rej)
    return parts


# ---------------------------------------------------------------- single post (write one / regenerate)


def build_post_prompt(cfg: dict, plan: dict, slot: datetime | None, history: list[dict],
                      topic_request: str | None = None, feedback: list[str] | None = None,
                      previous_post: str | None = None, carousel: bool = False, brief: str | None = None,
                      image: bool = False) -> str:
    when = slot.strftime("%A, %d %B %Y, %I:%M %p %Z") if slot else "right now"
    genre = plan.get("genre_info") or {}
    parts = [
        "[AUTOMATION] LinkedIn ghostwriter run (research -> write; a strict editor checks it next). "
        "Follow the instructions below exactly and finish with the JSON output only.",
        _read(paths.GHOSTWRITER_PROMPT),
        profile_block(cfg),
        "# Today's brief\n" + "\n".join([
            f"- Goes live: {when}",
            f"- Post type: {plan['pillar_info'].get('name', plan['pillar'])}. {plan['pillar_info'].get('description', '')}",
            f"- Genre: {genre.get('name', plan.get('genre') or 'any')}. {genre.get('description', '')}" if genre else "- Genre: any of the author's genres",
            f"- Format: {plan['format_info'].get('name')}. {plan['format_info'].get('description')}",
            f"- Hook style: {plan['hook_info'].get('name', plan['hook_type'])}. {plan['hook_info'].get('description', '')}",
            length_rules(cfg),
            "- Carousel: YES - also write `carousel` (title, subtitle, image_query, 5-7 slides with layouts) as described in the guide." if carousel
            else ("- Image: YES - write `image` as a POSTER exactly as described in section 5b of the guide (layout split|scene, heading, subheading, labels, punchline, scene, alt_text). It must be relevant to THIS post."
                  if image else "- Media: text only (leave the carousel and image fields out)."),
        ]),
    ]
    if brief:
        parts.append(
            "# The owner's brief (highest priority - follow it closely)\n" + brief.strip() +
            "\n\nResearch anything in the brief that depends on current facts. Keep every ghostwriter rule unless the brief explicitly overrides one."
        )
    elif topic_request:
        parts.append(f"# Topic requested by the owner\n\"{topic_request}\"\nWrite about this. Research it so the details are current and correct.")
    else:
        parts.append(
            "# Research step (do this first)\n"
            f"Use web search to find what is trending or newly announced in the LAST 7 DAYS for this genre and post type (today is {datetime.now().strftime('%d %B %Y')}). "
            f"Look at fresh news and conversations in {cfg.get('profile', {}).get('niche') or 'the author’s niche'}, including LinkedIn and other public sources. "
            f"Pick a topic useful or funny for {cfg.get('profile', {}).get('audience') or 'the author’s audience'}, easy to get in a short post, and NOT already covered below. "
            + (f"Use local examples, currency and festivals for {cfg['profile']['country']}. " if cfg.get('profile', {}).get('country') else "Keep examples global. ")
        )
    parts += memory_blocks(history)
    parts.append("# Recent posts - DO NOT repeat these topics, angles, jokes or openings\n" + recent_list(history))
    if feedback:
        parts.append("# Your previous attempt was sent back by the editor. Fix ALL of these and rewrite:\n" + "\n".join(f"- {f}" for f in feedback)
                     + (f"\n\nPrevious attempt (do not resend unchanged):\n\"\"\"\n{previous_post}\n\"\"\"" if previous_post else ""))
    parts.append(
        "# Output\nReturn ONLY a JSON object with: topic (3-8 words), angle (one sentence), why_now, sources (URLs you read), "
        "post (final text, plain text with \\n line breaks, hashtags on the last line), hook_alternatives (2 strings), "
        "self_score (1-10)" + (", carousel ({title, subtitle, image_query, slides:[{layout, heading, ...}]})" if carousel else "")
        + (", image ({layout: split|scene, heading, subheading, left_label, right_label, labels, punchline, scene, style_notes, alt_text})" if image and not carousel else "")
        + ". No text outside the JSON."
    )
    return "\n\n".join(p for p in parts if p)


# ---------------------------------------------------------------- weekly batch


def _pillar_menu(cfg: dict, pb: dict) -> str:
    rows = []
    for k, p in cfg["content"]["pillars"].items():
        if int(p.get("per_week", 1)) <= 0:
            continue
        fm = ", ".join(f for f in (p.get("formats") or []) if f in pb["formats"])
        rows.append(f"- `{k}` x{p.get('per_week', 1)} per week: {p.get('name')}. {p.get('description')} Allowed formats: {fm}")
    return "\n".join(rows)


def _genre_menu(cfg: dict) -> str:
    return "\n".join(f"- `{k}`: {g.get('name')}. {g.get('description')}" for k, g in (cfg["content"].get("genres") or {}).items())


def build_week_plan_prompt(cfg: dict, slots: list[datetime], history: list[dict], stats: dict, counts: dict[str, int]) -> str:
    pb = planner.load_playbook()
    base = (_read(paths.WEEK_PLAN_PROMPT).replace("{carousels}", str(cfg["content"].get("carousels_per_week", 1)))
            .replace("{images}", str(cfg["content"].get("images_per_week", 2))))
    slot_lines = "\n".join(f"- {s.date().isoformat()} ({s.strftime('%A')}) {s.strftime('%I:%M %p %Z')}" for s in slots)
    mix = ", ".join(f"{k} x{n}" for k, n in counts.items() if n)
    from . import special_days
    special = special_days.upcoming(cfg, slots[0].date(), (slots[-1].date() - slots[0].date()).days + 1) if slots else []
    parts = [
        base,
        profile_block(cfg),
        f"# Today\n{datetime.now().strftime('%A %d %B %Y')}",
        f"# Slots to fill ({len(slots)})\n{slot_lines}",
        "# Special days this week (avoid clashing themes in normal posts)\n" + ("\n".join(f"- {x.get('date')}: {x.get('name')}" for x in special) or "- None"),
        f"# Post-type mix for these slots\n{mix}\n\n## Post types (use the key in `pillar`)\n{_pillar_menu(cfg, pb)}",
        f"# Genres (use the key in `genre`; spread them across the week)\n{_genre_menu(cfg)}",
        "# Hook styles (use the key)\n" + "\n".join(f"- `{k}`: {v.get('name')}" for k, v in pb["hook_types"].items()),
        "# Formats (use the key)\n" + "\n".join(f"- `{k}`: {v.get('name')} - {v.get('description')}" for k, v in pb["formats"].items()),
        "# Stats from past posts (engagement rate = (reactions + 3*comments + 4*reposts) / impressions)\n" + json.dumps(stats, indent=1),
    ]
    edits = owner_edits(history)
    if edits:
        parts.append("# Owner edits (what they changed before publishing)\n" + edits)
    notes = editor_notes(history)
    if notes:
        parts.append("# Editor notes on recent posts (recurring weaknesses to plan around)\n" + notes)
    parts += memory_blocks(history, include_voice=False)
    parts.append("# Recent posts - DO NOT repeat these topics, angles, jokes or openings\n"
                 + recent_list(history, exclude_dates={s.date().isoformat() for s in slots}))
    return "\n\n".join(p for p in parts if p)


def build_week_write_prompt(cfg: dict, plan_items: list[dict], history: list[dict]) -> str:
    pb = planner.load_playbook()
    used_f = {i.get("format") for i in plan_items}
    used_h = {i.get("hook_type") for i in plan_items}
    parts = [
        _read(paths.WEEK_WRITE_PROMPT),
        "# The ghostwriter guide (follow every rule)\n" + _read(paths.GHOSTWRITER_PROMPT),
        profile_block(cfg),
        "# Length and format rules\n" + length_rules(cfg),
        "# Formats used this week\n" + "\n".join(f"- `{k}`: {v.get('name')} - {v.get('description')}" for k, v in pb["formats"].items() if k in used_f),
        "# Hook styles used this week\n" + "\n".join(f"- `{k}`: {v.get('name')} - {v.get('description')}" for k, v in pb["hook_types"].items() if k in used_h),
        "# The plan (one post per item)\n" + json.dumps(plan_items, ensure_ascii=False, indent=1),
    ]
    parts += memory_blocks(history)
    parts.append("# Recent openings - don't reuse these\n" + recent_list(history, n=25, exclude_dates={i["slot"] for i in plan_items}))
    return "\n\n".join(p for p in parts if p)


def build_fix_prompt(cfg: dict, items: list[dict]) -> str:
    """items: [{slot, plan, post, issues}]"""
    body = []
    for it in items:
        body.append(json.dumps({"slot": it["slot"], "post_type": it["plan"].get("pillar"), "genre": it["plan"].get("genre"),
                                "topic": it["plan"].get("topic"), "angle": it["plan"].get("angle"),
                                "key_facts": it["plan"].get("key_facts", []),
                                "format": it["plan"].get("format"), "carousel": bool(it["plan"].get("carousel")),
                                "image": bool(it["plan"].get("image")), "length": it["plan"].get("length", ""),
                                "current_post": it["post"], "current_carousel": it.get("carousel"),
                                "current_image": it.get("image"),
                                "problems_to_fix": it["issues"]}, ensure_ascii=False, indent=1))
    return "\n\n".join([
        "[AUTOMATION] Rewrite LinkedIn posts that the editor sent back (checklist failed). Finish with the JSON output only.",
        "# The ghostwriter guide (follow every rule)\n" + _read(paths.GHOSTWRITER_PROMPT),
        "# Length and format rules\n" + length_rules(cfg),
        "# Posts to fix (keep the topic and angle, fix every listed problem, keep what was good)\n" + "\n\n".join(body),
        "# Output\nReturn ONLY: {\"posts\": [{\"slot\": \"YYYY-MM-DD\", \"post\": \"...\", \"hook_alternatives\": [...], \"self_score\": 8"
        ", \"carousel\": {...only if it had one...}, \"image\": {...only if it had one...}}]}",
    ])


# ---------------------------------------------------------------- stage 3: the editor checklist


def editor_notes(history: list[dict], n: int = 6) -> str:
    out = []
    for p in history[-n:]:
        r = p.get("review") or {}
        if r.get("must_fix_history"):
            out.append(f"- {p.get('date')} {p.get('topic')}: " + "; ".join(r["must_fix_history"][:3]))
    return "\n".join(out)


def build_review_prompt(cfg: dict, items: list[dict], history: list[dict]) -> str:
    """items: [{slot, plan, post, carousel}] -> one editor call for all of them."""
    base = _read(paths.EDITOR_PROMPT).replace("{pass_score}", str(cfg["content"].get("editor_pass_score", 8)))
    body = []
    for it in items:
        p = it.get("plan") or {}
        body.append(json.dumps({
            "slot": it["slot"], "post_type": p.get("pillar"), "genre": p.get("genre"), "format": p.get("format"),
            "planned_topic": p.get("topic"), "planned_angle": p.get("angle"), "key_facts_from_research": p.get("key_facts", []),
            "sources": p.get("sources", []), "owner_brief": p.get("brief", ""),
            "post": it["post"], "chars": len(it["post"]), "carousel": it.get("carousel"), "image": it.get("image"),
            "planned_length": p.get("length", ""),
        }, ensure_ascii=False, indent=1))
    return "\n\n".join(x for x in [
        base,
        "# House rules the writer had to follow\n" + _read(paths.GHOSTWRITER_PROMPT),
        "# Length and format rules\n" + length_rules(cfg),
        "# Recent posts (for the freshness check)\n" + recent_list(history, n=25, exclude_dates={i["slot"] for i in items}),
        "# Posts to review\n" + "\n\n".join(body),
    ] if x)
