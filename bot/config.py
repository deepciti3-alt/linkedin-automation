"""Loads config.yaml (defaults) + data/settings.json (changes made in the app) + the .env file."""
from __future__ import annotations

import copy
import json
import os
import re
from typing import Any

import yaml

from . import paths

DEFAULTS: dict[str, Any] = {
    "profile": {"name": "", "handle": "", "niche": "", "audience": "", "about_me": "", "language": "English"},
    "week": {
        "generate_on": "Sat 18:00",
        "max_posts_per_week": 5,
        "post_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
        "post_times": {
            "Mon": "09:00", "Tue": "09:00", "Wed": "09:30", "Thu": "09:00",
            "Fri": "09:30", "Sat": "10:00", "Sun": "20:30",
        },
        "time_variation_minutes": 20,
        "max_late_minutes": 240,
        "catch_up_until": "21:30",
        "festival_time": "08:30",
        "max_posts_per_day": 1,
    },
    "approval": {"ask_me": True, "auto_post_if_no_reply": True, "remind_hours_before": 3},
    "content": {
        "min_chars": 500,
        "max_chars": 1300,
        "hashtags_min": 3,
        "hashtags_max": 3,
        "max_emojis": 2,
        "allow_links": False,
        "avoid_repeat_days": 60,
        "similarity_limit": 0.42,
        "carousels_per_week": 1,
        "images_per_week": 3,
        "media_mix": {"image": 3, "text": 1, "carousel": 1},
        "editor_pass_score": 8,
        "pillars": {},
        "genres": {},
    },
    "quality": {"second_opinion_enabled": True, "second_opinion": ["gemini"],
                "gemini_models": ["gemini-3.5-flash", "gemini-2.5-flash"]},
    "images": {"signature": True},
    "carousel": {"theme": "auto", "photos": True},
    "writer": {
        "engine": "auto",
        "fallback_to_api": True,
        "claude_cli": "",
        "claude_model": "",
        "api_model": "claude-sonnet-5-5",
        "gemini_models": ["gemini-3.5-flash", "gemini-2.5-flash"],
        "timeout_seconds": 1200,
        "max_fix_rounds": 2,
    },
    "linkedin": {"api_version": "auto", "visibility": "PUBLIC"},
    "app": {"port": 8787, "autostart": True, "open_on_startup": True, "engine_every_seconds": 60},
    "timezone": "Asia/Kolkata",
}

# Older content-type keys (first version of the app) -> current post types
PILLAR_ALIASES = {
    "big_news": "trend", "tech_humor": "funny", "must_know": "educational",
    "tech_explained": "educational", "motivation": "motivational",
}


def canon_pillar(key: str | None) -> str:
    return PILLAR_ALIASES.get(key or "", key or "")


