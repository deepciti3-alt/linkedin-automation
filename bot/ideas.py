"""Owner supplied ideas and related post series."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from . import paths, store

IDEAS_FILE = paths.DATA / "ideas.json"


def _read() -> list[dict]:
    value = store._read_json(IDEAS_FILE, [])
    return value if isinstance(value, list) else []


def _write(items: list[dict]) -> None:
    store._write_json(IDEAS_FILE, items)


def list_ideas() -> list[dict]:
    return _read()


def add_idea(title: str, details: str = "", count: int = 1, spread: str = "this_week", media: str = "auto") -> dict:
    item = {"id": uuid.uuid4().hex[:12], "created_at": datetime.now().isoformat(timespec="seconds"),
            "title": str(title)[:200], "details": str(details)[:6000], "count": max(1, min(6, int(count))),
            "spread": spread if spread in ("this_week", "one_per_week") else "this_week",
            "media": media if media in ("auto", "image", "text", "carousel") else "auto", "status": "open", "parts": []}
    item["parts"] = [{"n": n, "draft_id": "", "status": "todo", "topic": ""} for n in range(1, item["count"] + 1)]
    data = _read(); data.append(item); _write(data)
    return item


def update_idea(idea_id: str, **fields) -> dict | None:
    data = _read()
    for item in data:
        if item.get("id") == idea_id:
            for key in ("title", "details"):
                if key in fields:
                    item[key] = str(fields[key])[:200 if key == "title" else 6000]
            if fields.get("spread") in ("this_week", "one_per_week"):
                item["spread"] = fields["spread"]
            if fields.get("media") in ("auto", "image", "text", "carousel"):
                item["media"] = fields["media"]
            if fields.get("status") in ("open", "in_progress", "done", "archived"):
                item["status"] = fields["status"]
            if "count" in fields:
                count = max(1, min(6, int(fields["count"])))
                existing = {int(p.get("n", 0)): p for p in item.get("parts", []) if isinstance(p, dict)}
                item["count"] = count
                item["parts"] = [existing.get(n, {"n": n, "draft_id": "", "status": "todo", "topic": ""}) for n in range(1, count + 1)]
                if item.get("status") == "done" and any(p.get("status") == "todo" for p in item["parts"]):
                    item["status"] = "in_progress"
            _write(data); return item
    return None


def delete_idea(idea_id: str) -> bool:
    data = _read(); kept = [x for x in data if x.get("id") != idea_id]
    _write(kept); return len(kept) != len(data)


def next_parts(n_slots: int, week_key: str) -> list[tuple[dict, int]]:
    result = []
    for idea in sorted(_read(), key=lambda x: x.get("created_at", "")):
        if idea.get("status") not in ("open", "in_progress"):
            continue
        parts = idea.get("parts") if isinstance(idea.get("parts"), list) else []
        already = any(p.get("status") in ("drafted", "published") and p.get("week_key") == week_key for p in parts)
        for part in parts:
            if part.get("status") != "todo" or (idea.get("spread") == "one_per_week" and already):
                continue
            result.append((idea, int(part.get("n", 1))))
            already = True
            if len(result) >= n_slots:
                return result
    return result


def mark_drafted(idea_id: str, n: int, draft_id: str, topic: str) -> None:
    data = _read()
    for idea in data:
        if idea.get("id") == idea_id:
            for part in idea.get("parts", []):
                if part.get("n") == n:
                    draft = store.find_draft(draft_id)
                    try:
                        week = __import__("datetime").date.fromisoformat(draft.date).isocalendar()
                        week_key = f"{week.year}-W{week.week:02d}"
                    except (AttributeError, ValueError):
                        week_key = ""
                    part.update(status="drafted", draft_id=draft_id, topic=topic, week_key=week_key)
            idea["status"] = "in_progress"; _write(data); return


def sync_status() -> None:
    drafts = {d.id: d for d in store.list_drafts()}
    history = {p.get("id"): p for p in store.load_history()}
    data = _read(); changed = False
    for idea in data:
        for part in idea.get("parts", []):
            if part.get("status") != "drafted": continue
            if part.get("draft_id") in history:
                part["status"] = "published"; changed = True
            elif part.get("draft_id") not in drafts:
                part.update(status="todo", draft_id=""); changed = True
        if idea.get("status") in ("done", "archived"):
            continue
        if idea.get("parts") and all(p.get("status") == "published" for p in idea["parts"]):
            idea["status"] = "done"; changed = True
    if changed: _write(data)


def brief_for(idea: dict, n: int) -> str:
    earlier = [p for p in idea.get("parts", []) if int(p.get("n", 0)) < n]
    context = []
    for part in earlier:
        text = ""
        d = store.find_draft(part.get("draft_id", "")) if part.get("draft_id") else None
        if d: text = d.text
        if not text and part.get("draft_id"):
            text = next((p.get("text", "") for p in store.load_history() if p.get("id") == part.get("draft_id")), "")
        if not (text or part.get("topic")):
            continue
        context.append(f"Part {part.get('n')}: {part.get('topic', '')}. {text[:400]}")
    count = int(idea.get("count") or 1)
    out = [
        "This post comes from the OWNER'S OWN IDEA. Everything they wrote below is true and theirs: you may tell it in first person "
        "as the owner's real experience (this counts as one of the owner's real stories). Do not add facts, numbers or results they didn't give.",
        f"Idea: {idea.get('title', '')}",
        f"Owner's notes:\n{idea.get('details', '')}",
        "Keep the house style: AI at the centre from a business owner's side, light and human, normal LinkedIn length, easy closing question.",
    ]
    if count > 1:
        angles = ["the problem / why it matters", "how it works or what changed", "a lesson, mistake or funny moment along the way",
                  "results and what surprised us", "who should and shouldn't try this", "what's next / an honest reflection"]
        out.append(f"This is part {n} of {count} in a series of related posts. Suggested angle for this part: {angles[(n - 1) % len(angles)]} "
                   "(change it if another angle fits the notes better).")
        if context:
            out.append("Earlier parts (do NOT repeat their hook, examples, jokes or lines; build on them):\n" + "\n".join(context))
        out.append("Each part must work on its own for someone who missed the others. Mention the series only if it reads naturally.")
    return "\n\n".join(out)
