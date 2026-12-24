# Job Hunter Bot

A personal job-search assistant that scans about 3,000 open positions every hour, reads each description the way a recruiter would, and sends me on Telegram only the jobs that a second-year CS student in the south of Israel can actually apply to. Everything else waits in a small Telegram Mini App, ranked and filterable.

I built it during my second year of a Computer Science degree, after weeks of refreshing career pages by hand. It runs for free on GitHub Actions, with no server.

<p align="center">
  <img src="docs/assets/app-list.png" width="300" alt="The Mini App: jobs ranked for me, with filters by job type, region and field">
  &nbsp;&nbsp;
  <img src="docs/assets/app-not-relevant.png" width="300" alt="Marking a job as not relevant: the bot asks why and learns from the answer">
</p>

## What it does

- **Scans 34 company career boards** (Greenhouse, Comeet and TalentBrew sites: Wiz, Upwind, Palo Alto Networks, Samsung, Nebius and more) plus the job-alert emails of sites that don't allow scraping (AllJobs, Drushim, LinkedIn, Workday).
- **Reads every description**, not just the title: years of experience, Master's-only or degree-holders-only roles, minimum GPA, "final year students only", "2+ years left until graduation", other disciplines only ("accounting students"), remote work, housing or travel paid, and visa sponsorship for internships abroad.
- **Scores and filters**: student, junior and possible-fit roles stay; senior roles and jobs I can't apply to are dropped. Each job shows the reasons behind its score.
- **Alerts only the best matches** on Telegram: a student position in a CS field, open to a second-year student, in the south, from home, or in the center with housing or travel paid. US internships that don't require US work authorization are flagged too.
- **Learns from "not relevant"**: marking a job asks why (too far, not my field, requirements, company, hours). Repeated reasons become rules that hide similar jobs; a single mark only pushes them down. Every rule is shown and can be undone.
- **Gets a second opinion from an LLM** on the jobs that matter: every alert candidate and new top-tier job is sent to Gemini with my profile, which returns a fit score, a verdict and one sentence on why ("requires C# and Azure, you know Java and C++"). A clear blocker stops the alert; the job stays in the app with the reason.
- **Keeps the list clean**: duplicates and agency reposts are merged, closed positions are removed (a link that now lands on a general careers page means the job is gone), and alerts for jobs that closed say so on the message.

Applications are always sent by me. The bot finds, sorts and reports.

## How it works

```mermaid
flowchart TD
    A[GitHub Actions, hourly] --> B[Career boards: Greenhouse, Comeet, TalentBrew]
    A --> C[Gmail: job-alert emails]
    B --> D[Title filter: level, field, location]
    C --> D
    D --> E[Read the description: requirements and facts]
    E --> F[Score, drop rules, learned rules, link check]
    F --> G[docs/jobs.json]
    G --> H[Telegram Mini App on GitHub Pages]
    F --> I[Telegram alert: best matches only]
    I -- "not relevant, because..." --> J[data/feedback.json]
    H -- "not relevant, because..." --> K[Telegram CloudStorage]
    J --> F
```

| Module | What it does |
|---|---|
| `jobbot/sources.py` | Fetchers for Greenhouse and Comeet APIs and TalentBrew listing pages |
| `jobbot/email_alerts.py` | Gmail IMAP reader and parsers for AllJobs and LinkedIn alert emails; personal tracking parameters are stripped from links |
| `jobbot/filters.py` | Location, seniority and field rules, in English and Hebrew |
| `jobbot/scoring.py` | Facts read from the description, and the relevance score with its reasons |
| `jobbot/pipeline.py` | Builds the list: merge, de-duplicate, drop rules, alert rule |
| `jobbot/learning.py` | Rules learned from "not relevant" feedback; Telegram reason buttons |
| `jobbot/links.py` | Drops jobs whose link no longer opens the position |
| `docs/index.html` | The Mini App: vanilla JS, no build step, Telegram theme and CloudStorage |
| `worker/` | Multi-user version on Cloudflare Workers: CV reading with Gemini, per-user profiles and alerts |

## Design choices

- **No server.** A scheduled GitHub Actions workflow does the work and commits its state (`seen.json`, `docs/jobs.json`, `data/`) back to the repo; GitHub Pages serves the app.
- **Respectful sources.** Only public APIs and listing pages that `robots.txt` allows. Sites that forbid scraping are read through their own alert emails, from my inbox.
- **Each description is read once.** Facts are cached in `data/facts.json` with a version number, so improving the rules re-reads everything once and nothing more.
- **Rules first, LLM last.** Rules filter all ~3,000 jobs for free and explain every decision. The LLM only sees the 10-20 jobs that survive, where judging the fit to one person is what rules do badly. Reviews are cached (`data/ai.json`), so each job costs one call, and the bot runs as before without an API key.
- **Rules you can see.** Every score lists its reasons, and every learned rule can be forgotten from the app.
- **Fails soft.** A board that's down, a Gmail error or a Telegram error never breaks a run.

## Running it yourself

1. Create a Telegram bot with [@BotFather](https://t.me/BotFather) and get your chat id.
2. Add repository secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Optional, for the email relay: `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` (a Google app password); for the LLM review, `GEMINI_API_KEY` and your profile under `ai:` in `config.yaml`.
3. Edit [`config.yaml`](config.yaml): regions, keywords, companies, your graduation date, and the drop rules.
4. Enable GitHub Actions, set **Settings → Pages → Source** to **GitHub Actions**, and set the bot's menu button to the Pages URL in @BotFather.

Run locally (alerts are printed instead of sent when no token is set):

```bash
pip install -r requirements.txt
python -m jobbot.main          # one scan
python -m jobbot.main --check  # which boards work, and how many jobs each has
python -m pytest               # 124 tests
cd worker && node --test       # 42 tests for the multi-user worker
```

## Tech

Python 3.12 · requests · PyYAML · pytest · GitHub Actions · GitHub Pages · Telegram Bot API and Mini Apps · vanilla JavaScript · Cloudflare Workers and KV · Gemini API
