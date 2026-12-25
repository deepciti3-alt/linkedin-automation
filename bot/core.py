"""Draft lifecycle: write, edit, approve, reject, publish. Used by the app, the scheduler, the CLI and Claude Code."""
from __future__ import annotations

import difflib
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import carousel as carousel_mod
from . import linkedin, planner, prompt_builder, quality, store, timeutil, writer
from . import review as review_mod
from .config import canon_pillar  # noqa: F401  (used by weekly.py as core.canon_pillar)
from .paths import CAROUSELS, DRAFTS, ORIGINALS, PUBLISHED, ROOT, VOICE_FILE

log = logging.getLogger("bot.core")


class WeeklyLimit(RuntimeError):
    """5 posts already went out this week - nothing more is published until Monday."""


# ---------------------------------------------------------------- helpers


def _save_original(draft_id: str, text: str) -> None:
    ORIGINALS.mkdir(parents=True, exist_ok=True)
    (ORIGINALS / f"{draft_id}.txt").write_text(text, encoding="utf-8")


def _pop_original(draft: store.Draft) -> str:
    p = ORIGINALS / f"{draft.id}.txt"
    if p.exists():
        txt = p.read_text(encoding="utf-8")
        p.unlink(missing_ok=True)
        return txt
    return str(draft.meta.pop("original_text", "") or "")


def corpus(exclude_ids: set[str] | None = None) -> list[dict]:
    """Everything already written: published history + queued drafts + old posts you dropped in."""
    ex = exclude_ids or set()
    items = [p for p in store.load_history() if p.get("id") not in ex]
    items += [{"id": d.id, "date": d.date, "topic": d.meta.get("topic", ""), "text": d.text, "pillar": d.meta.get("pillar")}
              for d in store.list_drafts() if d.id not in ex]
    items += store.past_post_texts()
    return items


def taken_dates() -> set[str]:
    return {d.date for d in store.list_drafts()} | {p.get("date") for p in store.load_history()}


# ---------------------------------------------------------------- weekly cap (max 5 posts in a Mon-Sun week)


def week_key(day: date) -> str:
    return timeutil.iso_week(day)


def published_in_week(day: date) -> int:
    k = week_key(day)
    n = 0
    for p in store.load_history():
        if p.get("pillar") == "festival":
            continue  # festival greetings are extra, they never use up the weekly limit
        when = (p.get("published_at") or p.get("date") or "")[:10]
        try:
            if when and week_key(date.fromisoformat(when)) == k:
                n += 1
        except ValueError:
            continue
    return n


def week_load(day: date, exclude_ids: set[str] | None = None) -> int:
    """Published + queued posts in the week of `day`."""
    k = week_key(day)
    queued = sum(1 for d in store.list_drafts() if d.meta.get("pillar") != "festival" and d.date and d.id not in (exclude_ids or set())
                 and week_key(date.fromisoformat(d.date)) == k)
    return published_in_week(day) + queued


def week_cap(cfg: dict) -> int:
    return int(cfg["week"].get("max_posts_per_week", 5))


def next_free_slot(cfg: dict, start: datetime | None = None) -> datetime:
    start = start or timeutil.now(cfg)
    taken = taken_dates()
    for s in timeutil.next_slots(cfg, start, n=60):
        if s.date().isoformat() not in taken and week_load(s.date()) < week_cap(cfg):
            return timeutil.varied(s, cfg)
    raise RuntimeError("No free posting slot in the next weeks (the weekly limit is reached).")


def initial_status(cfg: dict, issues: list, passed: bool = True) -> str:
    if not quality.is_publishable(issues) or not passed:
        return "needs_attention"
    return "pending" if cfg["approval"].get("ask_me", True) else "approved"


def check_text(cfg: dict, text: str, topic: str, day: date | None, exclude: set[str], has_carousel: bool = False) -> list:
    issues = quality.check(text, cfg, corpus(exclude), topic=topic, today=day)
    if not has_carousel:
        limit = int(cfg["content"]["max_chars"])
        if len(text) > limit and not any(i.code == "too_long" for i in issues):
            issues.append(quality.Issue("soft", "too_long", f"Too long for a normal post: {len(text)} characters (aim for under {limit})."))
    return issues


