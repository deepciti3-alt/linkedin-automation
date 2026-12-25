"""Owner feedback memory for writing and image generation."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

from . import paths, store, writer

log = logging.getLogger("bot.taste")
FEEDBACK_FILE = paths.DATA / "feedback.json"
PROFILE_FILE = paths.MEMORY / "taste.md"
SCHEMA = {"type": "object", "properties": {"taste_markdown": {"type": "string"}, "summary": {"type": "string"}}, "required": ["taste_markdown", "summary"]}


def _read() -> list[dict]:
    value = store._read_json(FEEDBACK_FILE, [])
    return value if isinstance(value, list) else []


def record(target="post", id="", topic="", vote=0, note="", kind="vote", snapshot="") -> dict:
    event = {"at": datetime.now().isoformat(timespec="seconds"), "target": target if target in ("post", "image") else "post",
             "id": str(id), "topic": str(topic)[:200], "vote": int(vote) if int(vote) in (-1, 0, 1) else 0,
             "note": str(note)[:500], "kind": str(kind), "snapshot": str(snapshot)[:300]}
    data = _read()
    if event["kind"] == "vote":  # a new like/dislike replaces the earlier vote on the same post or image
        data = [e for e in data if not (e.get("kind") == "vote" and e.get("id") == event["id"] and e.get("target") == event["target"])]
    data.append(event); store._write_json(FEEDBACK_FILE, data[-1000:]); return event


def unvote(target: str, id: str) -> None:
    """The owner took back a like/dislike: drop their latest vote on that post or image."""
    data = _read()
    for i in range(len(data) - 1, -1, -1):
        e = data[i]
        if e.get("kind") == "vote" and e.get("id") == str(id) and e.get("target") == target:
            del data[i]
            store._write_json(FEEDBACK_FILE, data)
            return


def summary() -> dict:
    events = _read()
    return {"likes": sum(e.get("vote") == 1 for e in events), "dislikes": sum(e.get("vote") == -1 for e in events), "recent": events[-20:]}


_KIND = {"vote": "", "reject": " (rejected the draft)", "regen_note": " (asked for a rewrite)", "image_regen": " (asked for a new image)"}


def taste_block() -> str:
    """Prompt block: the taste profile + the owner's latest explicit signals (likes, dislikes, reject reasons, rewrite wishes)."""
    events = [e for e in _read() if e.get("kind") in _KIND and e.get("vote") in (-1, 1)][-20:]
    profile = (PROFILE_FILE.read_text(encoding="utf-8").strip() if PROFILE_FILE.exists() else "")
    lines = []
    for e in events:
        what = "image" if e.get("target") == "image" else "post"
        line = f"- {'LIKED' if e.get('vote') == 1 else 'DISLIKED'} {what}{_KIND.get(e.get('kind'), '')}: {e.get('topic', '')}"
        if e.get("note"):
            line += f' - owner said: "{e["note"]}"'
        lines.append(line)
    if not profile and not lines:
        return ""
    out = "# The owner's taste (built from their likes, dislikes, edits and rejections - follow it closely)"
    if profile:
        out += "\n" + profile
    if lines:
        out += "\n\n## Latest signals (newest last)\n" + "\n".join(lines)
    return out


def image_taste_hint() -> str:
    events = [e for e in _read() if e.get("target") == "image" and e.get("vote")]
    lines = [f"{'Liked' if e['vote'] == 1 else 'Disliked'} scene: {e.get('snapshot','')} {e.get('note','')}" for e in events[-12:]]
    out, total = [], 0
    for line in reversed(lines):  # newest first, whole lines only
        line = line[:260]
        if total + len(line) > 800:
            break
        out.insert(0, line); total += len(line) + 1
    return "\n".join(out)


def rebuild_profile(cfg: dict, progress=None) -> bool:
    events = _read()
    if not events:
        return False
    raw = json.dumps(events, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    st = store.load_state()
    if st.get("taste_hash") == digest: return False
    posts = [{"topic": p.get("topic"), "pillar": p.get("pillar"), "has_image": p.get("has_image"), "owner_vote": p.get("owner_vote"),
              "opening": (p.get("text") or "")[:200], "metrics": p.get("metrics")} for p in store.load_history()]
    prompt = ("[AUTOMATION] You maintain a LinkedIn creator's taste profile. Do not edit files or run commands; return only the JSON.\n"
              "From ONLY the owner's feedback events (likes, dislikes, approvals, rejections with reasons, rewrite wishes, edits, image redraw wishes) "
              "and the published posts' numbers below, write concise markdown, max 25 bullets, in sections: "
              "'## Likes', '## Dislikes', '## Images (3D cartoon)', '## Length and tone'. Say how strong each signal is (one event = weak). "
              "Explicit likes/dislikes and reasons beat approvals. Never invent preferences.\n"
              + json.dumps({"events": events[-120:], "published": posts[-40:]}, ensure_ascii=False))
    result, _ = writer.generate(prompt, cfg, schema=SCHEMA, research=False)
    text = str(result.get("taste_markdown", "")).strip()
    if not text:
        return False  # try again next time
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True); PROFILE_FILE.write_text(text[:12000] + "\n", encoding="utf-8")
    st = store.load_state()  # fresh copy: the writer call took a while
    st["taste_hash"] = digest; store.save_state(st)
    return True
