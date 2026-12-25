"""Storage: drafts (markdown files you can edit), post history, bot state, run lock, CSV tracker."""
from __future__ import annotations

import csv
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from . import paths

# pending = waiting for your approval | approved = will post at its time
# needs_attention = failed the quality check, never posts by itself
DRAFT_STATUSES_OPEN = ("pending", "approved", "needs_attention", "ready", "pending_review")
STATUS_ALIASES = {"ready": "approved", "pending_review": "pending"}

# ---------------------------------------------------------------- JSON helpers


def _read_json(p: Path, default: Any) -> Any:
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError:
        backup = p.with_suffix(p.suffix + f".broken-{int(time.time())}")
        p.replace(backup)
        return default


def _write_json(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


# ---------------------------------------------------------------- history


def load_history() -> list[dict]:
    return _read_json(paths.HISTORY_FILE, {"posts": []}).get("posts", [])


def save_history(posts: list[dict]) -> None:
    _write_json(paths.HISTORY_FILE, {"posts": posts})


def add_to_history(entry: dict) -> None:
    posts = load_history()
    posts = [p for p in posts if p.get("id") != entry.get("id")]
    posts.append(entry)
    posts.sort(key=lambda p: p.get("published_at") or p.get("date") or "")
    save_history(posts)


def past_post_texts() -> list[dict]:
    """Old posts the user dropped into memory/past_posts (used for no-repeat + voice)."""
    out = []
    if paths.PAST_POSTS.exists():
        for f in sorted(paths.PAST_POSTS.glob("*")):
            if f.suffix.lower() in (".txt", ".md") and f.name.lower() != "readme.txt":
                txt = f.read_text(encoding="utf-8", errors="replace").strip()
                if len(txt) > 40:
                    out.append({"id": f"past:{f.stem}", "text": txt, "topic": f.stem, "date": ""})
    return out


# ---------------------------------------------------------------- state


def load_state() -> dict:
    return _read_json(paths.STATE_FILE, {})


def save_state(state: dict) -> None:
    _write_json(paths.STATE_FILE, state)


# ---------------------------------------------------------------- drafts (markdown + YAML front matter)

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)


@dataclass
class Draft:
    path: Path
    meta: dict = field(default_factory=dict)
    text: str = ""

    @property
    def id(self) -> str:
        return self.meta.get("id") or self.path.stem

    @property
    def status(self) -> str:
        st = str(self.meta.get("status", "pending"))
        return STATUS_ALIASES.get(st, st)

    @property
    def date(self) -> str:
        return str(self.meta.get("date", ""))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        head = yaml.safe_dump(self.meta, sort_keys=False, allow_unicode=True, width=1000).strip()
        body = (
            f"---\n{head}\n---\n"
            "<!-- Everything below this line is the post, exactly as it will be published. Edit freely. -->\n\n"
            f"{self.text.strip()}\n"
        )
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, self.path)


def read_draft(p: Path) -> Draft:
    raw = p.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    m = FM_RE.match(raw)
    if not m:
        return Draft(p, {"id": p.stem, "status": "pending"}, raw.strip())
    meta = yaml.safe_load(m.group(1)) or {}
    body = re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S).strip()
    for k in ("date", "scheduled_for"):
        if k in meta and not isinstance(meta[k], str):
            meta[k] = str(meta[k])
    return Draft(p, meta, body)


def list_drafts(statuses: tuple[str, ...] | None = DRAFT_STATUSES_OPEN) -> list[Draft]:
    out = []
    for f in sorted(paths.DRAFTS.glob("*.md")):
        try:
            d = read_draft(f)
        except Exception:
            continue
        if statuses is None or d.status in statuses:
            out.append(d)
    return out


def draft_for_date(day: str) -> Draft | None:
    for d in list_drafts():
        if d.date == day:
            return d
    return None


def find_draft(ref: str | None) -> Draft | None:
    """Find by id, file name, or date. None -> the earliest open draft."""
    drafts = list_drafts()
    if not ref:
        return sorted(drafts, key=lambda d: (d.date, d.id))[0] if drafts else None
    ref_l = ref.lower().replace(".md", "")
    for d in drafts:
        if ref_l in (d.id.lower(), d.path.stem.lower(), d.date):
            return d
    for d in drafts:
        if ref_l in d.id.lower():
            return d
    p = Path(ref)
    if p.exists():
        return read_draft(p)
    return None