def _clean_carousel(c: dict) -> dict:
    keep = ("layout", "heading", "body", "items", "stat", "stat_label", "left_title", "left_items",
            "right_title", "right_items", "chat")
    slides = []
    for sl in (c.get("slides") or [])[:9]:
        x = {k: sl[k] for k in keep if sl.get(k)}
        x.setdefault("layout", "points" if sl.get("items") else "text")
        x.setdefault("heading", "")
        slides.append(x)
    return {"title": str(c.get("title", "")), "subtitle": str(c.get("subtitle", "")),
            "image_query": str(c.get("image_query", "")), "slides": slides}


IMAGE_LAYOUTS = ("headline", "chat", "compare", "big_number", "quote", "points", "steps", "text")


def _clean_image(c: dict) -> dict | None:
    if not isinstance(c, dict):
        return None
    keep = ("scene", "caption", "style_notes", "layout", "kicker", "heading", "body", "items", "stat", "stat_label", "left_title", "left_items",
            "right_title", "right_items", "chat", "alt_text",
            "subheading", "left_label", "right_label", "labels", "punchline")  # poster SOP fields (prompts/image_sop.md)
    x = {k: c[k] for k in keep if c.get(k)}
    if x.get("scene"):
        from .ai_image import normalize_poster
        if any(x.get(k) for k in ("subheading", "labels", "punchline", "left_label", "right_label")):
            for k in ("layout", "heading", "subheading", "left_label", "right_label", "labels", "punchline"):
                x.pop(k, None)  # replace poster keys with the normalised ones (drops blank labels, panel titles on 'scene')
            x.update(normalize_poster({**c, **x}))
        return x
    if x.get("layout") not in IMAGE_LAYOUTS:
        x["layout"] = "headline"
    if not any(x.get(k) for k in ("heading", "body", "items", "chat", "stat", "left_items")):
        return None
    return x


def render_image(cfg: dict, d: store.Draft) -> None:
    spec = d.meta.get("image")
    if not spec:
        return
    if spec.get("scene"):
        try:
            from . import ai_image
            if ai_image.available(cfg):
                if (cfg.get("images") or {}).get("style", "poster") == "poster" and not ai_image.is_poster(spec):
                    try:  # heading-only cartoon spec (older drafts): upgrade to the poster SOP using the post text
                        upgraded = ai_image.poster_from_post(d.text, cfg, spec.get("regen_note", ""), spec)
                        upgraded.setdefault("alt_text", spec.get("alt_text", ""))
                        if spec.get("regen_note"):
                            upgraded["regen_note"] = spec["regen_note"]
                        upgraded["scene_auto"] = True
                        d.meta["image"] = spec = upgraded
                    except Exception as e:  # noqa: BLE001 - keep the old spec if the brief fails
                        log.warning("Poster brief failed for %s, using the old spec: %s", d.id, e)
                result = ai_image.generate(spec, CAROUSELS / f"{d.id}-image.png", cfg,
                                           taste_hint=__import__("bot.taste", fromlist=["image_taste_hint"]).image_taste_hint(),
                                           note=spec.get("regen_note", ""))
                p = str(Path(result["path"]).resolve().relative_to(ROOT.resolve())).replace("\\", "/")
                d.meta.update(image_path=p, image_engine=result.get("engine"), image_model=result.get("model"), image_check=result.get("check"))
                log.info("AI image generated for %s using %s", d.id, result.get("engine"))
                return
            raise RuntimeError("No AI image engine is available")
        except Exception as e:  # noqa: BLE001 - media failure must not block text publishing
            log.warning("AI image failed for %s: %s", d.id, e)
            if not spec.get("layout"):
                d.meta.pop("image_path", None)
                d.meta["image_error"] = str(e)[:300]
                return
    p = carousel_mod.render_image_for_draft(d.id, spec, cfg, d.meta.get("pillar", ""), d.meta.get("genre", ""))
    if p:
        d.meta["image_path"] = p


def render_media(cfg: dict, d: store.Draft) -> None:
    render_carousel(cfg, d)
    render_image(cfg, d)


def render_carousel(cfg: dict, d: store.Draft) -> None:
    c = d.meta.get("carousel")
    if not c:
        return
    label = cfg["content"]["all_pillars"].get(d.meta.get("pillar") or "", {}).get("name", "")
    res = carousel_mod.render_for_draft(d.id, c, cfg, d.meta.get("pillar", ""), d.meta.get("genre", ""), label)
    if res:
        d.meta["carousel_pdf"] = res["pdf"]
        d.meta["carousel_previews"] = res["previews"]


