"""Command line. Run `python main.py help` for the list of commands."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import shutil
import sys
from datetime import date, datetime

from . import __version__, core, learn, linkedin, paths, scheduler, store, timeutil, weekly, writer
from . import config as config_mod
from .config import load_config, load_env
from .progress import Progress

log = logging.getLogger("bot")

HELP = """
LinkedIn Ghostwriter - commands  (run from this folder:  python main.py <command>)

 THE APP (easiest)
   open                      Open the app in your browser (starts it in the background if needed).
   app                       Run the app in this window instead (shows errors; Ctrl+C stops it).

 SETUP
   setup                     First-time setup: prepares files and opens the setup screens in the app.
   import-linkedin ZIP       Learn your profile + writing style from your LinkedIn data export ZIP.
   analyze-profile           Rebuild your profile and voice guide from memory/past_posts.
   auth                      Connect your LinkedIn account (opens the browser). Redo every ~60 days.
   doctor                    Check everything: Python, .env, AI writer, LinkedIn login, automation.
   install-schedule          Turn on full automation: posts every 10 min check, app starts at login, desktop shortcut.
   remove-schedule           Turn automation off.

 WEEKLY FLOW
   week                      Research + write the next 7 days of posts now (normally runs Saturday 6 PM).
   improve                   Analyse recent post results and refresh next week's writing rules.
   festival YYYY-MM-DD       Write the configured special-day post for that date.
   status                    What's scheduled, what's waiting for approval, login days left.
   show [ID]                 Print a queued post.
   approve [ID|all]          Approve a post (or all waiting posts).
   reject ID [--reason ".."] Delete a queued post (the bot learns to avoid similar ones).
   write [--brief ".."]      Write one post for the next free slot (research -> write -> editor checklist).
                             [--topic ..] [--date YYYY-MM-DD] [--pillar trend|funny|educational|motivational]
                             [--genre <genre key from Settings>] [--carousel auto|yes|no]
   publish [ID] [--yes]      Publish a queued post right now. --dry-run to test without posting.
   post-now [--topic ".."]   Write + publish immediately (asks first unless --yes).

 LEARNING
   stats                     Type in impressions/reactions/comments for recent posts.
   learn                     Rewrite memory/learnings.md from your numbers now.
   history [-n 10]           Recent published posts.

 AUTOMATION (used by the scheduler / Claude Code)
   tick                      Do whatever is due right now.
   fix-schedule              Repair queued dates so posts use the earliest free days.
   save-draft --file F --topic ".." [--pillar P] [--date D]   Queue a post written elsewhere.
