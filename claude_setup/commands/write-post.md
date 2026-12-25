---
description: Research a trending topic and write one LinkedIn post together, then add it to the queue
argument-hint: "[optional topic or idea]"
---

Write one LinkedIn post with me.

Topic from me (may be empty): $ARGUMENTS

Steps:
1. Read `prompts/ghostwriter.md` (the rules), `memory/learnings.md`, `memory/voice_samples.md`, and the post types (`content -> pillars`) and genres (`content -> genres`) in `config.yaml`.
2. Run `python main.py history -n 30` and `python main.py status` to see recent topics and the open slots. Avoid anything already covered.
3. If I gave no topic: use web search for what's trending in my niche in the last 7 days (see my profile in config.yaml / data/settings.json). Show me 3 options in one line each (content type + topic + angle + why now) and let me pick. If I gave a topic, research it so the details are current.
4. Write the post following every rule in `prompts/ghostwriter.md` (funny/sarcastic posts: follow the humour section). Give me the post plus 2 alternative hooks. Iterate until I'm happy.
5. Save it: write the final text to `posts/drafts/_incoming.txt`, then run
   `python main.py save-draft --file posts/drafts/_incoming.txt --topic "<topic>" --pillar <post type key> --format <format> --json`
   (add `--date YYYY-MM-DD` if I asked for a specific day), then delete `posts/drafts/_incoming.txt`.
6. Show me the quality-check result and when it goes live. If there are issues, fix and save again.
Tip: for the fully automatic version (research, editor checklist, carousel) run `python main.py write --brief "<my brief>"`.
Do not publish. Publishing is `/publish-post` (or the app).
