# Security & privacy

## How your data is handled
- **Everything runs on your computer.** There is no server and no telemetry.
- **Keys** (Gemini / Anthropic / LinkedIn client secret) are stored only in the local `.env` file. The app never sends them back to the browser and never writes them to logs.
- **LinkedIn access token** is stored in `data/linkedin_token.json` on your computer. It expires after 60 days.
- **Your LinkedIn email** from the sign-in step is never stored.
- **LinkedIn data export ZIP**: read locally, only post/profile text is kept, the ZIP is deleted after import.
- `.env`, `data/`, `posts/`, `memory/` and `logs/` are in `.gitignore`, so they are never committed if you fork or push this repo.
- The local web app listens on `127.0.0.1` only and rejects requests coming from other websites (Host and Origin checks).

## LinkedIn rules
This project uses only LinkedIn's official, self-serve API products (Share on LinkedIn, Sign In with LinkedIn using OpenID Connect). It does not scrape, automate the browser, or perform engagement actions. Please keep it that way in contributions.

## Reporting a vulnerability
Please open a [private security advisory](https://github.com/deepciti3-alt/linkedin-automation/security/advisories/new) instead of a public issue. Never include real keys or tokens in reports.
