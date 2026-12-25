"""The local app: http://localhost:8787 - a tiny server (Python standard library only) + one HTML page."""
from __future__ import annotations

import base64
import json
import zipfile
import logging
import mimetypes
import os
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from . import config as config_mod
from . import ideas as ideas_mod, taste
from . import carousel as carousel_mod
from . import __version__, appctl, core, learn, linkedin, notify, paths, progress, scheduler, store, timeutil, weekly, writer
from .progress import Progress
from . import profile_import


def ai_image_mod():
    """Lazy import: google-genai is heavy and only needed for image work."""
    from . import ai_image
    return ai_image

log = logging.getLogger("bot.app")

_job_lock = threading.Lock()
_health_cache: dict = {"t": 0, "data": {}}
_stop = threading.Event()
# what this running copy is: version, when it started, what its built-in engine did last
APP: dict = {"code": "", "started": "", "pid": os.getpid(), "restart": False, "httpd": None, "index": b"",
             "engine_last": None, "engine_msg": "", "update_waiting": False}


# ---------------------------------------------------------------- background jobs (one at a time)


def run_job(kind: str, title: str, fn) -> tuple[bool, str]:
    """Start fn(progress) in the background. Returns (started, message)."""
    if not _job_lock.acquire(blocking=False):
        return False, "Another job is running. Wait for it to finish."

    def worker():
        lock = store.RunLock()
        prog = Progress(kind, title)
        try:
            with lock:
                if not lock.acquired:
                    prog.done(False, "The scheduler is busy right now. Try again in a minute.")
                    return
                result = fn(prog)
                if prog.data.get("running"):
                    prog.done(True, result or "Done.")
        except Exception as e:  # noqa: BLE001 - shown to the user in the app
            log.exception("Job %s failed", kind)
            prog.done(False, f"Failed: {e}")
        finally:
            _job_lock.release()

    threading.Thread(target=worker, daemon=True).start()
    return True, "Started."


# ---------------------------------------------------------------- data for the page


def _health(cfg: dict) -> dict:
    if time.time() - _health_cache["t"] < 60 and _health_cache["data"]:
        h = dict(_health_cache["data"])
    else:
        tok = linkedin.load_token()
        cli = writer.find_claude_cli(cfg)
        tasks = scheduler.task_info() if os.name == "nt" else {}
        h = {
            "linkedin": {"connected": bool(tok), "days_left": tok.days_left() if tok else None},
            "claude": {"found": bool(cli), "api_fallback": bool(config_mod.env("ANTHROPIC_API_KEY"))},
            "writer": dict(zip(("engine", "why"), writer.selected_engine(cfg))),
            "automation": scheduler.windows_task_status() if os.name == "nt" else "not Windows",
            "autostart": (scheduler.autostart_on() if os.name == "nt" else None),
            "tasks": tasks,
        }
        _health_cache.update(t=time.time(), data=h)
    st = store.load_state()
    now = timeutil.now(cfg)
    h["last_check"] = st.get("last_tick")
    h["engine"] = {"running": True, "every": int(cfg["app"].get("engine_every_seconds", 60)),
                   "last": APP["engine_last"], "started": APP["started"], "update_waiting": APP["update_waiting"]}
    h["next_batch"] = timeutil.pretty(timeutil.next_batch_time(cfg, now))
    h["next_post"] = ""
    for d in sorted(store.list_drafts(("pending", "approved")), key=lambda d: d.meta.get("scheduled_for", "")):
        try:
            when = datetime.fromisoformat(d.meta.get("scheduled_for", ""))
        except ValueError:
            continue
        if when >= now:
            h["next_post"] = timeutil.pretty(when)
            break
    return h


def _pname(cfg: dict, key: str | None) -> str:
    k = config_mod.canon_pillar(key)
    return cfg["content"]["all_pillars"].get(k or "", {}).get("name", key or "")


def _gname(cfg: dict, key: str | None) -> str:
    return (cfg["content"].get("all_genres") or {}).get(key or "", {}).get("name", key or "")


def _file_url(rel: str) -> str:
    rel = (rel or "").replace("\\", "/")
    return "/files/" + rel.split("posts/", 1)[-1] if rel else ""


def _draft_json(cfg: dict, d: store.Draft) -> dict:
    m = d.meta
    slot = m.get("scheduled_for", "")
    try:
        when = timeutil.pretty(datetime.fromisoformat(slot))
    except ValueError:
        when = d.date
    rev = m.get("review") or {}
    return {
        "id": d.id, "status": d.status, "date": d.date, "when": when, "scheduled_for": slot,
        "weekday": timeutil.DAYS[date.fromisoformat(d.date).weekday()] if d.date else "",
        "pillar": m.get("pillar"), "pillar_name": _pname(cfg, m.get("pillar")),
        "genre": m.get("genre", ""), "genre_name": _gname(cfg, m.get("genre")),
        "format": m.get("format"), "topic": m.get("topic", ""), "angle": m.get("angle", ""),
        "why_now": m.get("why_now", ""), "sources": m.get("sources") or [], "text": d.text, "chars": len(d.text),
        "issues": m.get("quality_issues") or [], "hook_alternatives": m.get("hook_alternatives") or [],
        "self_score": m.get("self_score"), "carousel": m.get("carousel"),
        "carousel_pdf": _file_url(m.get("carousel_pdf", "")),
        "carousel_previews": [_file_url(x) for x in (m.get("carousel_previews") or [])],
        "image": m.get("image"), "image_url": _file_url(m.get("image_path", "")),
        "media": m.get("media", "carousel" if m.get("carousel") else "image" if m.get("image") else "text"),
        "idea_id": m.get("idea_id"), "idea_part": m.get("idea_part"), "idea_count": m.get("idea_count"),
        "series_title": m.get("series_title"), "image_engine": m.get("image_engine"), "image_error": m.get("image_error"),
        "owner_vote": m.get("owner_vote"), "image_vote": m.get("image_vote"), "second_opinion": m.get("second_opinion") or {},
        "review": {"overall": rev.get("overall"), "verdict": rev.get("verdict"), "strengths": rev.get("strengths", ""),
                   "must_fix": rev.get("must_fix") or [], "scores": rev.get("scores") or {}, "rounds": rev.get("rounds")},
        "brief": m.get("brief", ""), "note": m.get("note", ""),
    }


