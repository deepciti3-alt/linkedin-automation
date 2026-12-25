"""Every file and folder the bot uses, in one place."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("LI_BOT_ROOT") or Path(__file__).resolve().parent.parent)

CONFIG_FILE = ROOT / "config.yaml"
ENV_FILE = ROOT / ".env"

PROMPTS = ROOT / "prompts"
GHOSTWRITER_PROMPT = PROMPTS / "ghostwriter.md"
PLAYBOOK_FILE = PROMPTS / "playbook.yaml"
BANNED_FILE = PROMPTS / "banned_phrases.txt"
LEARN_PROMPT = PROMPTS / "weekly_review.md"
WEEK_PLAN_PROMPT = PROMPTS / "week_plan.md"
WEEK_WRITE_PROMPT = PROMPTS / "week_write.md"
EDITOR_PROMPT = PROMPTS / "editor.md"
FONTS = Path(__file__).resolve().parent / "assets" / "fonts"

MEMORY = ROOT / "memory"
LEARNINGS_FILE = MEMORY / "learnings.md"
VOICE_FILE = MEMORY / "voice_samples.md"
STORIES_FILE = MEMORY / "my_stories.md"
PAST_POSTS = MEMORY / "past_posts"
ARCHIVE = MEMORY / "archive"

POSTS = ROOT / "posts"
DRAFTS = POSTS / "drafts"
PUBLISHED = POSTS / "published"
TRACKER_CSV = POSTS / "posts_tracker.csv"
CAROUSELS = POSTS / "carousels"

DATA = ROOT / "data"
HISTORY_FILE = DATA / "history.json"
STATE_FILE = DATA / "state.json"
TOKEN_FILE = DATA / "linkedin_token.json"
LOCK_FILE = DATA / ".lock"
SETTINGS_FILE = DATA / "settings.json"
PROGRESS_FILE = DATA / "progress.json"
REJECTED_FILE = DATA / "rejected.json"
ORIGINALS = DATA / "originals"

WEB = Path(__file__).resolve().parent / "web"

# Token files from the older version of this tool (read-only, never overwritten)
LEGACY_TOKEN_FILES = [
    ROOT / "linkedin_token.json",
    ROOT / "linkedin_token.txt",
    ROOT / "linkedin_token",
    ROOT / "token.json",
]

LOGS = ROOT / "logs"
LOG_FILE = LOGS / "bot.log"
NOTIFY_LOG = LOGS / "notifications.log"
SCRIPTS = ROOT / "scripts"


def ensure_dirs() -> None:
    for d in (PROMPTS, MEMORY, PAST_POSTS, ARCHIVE, POSTS, DRAFTS, PUBLISHED, CAROUSELS, DATA, LOGS, SCRIPTS):
        d.mkdir(parents=True, exist_ok=True)