# Settings the app is allowed to change (everything else stays in config.yaml)
EDITABLE = {
    "approval": ("ask_me", "auto_post_if_no_reply", "remind_hours_before"),
    "week": ("generate_on", "post_days", "post_times", "time_variation_minutes", "catch_up_until"),
    "content": ("carousels_per_week", "images_per_week", "max_chars", "media_mix"),
    "carousel": ("theme", "photos"),
    "profile": ("name", "handle", "niche", "audience", "about_me", "language", "country", "voice_guide", "avoid", "stories"),
    "app": ("autostart", "open_on_startup"),
    "pillar_counts": None,  # {pillar_key: per_week}
    "pillar_enabled": None,  # {pillar_key: bool}
    "genre_enabled": None,  # {genre_key: bool}
    "genres": None,
    "timezone": None,
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_user_settings() -> dict:
    try:
        with open(paths.SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_user_settings(changes: dict) -> dict:
    """Validate + store changes coming from the app. Returns the stored settings."""
    cur = load_user_settings()
    for section, keys in EDITABLE.items():
        if section not in changes:
            continue
        val = changes[section]
        if keys is None:
            if isinstance(val, dict):
                if section == "genres": cur[section] = copy.deepcopy(val)
                else: cur.setdefault(section, {}).update(val)
            elif section == "timezone" and isinstance(val, str):
                cur[section] = val
            continue
        if isinstance(val, dict):
            dst = cur.setdefault(section, {})
            for k in keys:
                if k in val:
                    dst[k] = val[k]
    paths.DATA.mkdir(parents=True, exist_ok=True)
    tmp = paths.SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    os.replace(tmp, paths.SETTINGS_FILE)
    return cur


def load_config() -> dict:
    data: dict = {}
    if paths.CONFIG_FILE.exists():
        with open(paths.CONFIG_FILE, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    cfg = _deep_merge(DEFAULTS, data)
    user = load_user_settings()
    for section in ("approval", "week", "content", "carousel", "profile", "app"):
        if isinstance(user.get(section), dict):
            cfg[section] = _deep_merge(cfg[section], user[section])
    if isinstance(user.get("timezone"), str) and user["timezone"].strip():
        cfg["timezone"] = user["timezone"].strip()
    all_pillars = cfg["content"].get("pillars") or {}
    for k, n in (user.get("pillar_counts") or {}).items():
        if k in all_pillars:
            all_pillars[k]["per_week"] = max(0, int(n))
    for k, on in (user.get("pillar_enabled") or {}).items():
        if k in all_pillars:
            all_pillars[k]["enabled"] = bool(on)
    cfg["content"]["all_pillars"] = all_pillars
    mix = cfg["content"].get("media_mix") or {}
    mix = {k: max(0, min(5, int(mix.get(k, 0) or 0))) for k in ("image", "text", "carousel")}
    cfg["content"]["media_mix"] = mix
    cfg["content"]["images_per_week"] = mix["image"]
    cfg["content"]["carousels_per_week"] = mix["carousel"]
    pillars = {k: v for k, v in all_pillars.items() if (v or {}).get("enabled", True)}
    if not pillars:
        raise SystemExit("No enabled content pillars. Enable at least one in config.yaml or the app settings.")
    cfg["content"]["pillars"] = pillars
    all_genres = user.get("genres") if isinstance(user.get("genres"), dict) else cfg["content"].get("genres") or {}
    for k, on in (user.get("genre_enabled") or {}).items():
        if k in all_genres:
            all_genres[k]["enabled"] = bool(on)
    cfg["content"]["all_genres"] = all_genres
    cfg["content"]["genres"] = {k: v for k, v in all_genres.items() if (v or {}).get("enabled", True)}
    # never plan more than the weekly cap, even if more days are ticked
    cap = int(cfg["week"].get("max_posts_per_week", 5) or 5)
    cfg["week"]["max_posts_per_week"] = max(1, min(cap, 7))
    # older config files used schedule/mode - keep them working
    if "schedule" in data:
        sch = data["schedule"]
        for k in ("post_days", "post_times", "max_late_minutes", "max_posts_per_day"):
            if k in sch and k not in (data.get("week") or {}):
                cfg["week"][k] = sch[k]
    if data.get("mode") == "auto" and "approval" not in data and "approval" not in user:
        cfg["approval"]["ask_me"] = False
    cfg["schedule"] = {"timezone": cfg.get("timezone", "Asia/Kolkata"), **cfg["week"]}
    return cfg


# ---------------------------------------------------------------- .env

def load_env() -> None:
    """Minimal .env reader (KEY=VALUE). Does not override real environment variables."""
    if not paths.ENV_FILE.exists():
        return
    for raw in paths.ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if value and value[0] in "'\"" and value[-1:] == value[0]:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        if key and key not in os.environ:
            os.environ[key] = value


def env(*names: str, default: str | None = None) -> str | None:
    """First non-empty environment variable among several accepted names."""
    for n in names:
        v = os.environ.get(n)
        if v and v.strip():
            return v.strip()
    return default


def write_env_values(values: dict[str, str]) -> None:
    """Safely replace selected .env keys without disturbing comments or other values."""
    clean = {}
    for key, raw in values.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ValueError("Invalid setting name.")
        val = str(raw).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1].strip()
        if val.startswith("=") or any(ord(c) < 32 or ord(c) == 127 or c in "\x85\u2028\u2029\"'#" or c.isspace() for c in val):
            raise ValueError("That value cannot be saved. Copy it again without spaces, quotes or line breaks.")
        clean[key] = val
    lines = paths.ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if paths.ENV_FILE.exists() else []
    found = set()
    out = []
    for line in lines:
        stripped = line.strip()
        match = re.match(r"^(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=", stripped)
        if match and match.group(1) in clean:
            k = match.group(1); out.append(f"{k}={clean[k]}"); found.add(k)
        else:
            out.append(line)
    for k, v in clean.items():
        if k not in found: out.append(f"{k}={v}")
    paths.ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = paths.ENV_FILE.with_suffix(paths.ENV_FILE.suffix + ".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, paths.ENV_FILE)
    for k, v in clean.items():
        if v:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)


CLIENT_ID_KEYS = ("LINKEDIN_CLIENT_ID", "CLIENT_ID", "LI_CLIENT_ID")
CLIENT_SECRET_KEYS = ("LINKEDIN_CLIENT_SECRET", "CLIENT_SECRET", "LI_CLIENT_SECRET")
REDIRECT_KEYS = ("LINKEDIN_REDIRECT_URI", "REDIRECT_URI", "LI_REDIRECT_URI")
ACCESS_TOKEN_KEYS = ("LINKEDIN_ACCESS_TOKEN", "ACCESS_TOKEN", "LINKEDIN_TOKEN", "LI_ACCESS_TOKEN")
PERSON_URN_KEYS = ("LINKEDIN_PERSON_URN", "LINKEDIN_AUTHOR_URN", "PERSON_URN", "AUTHOR_URN", "LINKEDIN_URN")