def slugify(s: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s.lower()).strip("-")
    return (s[:max_len].rstrip("-")) or "post"


# ---------------------------------------------------------------- run lock


def _lock_owner() -> int:
    try:
        return int(paths.LOCK_FILE.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def _lock_is_stale(stale_seconds: float) -> bool:
    """A lock left behind by a closed/crashed process (or older than the limit) doesn't count."""
    from .appctl import pid_alive
    try:
        age = time.time() - paths.LOCK_FILE.stat().st_mtime
    except FileNotFoundError:
        return False
    if age > stale_seconds:
        return True
    pid = _lock_owner()
    return bool(pid) and age > 5 and not pid_alive(pid)


def lock_busy() -> bool:
    """True while a post, batch or check is really running (in any process)."""
    return paths.LOCK_FILE.exists() and not _lock_is_stale(120 * 60)


class RunLock:
    """Stops two scheduler runs from working at the same time (also across processes)."""

    def __init__(self, stale_minutes: int = 120):
        self.stale = stale_minutes * 60
        self.acquired = False

    def __enter__(self):
        paths.DATA.mkdir(parents=True, exist_ok=True)
        try:
            if _lock_is_stale(self.stale):
                try:
                    paths.LOCK_FILE.unlink()
                except FileNotFoundError:
                    pass
            fd = os.open(paths.LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {datetime.now().isoformat()}".encode())
            os.close(fd)
            self.acquired = True
        except FileExistsError:
            self.acquired = False
        return self

    def __exit__(self, *exc):
        if self.acquired:
            try:
                paths.LOCK_FILE.unlink()
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- CSV tracker (open in Excel, fill numbers)

TRACKER_COLS = [
    "id", "date", "weekday", "time", "pillar", "format", "hook_type", "topic", "chars",
    "impressions", "reactions", "comments", "reposts", "url", "first_line",
]
METRIC_COLS = ("impressions", "reactions", "comments", "reposts")


def _to_int(v: Any) -> int | None:
    try:
        s = str(v).replace(",", "").strip()
        return int(float(s)) if s else None
    except (TypeError, ValueError):
        return None


def sync_tracker() -> int:
    """Import numbers you typed into posts_tracker.csv, then rewrite it from history.
    Returns how many posts got new metrics from the CSV."""
    posts = load_history()
    imported = 0
    if paths.TRACKER_CSV.exists():
        try:
            with open(paths.TRACKER_CSV, encoding="utf-8-sig", newline="") as f:
                rows = {r.get("id"): r for r in csv.DictReader(f)}
        except (OSError, csv.Error):
            rows = {}
        for p in posts:
            r = rows.get(p.get("id"))
            if not r:
                continue
            m = p.setdefault("metrics", {})
            changed = False
            for c in METRIC_COLS:
                v = _to_int(r.get(c))
                if v is not None and m.get(c) != v:
                    m[c] = v
                    changed = True
            if changed:
                m["logged_at"] = datetime.now().isoformat(timespec="seconds")
                imported += 1
        if imported:
            save_history(posts)
    try:
        tmp = paths.TRACKER_CSV.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=TRACKER_COLS)
            w.writeheader()
            for p in posts:
                m = p.get("metrics") or {}
                pub = p.get("published_at") or ""
                w.writerow({
                    "id": p.get("id"), "date": p.get("date"),
                    "weekday": p.get("weekday", ""), "time": pub[11:16] if len(pub) >= 16 else "",
                    "pillar": p.get("pillar"), "format": p.get("format"), "hook_type": p.get("hook_type"),
                    "topic": p.get("topic"), "chars": len(p.get("text", "")),
                    **{c: m.get(c, "") for c in METRIC_COLS},
                    "url": p.get("url", ""),
                    "first_line": (p.get("text", "").strip().splitlines() or [""])[0][:120],
                })
        os.replace(tmp, paths.TRACKER_CSV)
    except PermissionError:
        # File is open in Excel - try again next run.
        pass
    return imported


# ---------------------------------------------------------------- rejected posts (so the bot learns what you don't like)


def load_rejected() -> list[dict]:
    return _read_json(paths.REJECTED_FILE, {"rejected": []}).get("rejected", [])


def add_rejected(entry: dict) -> None:
    items = load_rejected()
    items.append(entry)
    _write_json(paths.REJECTED_FILE, {"rejected": items[-100:]})
