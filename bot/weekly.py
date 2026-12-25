"""The weekly batch, in 3 stages:
1. research + plan (1 Claude Code call with web search)
2. write all posts (1 call)
3. editor checklist (1 call) -> rewrite the weak ones (0-2 rounds) -> regenerate from scratch if still weak
"""
from __future__ import annotations

import logging
import shutil
from datetime import date, datetime, timedelta

from . import carousel as carousel_mod, ideas, special_days
from . import core, learn, notify, paths, planner, prompt_builder, quality, store, timeutil, writer
from . import review as review_mod
from .progress import NullProgress, Progress

log = logging.getLogger("bot.weekly")


def open_slots(cfg: dict, start: datetime, days: int = 7) -> list[datetime]:
    """Posting slots in the next `days` days without a post, respecting the weekly cap (max 5 per Mon-Sun week)."""
    taken = core.taken_dates()
    end = start + timedelta(days=days)
    cap = core.week_cap(cfg)
    load: dict[str, int] = {}
    out = []
    for s in timeutil.slots_between(cfg, start + timedelta(minutes=30), end):
        if s.date().isoformat() in taken:
            continue
        wk = core.week_key(s.date())
        if wk not in load:
            load[wk] = core.week_load(s.date())
        if load[wk] >= cap:
            continue
        load[wk] += 1
        out.append(timeutil.varied(s, cfg))
    return out


def _save_learnings(md: str, stats: dict) -> bool:
    md = (md or "").strip()
    if len(md) < 200 or "#" not in md:
        return False
    paths.ARCHIVE.mkdir(parents=True, exist_ok=True)
    if paths.LEARNINGS_FILE.exists():
        shutil.copy2(paths.LEARNINGS_FILE, paths.ARCHIVE / f"learnings_{date.today().isoformat()}.md")
    note = f"_Updated {date.today().isoformat()} from {stats['posts_total']} posts ({stats['posts_with_numbers']} with numbers)._"
    if md.startswith("# Learnings"):
        md = md.replace("# Learnings", "# Learnings\n\n" + note, 1)
    else:
        md = "# Learnings\n\n" + note + "\n\n" + md
    paths.LEARNINGS_FILE.write_text(md.rstrip() + "\n", encoding="utf-8")
    return True


def _normalise_plan(cfg: dict, raw_posts: list[dict], slots: list[datetime], counts: dict[str, int]) -> list[dict]:
    """Make sure every slot has exactly one valid plan item with a post type + genre (fills gaps locally)."""
    pb = planner.load_playbook()
    pillars = cfg["content"]["pillars"]
    genres = cfg["content"].get("genres") or {}
    by_slot: dict[str, dict] = {}
    for it in raw_posts or []:
        s = str(it.get("slot", ""))[:10]
        if s in {x.date().isoformat() for x in slots} and s not in by_slot:
            by_slot[s] = it
    mix = cfg["content"].get("media_mix") or {"image": cfg["content"].get("images_per_week", 1), "text": 0, "carousel": cfg["content"].get("carousels_per_week", 1)}
    used = {"image": 0, "text": 0, "carousel": 0}
    week_keys = {timeutil.iso_week(s.date()) for s in slots}
    for d in store.list_drafts():
        try:
            if timeutil.iso_week(date.fromisoformat(d.date)) in week_keys:
                kind = d.meta.get("media") or ("carousel" if d.meta.get("carousel") else "image" if d.meta.get("image") else "text")
                if kind in used: used[kind] += 1
        except ValueError: pass
    for post in store.load_history():
        try:
            if timeutil.iso_week(date.fromisoformat((post.get("date") or "")[:10])) in week_keys:
                kind = "carousel" if post.get("has_carousel") else "image" if post.get("has_image") else "text"
                used[kind] += 1
        except ValueError: pass
    priority = ["image", "carousel", "image", "text", "image"]
    remaining = {k: max(0, int(mix.get(k, 0)) - used[k]) for k in used}
    targets = []
    for media in priority:
        if remaining.get(media, 0) > 0 and len(targets) < len(slots):
            targets.append(media); remaining[media] -= 1
    for media in ("image", "text", "carousel"):
        while remaining.get(media, 0) > 0 and len(targets) < len(slots):
            targets.append(media); remaining[media] -= 1
    lengths = ("short", "medium", "long")
    entries = store.load_history() + [{"date": d.date, "genre": d.meta.get("genre")} for d in store.list_drafts()]
    items, prev_genre = [], None
    for s in slots:
        key = s.date().isoformat()
        it = dict(by_slot.get(key) or {})
        it["pillar"] = core.canon_pillar(it.get("pillar"))
        if it.get("pillar") not in pillars or it.get("pillar") == "festival":
            it["pillar"] = planner.plan(cfg, s.date())["pillar"]
        if genres and (it.get("genre") not in genres or it.get("genre") == prev_genre):
            it["genre"] = planner.pick_genre(cfg, s.date(), entries, avoid={prev_genre} if prev_genre else None)
        entries.append({"date": key, "genre": it.get("genre")})
        prev_genre = it.get("genre")
        allowed = pillars[it["pillar"]].get("formats") or list(pb["formats"])
        if it.get("format") not in pb["formats"]:
            it["format"] = allowed[0] if allowed else "observation"
        if it.get("hook_type") not in pb["hook_types"]:
            it["hook_type"] = planner.plan(cfg, s.date(), pillar=it["pillar"], fmt=it["format"])["hook_type"]
        if it.get("length") not in lengths:
            it["length"] = "long" if it["pillar"] in ("story", "educational") else "medium"
        it.update({"slot": key, "goes_live": s.strftime("%A %d %B, %I:%M %p %Z"),
                   "pillar_name": pillars[it["pillar"]].get("name", it["pillar"]),
                   "genre_name": (genres.get(it.get("genre") or "") or {}).get("name", "")})
        for k in ("topic", "angle"):
            it.setdefault(k, "")
        it.setdefault("key_facts", [])
        it.setdefault("sources", [])
        items.append(it)
    _assign_media(items, targets)
    return items


