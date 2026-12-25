"""Quality gate: auto-fixes small things, flags real problems before anything goes live."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from . import paths, similarity

EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U0001F000-\U0001F2FF☀-➿⬀-⯿\U0001F900-\U0001F9FF]"
)
HASHTAG_RE = re.compile(r"(?<![\w#])#([A-Za-z][A-Za-z0-9_]*)")
URL_RE = re.compile(r"(https?://|www\.)\S+", re.I)
DOMAIN_RE = re.compile(r"\b[a-z0-9-]{2,}\.(com|in|io|ai|dev|co|org|net|app)(/\S*)?\b", re.I)
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
NEWS_OPENING_RE = re.compile(
    rf"\b(on|since|from) \d{{1,2}} ({_MONTHS})\b|\b\d{{1,2}} ({_MONTHS})\b.*\b(launched|announced|released|rolled out|unveiled)\b"
    r"|\b(just |has |have )?(launched|announced|unveiled|rolled out)\b",
    re.I,
)
TEMPLATE_RE = re.compile(r"^(old way|new way|the catch)\b", re.I | re.M)
# "It's not X. It's Y." / "This isn't about X, it's about Y" - the most common AI rhythm on LinkedIn
AI_CONTRAST_RE = re.compile(r"\b(it'?s|it is|this is|that'?s|that is)\s+(not|n't)\b[^.!?\n]{1,60}[.,;:]\s*(it'?s|it is|this is|that'?s)\b"
                            r"|\b(isn'?t|wasn'?t|aren'?t)\s+(just\s+)?about\b[^.!?\n]{1,60}[.,;:]\s*(it'?s|it is)\s+about\b", re.I)
PLACEHOLDER_RE =re.compile(r"\[(insert|your|name|link|topic|x)[^\]]*\]|\{\{|\}\}|lorem ipsum|TODO", re.I)


@dataclass
class Issue:
    severity: str  # "hard" blocks publishing, "soft" triggers a rewrite when possible
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.severity}] {self.message}"


def banned_phrases() -> list[str]:
    if not paths.BANNED_FILE.exists():
        return []
    out = []
    for line in paths.BANNED_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line.lower())
    return out


def autofix(text: str) -> str:
    """Safe mechanical clean-ups. Never changes meaning."""
    t = text.replace("\r\n", "\n").strip()
    if len(t) > 2 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1].strip()
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)          # markdown bold does not render on LinkedIn
    t = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", t)
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.M)     # markdown headings
    t = re.sub(r"\s*—\s*", " - ", t)            # em dash: the #1 "written by AI" tell
    t = re.sub(r"\s+–\s+", " - ", t)
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


def hashtags(text: str) -> list[str]:
    return HASHTAG_RE.findall(text)


def first_line(text: str) -> str:
    for line in text.strip().splitlines():
        if line.strip():
            return line.strip()
    return ""


def check(text: str, cfg: dict, corpus: list[dict], topic: str = "", today: date | None = None) -> list[Issue]:
    c = cfg["content"]
    issues: list[Issue] = []
    n = len(text)
    today = today or date.today()

    if n == 0:
        return [Issue("hard", "empty", "Post is empty.")]
    if n > c["max_chars"]:
        sev = "hard" if n > c["max_chars"] * 1.12 else "soft"
        issues.append(Issue(sev, "too_long", f"Too long: {n} characters (limit {c['max_chars']}). Cut it down."))
    if n < c["min_chars"]:
        sev = "hard" if n < c["min_chars"] * 0.6 else "soft"
        issues.append(Issue(sev, "too_short", f"Too short: {n} characters (aim for at least {c['min_chars']})."))
    if PLACEHOLDER_RE.search(text):
        issues.append(Issue("hard", "placeholder", "Contains a placeholder / unfinished text."))
    if not c.get("allow_links"):
        if URL_RE.search(text):
            issues.append(Issue("hard", "link", "Contains a link. Links in the body cut reach - remove it."))
        elif DOMAIN_RE.search(text):
            issues.append(Issue("soft", "domain", f"Mentions a domain ({DOMAIN_RE.search(text).group(0)}); LinkedIn turns it into a link. Use the product name instead."))

    hook = first_line(text)
    opening = " ".join([ln.strip() for ln in text.strip().splitlines() if ln.strip()][:2])
    if NEWS_OPENING_RE.search(opening):
        issues.append(Issue("soft", "news_opening", "Opens with a date or a launch. Lead with an opinion, a joke or a money/hours number; the news can come later in one line."))
    if len(TEMPLATE_RE.findall(text)) >= 2:
        issues.append(Issue("soft", "old_template", "Uses the old template (Old way / New way / The catch). Pick a different structure."))
    if len(hook) > 110:
        issues.append(Issue("soft", "long_hook", f"First line is {len(hook)} chars. Hook must be under 110 so it shows before '...see more'."))
    tags = hashtags(text)
    if len(tags) < c["hashtags_min"] or len(tags) > c["hashtags_max"]:
        issues.append(Issue("soft", "hashtags", f"Has {len(tags)} hashtags; use {c['hashtags_min']}-{c['hashtags_max']} at the end."))
    emojis = EMOJI_RE.findall(text)
    if len(emojis) > c["max_emojis"]:
        issues.append(Issue("soft", "emojis", f"{len(emojis)} emojis; max {c['max_emojis']}."))

    low = text.lower()
    found = [p for p in banned_phrases() if p in low]
    if found:
        issues.append(Issue("soft", "ai_phrases", "Sounds AI-written, remove: " + ", ".join(f'"{p}"' for p in found[:8])))
    m = AI_CONTRAST_RE.search(text.replace("\u2019", "'"))
    if m:
        issues.append(Issue("soft", "ai_contrast", f"\"{m.group(0)[:70]}\" is the classic AI 'it's not X, it's Y' line. Say it plainly, the way you'd say it to a friend."))

    # a wall of text = a long line, or a long paragraph made of few lines (lists with many short lines are fine)
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    long_line = any(len(ln) > 210 for ln in text.splitlines())
    dense = any(len(p) > 300 and len(p.splitlines()) <= 2 for p in paras)
    if long_line or dense:
        issues.append(Issue("soft", "wall_of_text", "A line or paragraph is too long to scan. Break it into short lines."))

    body = HASHTAG_RE.sub("", text).strip()
    tail = body[-220:]
    if "?" not in tail:
        issues.append(Issue("soft", "no_cta", "Ends without a question for comments. Close with one specific, easy-to-answer question."))

    # ---- no-repeat checks
    limit = float(c.get("similarity_limit", 0.42))
    score, hit = similarity.most_similar(text, corpus)
    if hit and score >= limit:
        issues.append(Issue("hard", "repeat", f"Too similar ({score:.2f}) to the post from {hit.get('date') or 'your archive'} about \"{hit.get('topic','')}\". Pick a different topic/angle."))
    elif hit and score >= limit * 0.8:
        issues.append(Issue("soft", "near_repeat", f"Close ({score:.2f}) to the post from {hit.get('date') or 'archive'} about \"{hit.get('topic','')}\". Make the angle clearly different."))

    if topic:
        cutoff = (today - timedelta(days=int(c.get("avoid_repeat_days", 60)))).isoformat()
        for p in corpus:
            if p.get("date") and p["date"] < cutoff:
                continue
            ts = similarity.topic_similarity(topic, p.get("topic", ""))
            if ts >= 0.75 and len(similarity.tokens(topic)) >= 2:
                issues.append(Issue("hard", "topic_repeat", f"Topic \"{topic}\" was already covered on {p.get('date') or 'earlier'} (\"{p.get('topic')}\")."))
                break

    hook_words = " ".join(hook.lower().split()[:5])
    for p in corpus:
        if hook_words and " ".join(first_line(p.get("text", "")).lower().split()[:5]) == hook_words:
            issues.append(Issue("soft", "same_opening", f"Opens with the same words as the post from {p.get('date') or 'archive'}."))
            break
    return issues


def is_publishable(issues: list[Issue]) -> bool:
    return not any(i.severity == "hard" for i in issues)


def rank(issues: list[Issue]) -> tuple[int, int]:
    return (sum(i.severity == "hard" for i in issues), sum(i.severity == "soft" for i in issues))
