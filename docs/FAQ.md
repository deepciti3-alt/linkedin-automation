# FAQ: LinkedIn Automation (AI LinkedIn post generator & scheduler)

### Is it really free?
Yes. The software is open source under the MIT license. You bring your own AI: a Google Gemini key has a free tier that covers a normal week of posts and images for most people. Claude Code users can use their existing subscription.

### Is LinkedIn automation safe? Will my account get banned?
This tool only uses the **official LinkedIn API** ("Share on LinkedIn") with a developer app you own and permissions you approve. It does not scrape LinkedIn, does not control your browser, does not auto-like, auto-comment, auto-connect or send messages. By default it posts at most once a day. That is the same way scheduling tools like Buffer or Hootsuite post.

### How does it write in my voice?
In setup you import your LinkedIn data export (or paste a few posts). The AI studies how you write (your hooks, line length, emojis, humour, language, typical endings, the topics you know) and saves a voice guide plus your real stories on your computer. Every post is written with that guide, and it keeps learning from your edits and rejections.

### Why can't it just read my profile from a LinkedIn URL?
LinkedIn's API does not let normal apps read a member's past posts, and scraping the website breaks LinkedIn's rules (and can get accounts restricted). LinkedIn's own "Get a copy of your data" export is the safe, legal way, and it gives the best results.

### Which AI models does it use?
- Writing and research: Claude Code (if installed), Google Gemini (with Google Search grounding) or the Anthropic API. It picks the best available and falls back automatically.
- Images: Google Gemini image models, checked by a second Gemini model for spelling.
- Carousels: designed locally (PDF), no AI image needed.

### Does my computer need to be on?
At posting time, or later the same day: it catches up when the computer wakes (until 9:30 PM by default). On Windows it also creates a wake task. If you want 24/7 posting, run it on an always-on PC or a small server.

### Can I approve posts before they go live?
Yes. Choose "Only post what I approve" in setup or Settings. The default is "show me first, post anyway if I don't reply", with a reminder a few hours before.

### Can it write in Hindi, Hinglish or other languages?
Yes. It detects the language of your past posts. You can change it any time in Settings → My profile (for example "Simple English with a little Hinglish" or "Spanish").

### Can I post to a LinkedIn company page?
Not yet: personal profiles only. Company pages need extra LinkedIn API approval. Contributions welcome.

### Where are my keys and data stored?
Only on your computer: keys in the `.env` file, your posts in `posts/`, your learning data in `data/` and `memory/`. All of these are git-ignored, so they are never uploaded if you fork or push the code.

### How do I change the number of posts, days or times?
Settings → Days and times / Weekly mix. Default: 5 posts a week, Monday to Friday, 9:00 AM in your time zone.

### My LinkedIn token expired
LinkedIn tokens last 60 days. The app shows a "Reconnect LinkedIn" button before it expires: click it and press Allow.

### I'm a developer. Can I customise the prompts?
Yes. All writing rules are plain text in `prompts/` (`ghostwriter.md`, `week_plan.md`, `editor.md`, `image_sop.md`, `playbook.yaml`). Defaults are in `config.yaml`.