def build_draft(cfg: dict, *, slot: datetime, plan: dict, result: dict, text: str, issues: list,
                engine: str, now: datetime, carousel: dict | None, review: dict | None = None,
                passed: bool = True, image: dict | None = None) -> store.Draft:
    day = slot.date()
    topic = str(result.get("topic") or plan.get("topic") or plan.get("pillar", "post")).strip()
    did = f"{day.isoformat()}-{store.slugify(topic)}"
    meta = {
        "id": did,
        "status": initial_status(cfg, issues, passed),
        "date": day.isoformat(),
        "scheduled_for": slot.isoformat(),
        "pillar": plan.get("pillar"),
        "genre": plan.get("genre", ""),
        "format": plan.get("format"),
        "hook_type": plan.get("hook_type"),
        "topic": topic,
        "angle": str(result.get("angle") or plan.get("angle") or "").strip(),
        "why_now": str(result.get("why_now") or plan.get("why_now") or "").strip(),
        "sources": [str(s) for s in (result.get("sources") or plan.get("sources") or [])][:6],
        "hook_alternatives": [str(s) for s in (result.get("hook_alternatives") or [])][:3],
        "self_score": result.get("self_score"),
        "chars": len(text),
        "quality_issues": [str(x) for x in issues],
        "engine": engine,
        "created_at": now.isoformat(timespec="seconds"),
        "media": "carousel" if carousel else "image" if image else "text",
    }
    if plan.get("brief"):
        meta["brief"] = plan["brief"]
    if review:
        meta["review"] = review
    if carousel and carousel.get("slides"):
        meta["carousel"] = _clean_carousel(carousel)
    elif image:
        img = _clean_image(image)
        if img:
            meta["image"] = img
    d = store.Draft(path=DRAFTS / f"{did}.md", meta=meta, text=text)
    render_media(cfg, d)
    return d


# ---------------------------------------------------------------- one post: research -> write -> editor checklist -> rewrite / regenerate


def _write_once(cfg, p, slot, history, topic, brief, carousel, feedback=None, prev=None, image=False):
    prompt = prompt_builder.build_post_prompt(cfg, p, slot, history, topic, feedback, prev, carousel=carousel, brief=brief,
                                              image=image)
    result, engine = writer.generate(prompt, cfg, schema=prompt_builder.POST_SCHEMA)
    return result, engine, quality.autofix(str(result.get("post", "")))