def state_json(cfg: dict) -> dict:
    ideas_mod.sync_status()
    now = timeutil.now(cfg)
    drafts = sorted(store.list_drafts(), key=lambda d: (d.date, d.id))
    hist = store.load_history()
    published = []
    for p in reversed(hist[-40:]):
        m = p.get("metrics") or {}
        published.append({
            "id": p.get("id"), "date": p.get("date"), "topic": p.get("topic"), "pillar": p.get("pillar"),
            "pillar_name": _pname(cfg, p.get("pillar")), "genre_name": _gname(cfg, p.get("genre")),
            "url": p.get("url"), "text": p.get("text", ""), "metrics": m, "carousel": bool(p.get("has_carousel")),
            "published_at": p.get("published_at"), "rate": learn.engagement(p),
            "has_image": bool(p.get("has_image")),
            "image_url": _file_url(p.get("image_path", "")) if p.get("image_path") and (paths.ROOT / p.get("image_path", "")).exists() else "",
            "owner_vote": p.get("owner_vote"),
        })
    stats = learn.compute_stats(hist)
    open_slots = [{"date": s.date().isoformat(), "label": timeutil.pretty(s)} for s in weekly.open_slots(cfg, now, days=14)]
    upcoming = [{"date": s.date().isoformat(), "label": timeutil.pretty(s),
                 "draft": next((d.id for d in drafts if d.date == s.date().isoformat()), None)}
                for s in timeutil.next_slots(cfg, now, n=7)]
    idea_list = ideas_mod.list_ideas()
    draft_dates = {d.id: d.date for d in store.list_drafts()}
    for idea in idea_list:
        for part in idea.get("parts", []):
            part["date"] = draft_dates.get(part.get("draft_id", ""), next((p.get("date") for p in hist if p.get("id") == part.get("draft_id")), ""))
    return {
        "setup": {"done": _setup_done(), "has_gemini_key": bool(config_mod.env("GEMINI_API_KEY", "GOOGLE_API_KEY")),
                  "has_anthropic_key": bool(config_mod.env("ANTHROPIC_API_KEY")),
                  "has_linkedin_app": bool(config_mod.env(*config_mod.CLIENT_ID_KEYS) and config_mod.env(*config_mod.CLIENT_SECRET_KEYS)),
                  "linkedin_connected": bool(linkedin.load_token()), "writer_engine": writer.selected_engine(cfg)[0],
                  "redirect_uri": config_mod.env(*config_mod.REDIRECT_KEYS, default=linkedin.DEFAULT_REDIRECT)},
        "app": {"id": appctl.APP_ID, "version": __version__, "code": APP["code"], "pid": APP["pid"], "started": APP["started"]},
        "now": timeutil.pretty(now),
        "health": _health(cfg),
        "approval": cfg["approval"],
        "queue": [_draft_json(cfg, d) for d in drafts],
        "published": published,
        "ideas": idea_list, "taste": {**taste.summary(), "profile": taste.PROFILE_FILE.read_text(encoding="utf-8") if taste.PROFILE_FILE.exists() else ""},
        "media_mix": cfg["content"].get("media_mix", {}),
        "learnings": paths.LEARNINGS_FILE.read_text(encoding="utf-8") if paths.LEARNINGS_FILE.exists() else "",
        "improvements": (paths.MEMORY / "improvements.md").read_text(encoding="utf-8") if (paths.MEMORY / "improvements.md").exists() else "",
        "stats": stats,
        "open_slots": open_slots,
        "upcoming": upcoming,
        "progress": progress.read(),
        "pillars": {k: {"name": v.get("name", k), "per_week": v.get("per_week", 1), "enabled": v.get("enabled", True)}
                    for k, v in cfg["content"]["all_pillars"].items()},
        "genres": {k: {"name": v.get("name", k), "enabled": v.get("enabled", True)}
                   for k, v in (cfg["content"].get("all_genres") or {}).items()},
        "week_status": {"cap": core.week_cap(cfg), "published": core.published_in_week(now.date()),
                        "queued_or_published": core.week_load(now.date())},
        "themes": {k: {"bg": v["bg"][0], "accent": v["accent"], "dark": v["dark"]} for k, v in carousel_mod.THEMES.items()},
        "settings": {"week": {k: cfg["week"][k] for k in ("generate_on", "post_days", "post_times", "time_variation_minutes", "catch_up_until")},
                     "approval": cfg["approval"], "carousels_per_week": cfg["content"].get("carousels_per_week", 1),
                     "carousel": cfg.get("carousel", {}), "media_mix": cfg["content"].get("media_mix", {}), "timezone": cfg.get("timezone", "Asia/Kolkata"), "profile": {k: cfg["profile"].get(k, "") for k in ("name", "handle", "niche", "audience", "about_me", "language", "country")},
                     "app": {k: cfg["app"].get(k) for k in ("autostart", "open_on_startup")},
                     "photos_ready": bool(config_mod.env("PEXELS_API_KEY"))},
    }


