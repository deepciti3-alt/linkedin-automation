# Contributing

Thanks for helping make LinkedIn Automation better!

## Ground rules
- Keep it **simple for non-technical users**: every UI string in plain English, every new setting with a safe default.
- **Official LinkedIn API only.** No scraping, browser automation, auto-likes, auto-comments or connection bots.
- **Never commit secrets** or personal data (`.env`, `data/`, `posts/`, `memory/` are git-ignored on purpose).

## Dev setup
```bash
git clone https://github.com/deepciti3-alt/linkedin-automation.git
cd linkedin-automation
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt pytest
python -m pytest -q
```
Test the app on another port with a copy of the folder: set `LI_BOT_ROOT` to the copy and change `app.port` in its `config.yaml`.

## Where things are
| Path | What |
|---|---|
| `bot/webapp.py`, `bot/web/index.html` | Local app + setup wizard |
| `bot/writer.py` | AI engines (Claude Code, Gemini, Anthropic API) |
| `bot/weekly.py`, `bot/planner.py`, `bot/prompt_builder.py` | Weekly research → plan → write → editor |
| `bot/linkedin.py` | Official LinkedIn API (OAuth, posting, images, documents) |
| `bot/ai_image.py`, `bot/carousel.py` | Poster images and PDF carousels |
| `bot/scheduler.py`, `bot/core.py` | Scheduling, catch-up posting, Windows tasks |
| `prompts/` | All writing rules (plain text) |

## Pull requests
1. One change per PR, with a short "why".
2. `python -m pytest -q` passes.
3. Screenshots for UI changes (phone width + desktop).