def create_draft(cfg: dict, for_date: date | None = None, topic: str | None = None, pillar: str | None = None,
                 fmt: str | None = None, hook: str | None = None, carousel: bool | None = None, progress=None,
                 note: str | None = None, genre: str | None = None, brief: str | None = None,
                 publish_now: bool = False, image: bool | None = None) -> store.Draft:
    now = timeutil.now(cfg)
    if publish_now:
        slot = now
        if published_in_week(now.date()) >= week_cap(cfg):
            raise RuntimeError(f"You've already published {week_cap(cfg)} posts this week (the weekly limit).")
    elif for_date:
        if pillar == "festival":
            from .timeutil import parse_hhmm
            base = datetime.combine(for_date, parse_hhmm(cfg["week"].get("festival_time", "08:30")), tzinfo=now.tzinfo)
        else:
            base = timeutil.slot_for(for_date, cfg) or datetime.combine(for_date, timeutil.time_for_day(for_date, cfg), tzinfo=now.tzinfo)
        slot = timeutil.varied(base, cfg)
    else:
        slot = next_free_slot(cfg, now)
    day = slot.date()
    # posting live never replaces the post already scheduled for today (that one gets moved, see reschedule)
    existing = None if publish_now else store.draft_for_date(day.isoformat())
    exclude = {existing.id} if existing else set()
    if pillar != "festival" and not publish_now and not existing and week_load(day) >= week_cap(cfg):
        raise RuntimeError(f"That week already has {week_cap(cfg)} posts (the weekly limit). Pick another day, or reject one first.")
    history = store.load_history()
    if existing and not pillar and not topic and not brief:
        pillar = existing.meta.get("pillar")  # regenerating a slot keeps its planned type + genre
        genre = genre or existing.meta.get("genre")
    p = planner.plan(cfg, day, pillar=pillar, fmt=fmt, hook=hook, genre=genre)
    if brief:
        p["brief"] = brief
    if existing and (existing.meta.get("media") or existing.meta.get("carousel") or existing.meta.get("image")) and carousel is None and image is None:
        old_media = existing.meta.get("media") or ("carousel" if existing.meta.get("carousel") else "image" if existing.meta.get("image") else "text")
        carousel = old_media == "carousel"
        image = old_media == "image"
    if carousel is None:
        carousel = (p["pillar"] == "educational" and int(cfg["content"].get("carousels_per_week", 1)) > 0
                    and carousel_mod.available() and not _carousel_used_this_week(cfg, day, exclude))
    if carousel:
        image = False
    elif image is None:
        image = (p["pillar"] != "story" and int(cfg["content"].get("images_per_week", 1)) > 0
                 and not _images_used_this_week(cfg, day, exclude))
    def say(msg: str, level: str = "info") -> None:
        if progress:
            progress.step(msg, level)
        else:
            log.info(msg)
    what = f"{p['pillar_info'].get('name', p['pillar'])} / {p['genre_info'].get('name', p.get('genre') or 'any genre')}"
    say(f"Stage 1/3 - research: {what} post for {'right now' if publish_now else timeutil.pretty(slot)}"
        + (" (following your brief)" if brief else f" (topic: {topic})" if topic else " (searching this week's news)"))

    feedback, prev = None, None
    if note:
        feedback = [f"The owner reviewed the previous version and asked: {note}"]
        prev = existing.text if existing else None
    rounds = max(0, int(cfg["writer"].get("max_fix_rounds", 2)))
    best = None
    regenerated = False
    must_fix_history: list[str] = []
    attempt = 0
    while True:
        attempt += 1
        say("Stage 2/3 - writing" + (f" (rewrite {attempt - 1})" if attempt > 1 else "") + "...")
        result, engine, text = _write_once(cfg, p, slot, history, topic, brief, carousel, feedback, prev, image=image)
        has_car = bool(result.get("carousel")) and carousel
        mech = check_text(cfg, text, str(result.get("topic", "")), day, exclude, has_carousel=has_car)
        say("Stage 3/3 - editor checklist...")
        rev = review_mod.review(cfg, [{"slot": day.isoformat(), "plan": {**p, "topic": result.get("topic"), "angle": result.get("angle"),
                                                                        "sources": result.get("sources")},
                                       "post": text, "carousel": result.get("carousel") if has_car else None,
                                       "image": result.get("image") if image else None}], history)[day.isoformat()]
        ok = review_mod.passes(cfg, rev, mech)
        say(f"Checklist: {review_mod.summary(rev, ok)}" + ("" if ok else " - " + "; ".join(review_mod.feedback(rev, mech)[:3])),
            "ok" if ok else "warn")
        score = (1 if ok else 0, rev.get("overall") or 0, -quality.rank(mech)[0])
        if best is None or score > best[0]:
            best = (score, result, engine, text, mech, rev, ok)
        if ok:
            break
        must_fix_history += rev.get("must_fix") or []
        if attempt <= rounds:
            feedback, prev = review_mod.feedback(rev, mech), text
            continue
        if not regenerated and not brief and not topic:
            regenerated = True
            say("Still not good enough - regenerating from scratch with a fresh topic...", "warn")
            feedback = ["Previous topics/angles were rejected by the editor. Pick a DIFFERENT, stronger topic and angle."]
            prev = None
            continue
        break
    _, result, engine, text, mech, rev, ok = best
    second = {}
    try:
        from . import second_opinion
        second = second_opinion.review_post(cfg, text, p, result.get("image") if image else None)
        if second:
            hooks = list(dict.fromkeys([*(result.get("hook_alternatives") or []), *second.get("better_hooks", [])]))[:5]
            result["hook_alternatives"] = hooks
            if second.get("verdict") == "rewrite":
                say(f"Second opinion ({second['engine'].title()}): hook {second['hook_score']}/10, human {second['human_score']}/10 - rewrite recommended", "warn")
                try:
                    feedback = list(second.get("must_fix", []))
                    feedback.append("Use one of these stronger hooks or write a better one: " + " | ".join(second.get("better_hooks", [])))
                    result2, engine2, text2 = _write_once(cfg, p, slot, history, topic, brief, carousel, feedback, text, image=image)
                    mech2 = check_text(cfg, text2, str(result2.get("topic", "")), day, exclude,
                                       has_carousel=bool(result2.get("carousel") and carousel))
                    rev2 = review_mod.review(cfg, [{"slot": day.isoformat(), "plan": {**p, "topic": result2.get("topic"), "angle": result2.get("angle"), "sources": result2.get("sources")},
                                                   "post": text2, "carousel": result2.get("carousel") if carousel else None,
                                                   "image": result2.get("image") if image else None}], history)[day.isoformat()]
                    ok2 = review_mod.passes(cfg, rev2, mech2)
                    if ok2:
                        result, engine, text, mech, rev, ok = result2, engine2, text2, mech2, rev2, True
                    else:
                        say("Second-opinion rewrite did not pass the editor checklist; keeping the stronger checked draft.", "warn")
                except Exception as exc:
                    log.warning("Second-opinion rewrite failed: %s", exc)
            else:
                say(f"Second opinion ({second['engine'].title()}): hook {second['hook_score']}/10, human {second['human_score']}/10 - passed", "ok")
    except Exception as exc:
        log.warning("Second opinion skipped: %s", exc)
    rev["must_fix_history"] = must_fix_history[-8:]
    rev["rounds"] = attempt
    d = build_draft(cfg, slot=slot, plan=p, result=result, text=text, issues=mech, engine=engine, now=now,
                    carousel=result.get("carousel") if carousel else None, review=rev, passed=ok,
                    image=result.get("image") if image else None)
    d.meta["media"] = "carousel" if carousel else "image" if image else "text"
    if second: d.meta["second_opinion"] = second
    if d.meta.get("carousel_pdf"):
        say(f"Designed a {len(d.meta['carousel']['slides']) + 1}-slide carousel")
    elif d.meta.get("image_path"):
        say(f"Designed a post image ({d.meta['image'].get('layout')})")
    if publish_now:
        d.meta["status"] = "approved" if ok else "needs_attention"
    d.save()
    _save_original(d.id, text)
    if existing and existing.path != d.path:
        remove_draft_files(existing)
    log.info("Draft saved: %s (%s)", d.path.name, d.status)
    return d


