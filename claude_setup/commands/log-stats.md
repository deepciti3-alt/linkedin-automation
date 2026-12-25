---
description: Record LinkedIn numbers (impressions, reactions, comments, reposts) for recent posts
---

1. Run `python main.py history -n 8` and list the posts that have no numbers yet (date, topic, link).
2. Ask me for each post's impressions, reactions, comments and reposts (I can paste them in any format, e.g. "28 oct: 1.2k, 40, 9, 2").
3. Save each one with:
   `python main.py stats --id <date-or-id> --impressions N --reactions N --comments N --reposts N`
4. Then give me a 3-line read: which post did best, which pillar/format is winning so far, one thing to try next week.
