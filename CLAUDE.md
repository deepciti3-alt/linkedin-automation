# LinkedIn Automation (LinkedIn Ghostwriter) - guide for Claude Code

This folder is a local LinkedIn automation app. Once a week (Saturday 6 PM by default) it runs 3 stages: research (web search) -> write (`prompts/ghostwriter.md`) -> editor checklist (`prompts/editor.md`, rewrite/regenerate until it passes). Default: 5 posts a week (Mon-Fri) with a mix of AI poster images, text posts and one PDF carousel. Posts are written for the author described in Settings -> My profile (`data/settings.json` overrides `config.yaml`), in the voice from `memory/voice_samples.md`, using only real stories from `memory/my_stories.md`. The owner approves, edits, rejects or regenerates posts in the local app (http://localhost:8787); posts go live via the official LinkedIn API.

## If the prompt starts with [AUTOMATION]
You are being run headless by `bot/writer.py`. Follow that prompt exactly, use web search when it asks, and return only the requested JSON. Do not edit files and do not run commands.

## Interactive use (the owner is chatting with you)
Slash commands (installed into `.claude/commands/` from `claude_setup/`):
- `/generate-week` - run the weekly batch now
- `/write-post [topic]` - research + write one post together and queue it
- `/publish-post [id]` - review queued posts: approve, edit, reject, or publish now (only after the owner says yes)
- `/log-stats` - record impressions/reactions/comments
- `/status` - what's scheduled, what's waiting, health

Always use `python main.py <command>` for actions (`python main.py help` lists them). Never call the LinkedIn API yourself.

## Rules
- **Never publish without the owner's explicit "yes" in this conversation.**
- Follow `prompts/ghostwriter.md` for every post. Before writing, read `memory/learnings.md`, `memory/voice_samples.md`, `memory/my_stories.md` and check recent topics with `python main.py history -n 30`.
- Never invent facts, clients, numbers or stories.
- Never read or print `.env` or any token file.
- Explain changes to `config.yaml` or `data/settings.json` to the owner before editing them.