def _carousel_used_this_week(cfg: dict, day: date, exclude: set[str]) -> bool:
    k = week_key(day)
    used = sum(1 for d in store.list_drafts() if d.id not in exclude and d.meta.get("carousel_pdf") and d.date
               and week_key(date.fromisoformat(d.date)) == k)
    used += sum(1 for p in store.load_history() if p.get("has_carousel") and (p.get("date") or "")[:10]
                and week_key(date.fromisoformat(p["date"][:10])) == k)
    return used >= int(cfg["content"].get("carousels_per_week", 1))


def _images_used_this_week(cfg: dict, day: date, exclude: set[str]) -> bool:
    k = week_key(day)
    used = sum(1 for d in store.list_drafts() if d.id not in exclude and d.meta.get("image_path") and d.date
               and week_key(date.fromisoformat(d.date)) == k)
    used += sum(1 for p in store.load_history() if p.get("has_image") and (p.get("date") or "")[:10]
                and week_key(date.fromisoformat(p["date"][:10])) == k)
    return used >= int(cfg["content"].get("images_per_week", 1))


def save_manual_draft(cfg: dict, text: str, topic: str, pillar: str | None, fmt: str | None,
                      hook: str | None, for_date: date | None, sources: list[str] | None = None) -> tuple[store.Draft, list]:
    """For drafts written interactively in Claude Code (or by hand)."""
    now = timeutil.now(cfg)
    slot = (timeutil.slot_for(for_date, cfg) if for_date else None) or next_free_slot(cfg, now)
    if for_date and slot.date() != for_date:
        slot = datetime.combine(for_date, slot.timetz())
    day = slot.date()
    text = quality.autofix(text)
    old = store.draft_for_date(day.isoformat())
    issues = check_text(cfg, text, topic, day, {old.id} if old else set())
    pillar = pillar if pillar in cfg["content"]["pillars"] else planner.plan(cfg, day)["pillar"]
    d = build_draft(cfg, slot=slot, plan={"pillar": pillar, "format": fmt or "", "hook_type": hook or ""},
                    result={"topic": topic, "sources": sources or []}, text=text, issues=issues, engine="manual",
                    now=now, carousel=None)
    d.save()
    _save_original(d.id, text)
    if old and old.path != d.path:
        remove_draft_files(old)
    return d, issues


