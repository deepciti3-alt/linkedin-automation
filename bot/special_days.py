"""Configured special dates (prompts/special_days.yaml)."""
from __future__ import annotations

from datetime import date

import yaml

from . import paths

FILE = paths.PROMPTS / "special_days.yaml"


def upcoming(cfg: dict, start: date, days: int) -> list[dict]:
    try:
        data = yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    end = start.toordinal() + max(0, days)
    found = []
    for item in data.get("days", []) if isinstance(data, dict) else []:
        try: d = date.fromisoformat(str(item.get("date", "")))
        except (ValueError, TypeError): continue
        if start <= d < date.fromordinal(end): found.append(dict(item))
    return sorted(found, key=lambda x: x.get("date", ""))


def brief_for(day: dict) -> str:
    name = str(day.get("name") or "special day")
    return (f"Today is {name}. Write a warm, light festival post for {name} from an AI founder: greet people "
            f"(e.g. 'Happy New Year'), tie it to AI / tech / business in a fun, relatable way "
            "(a cute image idea: the festival + a friendly AI robot), keep it short (500-800 chars), "
            "3 hashtags including the festival one, easy question. No selling.")
