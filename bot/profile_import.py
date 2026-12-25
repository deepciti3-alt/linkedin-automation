"""Safe, local reading of a LinkedIn data archive."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import PurePosixPath

MAX_BYTES = 200 * 1024 * 1024
MAX_FILES = 5000


def _safe_members(zf: zipfile.ZipFile):
    infos = zf.infolist()
    if len(infos) > MAX_FILES or sum(x.file_size for x in infos) > MAX_BYTES:
        raise ValueError("This ZIP is too large. Keep it under 200 MB and 5,000 files.")
    for info in infos:
        name = info.filename.replace("\\", "/")
        p = PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts or re.match(r"^[A-Za-z]:", name):
            raise ValueError("This ZIP has an unsafe file path and cannot be opened.")
        if info.file_size > MAX_BYTES:
            raise ValueError("This ZIP contains a file that is too large.")
        yield info


def _rows(raw: bytes):
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))


def parse_linkedin_zip(path) -> dict:
    """Return profile fields and newest-first original text posts."""
    with zipfile.ZipFile(path) as zf:
        infos = list(_safe_members(zf))
        by_name = {}
        for x in sorted((i for i in infos if not i.is_dir()), key=lambda i: i.filename.count("/")):
            by_name.setdefault(PurePosixPath(x.filename.replace("\\", "/")).name.lower(), x)  # shallowest file wins
        profile: dict = {}
        info = by_name.get("profile.csv")
        if info:
            rows = _rows(zf.read(info))
            row = {str(k).strip().lower(): str(v or "").strip() for k, v in (rows[0] if rows else {}).items()}
            name = " ".join(x for x in (row.get("first name", ""), row.get("last name", "")) if x)
            for key, val in (("name", name), ("headline", row.get("headline", "")), ("about", row.get("summary", "")),
                             ("industry", row.get("industry", "")), ("location", row.get("geo location", ""))):
                if val: profile[key] = val[:4000]
        info = by_name.get("positions.csv")
        if info:
            jobs = []
            for row in _rows(zf.read(info))[:8]:
                r = {str(k).strip().lower(): str(v or "").strip() for k, v in row.items()}
                title, company = r.get("title", ""), r.get("company name", "")
                if title or company:
                    when = r.get("started on", "") + (" - " + r["finished on"] if r.get("finished on") else " - now")
                    desc = r.get("description", "")[:400]
                    jobs.append(f"{title} at {company} ({when})" + (f": {desc}" if desc else ""))
            if jobs: profile["positions"] = jobs
        info = by_name.get("skills.csv")
        if info:
            skills = [str(r.get("Name") or r.get("name") or "").strip() for r in _rows(zf.read(info))]
            skills = [x for x in skills if x][:25]
            if skills: profile["skills"] = skills
        posts = []
        shares = by_name.get("shares.csv")
        if shares:
            for row in _rows(zf.read(shares)):
                text = str(row.get("ShareCommentary") or row.get("Share Commentary") or "").strip()
                link = str(row.get("ShareLink") or row.get("Share Link") or "").strip()
                if not text or (not re.search(r"[A-Za-z0-9]", text)): continue
                if text.lower().startswith(("http://", "https://")) and len(text.split()) == 1: continue  # bare link reshare
                posts.append({"date": str(row.get("Date") or ""), "text": text})
        posts.sort(key=lambda x: x["date"], reverse=True)
        return {"profile": profile, "posts": posts}


# ---------------------------------------------------------------- profile analysis (setup wizard step 3)

_S = {"type": "string"}
ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "name": _S, "handle": _S, "niche": _S, "audience": _S, "about_me": _S, "language": _S, "country": _S,
        "voice_guide": {"type": "array", "items": _S},
        "topics_that_worked": {"type": "array", "items": _S},
        "genres": {"type": "array", "items": {"type": "object", "properties": {"key": _S, "name": _S, "description": _S}}},
        "pillar_counts": {"type": "object", "properties": {}},
        "stories": {"type": "array", "items": _S},
        "avoid": _S,
    },
    "required": ["niche", "audience", "voice_guide", "genres"],
}


def analysis_prompt(text: str, pillar_keys: list[str]) -> str:
    keys = ", ".join(pillar_keys) or "funny, story, educational, trend"
    return f"""[AUTOMATION] Profile analysis for a LinkedIn ghostwriter. Reply with ONE JSON object only.

Below is a person's own LinkedIn profile data and/or their real past posts. Study them so a ghostwriter can write new posts that sound exactly like this person and stay inside their expertise.