# ---------------------------------------------------------------- review actions (app buttons)


def remove_draft_files(d: store.Draft) -> None:
    import shutil

    d.path.unlink(missing_ok=True)
    (ORIGINALS / f"{d.id}.txt").unlink(missing_ok=True)
    (CAROUSELS / f"{d.id}.pdf").unlink(missing_ok=True)
    (CAROUSELS / f"{d.id}-image.png").unlink(missing_ok=True)
    shutil.rmtree(CAROUSELS / d.id, ignore_errors=True)


def approve(cfg: dict, d: store.Draft) -> list:
    issues = check_text(cfg, d.text, d.meta.get("topic", ""), None, {d.id}, has_carousel=bool(d.meta.get("carousel")))
    if not quality.is_publishable(issues):
        raise RuntimeError("Can't approve yet: " + "; ".join(i.message for i in issues if i.severity == "hard"))
    d.meta["status"] = "approved"
    d.meta["approved_at"] = datetime.now().isoformat(timespec="seconds")
    d.meta["quality_issues"] = [str(x) for x in issues]
    d.save()
    try:
        from .taste import record
        record("post", d.id, d.meta.get("topic", ""), 1, "", "approve", d.text)
    except Exception as e:
        log.warning("Could not save approval feedback: %s", e)
    return issues


def update_text(cfg: dict, d: store.Draft, text: str) -> list:
    text = quality.autofix(text)
    d.text = text
    issues = check_text(cfg, text, d.meta.get("topic", ""), None, {d.id}, has_carousel=bool(d.meta.get("carousel")))
    d.meta["chars"] = len(text)
    d.meta["quality_issues"] = [str(x) for x in issues]
    if d.status == "needs_attention" and quality.is_publishable(issues):
        d.meta["status"] = "pending"
    d.save()
    return issues


def reject(d: store.Draft, reason: str = "") -> None:
    try:
        from .taste import record
        record("post", d.id, d.meta.get("topic", ""), -1, reason, "reject", d.text)
    except Exception as e:
        log.warning("Could not save rejection feedback: %s", e)
    store.add_rejected({"date": datetime.now().date().isoformat(), "slot": d.date, "pillar": d.meta.get("pillar"),
                        "topic": d.meta.get("topic"), "first_line": quality.first_line(d.text)[:120], "reason": reason[:300]})
    remove_draft_files(d)
    log.info("Rejected and deleted %s", d.id)


def reschedule(cfg: dict, d: store.Draft) -> str | None:
    """Move a queued post to the next free slot (used when you post something live on its day)."""
    try:
        slot = next_free_slot(cfg, timeutil.now(cfg) + timedelta(hours=1))
    except RuntimeError:
        return None
    d.meta["date"] = slot.date().isoformat()
    d.meta["scheduled_for"] = slot.isoformat()
    d.save()
    return timeutil.pretty(slot)


def mark(draft: store.Draft, status: str, note: str = "") -> None:
    draft.meta["status"] = status
    if note:
        draft.meta["note"] = note
    draft.save()


def rescue_missed(cfg: dict, d: store.Draft, now: datetime | None = None) -> str | None:
    """A post that couldn't go out (laptop off or asleep) moves to the next free slot instead of being lost.
    Returns the new time, or None if it can't be moved (then it's marked missed)."""
    now = now or timeutil.now(cfg)
    if d.status not in ("pending", "approved"):
        return None
    moves = int(d.meta.get("moves") or 0)
    try:
        first_day = date.fromisoformat(str(d.meta.get("original_date") or d.date))
    except ValueError:
        return None
    if moves >= 3:
        return None
    if canon_pillar(d.meta.get("pillar")) == "trend" and (now.date() - first_day).days > 3:
        return None  # news gets stale
    taken = taken_dates() - {d.date}
    slot = None
    for offset in range(1, 22):
        day = now.date() + timedelta(days=offset)
        s = timeutil.calendar_slot(day, cfg)
        if s.date().isoformat() in taken:
            continue
        if week_load(s.date(), exclude_ids={d.id}) < week_cap(cfg):
            slot = timeutil.varied(s, cfg)
            break
    if slot is None:
        return None
    d.meta.setdefault("original_date", d.date)
    d.meta["moves"] = moves + 1
    d.meta["date"] = slot.date().isoformat()
    d.meta["scheduled_for"] = slot.isoformat()
    d.meta["note"] = f"Moved from {first_day:%a %d %b}: it couldn't go out then (laptop off or asleep)."
    d.save()
    log.info("Moved %s to %s (missed its time)", d.id, slot.isoformat())
    return timeutil.pretty(slot)