def _assign_media(items: list[dict], targets: list[str]) -> None:
    """Give each slot its media from this week's remaining budget: the carousel goes to the saveable guide,
    text-only to the real story, images to the rest (satire and AI news work best as one cartoon scene)."""
    budget = {k: targets.count(k) for k in ("image", "text", "carousel")}
    media: dict[int, str] = {}

    def give(kind: str, order: list[int]) -> None:
        for i in order:
            if budget[kind] <= 0:
                return
            if i not in media:
                media[i] = kind
                budget[kind] -= 1

    idx = range(len(items))
    give("carousel", [i for i in idx if items[i]["pillar"] == "educational"] + [i for i in idx if items[i].get("carousel") and items[i]["pillar"] != "story"])
    give("text", [i for i in idx if items[i]["pillar"] == "story"] + [i for i in idx if not items[i].get("image") and not items[i].get("carousel")])
    budget["image"] += budget["carousel"]  # no saveable guide this week: the carousel slot becomes an image post
    budget["carousel"] = 0
    give("image", [i for i in idx if items[i]["pillar"] in ("funny", "trend")] + [i for i in idx if items[i]["pillar"] != "story"] + list(idx))
    give("text", list(idx))
    for i, it in enumerate(items):
        m = media.get(i, "text")
        it.update({"media": m, "carousel": m == "carousel", "image": m == "image"})