Return:
- name: their name if given, else "".
- handle: a short headline for slides, max 6 words (e.g. "Founder, Acme Studio").
- niche: 1-2 sentences: what they post about with authority.
- audience: 1 sentence: who reads and should read them.
- about_me: 2-3 sentences of context about them, only from the data.
- language: how they write, e.g. "Simple English", "English with a little Hinglish", "Spanish".
- country: only if obvious from the data, else "".
- voice_guide: 8-12 short, concrete observations of HOW they write: hook style, line length, paragraphing, emoji use, humour, formatting (lists, line breaks), typical endings and questions, favourite words or phrases, things they never do. Quote tiny examples where useful.
- topics_that_worked: up to 8 themes that look strongest (use any numbers in the data, else judge by content).
- genres: 5-7 subject areas for their weekly posts, specific to their niche: {{key (snake_case), name (2-5 words), description (1-2 sentences)}}.
- pillar_counts: posts per week for these post types, total exactly 5: {keys}. Usually funny 2, story 1, educational 1, trend 1; adjust to what this person does best.
- stories: real experiences they explicitly mention (who/what/numbers), one per item, written as short notes. NEVER invent or embellish. Empty list if none.
- avoid: topics or styles this person clearly avoids or that would be off-brand, in one line.

If there is very little data, still fill every field with sensible, clearly general values and keep stories empty.

DATA (between the markers):
<<<DATA
{text[:45000]}
DATA>>>
"""


def _key(s: str) -> str:
    k = re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")
    return (k or "genre")[:40]


def clean_genres(raw) -> dict:
    """Accept a list [{key,name,description}] or a dict {key: {...}} -> {key: {enabled, name, description}}."""
    items = []
    if isinstance(raw, dict):
        items = [dict(v or {}, key=k) for k, v in raw.items() if isinstance(v, dict)]
    elif isinstance(raw, list):
        items = [x for x in raw if isinstance(x, dict)]
    out = {}
    for g in items[:12]:
        name = str(g.get("name") or "").strip()[:80]
        if not name:
            continue
        key = _key(g.get("key") or name)
        while key in out:
            key += "_2"
        out[key] = {"enabled": g.get("enabled", True) is not False, "name": name,
                    "description": str(g.get("description") or "").strip()[:600]}
    return out


def clean_pillars(raw, allowed: list[str]) -> dict:
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k in allowed:
                if isinstance(v, bool):
                    continue
                try:
                    out[k] = max(0, min(7, int(v)))
                except (TypeError, ValueError, OverflowError):
                    pass
    return out


def _as_list(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip(" -*\t") for x in str(v or "").splitlines() if x.strip(" -*\t")]


def clean_analysis(r: dict) -> dict:
    r = dict(r or {})
    out = {k: str(r.get(k) or "").strip() for k in ("name", "handle", "niche", "audience", "about_me", "language", "country", "avoid")}
    out["voice_guide"] = _as_list(r.get("voice_guide"))[:15]
    out["topics_that_worked"] = _as_list(r.get("topics_that_worked"))[:10]
    out["stories"] = _as_list(r.get("stories"))[:20]
    out["genres"] = [dict(v, key=k) for k, v in clean_genres(r.get("genres")).items()]
    pc = r.get("pillar_counts") if isinstance(r.get("pillar_counts"), dict) else {}
    out["pillar_counts"] = {k: v for k, v in pc.items() if isinstance(v, (int, float))}
    return out


def voice_file(voice_guide, posts: list[str]) -> str:
    """memory/voice_samples.md. The writer reads the END of this file first, so the guide goes last."""
    guide = _as_list(voice_guide)
    parts = ["# Voice samples", "", "<!-- Written by the setup wizard. Edit freely: add posts you love, remove ones you don't. -->", ""]
    if posts:
        parts += ["## A few of my real posts (match the tone and rhythm, never copy)", ""]
        for p in posts[:8]:
            parts += [p.strip()[:1500], "", "---", ""]
    if guide:
        parts += ["## How I write (voice guide)", ""] + [f"- {g}" for g in guide] + [""]
    return "\n".join(parts)


def stories_file(stories) -> str:
    items = _as_list(stories)
    head = ("# My real stories\n\n<!-- The ONLY personal stories the writer may tell. Add real experiences with real numbers. "
            "Never put anything here that did not happen. -->\n\n")
    return head + "\n".join(f"- {s}" for s in items) + ("\n" if items else "")