def fix_schedule(cfg: dict, now: datetime | None = None) -> list[str]:
    """Repair queued dates in original order, assigning the earliest free calendar days."""
    now = now or timeutil.now(cfg)
    drafts = sorted((d for d in store.list_drafts(("pending", "approved"))),
                    key=lambda d: (d.meta.get("original_date") or d.date, d.meta.get("created_at", ""), d.id))
    reserved = {(p.get("published_at") or p.get("date") or "")[:10] for p in store.load_history()}
    reserved.update(d.date for d in store.list_drafts() if d.status not in ("pending", "approved"))
    weekly_counts: dict[str, int] = {}
    for p in store.load_history():
        try:
            k = week_key(date.fromisoformat((p.get("published_at") or p.get("date", ""))[:10]))
            weekly_counts[k] = weekly_counts.get(k, 0) + 1
        except ValueError:
            pass
    out = []
    for d in drafts:
        try:
            old = d.date  # open drafts' own dates were never reserved, so nothing to release here
            start_offset = 0 if now.time() < timeutil.parse_hhmm(cfg["week"].get("catch_up_until", "21:30")) and not published_on(now.date().isoformat()) else 1
            for offset in range(start_offset, 60):
                day = now.date() + timedelta(days=offset)
                wk = week_key(day)
                if day.isoformat() in reserved or weekly_counts.get(wk, 0) >= week_cap(cfg):
                    continue
                slot = timeutil.calendar_slot(day, cfg)  # today's slot may be in the past: the catch-up window posts it right away
                d.meta["original_date"] = d.meta.get("original_date") or old
                d.meta["date"] = day.isoformat()
                d.meta["scheduled_for"] = slot.isoformat()
                d.save()
                reserved.add(day.isoformat())
                weekly_counts[wk] = weekly_counts.get(wk, 0) + 1
                if old != d.date:
                    out.append(f"{d.meta.get('topic', d.id)}: {old} -> {d.date}")
                break
        except (ValueError, OSError):
            continue
    return out


def stale_cleanup(cfg: dict) -> list[str]:
    """Drafts whose day passed without publishing move to the next free slot, or are marked 'missed'."""
    now = timeutil.now(cfg)
    today = now.date()
    msgs = []
    for d in store.list_drafts():
        try:
            if d.date and date.fromisoformat(d.date) < today:
                when = rescue_missed(cfg, d, now)
                if when:
                    msgs.append(f"\"{d.meta.get('topic', '')}\" missed its day, moved to {when}.")
                else:
                    mark(d, "missed", "The posting day passed without publishing.")
        except ValueError:
            continue
    return msgs


# ---------------------------------------------------------------- publish


def published_on(day: str) -> list[dict]:
    return [p for p in store.load_history() if (p.get("published_at") or "")[:10] == day or (p.get("date") == day and p.get("urn"))]


def _learn_from_edit(original: str, final: str) -> None:
    """If you edited the draft before it went out, keep the change so future posts sound more like you."""
    if not original or not final:
        return
    ratio = difflib.SequenceMatcher(None, original, final).ratio()
    if ratio >= 0.999:
        return
    try:
        cur = VOICE_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        cur = "# Voice samples\n"
    if ratio > 0.97:
        a, b = original.strip().splitlines(), final.strip().splitlines()
        pairs = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
            if tag != "equal":
                pairs.append(f'- owner changed "{" / ".join(a[i1:i2]).strip()}" to "{" / ".join(b[j1:j2]).strip()}"')
        if not pairs:
            return
        entry = f"\n---\n(small edits by owner {date.today().isoformat()})\n" + "\n".join(pairs[:4]) + "\n"
    else:
        entry = f"\n---\n(edited by owner {date.today().isoformat()}, {int((1 - ratio) * 100)}% changed)\n{final.strip()}\n"
    samples = re.split(r"\n---\n", cur)
    if len(samples) > 12:
        cur = samples[0] + "\n---\n" + "\n---\n".join(samples[-10:])
    VOICE_FILE.write_text(cur.rstrip() + "\n" + entry, encoding="utf-8")


