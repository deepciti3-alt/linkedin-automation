"""Decides WHAT to write next: pillar, format and hook style, rotating and learning from results."""
from __future__ import annotations

from datetime import date

import yaml

from . import paths, store
from .config import canon_pillar


def load_playbook() -> dict:
    with open(paths.PLAYBOOK_FILE, encoding="utf-8") as f:
        pb = yaml.safe_load(f) or {}
    pb.setdefault("formats", {})
    pb.setdefault("hook_types", {})
    return pb


def _days_since(day: str | None, today: date) -> int:
    if not day:
        return 999
    try:
        return (today - date.fromisoformat(day[:10])).days
    except ValueError:
        return 999


def _usage(entries: list[dict], key: str) -> dict[str, str]:
    """Most recent date each value of `key` was used."""
    last: dict[str, str] = {}
    for e in entries:
        v, d = e.get(key), (e.get("date") or "")
        if key == "pillar":
            v = canon_pillar(v)
        if v and d >= last.get(v, ""):
            last[v] = d
    return last


def _recent_values(entries: list[dict], key: str, n: int) -> list[str]:
    ordered = sorted(entries, key=lambda e: e.get("date") or "")
    return [e.get(key) for e in ordered[-n:] if e.get(key)]


def pick_genre(cfg: dict, for_date: date, entries: list[dict] | None = None, avoid: set[str] | None = None) -> str:
    """Least recently used genre (keeps the feed balanced across AI automation, tech terms, websites, new apps)."""
    genres = list(cfg["content"].get("genres") or {})
    if not genres:
        return ""
    if entries is None:
        entries = store.load_history() + [{"date": d.date, "genre": d.meta.get("genre")} for d in store.list_drafts()
                                          if d.date != for_date.isoformat()]
    last = _usage(entries, "genre")
    cands = [g for g in genres if g not in (avoid or set())] or genres
    return max(cands, key=lambda g: (_days_since(last.get(g), for_date), -cands.index(g)))


def plan(cfg: dict, for_date: date, pillar: str | None = None, fmt: str | None = None, hook: str | None = None,
         genre: str | None = None) -> dict:
    pb = load_playbook()
    pillars = cfg["content"]["pillars"]
    state = store.load_state()
    weights = state.get("pillar_weights", {})
    entries = store.load_history() + [
        {"date": d.date, "pillar": d.meta.get("pillar"), "format": d.meta.get("format"),
         "hook_type": d.meta.get("hook_type"), "genre": d.meta.get("genre")}
        for d in store.list_drafts()
        if d.date != for_date.isoformat()
    ]
    pillar = canon_pillar(pillar) if pillar else pillar

    # ---- pillar: least recently used, nudged by what performs (weights come from the weekly review)
    if pillar not in pillars:
        last = _usage(entries, "pillar")
        order = [k for k in pillars if int(pillars[k].get("per_week", 1)) > 0] or list(pillars)

        def p_score(k: str) -> float:
            return min(_days_since(last.get(k), for_date), 30) * float(weights.get(k, 1.0))

        pillar = max(order, key=lambda k: (p_score(k), -order.index(k)))

    # ---- format: allowed for this pillar, avoid the last 3 used, then least recently used
    allowed = [f for f in (pillars[pillar].get("formats") or list(pb["formats"])) if f in pb["formats"]] or list(pb["formats"])
    if fmt not in pb["formats"]:
        recent = _recent_values(entries, "format", 3)
        candidates = [f for f in allowed if f not in recent] or allowed
        last_f = _usage(entries, "format")
        fmt = max(candidates, key=lambda f: (_days_since(last_f.get(f), for_date), -candidates.index(f)))

    # ---- hook style: avoid the last 2 used
    hooks = list(pb["hook_types"])
    if hook not in pb["hook_types"]:
        recent_h = _recent_values(entries, "hook_type", 2)
        cand_h = [h for h in hooks if h not in recent_h] or hooks
        if fmt == "news_breakdown" and "news_flash" in cand_h:
            hook = "news_flash"
        else:
            last_h = _usage(entries, "hook_type")
            hook = max(cand_h, key=lambda h: (_days_since(last_h.get(h), for_date), -cand_h.index(h)))

    genres = cfg["content"].get("genres") or {}
    if genre not in genres:
        genre = pick_genre(cfg, for_date, entries)
    return {
        "genre": genre,
        "genre_info": genres.get(genre, {}),
        "pillar": pillar,
        "pillar_info": pillars[pillar],
        "format": fmt,
        "format_info": pb["formats"][fmt],
        "hook_type": hook,
        "hook_info": pb["hook_types"].get(hook, {}),
    }


def week_counts(cfg: dict, n_slots: int) -> dict[str, int]:
    """How many posts of each pillar for `n_slots` slots, following per_week (scaled if needed)."""
    pillars = cfg["content"]["pillars"]
    want = {k: max(0, int(v.get("per_week", 1))) for k, v in pillars.items()}
    total = sum(want.values())
    if n_slots <= 0:
        return {k: 0 for k in want}
    if total == 0:
        want = {k: 1 for k in pillars}
        total = len(want)
    if total == n_slots:
        return want
    # scale, then fix rounding by giving/taking from the largest pillars first
    scaled = {k: (v * n_slots) / total for k, v in want.items()}
    out = {k: int(v) for k, v in scaled.items()}
    order = sorted(scaled, key=lambda k: (scaled[k] - out[k], want[k]), reverse=True)
    i = 0
    while sum(out.values()) < n_slots:
        out[order[i % len(order)]] += 1
        i += 1
    return out
