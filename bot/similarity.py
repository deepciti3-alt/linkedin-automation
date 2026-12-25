"""Cheap, dependency-free text similarity used by the no-repeat check."""
from __future__ import annotations

import re

_STOP = set(
    """a an the and or but if of to in on for with at by from is are was were be been being it its this that these
    those you your yours i me my we our us they them their he she his her as not no so do does did doing have has had
    can could will would should just than then there here what when where which who whom why how all any both each few
    more most other some such only own same too very also into out up down over under again further once about
    because until while am get got make made like one two now new use using used really still even much many
    dont don't im i'm it's thats that's youre you're""".split()
)
_HASHTAG = re.compile(r"(?<![\w#])#\w+")


def tokens(text: str) -> list[str]:
    text = _HASHTAG.sub(" ", text.lower())
    return [w for w in re.findall(r"[a-z0-9]+", text) if len(w) > 2 and w not in _STOP]


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(t1: str, t2: str) -> float:
    """0..1. Blend of word overlap and two-word-phrase overlap (phrases catch near copies)."""
    a, b = tokens(t1), tokens(t2)
    uni = _jaccard(set(a), set(b))
    bi = _jaccard(set(zip(a, a[1:])), set(zip(b, b[1:])))
    return round(min(1.0, 0.65 * uni + 0.35 * min(1.0, bi * 2.0)), 3)


def topic_similarity(t1: str, t2: str) -> float:
    a, b = set(tokens(t1)), set(tokens(t2))
    if not a or not b:
        return 0.0
    # overlap relative to the smaller topic: "AI agents" vs "AI agents for HR teams" counts as a repeat
    return round(len(a & b) / min(len(a), len(b)), 3)


def most_similar(text: str, corpus: list[dict]) -> tuple[float, dict | None]:
    best, hit = 0.0, None
    for p in corpus:
        s = similarity(text, p.get("text", ""))
        if s > best:
            best, hit = s, p
    return min(best, 1.0), hit