def publish_draft(cfg: dict, draft: store.Draft, dry_run: bool = False, force: bool = False, now: datetime | None = None) -> dict:
    text = quality.autofix(draft.text)
    has_car = bool(draft.meta.get("carousel_pdf"))
    issues = check_text(cfg, text, draft.meta.get("topic", ""), None, {draft.id}, has_carousel=has_car)
    if not quality.is_publishable(issues) and not force:
        raise RuntimeError("Draft has blocking problems: " + "; ".join(i.message for i in issues if i.severity == "hard"))
    now = now or timeutil.now(cfg)
    today = now.date().isoformat()
    limit = int(cfg["week"].get("max_posts_per_day", 1))
    if not force and not dry_run and len(published_on(today)) >= limit:
        raise RuntimeError(f"Already published {limit} post(s) today. Use force to post anyway.")
    if not dry_run and published_in_week(now.date()) >= week_cap(cfg):
        raise WeeklyLimit(f"Weekly limit reached: {week_cap(cfg)} posts already published this week.")

    doc = draft.meta.get("carousel_pdf") if has_car else None
    if doc and not (ROOT / doc).exists() and draft.meta.get("carousel"):
        render_carousel(cfg, draft)
        doc = draft.meta.get("carousel_pdf")
    title = carousel_mod.plain_title((draft.meta.get("carousel") or {}).get("title") or draft.meta.get("topic", ""))
    img = None
    if not doc and draft.meta.get("image"):
        img = draft.meta.get("image_path")
        if not img or not (ROOT / img).exists():
            render_image(cfg, draft)
            img = draft.meta.get("image_path")
    spec = draft.meta.get("image") or {}
    alt = spec.get("alt_text") or carousel_mod.plain_title(" ".join(
        str(x) for x in [spec.get("heading", ""), spec.get("body", "")] if x)) or draft.meta.get("topic", "")
    try:
        res = linkedin.publish(text, cfg, document_path=doc, document_title=title,
                               image_path=img, alt_text=alt, dry_run=dry_run)
    except linkedin.LinkedInError as e:
        if (doc or img) and not isinstance(e, (linkedin.TokenError, linkedin.UncertainPublish)):
            log.warning("Media upload failed (%s) - posting text only", e)
            res = linkedin.publish(text, cfg, dry_run=dry_run)
            res["note"] = ("Carousel" if doc else "Image") + " could not be attached, posted as text."
        else:
            raise
    if dry_run:
        return res

    original = _pop_original(draft)
    entry = {
        **{k: v for k, v in draft.meta.items() if k not in ("status", "quality_issues", "hook_alternatives", "carousel",
                                                             "carousel_previews")},
        "date": today,
        "weekday": timeutil.DAYS[now.weekday()],
        "published_at": now.isoformat(timespec="seconds"),
        "text": text,
        "original_text": original if original and original != text else "",
        "chars": len(text),
        "has_carousel": bool(doc) and "note" not in res,
        "has_image": bool(img) and "note" not in res,
        "urn": res["urn"], "url": res["url"], "api": res["api"],
        "metrics": {},
    }
    store.add_to_history(entry)
    if original and original != text:
        try:
            from .taste import record
            pct = int((1 - difflib.SequenceMatcher(None, original, text).ratio()) * 100)
            record("post", draft.id, draft.meta.get("topic", ""), 0, f"owner edited {pct}%", "edit", text)
        except Exception as e:
            log.warning("Could not save edit feedback: %s", e)
    draft.meta.update({"status": "published", "published_at": entry["published_at"], "urn": res["urn"], "url": res["url"]})
    old_path = draft.path
    draft.path = PUBLISHED / old_path.name
    draft.save()
    if old_path != draft.path:
        Path(old_path).unlink(missing_ok=True)
    _learn_from_edit(original, text)
    store.sync_tracker()
    log.info("Published %s -> %s", draft.id, res["url"])
    return res