"""


def cmd_setup(cfg, a):
    paths.ensure_dirs(); load_env()
    if not paths.ENV_FILE.exists() and (paths.ROOT / ".env.example").exists():
        shutil.copy2(paths.ROOT / ".env.example", paths.ENV_FILE)
    install_claude_files()
    say("Setup files are ready. Open the app and follow Step 1: Connect your AI writer.")
    cmd_open(cfg, a)


def cmd_import_linkedin(cfg, a):
    """Read a LinkedIn data export ZIP locally, then build the profile + voice guide from it."""
    from . import profile_import
    parsed = profile_import.parse_linkedin_zip(a.zip)
    paths.PAST_POSTS.mkdir(parents=True, exist_ok=True)
    for i, post in enumerate(parsed["posts"][:200], 1):
        (paths.PAST_POSTS / f"{i:03d}.txt").write_text(post["text"], encoding="utf-8")
    (paths.DATA / "linkedin_profile.json").write_text(json.dumps(parsed["profile"], ensure_ascii=False, indent=2), encoding="utf-8")
    say(f"Imported {len(parsed['posts'])} of your posts (kept on this computer).")
    cmd_analyze_profile(cfg, a)


def cmd_analyze_profile(cfg, a):
    """Build niche, audience, voice guide, topics and stories from the imported posts and save them."""
    from . import profile_import
    posts = [x["text"] for x in store.past_post_texts()]
    prof = {}
    try:
        prof = json.loads((paths.DATA / "linkedin_profile.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if not posts and not prof:
        raise RuntimeError("No posts found. Run: python main.py import-linkedin <your LinkedIn data ZIP>  (or use Step 3 in the app).")
    text = json.dumps(prof, ensure_ascii=False) + "\n\nPAST POSTS (newest first):\n\n" + "\n\n---\n\n".join(posts[:30])
    say("Analyzing your profile and writing style (about a minute)...")
    pillars = list((cfg["content"].get("all_pillars") or {}).keys())
    raw, engine = writer.generate(profile_import.analysis_prompt(text, pillars), cfg, schema=profile_import.ANALYSIS_SCHEMA, research=False)
    r = profile_import.clean_analysis(raw)
    if not r.get("name") and prof.get("name"):
        r["name"] = prof["name"]
    changes = {"profile": {k: r[k] for k in ("name", "handle", "niche", "audience", "about_me", "language", "country", "avoid") if r.get(k)},
               "pillar_counts": profile_import.clean_pillars(r.get("pillar_counts"), pillars)}
    genres = profile_import.clean_genres(r.get("genres"))
    if genres:
        changes["genres"] = genres
    config_mod.save_user_settings(changes)
    paths.ARCHIVE.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for target, content in ((paths.VOICE_FILE, profile_import.voice_file(r["voice_guide"], posts)),
                            (paths.STORIES_FILE, profile_import.stories_file(r["stories"]))):
        if target.exists():
            shutil.copy2(target, paths.ARCHIVE / f"{target.stem}-{stamp}{target.suffix}")
        target.write_text(content, encoding="utf-8")
    say(f"\nSaved (writer: {engine}).\n  Niche: {r.get('niche')}\n  Audience: {r.get('audience')}\n  Language: {r.get('language')}")
    say("  Topics: " + ", ".join(g["name"] for g in genres.values()))
    say("Edit any of it in the app: Settings -> My profile, or memory/voice_samples.md and memory/my_stories.md.")


def install_claude_files() -> None:
    """Copy Claude Code slash commands + permissions from claude_setup/ into .claude/ (new or updated files)."""
    src, dst = paths.ROOT / "claude_setup", paths.ROOT / ".claude"
    if not src.exists():
        return
    try:
        for f in src.rglob("*"):
            if f.is_file():
                target = dst / f.relative_to(src)
                if not target.exists() or f.stat().st_mtime > target.stat().st_mtime + 1:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, target)
    except OSError:
        pass


def setup_logging(verbose: bool = False) -> None:
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = logging.handlers.RotatingFileHandler(paths.LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(logging.Formatter("  %(message)s"))
        sh.setLevel(logging.DEBUG if verbose else logging.INFO)
        root.addHandler(sh)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _fix_console() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            if s is not None and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def say(msg: str = "") -> None:
    if sys.stdout is not None:
        print(msg)


def _confirm(question: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    return input(f"{question} [y/N]: ").strip().lower() in ("y", "yes", "haan", "ha", "han")


def _show(d: store.Draft) -> None:
    m = d.meta
    say(f"\n=== {d.id}  [{d.status}] ===")
    say(f"Goes live : {m.get('scheduled_for', '?')}")
    say(f"Type      : {m.get('pillar')} / {m.get('genre', '-')} | format: {m.get('format')} | hook: {m.get('hook_type')}")
    rv = m.get("review") or {}
    if rv:
        say(f"Editor    : {rv.get('overall')}/10, {rv.get('verdict')}")
    say(f"Topic     : {m.get('topic')}")
    say(f"Length    : {len(d.text)} chars | self-score: {m.get('self_score', '-')}")
    if m.get("carousel_pdf"):
        say(f"Carousel  : {m['carousel_pdf']}")
    if m.get("quality_issues"):
        say("Notes     : " + "; ".join(m["quality_issues"]))
    say(f"File      : {d.path}")
    say("-" * 60 + f"\n{d.text}\n" + "-" * 60)


# ---------------------------------------------------------------- commands


def cmd_app(cfg, a):
    from . import webapp
    webapp.serve(open_browser=not a.no_browser, startup=a.startup)


def cmd_open(cfg, a):
    """Open the app in the browser: starts it in the background first if needed (no window to keep open)."""
    import webbrowser
    from . import appctl
    port = appctl.port_of(cfg)
    url = f"http://127.0.0.1:{port}/"
    mine = appctl.code_version()
    info = appctl.ping(port)
    if info and not info.get("old") and info.get("code") == mine:
        webbrowser.open(url)
        say(f"Opened {url}")
        return
    if info and not info.get("old"):
        say("Updating the running app to the new version...")
        try:
            appctl.post(port, "/api/restart")
        except Exception:  # noqa: BLE001 - busy with a job: it updates itself afterwards
            pass
        appctl.wait_for(port, mine, 60)
        webbrowser.open(url)
        say(f"Opened {url}")
        return
    if info and info.get("old"):
        say("An older copy of the app is still running in the background - closing it...")
        n = appctl.stop_old_copies(port)
        say(f"Closed {n} old copy(ies).")
    elif appctl.listening_pids(port):
        appctl.stop_old_copies(port)  # stuck copy
    say("Starting LinkedIn Ghostwriter in the background...")
    appctl.start_background(quiet=True, port=port)
    if not appctl.wait_for(port, mine, 90):
        from . import notify
        notify.notify("LinkedIn Ghostwriter could not start", f"Details are in {paths.LOG_FILE}. Try start_app.bat in the folder.", open_app=False)
        raise RuntimeError(f"The app did not start. Details are in {paths.LOG_FILE}. "
                           "You can also run:  python main.py app   to see any error.")
    webbrowser.open(url)
    say(f"Opened {url}\nIt keeps running in the background (and starts by itself when you log in). You can close this window.")


def cmd_auth(cfg, a):
    tok = linkedin.run_auth_flow()
    say(f"\nConnected. Login valid for {tok.days_left():.0f} days. Saved to {paths.TOKEN_FILE}")
    if tok.person_urn:
        say(f"Posting as {tok.person_urn}")


def cmd_doctor(cfg, a):
    ok = True
    from .config import CLIENT_ID_KEYS, CLIENT_SECRET_KEYS, env
    from . import carousel
    say(f"LinkedIn Ghostwriter {__version__}  |  folder: {paths.ROOT}")
    say(f"[ok] Python {sys.version.split()[0]}")
    ap = cfg["approval"]
    say(f"[ok] Posting days: {', '.join(timeutil.post_days(cfg))}  |  weekly batch: {cfg['week']['generate_on']}")
    say(f"[ok] Approval: {'ask me' if ap['ask_me'] else 'off'}"
        + (f", auto-post if no reply: {'yes' if ap['auto_post_if_no_reply'] else 'no'}" if ap["ask_me"] else ""))
    say("[ok] .env found" if paths.ENV_FILE.exists() else "[..] .env missing - copy .env.example to .env (needed to connect LinkedIn)")
    if not (env(*CLIENT_ID_KEYS) and env(*CLIENT_SECRET_KEYS)):
        say("[..] LinkedIn client id/secret not in .env (only needed to connect/renew LinkedIn)")
    tok = linkedin.load_token()
    if not tok:
        say("[!!] LinkedIn not connected - run: python main.py auth  (or use Connect LinkedIn in the app)"); ok = False
    else:
        left = tok.days_left()
        live = linkedin.check_token(tok)
        days = f"{left:.0f} days left" if left is not None else "expiry unknown (old token file)"
        if live.get("ok"):
            say(f"[ok] LinkedIn login works ({days}){' - ' + live['name'] if live.get('name') else ''}")
        else:
            say(f"[!!] LinkedIn login problem: {live.get('error')} - run: python main.py auth"); ok = False
    chosen, why = writer.selected_engine(cfg)
    say(f"[ok] Writer engine: {chosen} — {why}" if chosen else f"[!!] Writer engine: {why}")
    if not chosen: ok = False
    say("[ok] Carousels: ready (Poppins font, themes)" if carousel.available() else "[..] Carousels off - run: pip install fpdf2")
    say("[ok] Cover photos: Pexels key found" if env("PEXELS_API_KEY") else "[..] Cover photos: add PEXELS_API_KEY to .env (optional)")
    say(f"[ok] Weekly limit: {core.week_cap(cfg)} posts  |  this week so far: {core.published_in_week(timeutil.now(cfg).date())}")
    say(f"[..] Automation (every 10 min): {scheduler.windows_task_status()}")
    import os as _os
    if _os.name == "nt":
        say(f"[..] Starts at login: {'yes' if scheduler.autostart_on() else 'no - run: python main.py install-schedule'}")
    from . import appctl
    info = appctl.ping(appctl.port_of(cfg))
    say("[ok] App: running (current version)" if info and info.get("code") == appctl.code_version()
        else "[..] App: an OLDER copy is running - run: python main.py open" if info
        else "[..] App: not running - run: python main.py open")
    chosen, why = writer.selected_engine(cfg)
    say(f"[ok] Next batch: {timeutil.pretty(timeutil.next_batch_time(cfg, timeutil.now(cfg)))} {timeutil.label(cfg)}")
    say("\nAll good." if ok else "\nFix the [!!] items above.")


def cmd_status(cfg, a):
    store.sync_tracker()
    now = timeutil.now(cfg)
    say(f"Now: {timeutil.pretty(now)}  |  next weekly batch: {timeutil.pretty(timeutil.next_batch_time(cfg, now))}")
    tok = linkedin.load_token()
    left = tok.days_left() if tok else None
    say(f"LinkedIn: {'not connected' if not tok else (f'{left:.0f} days left' if left is not None else 'connected')}")
    done_dates = {p.get("date") for p in store.load_history()}
    say("\nNext 7 posting slots:")
    for s in timeutil.next_slots(cfg, now, n=7):
        d = store.draft_for_date(s.date().isoformat())
        note = "already published" if s.date().isoformat() in done_dates else (f"[{d.status}] {d.meta.get('topic', '')}" if d else "(empty)")
        say(f"  {timeutil.pretty(s):<24} {note}")
    hist = store.load_history()
    say(f"\nPublished so far: {len(hist)}")
    for p in hist[-3:]:
        say(f"  {p.get('date')}  {p.get('topic', '')}  {p.get('url', '')}")
    st = store.load_state()
    if st.get("last_tick"):
        say(f"\nLast automatic check: {st['last_tick']}")


def cmd_week(cfg, a):
    with store.RunLock() as lock:
        if not lock.acquired:
            say("Another job is running. Try again in a few minutes."); return
        say(weekly.run_week(cfg, progress=Progress("week", "Writing next week's posts (command line)")))
    say("Review them in the app:  python main.py app")


def cmd_write(cfg, a):
    d = core.create_draft(cfg, for_date=date.fromisoformat(a.date) if a.date else None,
                          topic=a.topic, pillar=a.pillar, fmt=a.format, genre=a.genre, brief=a.brief,
                          carousel={"yes": True, "no": False}.get(a.carousel or "auto"))
    _show(d)
    if d.status == "needs_attention":
        say("The quality check found blocking problems - fix the text in the app or the file.")
    else:
        say("Queued. Review it in the app (python main.py app) or with: python main.py approve")


def cmd_save_draft(cfg, a):
    text = open(a.file, encoding="utf-8").read() if a.file != "-" else sys.stdin.read()
    d, issues = core.save_manual_draft(
        cfg, text, topic=a.topic, pillar=a.pillar, fmt=a.format, hook=a.hook,
        for_date=date.fromisoformat(a.date) if a.date else None, sources=a.source or [],
    )
    out = {"id": d.id, "status": d.status, "file": str(d.path), "chars": len(d.text),
           "scheduled_for": d.meta["scheduled_for"], "issues": [str(i) for i in issues]}
    say(json.dumps(out, indent=2, ensure_ascii=False) if a.json else "\n".join(f"{k}: {v}" for k, v in out.items()))


def cmd_show(cfg, a):
    d = store.find_draft(a.id)
    if not d:
        say("Nothing in the queue."); return
    _show(d)


def cmd_approve(cfg, a):
    targets = store.list_drafts(("pending",)) if (a.id or "").lower() == "all" else [store.find_draft(a.id)]
    targets = [t for t in targets if t]
    if not targets:
        say("Nothing waiting for approval."); return
    for d in targets:
        try:
            core.approve(cfg, d)
            say(f"Approved {d.id} - goes live {d.meta.get('scheduled_for')}")
        except RuntimeError as e:
            say(f"Skipped {d.id}: {e}")


def cmd_reject(cfg, a):
    d = store.find_draft(a.id)
    if not d or not a.id:
        say("Give the id or date of the post to reject (see: python main.py status)."); return
    core.reject(d, a.reason or "")
    say(f"Rejected and deleted {d.id}.")


def cmd_publish(cfg, a):
    d = store.find_draft(a.id)
    if not d:
        say("Nothing in the queue. Write one first:  python main.py write"); return
    _show(d)
    if not a.dry_run and not a.yes and not _confirm("Publish this to LinkedIn now?"):
        say("Not published. (Use --yes to skip this question.)"); return
    res = core.publish_draft(cfg, d, dry_run=a.dry_run, force=a.force)
    if a.dry_run:
        say("DRY RUN - this is what would be sent:\n" + json.dumps(res.get("payload"), indent=2, ensure_ascii=False))
    else:
        say(f"Published: {res['url']}  (via {res['api']}, version {res['version']}) {res.get('note', '')}")


def cmd_post_now(cfg, a):
    d = core.create_draft(cfg, for_date=timeutil.now(cfg).date(), topic=a.topic, pillar=a.pillar)
    a.id = d.id
    cmd_publish(cfg, a)


def cmd_tick(cfg, a):
    import os
    if not a.dry_run and (os.name == "nt" or os.environ.get("LI_BOT_WATCHDOG")):
        from . import appctl
        for step in (scheduler.upgrade_install, appctl.watchdog):
            try:
                msg = step(cfg)
                if msg:
                    say(msg)
            except Exception:  # noqa: BLE001 - never block posting
                log.exception("%s failed", getattr(step, "__name__", "step"))
    say(scheduler.tick(cfg, dry_run=a.dry_run))


def cmd_stats(cfg, a):
    store.sync_tracker()
    hist = store.load_history()
    if a.id:
        for p in hist:
            if p.get("id") == a.id or p.get("date") == a.id:
                m = p.setdefault("metrics", {})
                for k in ("impressions", "reactions", "comments", "reposts"):
                    v = getattr(a, k)
                    if v is not None:
                        m[k] = v
                m["logged_at"] = timeutil.now(cfg).isoformat(timespec="seconds")
                store.save_history(hist)
                store.sync_tracker()
                say(f"Saved numbers for {p['id']}: {m}")
                return
        say(f"No published post matches '{a.id}'."); return
    if not sys.stdin or not sys.stdin.isatty():
        say("Use flags, e.g.: python main.py stats --id 2026-10-28 --impressions 1200 --reactions 35 --comments 9 --reposts 2")
        return
    todo = [p for p in hist[-12:] if not (p.get("metrics") or {}).get("impressions")]
    if not todo:
        say("All recent posts have numbers."); return
    say("Open each post on LinkedIn -> 'View analytics'. Press Enter to skip a field.\n")
    for p in todo:
        say(f"{p['date']}  {p.get('topic', '')}\n  {p.get('url', '')}")
        m = p.setdefault("metrics", {})
        for k in ("impressions", "reactions", "comments", "reposts"):
            v = input(f"  {k}: ").strip().replace(",", "")
            if v.isdigit():
                m[k] = int(v)
        m["logged_at"] = timeutil.now(cfg).isoformat(timespec="seconds")
        store.save_history(hist)
    store.sync_tracker()
    say("Saved. The weekly batch will learn from these numbers.")


def cmd_learn(cfg, a):
    say(learn.run_weekly_review(cfg))


def cmd_improve(cfg, a):
    from . import improve
    say(improve.run_weekly(cfg))


def cmd_festival(cfg, a):
    from . import special_days
    day = date.fromisoformat(a.date)
    matches = [x for x in special_days.upcoming(cfg, day, 1) if x.get("date") == a.date]
    if not matches:
        say(f"No special day is configured for {a.date}."); return
    item = matches[0]
    old = store.draft_for_date(day.isoformat())
    if old and old.meta.get("pillar") != "festival":
        when = core.reschedule(cfg, old)
        if not when:
            say("That day already has a post and there is no free day to move it to."); return
        say(f"Moved \"{old.meta.get('topic')}\" to {when} to make room for {item.get('name')}.")
    d = core.create_draft(cfg, for_date=day, pillar="festival", image=True, brief=special_days.brief_for(item))
    _show(d)


def cmd_history(cfg, a):
    store.sync_tracker()
    for p in store.load_history()[-a.n:]:
        m = p.get("metrics") or {}
        nums = f"{m.get('impressions', '-')} imp, {m.get('reactions', '-')} react, {m.get('comments', '-')} com" if m else "no numbers yet"
        say(f"{p.get('date')}  [{p.get('pillar')}/{p.get('format')}]  {p.get('topic')}\n   {nums}  {p.get('url', '')}")


def cmd_install(cfg, a):
    say(scheduler.install_windows_task())
    say(f"Weekly batch: {timeutil.pretty(timeutil.next_batch_time(cfg, timeutil.now(cfg)))} {timeutil.label(cfg)}. "
        f"Open the app any time at http://localhost:{cfg['app'].get('port', 8787)}")
    say("Keep the PC on and logged in around posting times. Missed? It still posts up to "
        f"{cfg['week']['max_late_minutes']} minutes late, otherwise skips that day.")


def cmd_remove(cfg, a):
    say(scheduler.remove_windows_task())


def cmd_fix_schedule(cfg, a):
    moved = core.fix_schedule(cfg)
    say("Schedule repaired." if not moved else "Moved posts:\n" + "\n".join("  " + x for x in moved))


# ---------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="main.py", add_help=False)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    for name in ("help", "auth", "doctor", "status", "week", "learn", "improve", "install-schedule", "remove-schedule", "fix-schedule", "setup", "analyze-profile"):
        sub.add_parser(name)
    s = sub.add_parser("import-linkedin"); s.add_argument("zip")
    s = sub.add_parser("festival"); s.add_argument("date")
    s = sub.add_parser("app"); s.add_argument("--no-browser", action="store_true"); s.add_argument("--startup", action="store_true")
    sub.add_parser("open")
    s = sub.add_parser("write")
    s.add_argument("--topic"); s.add_argument("--date"); s.add_argument("--pillar"); s.add_argument("--format")
    s.add_argument("--genre"); s.add_argument("--brief"); s.add_argument("--carousel", choices=["auto", "yes", "no"])
    s = sub.add_parser("save-draft")
    s.add_argument("--file", required=True); s.add_argument("--topic", required=True); s.add_argument("--pillar")
    s.add_argument("--format"); s.add_argument("--hook"); s.add_argument("--date"); s.add_argument("--source", action="append")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("show"); s.add_argument("id", nargs="?")
    s = sub.add_parser("approve"); s.add_argument("id", nargs="?")
    s = sub.add_parser("reject"); s.add_argument("id", nargs="?"); s.add_argument("--reason")
    for name in ("publish", "post-now"):
        s = sub.add_parser(name)
        if name == "publish":
            s.add_argument("id", nargs="?")
        else:
            s.add_argument("--topic"); s.add_argument("--pillar")
        s.add_argument("--yes", "-y", action="store_true"); s.add_argument("--dry-run", action="store_true")
        s.add_argument("--force", action="store_true")
    s = sub.add_parser("tick"); s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("stats"); s.add_argument("--id")
    for k in ("impressions", "reactions", "comments", "reposts"):
        s.add_argument(f"--{k}", type=int)
    s = sub.add_parser("history"); s.add_argument("-n", type=int, default=10)
    return p


COMMANDS = {
    "app": cmd_app, "open": cmd_open, "auth": cmd_auth, "doctor": cmd_doctor, "status": cmd_status, "week": cmd_week,
    "write": cmd_write, "save-draft": cmd_save_draft, "show": cmd_show, "approve": cmd_approve, "reject": cmd_reject,
    "publish": cmd_publish, "post-now": cmd_post_now, "tick": cmd_tick, "stats": cmd_stats, "learn": cmd_learn,
    "history": cmd_history, "improve": cmd_improve, "festival": cmd_festival,
    "install-schedule": cmd_install, "remove-schedule": cmd_remove, "fix-schedule": cmd_fix_schedule,
    "setup": cmd_setup, "import-linkedin": cmd_import_linkedin, "analyze-profile": cmd_analyze_profile,
}


def main(argv: list[str] | None = None) -> int:
    _fix_console()
    args = build_parser().parse_args(argv)
    if not args.cmd or args.cmd == "help":
        say(HELP); return 0
    paths.ensure_dirs()
    install_claude_files()
    load_env()
    setup_logging(args.verbose)
    cfg = load_config()
    try:
        from . import notify
        notify.set_app_url(int(cfg["app"].get("port", 8787)))
        COMMANDS[args.cmd](cfg, args)
        return 0
    except (linkedin.LinkedInError, writer.WriterError, RuntimeError, FileNotFoundError, ValueError) as e:
        log.error("%s", e)
        say(f"\nError: {e}")
        return 1
    except KeyboardInterrupt:
        say("\nStopped.")
        return 130
    except Exception as e:  # noqa: BLE001 - unexpected: keep the full trace in logs/bot.log
        log.exception("Unexpected error in '%s'", args.cmd)
        say(f"\nUnexpected error: {e}\nDetails are in {paths.LOG_FILE}")
        return 1
