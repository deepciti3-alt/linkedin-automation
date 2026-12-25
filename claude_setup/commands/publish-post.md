---
description: Review queued LinkedIn posts here - approve, edit, reject, or publish now (after I confirm)
argument-hint: "[optional post id or date]"
---

1. Run `python main.py show $ARGUMENTS` and show me the post exactly as it will appear, with its time and status. If no id was given and several posts are waiting, list them first (`python main.py status`).
2. Ask me: approve, edit, reject, publish now, or leave it.
3. Only after I clearly say so:
   - approve: `python main.py approve <id>` (or `approve all`)
   - edit: change the text in the draft file under `posts/drafts/` (only the part below the front matter), then show it again
   - reject: `python main.py reject <id> --reason "<my reason>"`
   - publish now: `python main.py publish <id> --yes`
4. Report the result (post link, or the exact error and how to fix it). If the LinkedIn login expired, tell me to use Connect LinkedIn in the app or run `python main.py auth`.
