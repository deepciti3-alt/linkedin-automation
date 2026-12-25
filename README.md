<div align="center">

<img src="docs/assets/banner.png" alt="LinkedIn Automation - free AI LinkedIn post generator and auto scheduler that writes in your own voice" width="100%">

# LinkedIn Automation: Free AI LinkedIn Post Generator & Auto Scheduler

**An open-source AI LinkedIn ghostwriter that learns your profile and past posts, writes a week of posts in *your* voice, makes AI poster images and PDF carousels, and auto-publishes them on time through the official LinkedIn API.**

One-click setup · No coding · Runs on your own computer · Free with a Google Gemini key

[**Quick start**](#-quick-start-5-minutes) · [**Setup guide**](docs/SETUP_GUIDE.md) · [**Features**](#-features) · [**FAQ**](docs/FAQ.md) · [**Website**](https://deepciti3-alt.github.io/linkedin-automation/)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-one--click%20setup-0078D6?logo=windows&logoColor=white)
![macOS | Linux](https://img.shields.io/badge/macOS%20%7C%20Linux-supported-555)
![LinkedIn API](https://img.shields.io/badge/LinkedIn-official%20API-0A66C2?logo=linkedin&logoColor=white)
![AI](https://img.shields.io/badge/AI-Gemini%20%7C%20Claude-8E75B2)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

</div>

---

## What is this?

**LinkedIn Automation** is a free, open-source **LinkedIn post scheduler and AI content generator** for founders, freelancers, creators, job seekers and small businesses who want to post on LinkedIn consistently without spending hours writing.

You install it once. It reads **your own LinkedIn profile and past posts**, learns how *you* write, and then every week it:

1. **Researches** what is trending in your niche this week (web search).
2. **Writes** 5 LinkedIn posts in your voice: opinions, real stories, saveable guides, news with your take.
3. **Checks** every post with a strict AI editor (hook, value, voice, length, no "AI-sounding" words) and rewrites the weak ones.
4. **Designs** eye-catching 3D-cartoon poster images and PDF carousels for some posts.
5. **Shows** them to you in a simple app on your computer: approve, edit, regenerate or reject with one click.
6. **Publishes** them automatically at the best time, using the **official LinkedIn API** (no scraping, no browser bots, no password sharing).

It keeps learning from your edits, rejections and post numbers, so the posts get more "you" every week.

> **Not a coder?** Perfect. Download, double-click `setup.bat`, follow the friendly setup screens. That's it.

---

## ⚡ Quick start (5 minutes)

### Windows (one click)

1. **Download** this repo: click the green **Code** button above → **Download ZIP** → right-click the ZIP → **Extract All**.
2. Open the extracted folder and **double-click `setup.bat`**.
   It installs everything it needs by itself (even Python, if you don't have it), then opens the app in your browser.
3. **Follow the 5 setup screens** in the app:

| Step | What you do | Time |
|---|---|---|
| 1. Connect your AI | Paste a **free Google Gemini key** (or it auto-detects Claude Code) | 1 min |
| 2. Connect LinkedIn | Create your free LinkedIn developer app (guided, click-by-click) and click **Allow** | 3 min |
| 3. Teach it your style | Upload your LinkedIn data ZIP, or paste a few of your past posts | 1 min |
| 4. Posting times | Pick days and times (your time zone is detected automatically) | 30 sec |
| 5. Done | Click **Write my first week now** | - |

From now on it starts by itself when you turn on your computer and posts on time.

### macOS / Linux

```bash
git clone https://github.com/deepciti3-alt/linkedin-automation.git
cd linkedin-automation
bash setup.sh
```

The same setup screens open in your browser.

👉 Full step-by-step help: **[Setup guide (English)](docs/SETUP_GUIDE.md)** · **[Setup guide (Hinglish)](docs/SETUP_GUIDE_HINGLISH.md)**

---

## ✨ Features

### Writes like you, not like ChatGPT
- **Profile-aware drafting**: imports your LinkedIn data export (profile, positions, all your past posts) or pasted posts, and builds a personal **voice guide** (hooks you use, sentence length, emojis, humour, language, endings).
- Uses your **real stories only**. It never invents clients, numbers or quotes.
- Built-in **anti-AI filter**: bans words like *delve, game-changer, unlock, leverage*, em dashes and "It's not X, it's Y" lines that make readers scroll.
- **Learns every week** from what you approve, edit, reject and from your impressions, reactions and comments.

### Plans and researches for you
- A **weekly content calendar** (default 5 posts, Mon-Fri) with a smart mix: opinion, real story, saveable guide, news with your take.
- **Trend-first research**: it finds what your audience is talking about *this week* and ties it to your niche.
- **Festival and special-day posts** (editable list).
- **No repeats**: it checks your past posts and rejected topics so it never posts the same idea twice.
- **My ideas**: add your own post ideas or a whole series, and they get the first slots.

### Images and carousels
- **AI poster images** in the viral LinkedIn "cartoon infographic" style (big headline, 3D characters, punchline), checked by a second AI for spelling.
- **PDF carousels** (LinkedIn document posts) with 5 colour themes, auto-designed from the guide posts.

### Posts on autopilot, safely
- **Official LinkedIn API** (Share on LinkedIn + OpenID Connect). Your password never touches this app.
- Posts at your chosen times with small random variation so it looks human. **Catch-up posting** if your computer was asleep.
- **Approval modes**: "show me first, post anyway if I don't reply" or "only post what I approve".
- Desktop notifications, reminders before unapproved posts go live, and a 60-day token renewal reminder.

### Private by design
- Runs **100% on your own computer**. Your keys stay in a local `.env` file, your posts and data stay in local folders.
- No server, no account, no subscription, no tracking.

---

## 🤖 Which AI does it use?

| Option | Cost | Best for |
|---|---|---|
| **Google Gemini API key** (recommended for most people) | Free tier available | Writing + research + AI images with one key |
| **Claude Code** (auto-detected if installed) | Uses your Claude subscription | Best writing quality |
| **Anthropic API key** | Pay as you go | Backup writer |

You need **one** of these. The app picks the best one available automatically and falls back to another if one fails.

---

## 🧭 How it works

```
 Your profile + past posts ──► Voice guide
                                   │
 Saturday 6 PM:  Research trends ─► Plan the week ─► Write 5 posts ─► Strict editor check ─► Images & carousels
                                                                         │ (rewrite weak ones)
                                                                         ▼
 You:           Approve / edit / regenerate / reject in the app  ──►  Auto-publish on LinkedIn at your times
                                                                         │
 Every week:    Learns from your edits, rejections and post numbers ◄────┘
```

---

## 📸 The app

- **Queue**: every upcoming post exactly as it will look on LinkedIn (with the "...see more" cut), its image or carousel, the editor's score and notes. Buttons: Approve, Edit, Regenerate ("make it funnier"), Post now, Reject.
- **New post**: give a topic or brief and get a researched, checked post in minutes. Post now or schedule.
- **My ideas**: your own ideas and series.
- **Published**: every post with its LinkedIn link. Add numbers so it learns what works.
- **Settings**: my profile and voice, days and times, weekly mix, topics (genres), carousel theme, approval rules, start with computer.

---

## 🛠️ Commands (optional, for power users)

Everything is in the app, but you can also use the terminal:

```bash
python main.py setup             # install + open the setup screens
python main.py open              # open the app
python main.py doctor            # health check (AI engine, LinkedIn, schedule)
python main.py import-linkedin <LinkedIn-data.zip>   # learn from your LinkedIn data export
python main.py analyze-profile   # rebuild your voice guide
python main.py week              # write next week now
python main.py write --topic "your topic"   # write one post
python main.py status            # what's scheduled
python main.py help              # all commands
```

Using **Claude Code**? Open `claude` in this folder and use `/generate-week`, `/write-post`, `/publish-post`, `/log-stats`, `/status`.

---

## 🔒 Privacy and safety

- Uses only the **official LinkedIn API** with your own free developer app. No scraping, no auto-liking, no auto-connecting, no fake engagement, so your account stays safe.
- Your LinkedIn email is never stored. Keys are saved only in your local `.env` file, which is git-ignored.
- The local app only listens on `127.0.0.1` and blocks requests from other websites.
- Read more in [SECURITY.md](SECURITY.md).

---

## ❓ FAQ (short)

**Is this LinkedIn automation tool free?** Yes. The code is MIT licensed. With a free Gemini key it costs nothing to run.

**Will LinkedIn ban me?** It posts through LinkedIn's official API with permissions you approve, at most once a day by default. It does not scrape or automate the LinkedIn website.

**Does my computer need to be on?** Yes, at posting time (or later the same day: it catches up). It wakes the PC on Windows when possible.

**Can I write in Hindi, Hinglish, Spanish...?** Yes. It detects the language of your past posts, and you can change it in Settings.

**Can it post to a company page?** Not yet, personal profiles only. PRs welcome.

More answers: **[docs/FAQ.md](docs/FAQ.md)**

---

## 🤝 Contributing

Ideas, bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). If this saves you time, please **⭐ star the repo**, it helps other people find it.

## 📄 License

[MIT](LICENSE). Fonts: Poppins (SIL Open Font License, see `bot/assets/fonts/OFL.txt`).

<sub>Keywords: LinkedIn automation, LinkedIn post generator, AI LinkedIn post writer, LinkedIn post scheduler, LinkedIn auto poster, LinkedIn ghostwriter, LinkedIn content calendar, LinkedIn carousel maker, personal branding tool, LinkedIn API Python, auto post to LinkedIn, Gemini, Claude.</sub>