def _setup_file():
    return paths.DATA / "setup.json"


def _setup_done() -> bool:
    try: return json.loads(_setup_file().read_text(encoding="utf-8")).get("done") is True
    except (OSError, ValueError): return False


def _save_setup_done() -> None:
    paths.DATA.mkdir(parents=True, exist_ok=True)
    tmp = _setup_file().with_suffix(".tmp")
    tmp.write_text(json.dumps({"done": True}), encoding="utf-8")
    os.replace(tmp, _setup_file())


def _tail(path, n: int = 120) -> list[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.readlines()[-n:]
    except FileNotFoundError:
        return []


# ---------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "Ghostwriter/3"

    # -- plumbing
    def log_message(self, *a):
        pass

    def _host_ok(self) -> bool:
        raw = self.headers.get("Host", "").lower()
        try:
            u = urlparse("http://" + raw)
            return u.hostname in ("localhost", "127.0.0.1") and u.port == self.server.server_port
        except ValueError:
            return False

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin: return True
        try:
            u = urlparse(origin)
            h = urlparse("http://" + (self.headers.get("Host") or ""))
            return u.scheme == "http" and u.hostname == h.hostname and u.port == h.port
        except ValueError:
            return False

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200):
        self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            raise ValueError("Bad request.")
        if n > 280 * 1024 * 1024:  # a 200 MB ZIP is ~267 MB once base64-encoded
            raise ValueError("That upload is too large. Keep it under 200 MB.")
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    # -- GET
    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, APP["index"] or _load_index(), "text/html; charset=utf-8")
        if path == "/api/ping":
            return self._json({"app": appctl.APP_ID, "version": __version__, "code": APP["code"], "pid": APP["pid"],
                               "started": APP["started"], "busy": _job_lock.locked() or store.lock_busy()})
        if path == "/api/state":
            try:
                return self._json(state_json(load_cfg()))
            except Exception as e:  # noqa: BLE001 - the page shows this instead of hanging
                log.exception("state failed")
                return self._json({"ok": False, "error": f"The app hit an error while loading: {e}. Details are in Activity / logs/bot.log."}, 500)
        if path == "/api/progress":
            return self._json(progress.read())
        if path == "/api/activity":
            return self._json({"notifications": list(reversed(_tail(paths.NOTIFY_LOG, 60))),
                               "log": list(reversed(_tail(paths.LOG_FILE, 150)))})
        if path.startswith("/files/carousels/"):
            rel = unquote(path[len("/files/carousels/"):]).replace("\\", "/")
            f = (paths.CAROUSELS / rel).resolve()
            if paths.CAROUSELS.resolve() in f.parents and f.suffix.lower() in (".pdf", ".jpg", ".png") and f.exists():
                return self._send(200, f.read_bytes(), mimetypes.guess_type(str(f))[0] or "application/octet-stream")
        return self._send(404, b"not found", "text/plain")

    # -- POST (all actions)
    def do_POST(self):  # noqa: N802
        if not self._host_ok() or not self._origin_ok() or self.headers.get("X-Ghostwriter") != "1":
            return self._send(403, b"forbidden", "text/plain")
        path = urlparse(self.path).path.rstrip("/")
        try:
            body = self._body()
            cfg = load_cfg()
            return self._route(path, body, cfg)
        except (RuntimeError, ValueError, linkedin.LinkedInError, writer.WriterError) as e:
            msg = str(e)
            low = msg.lower()
            if "redirect_uri" in low or "redirect uri" in low: msg = "LinkedIn redirect URL does not match. Copy the exact URL shown in Step 2 into your app's Auth settings."
            elif "unauthorized_scope" in low or "invalid_scope" in low: msg = "LinkedIn needs both products. In your app's Products tab, request Share on LinkedIn and Sign In with LinkedIn using OpenID Connect."
            elif "invalid_client" in low or "client secret" in low: msg = "LinkedIn could not accept that Client ID or Secret. Copy both again from the app's Auth tab."
            return self._json({"ok": False, "error": msg}, 400)
        except Exception as e:  # noqa: BLE001
            log.exception("API error on %s", path)
            return self._json({"ok": False, "error": f"Unexpected error: {e}"}, 500)

    def _draft(self, did: str) -> store.Draft:
        d = store.find_draft(did)
        if not d or d.id != did:
            raise ValueError("That post is no longer in the queue. Refresh the page.")
        return d

    def _route(self, path: str, body: dict, cfg: dict):
        parts = path.split("/")
        # /api/posts/<id>/<action>
        if len(parts) == 5 and parts[1] == "api" and parts[2] == "posts":
            did, action = unquote(parts[3]), parts[4]
            d = self._draft(did)
            if action == "approve":
                issues = core.approve(cfg, d)
                return self._json({"ok": True, "message": "Approved. It goes live at its time.", "issues": [str(i) for i in issues]})
            if action == "save":
                issues = core.update_text(cfg, d, str(body.get("text", "")))
                return self._json({"ok": True, "message": "Saved.", "issues": [str(i) for i in issues], "chars": len(d.text)})
            if action == "unapprove":
                d.meta["status"] = "pending"
                d.save()
                return self._json({"ok": True, "message": "Moved back to waiting."})
            if action == "reject":
                core.reject(d, str(body.get("reason", "")))
                return self._json({"ok": True, "message": "Rejected and deleted. The bot will avoid similar topics."})
            if action == "regenerate":
                note = str(body.get("note", "")).strip() or None
                day = date.fromisoformat(d.date)
                pillar = d.meta.get("pillar")
                ok, msg = run_job("regenerate", f"Rewriting the {d.date} post",
                                  lambda prog: _regen(cfg, day, pillar, note, prog))
                return self._json({"ok": ok, "message": msg}, 200 if ok else 409)
            if action == "rerender":
                if not d.meta.get("carousel") and not d.meta.get("image"):
                    raise ValueError("This post has no carousel or image.")
                note = str(body.get("note", ""))[:500]
                img = d.meta.get("image")
                if img and not d.meta.get("carousel") and (cfg.get("images") or {}).get("style", "poster") == "poster" and (
                        not img.get("scene") or not ai_image_mod().is_poster(img) or (img.get("scene_auto") and note)):
                    # older posts (text card / heading-only cartoon) or an auto brief with a new owner note:
                    # write a fresh poster brief (prompts/image_sop.md). A poster written by the writer is kept as is.
                    try:
                        spec = ai_image_mod().poster_from_post(d.text, cfg, note, img)
                        for keep in ("alt_text", "style_notes"):
                            if img.get(keep) and not spec.get(keep):
                                spec[keep] = img[keep]
                        spec["scene_auto"] = True
                        d.meta["image"] = spec
                        d.meta["media"] = "image"
                        d.save()
                    except Exception as e:  # noqa: BLE001 - core.render_image retries the upgrade or uses the old spec
                        log.warning("Poster brief failed for %s: %s", d.id, e)
                if d.meta.get("image") and note:
                    d.meta["image"]["regen_note"] = note
                    taste.record("image", d.id, d.meta.get("topic", ""), -1, note, "image_regen", d.meta["image"].get("scene", ""))
                    d.save()
                ok, msg = run_job("rerender", "Redrawing the image", lambda prog: _rerender(cfg, d.id, prog))
                return self._json({"ok": ok, "message": msg}, 200 if ok else 409)
            if action == "publish":
                force = bool(body.get("force"))
                ok, msg = run_job("publish", f"Posting \"{d.meta.get('topic', '')}\" now",
                                  lambda prog: _publish_now(cfg, d.id, force, prog))
                return self._json({"ok": ok, "message": msg}, 200 if ok else 409)
            raise ValueError("Unknown action.")

        if path == "/api/approve-all":
            n, skipped = 0, 0
            for d in store.list_drafts(("pending",)):
                try:
                    core.approve(cfg, d)
                    n += 1
                except RuntimeError:
                    skipped += 1
            msg = f"Approved {n} post(s)." + (f" {skipped} need a fix first." if skipped else "")
            return self._json({"ok": True, "message": msg})

        if path == "/api/generate-week":
            ok, msg = run_job("week", "Writing next week's posts",
                              lambda prog: weekly.run_week(cfg, progress=prog, notify_when_done=False))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 409)

        if path == "/api/write-one":
            opts = {
                "topic": str(body.get("topic", "")).strip() or None,
                "brief": str(body.get("brief", "")).strip()[:6000] or None,
                "day": date.fromisoformat(body["date"]) if body.get("date") else None,
                "pillar": body.get("pillar") or None,
                "genre": body.get("genre") or None,
                "carousel": {"yes": True, "no": False}.get(str(body.get("carousel", "auto"))),
                "image": {"yes": True, "no": False}.get(str(body.get("image", "auto"))),
                "post_now": bool(body.get("post_now")),
            }
            if opts["post_now"] and core.published_in_week(timeutil.now(cfg).date()) >= core.week_cap(cfg):
                raise ValueError(f"You've already published {core.week_cap(cfg)} posts this week (the weekly limit).")
            ok, msg = run_job("write", "New post" + (" - going live when it passes the checklist" if opts["post_now"] else ""),
                              lambda prog: _write_one(cfg, prog, **opts))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 409)
        if path == "/api/metrics":
            hist = store.load_history()
            for p in hist:
                if p.get("id") == body.get("id"):
                    m = p.setdefault("metrics", {})
                    for k in store.METRIC_COLS:
                        v = store._to_int(body.get(k))
                        if v is not None:
                            m[k] = v
                    m["logged_at"] = datetime.now().isoformat(timespec="seconds")
                    store.save_history(hist)
                    store.sync_tracker()
                    return self._json({"ok": True, "message": "Numbers saved."})
            raise ValueError("Post not found.")

        if path == "/api/ideas":
            idea = ideas_mod.add_idea(str(body.get("title", "")).strip(), str(body.get("details", "")), body.get("count", 1),
                                      str(body.get("spread", "this_week")), str(body.get("media", "auto")))
            return self._json({"ok": True, "idea": idea})
        if path.startswith("/api/ideas/"):
            parts = path.split("/"); idea_id = unquote(parts[3]) if len(parts) > 3 else ""
            if len(parts) == 5 and parts[4] == "update":
                idea = ideas_mod.update_idea(idea_id, **body)
                return self._json({"ok": bool(idea), "idea": idea})
            if len(parts) == 5 and parts[4] == "delete":
                return self._json({"ok": ideas_mod.delete_idea(idea_id)})
            if len(parts) == 5 and parts[4] == "draft":
                if not any(x.get("id") == idea_id for x in ideas_mod.list_ideas()): raise ValueError("Idea not found.")
                ok, msg = run_job("idea", "Drafting your idea series", lambda prog: _draft_idea(cfg, idea_id, prog))
                return self._json({"ok": ok, "message": msg}, 200 if ok else 409)
        if path == "/api/feedback":
            did = str(body.get("id", "")); target = str(body.get("target", "post")); vote = int(body.get("vote", 0))
            if vote not in (-1, 0, 1): raise ValueError("Vote must be 1, 0 or -1.")
            d = store.find_draft(did); hist = store.load_history()
            post = next((p for p in hist if p.get("id") == did), None)
            if not d and not post: raise ValueError("Post not found.")
            snapshot = ((d.meta.get("image") or {}).get("scene", "") if d else (post.get("image") or {}).get("scene", "")) if target == "image" else (d.text if d else post.get("text", ""))
            field = "image_vote" if target == "image" else "owner_vote"
            if vote == 0:
                taste.unvote(target, did)
                if d: d.meta.pop(field, None); d.save()
                else: post.pop(field, None); store.save_history(hist)
                return self._json({"ok": True, "message": "Vote removed."})
            event = taste.record(target, did, d.meta.get("topic", "") if d else post.get("topic", ""), vote, body.get("note", ""), "vote", snapshot)
            if d: d.meta[field] = vote; d.save()
            else: post[field] = vote; store.save_history(hist)
            return self._json({"ok": True, "event": event})

        if path == "/api/settings":
            changes: dict = {}
            if "approval" in body:
                a = body["approval"]
                changes["approval"] = {"ask_me": bool(a.get("ask_me")), "auto_post_if_no_reply": bool(a.get("auto_post_if_no_reply")),
                                       "remind_hours_before": max(0, min(24, float(a.get("remind_hours_before", 3))))}
            if "week" in body:
                w = body["week"]
                days = [x for x in w.get("post_days", []) if x in timeutil.DAYS]
                times = {k: v for k, v in (w.get("post_times") or {}).items() if k in timeutil.DAYS and _valid_time(v)}
                gen = str(w.get("generate_on", "Sat 18:00"))
                if not days:
                    raise ValueError("Pick at least one posting day.")
                if len(gen.split()) != 2 or gen.split()[0] not in timeutil.DAYS or not _valid_time(gen.split()[1]):
                    raise ValueError("Weekly batch time should look like 'Sat 18:00'.")
                catch = str(w.get("catch_up_until", cfg["week"].get("catch_up_until", "21:30")))
                if not _valid_time(catch): raise ValueError("Catch-up time should look like 21:30.")
                changes["week"] = {"post_days": days, "post_times": times, "generate_on": gen, "catch_up_until": catch}
            if "pillar_counts" in body:
                changes["pillar_counts"] = {k: max(0, min(7, int(v))) for k, v in body["pillar_counts"].items()}
            if "pillar_enabled" in body:
                changes["pillar_enabled"] = {k: bool(v) for k, v in body["pillar_enabled"].items()}
            if "carousels_per_week" in body:
                changes["content"] = {"carousels_per_week": max(0, min(3, int(body["carousels_per_week"])))}
            if "media_mix" in body:
                mix = body.get("media_mix") or {}
                changes["content"] = {**changes.get("content", {}), "media_mix": {k: max(0, min(5, int(mix.get(k, 0)))) for k in ("image", "text", "carousel")}}
            if "genre_enabled" in body:
                changes["genre_enabled"] = {k: bool(v) for k, v in body["genre_enabled"].items()}
            if "carousel" in body:
                c = body["carousel"]
                theme = c.get("theme", "auto")
                changes["carousel"] = {"theme": theme if theme in carousel_mod.THEMES or theme == "auto" else "auto",
                                       "photos": bool(c.get("photos", True))}
            if "profile" in body:
                changes["profile"] = {k: str(body["profile"].get(k, ""))[:8000] for k in ("name", "handle", "niche", "audience", "about_me", "language", "country")}
            if "timezone" in body:
                from zoneinfo import ZoneInfo
                zone = str(body["timezone"]).strip()
                try: ZoneInfo(zone)
                except Exception as e: raise ValueError("Enter a valid time zone, such as America/New_York.") from e
                changes["timezone"] = zone
            if "app" in body:
                changes["app"] = {"open_on_startup": bool(body["app"].get("open_on_startup", True))}
            config_mod.save_user_settings(changes)
            saved_cfg = load_cfg()  # validate
            if "week" in changes:
                try:
                    scheduler.install_wake_task(saved_cfg)
                except Exception as e:  # noqa: BLE001 - settings must still save
                    log.warning("Could not update wake task: %s", e)
            return self._json({"ok": True, "message": "Settings saved."})

        if path == "/api/connect-linkedin":
            ok, msg = run_job("auth", "Connecting LinkedIn", lambda prog: _connect(prog))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 409)

        if path == "/api/install-automation":
            msg = scheduler.install_windows_task(start_app=False, autostart=bool(cfg["app"].get("autostart", True)))
            _health_cache["t"] = 0
            return self._json({"ok": True, "message": msg})

        if path == "/api/autostart":
            on = bool(body.get("on"))
            config_mod.save_user_settings({"app": {"autostart": on}})
            msg = scheduler.install_windows_task(start_app=False, autostart=True) if on else scheduler.remove_app_autostart()
            _health_cache["t"] = 0
            return self._json({"ok": True, "message": msg})

        if path == "/api/restart":
            if _job_lock.locked() or store.lock_busy():
                raise ValueError("A job is running. The app will restart after it finishes.")
            threading.Timer(0.5, request_restart, kwargs={"why": "restart requested from the app"}).start()
            return self._json({"ok": True, "message": "Restarting the app. The page reloads by itself in a few seconds."})

        if path == "/api/setup/ai":
            kind, key = str(body.get("kind", "gemini")), str(body.get("key", ""))
            env_key = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(kind)
            if not env_key: raise ValueError("Choose Gemini or Anthropic.")
            key = key.strip().strip("'\"").strip()
            if not key or any(c in key for c in "\r\n") or key.startswith("="): raise ValueError("Paste a valid key with no line breaks.")
            if kind == "gemini":
                from google import genai
                client = genai.Client(api_key=key)
                try: client.models.generate_content(model="gemini-2.5-flash", contents="Reply with the word OK.")
                except Exception as e: raise ValueError("That Gemini key did not work. Check it and try again.") from e
            else:
                import requests
                rr = requests.post("https://api.anthropic.com/v1/messages", headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                                   json={"model": "claude-sonnet-5-5", "max_tokens": 8, "messages": [{"role": "user", "content": "Reply OK."}]}, timeout=25)
                if rr.status_code >= 400: raise ValueError("That Anthropic key did not work. Check it and try again.")
            config_mod.write_env_values({env_key: key})
            return self._json({"ok": True, "message": f"Saved (ends with ...{key[-4:]})."})

        if path == "/api/setup/linkedin-keys":
            cid, secret = str(body.get("client_id", "")), str(body.get("client_secret", ""))
            if not cid.strip(" '\"") or not secret.strip(" '\""): raise ValueError("Enter both LinkedIn values.")
            config_mod.write_env_values({"LINKEDIN_CLIENT_ID": cid, "LINKEDIN_CLIENT_SECRET": secret})
            return self._json({"ok": True, "message": "LinkedIn app details saved."})

        if path == "/api/setup/linkedin-status":
            tok = linkedin.load_token()
            if not tok: return self._json({"ok": True, "connected": False})
            info = linkedin.check_token(tok)
            name = info.get("name", "")
            if name and not cfg["profile"].get("name"):
                config_mod.save_user_settings({"profile": {"name": name}})
            pic = str(info.get("picture") or "")
            return self._json({"ok": True, "connected": True, "name": name, "picture": pic if pic.startswith("https://") else ""})

        if path == "/api/setup/import":
            try:
                raw = base64.b64decode(str(body.get("zip", "")), validate=True)
            except ValueError as e:
                raise ValueError("Could not read that file. Choose the ZIP again.") from e
            if len(raw) > 200 * 1024 * 1024: raise ValueError("Keep the ZIP under 200 MB.")
            import tempfile
            fd, tmp_name = tempfile.mkstemp(suffix=".zip")  # Windows can't reopen a NamedTemporaryFile while it is open
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                try:
                    parsed = profile_import.parse_linkedin_zip(tmp_name)
                except zipfile.BadZipFile as e:
                    raise ValueError("That file is not a valid ZIP. Upload the ZIP LinkedIn emailed you.") from e
            finally:
                try: os.remove(tmp_name)
                except OSError: pass
            if not parsed["posts"] and not parsed["profile"]:
                raise ValueError("No posts or profile found in that ZIP. In LinkedIn's export, tick Posts and Profile.")
            return self._json({"ok": True, "profile": parsed["profile"], "posts": parsed["posts"][:60], "total_posts": len(parsed["posts"])})

        if path == "/api/setup/analyze":
            text = str(body.get("text", ""))[:50000]
            if not text.strip(): raise ValueError("Add your profile details or past posts first.")
            result, _ = writer.generate(profile_import.analysis_prompt(text, list((cfg["content"].get("all_pillars") or {}).keys())), cfg,
                                        schema=profile_import.ANALYSIS_SCHEMA, research=False)
            return self._json({"ok": True, "result": profile_import.clean_analysis(result)})

        if path == "/api/setup/save-profile":
            data = {k: str(v)[:8000] for k, v in (body.get("profile") or {}).items()
                    if k in ("name", "handle", "niche", "audience", "about_me", "language", "country", "avoid")}
            genres = profile_import.clean_genres(body.get("genres"))
            changes = {"profile": data, "pillar_counts": profile_import.clean_pillars(body.get("pillar_counts"), list((cfg["content"].get("all_pillars") or {}).keys()))}
            if genres: changes["genres"] = genres
            config_mod.save_user_settings(changes)
            paths.MEMORY.mkdir(parents=True, exist_ok=True)
            posts_in = [str(p)[:12000] for p in (body.get("posts") or []) if str(p).strip()][:200]
            for fname, content in (("voice_samples.md", profile_import.voice_file(body.get("voice_guide"), posts_in)),
                                   ("my_stories.md", profile_import.stories_file(body.get("stories")))):
                target = paths.MEMORY / fname
                if target.exists():
                    arc = paths.MEMORY / "archive"; arc.mkdir(parents=True, exist_ok=True)
                    target.replace(arc / (fname + ".previous"))
                target.write_text(content, encoding="utf-8")
            past = paths.PAST_POSTS; past.mkdir(parents=True, exist_ok=True)
            existing = [p for p in past.glob("*.txt") if p.is_file()]
            if existing and body.get("posts"):
                archive = paths.MEMORY / "archive" / ("past_posts-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
                archive.mkdir(parents=True, exist_ok=True)
                for old in existing: old.replace(archive / old.name)
            for i, post in enumerate(posts_in, 1):
                (past / f"{i:03d}.txt").write_text(post, encoding="utf-8")
            return self._json({"ok": True, "message": "Your profile and writing style are saved."})

        if path == "/api/setup/done":
            _save_setup_done()
            return self._json({"ok": True})

        raise ValueError("Unknown request.")


def _valid_time(v) -> bool:
    try:
        timeutil.parse_hhmm(str(v))
        return True
    except (ValueError, TypeError):
        return False


def _regen(cfg, day, pillar, note, prog):
    old = store.draft_for_date(day.isoformat())
    if note and old:
        taste.record("post", old.id, old.meta.get("topic", ""), -1, note, "regen_note", old.text)
    d = core.create_draft(cfg, for_date=day, pillar=pillar, note=note, progress=prog)
    return f"New version ready for {d.date}: {d.meta.get('topic')} (editor {(d.meta.get('review') or {}).get('overall', '-')}/10)."


def _rerender(cfg, did, prog):
    d = store.find_draft(did)
    if not d: return "That post is no longer in the queue."
    prog.step("Drawing a new image...")
    core.render_media(cfg, d); d.save()
    return "Image redrawn." if d.meta.get("image_path") else (d.meta.get("image_error") or "Media redrawn.")


def _draft_idea(cfg, idea_id, prog):
    idea = next((x for x in ideas_mod.list_ideas() if x.get("id") == idea_id), None)
    if not idea: return "Idea not found."
    parts = [p for p in idea.get("parts", []) if p.get("status") == "todo"]
    now = timeutil.now(cfg)
    count = len(parts)
    candidates = weekly.open_slots(cfg, now, days=max(14, count * 8))
    if idea.get("spread") == "one_per_week":
        chosen = []
        last_week = ""
        for candidate in candidates:
            wk = timeutil.iso_week(candidate.date())
            if wk != last_week:
                chosen.append(candidate); last_week = wk
            if len(chosen) >= count: break
    else:
        chosen = candidates[:count]
    made = 0
    for n, part in enumerate(parts[:count], 1):
        if n > len(chosen): break
        day = chosen[n - 1].date()
        media = idea.get("media", "auto")
        d = core.create_draft(cfg, for_date=day, brief=ideas_mod.brief_for(idea, part.get("n", n)),
                              image=True if media == "image" else False if media in ("text", "carousel") else None,
                              carousel=True if media == "carousel" else False if media in ("text", "image") else None,
                              progress=prog)
        d.meta.update(idea_id=idea_id, idea_part=part.get("n", n), idea_count=idea.get("count"), series_title=idea.get("title"))
        d.save(); ideas_mod.mark_drafted(idea_id, part.get("n", n), d.id, d.meta.get("topic", ""))
        prog.step(f"Your idea: {idea.get('title')} (part {part.get('n', n)} of {idea.get('count')}) -> {timeutil.DAYS[date.fromisoformat(d.date).weekday()]} {date.fromisoformat(d.date):%d %b}")
        made += 1
    return f"Drafted {made} part(s) from {idea.get('title')}."


def _write_one(cfg, prog, topic=None, brief=None, day=None, pillar=None, genre=None, carousel=None, image=None, post_now=False):
    d = core.create_draft(cfg, for_date=day, topic=topic, pillar=pillar, genre=genre, carousel=carousel, image=image,
                          brief=brief, publish_now=post_now, progress=prog)
    score = (d.meta.get("review") or {}).get("overall", "-")
    if post_now:
        if d.status == "needs_attention":
            return (f"Written, but it did not pass the checklist (editor {score}/10), so it was NOT posted. "
                    f"Open it in the queue to edit or regenerate.")
        prog.step("Checklist passed - posting to LinkedIn" + (" with the carousel" if d.meta.get("carousel_pdf") else "") + "...")
        today = timeutil.now(cfg).date().isoformat()
        scheduled = [x for x in store.list_drafts(("pending", "approved")) if x.date == today and x.id != d.id]
        res = core.publish_draft(cfg, d, force=True)
        moved = ""
        for x in scheduled:
            when = core.reschedule(cfg, x)
            moved += f" Today's scheduled post moved to {when}." if when else ""
        return f"Live on LinkedIn (editor {score}/10): {res.get('url')}.{moved}"
    return f"Saved for {timeutil.pretty(datetime.fromisoformat(d.meta['scheduled_for']))}: {d.meta.get('topic')} (editor {score}/10)."


def _publish_now(cfg, did, force, prog):
    d = store.find_draft(did)
    if not d:
        return "That post is no longer in the queue."
    prog.step("Uploading to LinkedIn" + (" with the carousel PDF" if d.meta.get("carousel_pdf") else "") + "...")
    res = core.publish_draft(cfg, d, force=force)
    return f"Posted: {res.get('url')}" + (f" ({res['note']})" if res.get("note") else "")


def _connect(prog):
    prog.step("Opening LinkedIn in your browser. Log in and click Allow (you have 5 minutes).")
    tok = linkedin.run_auth_flow(interactive=False)
    _health_cache["t"] = 0
    return f"LinkedIn connected. Login valid for {tok.days_left():.0f} days."


def load_cfg() -> dict:
    return config_mod.load_config()


def _load_index() -> bytes:
    """The page is read once at start, so the page and the server are always the same version."""
    html = (paths.WEB / "index.html").read_text(encoding="utf-8")
    boot = f'<script>window.GW_CODE = "{APP["code"]}";</script>'
    return html.replace("<!--GW_BOOT-->", boot, 1).encode("utf-8")


class _Server(ThreadingHTTPServer):
    # Windows lets two servers share a port when SO_REUSEADDR is on - that is what made the page hang.
    # Off on Windows (one copy only); on elsewhere (normal Unix behaviour, avoids TIME_WAIT trouble).
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def _bind(port: int):
    try:
        return _Server(("127.0.0.1", port), Handler)
    except OSError:
        return None


def request_restart(why: str = "") -> None:
    """Stop serving; serve() then starts a fresh copy of the app with the new code."""
    if APP["restart"]:
        return
    log.info("Restarting the app%s", f" ({why})" if why else "")
    APP["restart"] = True
    _stop.set()
    if APP["httpd"] is not None:
        threading.Thread(target=APP["httpd"].shutdown, daemon=True).start()


def _engine_loop() -> None:
    """While the app is open it checks every minute if a post (or the weekly batch) is due.
    The Windows task does the same every 10 minutes as a backup; a lock stops them overlapping."""
    if _stop.wait(15):
        return
    while not _stop.is_set():
        cfg = None
        try:
            cfg = load_cfg()
            msg = scheduler.tick(cfg)
            APP["engine_last"] = datetime.now().isoformat(timespec="seconds")
            APP["engine_msg"] = msg
            if msg not in ("Nothing due.", "Another job is running - skipping."):
                log.info("Engine: %s", msg)
                _health_cache["t"] = 0
        except Exception:  # noqa: BLE001 - keep the engine alive
            log.exception("Engine check failed")
        every = int((cfg or {}).get("app", {}).get("engine_every_seconds", 60)) if cfg else 60
        _stop.wait(max(20, every))


def _update_watch() -> None:
    """When the program files change (an update), restart into the new version as soon as nothing is running."""
    stamp = appctl.code_stamp()
    while not _stop.wait(15):
        now_stamp = appctl.code_stamp()
        if now_stamp == stamp and not APP["update_waiting"]:
            continue
        time.sleep(3)  # let a multi-file copy finish
        if appctl.code_version() == APP["code"]:
            stamp = appctl.code_stamp()
            APP["update_waiting"] = False
            continue
        if _job_lock.locked() or store.lock_busy():
            APP["update_waiting"] = True  # try again after the job
            continue
        request_restart("an update was installed")
        return


def _relaunch() -> None:
    """Start the new copy, then this one exits."""
    args = [appctl.pythonw(), str(paths.ROOT / "main.py"), "app", "--no-browser"]
    kw = dict(cwd=str(paths.ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        for flags in (0x00000008 | 0x00000200 | 0x01000000, 0x00000008 | 0x00000200):
            try:
                subprocess.Popen(args, creationflags=flags, **kw)
                return
            except OSError:
                continue
        appctl.start_background(quiet=True)
    else:
        subprocess.Popen(args, start_new_session=True, **kw)


def _welcome(cfg: dict, url: str, open_browser: bool, toast: bool) -> None:
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        return
    if not toast:
        return
    try:  # started at login without opening the page: one small "it's running" note
        h = _health(cfg)
        waiting = len(store.list_drafts(("pending",)))
        notify.notify("LinkedIn Ghostwriter is running",
                      f"Next post: {h.get('next_post') or 'none queued'}." + (f" {waiting} waiting for your approval." if waiting else ""))
    except Exception:  # noqa: BLE001
        pass


def serve(open_browser: bool = True, startup: bool = False) -> None:
    """Run the app. Only one copy can run: an older copy is closed first, the same version is reused."""
    cfg = load_cfg()
    port = int(cfg["app"].get("port", 8787))
    url = f"http://127.0.0.1:{port}/"
    notify.set_app_url(port)
    APP["code"] = appctl.code_version()
    quiet = appctl.quiet_start_requested() if startup else False
    if startup:
        open_browser = bool(cfg["app"].get("open_on_startup", True)) and not quiet

    httpd = None
    for attempt in range(150):  # up to ~5 minutes (Windows can hold a closed port for a while)
        httpd = _bind(port)
        if httpd:
            break
        info = appctl.ping(port)
        if info and not info.get("old"):
            if info.get("code") == APP["code"]:
                if open_browser:
                    webbrowser.open(url)  # already running - just show it
                print(f"The app is already running at {url}")
                return
            # same app, older code: ask it to restart into this version (it waits for a running job)
            try:
                appctl.post(port, "/api/restart")
            except Exception:  # noqa: BLE001 - busy: it restarts by itself after the job
                pass
            appctl.wait_for(port, APP["code"], 60)
            if open_browser:
                webbrowser.open(url)
            print(f"The app is running at {url}")
            return
        elif info and info.get("old"):
            if attempt == 0:
                print("An older copy of the app is still running - closing it...")
            if not store.lock_busy() or attempt > 60:
                appctl.stop_old_copies(port)
        elif attempt in (5, 30):  # port held but nobody answers: a stuck copy
            appctl.stop_old_copies(port)
        if attempt == 2 and sys.stdout is not None:
            print("Waiting for the port to be free...")
        time.sleep(2)
    if httpd is None:
        msg = f"Port {port} is used by another program. Close it, or change app: port in config.yaml."
        log.error(msg)
        print(msg)
        notify.notify("LinkedIn Ghostwriter could not start", msg)
        return

    APP.update(httpd=httpd, started=datetime.now().isoformat(timespec="seconds"), index=_load_index())
    print(f"LinkedIn Ghostwriter is running at {url}  (also http://localhost:{port})")
    log.info("App started at %s (version %s, code %s, pid %s)", url, __version__, APP["code"], APP["pid"])
    threading.Thread(target=_engine_loop, daemon=True, name="engine").start()
    threading.Thread(target=_update_watch, daemon=True, name="update-watch").start()
    _welcome(cfg, url, open_browser, toast=startup and not quiet)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        _stop.set()
        httpd.server_close()
    if APP["restart"]:
        _relaunch()
        log.info("App restarted into the new version.")
        logging.shutdown()
        os._exit(0)