def run_week(cfg: dict, start: datetime | None = None, progress: Progress | None = None, notify_when_done: bool = True) -> str:
    progress = progress or NullProgress()
    start = start or timeutil.now(cfg)
    try:
        from . import taste
        taste.rebuild_profile(cfg, progress)
        ts = taste.summary()
        progress.step(f"Checked your likes: {ts['likes']} liked, {ts['dislikes']} disliked - updated your taste profile")
    except Exception as e:  # noqa: BLE001 - learning must not block weekly writing
        log.warning("Taste profile update failed: %s", e)
    try:
        from . import improve
        improve.run_weekly(cfg, progress)
    except Exception as e:
        log.warning("Weekly self-review failed: %s", e)
    special = special_days.upcoming(cfg, start.date(), 7)
    slots = open_slots(cfg, start)
    special_dates = {x.get("date") for x in special}
    slots = [s for s in slots if s.date().isoformat() not in special_dates]
    for day_item in special:
        try:
            dday = date.fromisoformat(day_item["date"])
            old = store.draft_for_date(dday.isoformat())
            if old and old.meta.get("pillar") == "festival":
                progress.step(f"{day_item.get('name')} post already written for {dday:%a %d %b}.")
                continue
            if old:
                moved = core.reschedule(cfg, old)
                if not moved:
                    progress.step(f"Could not move existing post from {dday}; skipping {day_item.get('name')}.", "warn")
                    continue
            progress.step(f"Writing {day_item.get('name')} post for {dday:%a %d %b}...")
            festival = core.create_draft(cfg, for_date=dday, pillar="festival", image=True,
                                         brief=special_days.brief_for(day_item), progress=progress)
            festival.meta["media"] = "image"
            festival.save()
        except Exception as e:
            log.warning("Festival post failed for %s: %s", day_item.get("date"), e)
            progress.step(f"Could not write {day_item.get('name')} post: {e}", "warn")
    if not slots:
        msg = "Every posting slot in the next 7 days already has a post."
        progress.done(True, msg)
        return msg
    idea_parts = ideas.next_parts(len(slots), timeutil.iso_week(start.date()))
    idea_slots = slots[:len(idea_parts)]
    done_idea_slots = set()
    for slot, (idea, part_no) in zip(idea_slots, idea_parts):
        media = idea.get("media", "auto")
        progress.step(f"Your idea first: {idea.get('title')} (part {part_no} of {idea.get('count')}) -> {slot:%a %d %b}")
        try:
            d = core.create_draft(cfg, for_date=slot.date(), brief=ideas.brief_for(idea, part_no),
                                  image=True if media == "image" else False if media in ("text", "carousel") else None,
                                  carousel=True if media == "carousel" else False if media in ("text", "image") else None,
                                  progress=progress)
        except (writer.WriterError, RuntimeError) as e:
            progress.step(f"Could not write your idea '{idea.get('title')}' ({e}). That slot goes to a normal post.", "warn")
            continue
        d.meta.update(idea_id=idea["id"], idea_part=part_no, idea_count=idea.get("count"), series_title=idea.get("title"))
        d.save(); ideas.mark_drafted(idea["id"], part_no, d.id, d.meta.get("topic", ""))
        done_idea_slots.add(slot.date())
        progress.step(f"Saved your idea for {slot:%a %d %b}: {d.meta.get('topic')}", "ok")
    slots = [s for s in slots if s.date() not in done_idea_slots]
    if not slots:
        msg = f"Drafted {len(idea_parts)} post(s) from your ideas."
        progress.done(True, msg)
        return msg
    counts = planner.week_counts(cfg, len(slots))
    progress.step(f"{len(slots)} open slots: " + ", ".join(timeutil.pretty(s) for s in slots))
    progress.step("Content mix: " + ", ".join(f"{cfg['content']['pillars'][k].get('name', k)} x{n}" for k, n in counts.items() if n))

    # 1) learn from the past
    store.sync_tracker()
    history = store.load_history()
    stats = learn.compute_stats(history)
    weights = learn.update_weights(stats)
    progress.step(f"Studied {stats['posts_total']} past posts ({stats['posts_with_numbers']} with numbers), "
                  f"{len(store.load_rejected())} rejected topics" + (f", pillar weights {weights}" if weights else ""))

    # STAGE 1 - research + plan (Claude Code with web search)
    progress.step("Stage 1/3 - research: Claude Code is reading this week's AI and tech news, launches and jokes (web search). This takes a few minutes...")
    plan_prompt = prompt_builder.build_week_plan_prompt(cfg, slots, history, stats, counts)
    plan, engine = writer.generate(plan_prompt, cfg, schema=prompt_builder.PLAN_SCHEMA, research=True)
    if _save_learnings(str(plan.get("learnings_markdown", "")), stats):
        progress.step("Updated memory/learnings.md with what's working")
    items = _normalise_plan(cfg, plan.get("posts") or [], slots, counts)
    if plan.get("week_summary"):
        progress.step("Plan: " + str(plan["week_summary"]))
    for it in items:
        progress.step(f"  {it['slot']}  {it['pillar_name']} / {it['genre_name']}: {it.get('topic') or '(writer picks)'}"
                      + ("  [carousel]" if it["carousel"] else "  [image]" if it["image"] else "") + f"  [{it['length']}]")

    # STAGE 2 - write all posts (one call)
    progress.step("Stage 2/3 - writing all posts in one go...")
    write_prompt = prompt_builder.build_week_write_prompt(cfg, items, history)
    written, _ = writer.generate(write_prompt, cfg, schema=prompt_builder.WRITE_SCHEMA, research=True)
    by_slot = {str(p.get("slot", ""))[:10]: p for p in (written.get("posts") or [])}
    results: dict[str, dict] = {}
    for it in items:
        w = by_slot.get(it["slot"]) or {}
        results[it["slot"]] = {"post": quality.autofix(str(w.get("post", ""))), "w": w, "issues": [], "review": {},
                               "passed": False, "must_fix_history": []}

    # STAGE 3 - editor checklist -> rewrite the weak ones
    rounds = max(0, int(cfg["writer"].get("max_fix_rounds", 2)))
    for rnd in range(rounds + 1):
        todo = [it for it in items if not results[it["slot"]]["passed"]]
        for it in todo:
            r = results[it["slot"]]
            if not r["post"]:
                r["issues"] = [quality.Issue("hard", "missing", "The writer skipped this post - write it.")]
                continue
            others = [{"id": f"batch-{k}", "date": k, "topic": next((x.get("topic", "") for x in items if x["slot"] == k), ""),
                       "text": v["post"]} for k, v in results.items() if k != it["slot"] and v["post"]]
            issues = quality.check(r["post"], cfg, core.corpus() + others, topic=it.get("topic", ""),
                                   today=date.fromisoformat(it["slot"]))
            if not r["w"].get("carousel"):
                limit = int(cfg["content"]["max_chars"])
                if len(r["post"]) > limit and not any(i.code == "too_long" for i in issues):
                    issues.append(quality.Issue("soft", "too_long", f"Too long for a normal post: {len(r['post'])} chars (aim under {limit})."))
            r["issues"] = issues
        progress.step(f"Stage 3/3 - editor checklist{' (round ' + str(rnd + 1) + ')' if rnd else ''} on {len(todo)} post(s)...")
        revs = review_mod.review(cfg, [{"slot": it["slot"], "plan": it, "post": results[it["slot"]]["post"],
                                        "carousel": results[it["slot"]]["w"].get("carousel") if it["carousel"] else None,
                                        "image": results[it["slot"]]["w"].get("image") if it["image"] else None}
                                       for it in todo if results[it["slot"]]["post"]], history)
        for it in todo:
            r = results[it["slot"]]
            r["review"] = revs.get(it["slot"], r["review"])
            r["passed"] = bool(r["post"]) and review_mod.passes(cfg, r["review"], r["issues"])
            if not r["passed"]:
                r["must_fix_history"] += r["review"].get("must_fix") or []
            progress.step(f"  {it['slot']}: {review_mod.summary(r['review'], r['passed'])}" +
                          ("" if r["passed"] else " - " + "; ".join(review_mod.feedback(r["review"], r["issues"])[:2])),
                          "ok" if r["passed"] else "warn")
        failing = [it for it in items if not results[it["slot"]]["passed"]]
        if not failing or rnd == rounds:
            break
        progress.step(f"Sending {len(failing)} post(s) back to the writer with the editor's notes...")
        fix_prompt = prompt_builder.build_fix_prompt(cfg, [
            {"slot": it["slot"], "plan": it, "post": results[it["slot"]]["post"],
             "carousel": results[it["slot"]]["w"].get("carousel"),
             "image": results[it["slot"]]["w"].get("image"),
             "issues": review_mod.feedback(results[it["slot"]]["review"], results[it["slot"]]["issues"])} for it in failing])
        try:
            fixed, _ = writer.generate(fix_prompt, cfg, schema=prompt_builder.WRITE_SCHEMA, research=False)
        except writer.WriterError as e:
            progress.step(f"Rewrite round failed: {e}", "warn")
            break
        for p in fixed.get("posts") or []:
            k = str(p.get("slot", ""))[:10]
            if k in results and str(p.get("post", "")).strip():
                results[k]["post"] = quality.autofix(str(p["post"]))
                results[k]["w"] = {**results[k]["w"], **p}

    # Optional second editor runs only after the Claude checklist has passed.
    from . import second_opinion
    for it in items:
        r = results[it["slot"]]
        if not r["passed"]:
            continue
        try:
            opinion = second_opinion.review_post(cfg, r["post"], it, r["w"].get("image") if it.get("image") else None)
            r["second_opinion"] = opinion
            if not opinion:
                continue
            hooks = list(dict.fromkeys([*(r["w"].get("hook_alternatives") or []), *opinion.get("better_hooks", [])]))[:5]
            r["w"]["hook_alternatives"] = hooks
            label = opinion["engine"].title()
            if opinion["verdict"] == "rewrite":
                progress.step(f"Second opinion ({label}): hook {opinion['hook_score']}/10, human {opinion['human_score']}/10 - rewriting the hook", "warn")
                fix_prompt = prompt_builder.build_fix_prompt(cfg, [{"slot": it["slot"], "plan": it, "post": r["post"],
                    "carousel": r["w"].get("carousel"), "image": r["w"].get("image"),
                    "issues": [*opinion.get("must_fix", []), "Use one of these stronger hooks or write a better one: " + " | ".join(opinion.get("better_hooks", []))]}])
                fixed, _ = writer.generate(fix_prompt, cfg, schema=prompt_builder.WRITE_SCHEMA, research=False)
                replacement = next((x for x in fixed.get("posts", []) if str(x.get("slot", ""))[:10] == it["slot"]), None)
                if replacement and replacement.get("post"):
                    post = quality.autofix(str(replacement["post"]))
                    issues = quality.check(post, cfg, core.corpus(), topic=it.get("topic", ""), today=date.fromisoformat(it["slot"]))
                    revs = review_mod.review(cfg, [{"slot": it["slot"], "plan": it, "post": post,
                        "carousel": replacement.get("carousel") if it.get("carousel") else None,
                        "image": replacement.get("image") if it.get("image") else None}], history)
                    rev = revs.get(it["slot"], {})
                    if review_mod.passes(cfg, rev, issues):
                        r.update(post=post, issues=issues, review=rev, w={**r["w"], **replacement}, passed=True)
            else:
                progress.step(f"Second opinion ({label}): hook {opinion['hook_score']}/10, human {opinion['human_score']}/10 - passed", "ok")
        except Exception as exc:
            log.warning("Second opinion failed for %s: %s", it["slot"], exc)

    # save the posts that passed
    now = timeutil.now(cfg)
    saved = []
    slot_dt = {s.date().isoformat(): s for s in slots}
    still_failing = []
    image_total = sum(1 for item in items if item.get("image"))
    image_n = 0
    for it in items:
        r = results[it["slot"]]
        if not r["passed"]:
            still_failing.append(it)
            continue
        w = r["w"]
        if it.get("image"):
            image_n += 1
            progress.step(f"Drawing image {image_n}/{image_total} with AI...")
        rev = {**r["review"], "must_fix_history": r["must_fix_history"][-8:]}
        d = core.build_draft(cfg, slot=slot_dt[it["slot"]], plan=it,
                             result={"topic": it.get("topic"), "angle": it.get("angle"), "why_now": it.get("why_now"),
                                     "sources": it.get("sources"), "hook_alternatives": w.get("hook_alternatives"),
                                     "self_score": w.get("self_score")},
                             text=r["post"], issues=r["issues"], engine=engine, now=now,
                             carousel=w.get("carousel") if it["carousel"] else None, review=rev, passed=True,
                             image=w.get("image") if it["image"] else None)
        d.save()
        if r.get("second_opinion"):
            d.meta["second_opinion"] = r["second_opinion"]
            d.meta["hook_alternatives"] = list(dict.fromkeys([*(d.meta.get("hook_alternatives") or []), *r["second_opinion"].get("better_hooks", [])]))[:5]
            d.save()
        core._save_original(d.id, r["post"])
        saved.append(d)
        progress.step(f"Saved {d.date}: {d.meta.get('topic')} ({len(d.text)} chars"
                      f"{', ' + str(len(d.meta['carousel']['slides']) + 1) + '-slide carousel' if d.meta.get('carousel_pdf') else ''}"
                      f"{', image' if d.meta.get('image_path') else ''}, "
                      f"{review_mod.summary(r['review'], True)})", "ok")

    # still weak after the rewrites -> regenerate that slot from scratch (fresh topic, full 3 stages)
    for it in still_failing:
        progress.step(f"{it['slot']}: still below the bar - regenerating from scratch with a fresh topic...", "warn")
        try:
            d = core.create_draft(cfg, for_date=date.fromisoformat(it["slot"]), pillar=it["pillar"], genre=it.get("genre"),
                                  carousel=bool(it["carousel"]), image=bool(it["image"]), progress=progress)
            saved.append(d)
        except (writer.WriterError, RuntimeError) as e:
            progress.step(f"{it['slot']}: could not regenerate ({e}). Use Regenerate in the app.", "warn")

    st = store.load_state()
    st["last_week_run"] = now.isoformat(timespec="seconds")
    store.save_state(st)
    pending = sum(d.status == "pending" for d in saved)
    attention = sum(d.status == "needs_attention" for d in saved)
    msg = f"{len(saved)} posts ready for next week."
    if pending:
        msg += f" {pending} waiting for your approval."
    if attention:
        msg += f" {attention} need a quick fix."
    progress.done(True, msg)
    if notify_when_done:
        if cfg["approval"].get("ask_me", True):
            extra = " Unapproved posts still go out on time." if cfg["approval"].get("auto_post_if_no_reply") else " Only approved posts will go out."
            notify.notify("Your LinkedIn week is ready", msg + extra, open_app=True)
        else:
            notify.notify("Your LinkedIn week is scheduled", msg, open_app=True)
    return msg
