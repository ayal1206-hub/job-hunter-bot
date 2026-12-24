"""Second opinion from an LLM on the jobs that matter most.

The rule-based pipeline (filters.py, scoring.py) handles all ~3,000 jobs: it is fast, free
and explainable. Rules are weak at one thing: judging whether a specific role fits a specific
person ("C# backend with Azure" vs. "student who knows Java and C++"). So only the jobs that
can trigger an alert, plus the new top-tier ones, are sent to Gemini together with the
owner's profile. Gemini returns a fit score, a verdict and one Hebrew sentence explaining it.

- Reviews are cached by job key (data/ai.json), so each job is reviewed once.
- At most `max_per_run` new reviews per run, to stay inside the free tier.
- A "skip" verdict stops the Telegram alert; the job still appears in the app with the reason.
- Without GEMINI_API_KEY, or when Gemini fails, the bot works exactly as before.
"""

import json
import time

import requests

from .details import fetch_description

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
VERSION = 2
DESCRIPTION_CHARS = 6000

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "fit": {"type": "INTEGER"},
        "verdict": {"type": "STRING", "enum": ["apply", "maybe", "skip"]},
        "why_he": {"type": "STRING"},
    },
    "required": ["fit", "verdict", "why_he"],
}

PROMPT = """You screen job ads for one candidate, like a careful recruiter.

Candidate profile:
{profile}

Job:
Title: {title}
Company: {company}
Location: {location}
Description:
{description}

Decide how well this job fits the candidate right now.
- fit: 0-100. 80+ = strong match he should apply to today; 50-79 = possible; below 50 = poor.
- verdict: "apply", "maybe" or "skip". Use "skip" only for clear blockers: required experience or
  degree he does not have, a field he does not study, or a location he cannot reach.
- why_he: ONE short Hebrew sentence (max 20 words) with the main reason. Name concrete skills or
  requirements from the ad. No greetings, no names.
Judge only from the ad. If the description is missing, judge from the title and say so."""


class Reviewer:
    def __init__(self, api_key: str | None, cfg: dict, post=requests.post, fetch=fetch_description,
                 sleep=time.sleep):
        ai = cfg.get("ai") or {}
        self.api_key = api_key
        self.enabled = bool(api_key) and ai.get("enabled", True)
        self.profile = (ai.get("profile") or "").strip()
        self.models = ai.get("models") or ["gemini-flash-latest"]
        self.max_per_run = int(ai.get("max_per_run", 15))
        self.pause = float(ai.get("pause_seconds", 5))
        self._post, self._fetch, self._sleep = post, fetch, sleep

    def _ask(self, prompt: str) -> dict | None:
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json",
                                 "responseSchema": SCHEMA},
        }
        for model in self.models:
            try:
                resp = self._post(API.format(model=model), params={"key": self.api_key}, json=body, timeout=60)
            except requests.RequestException:
                continue
            if resp.status_code in (404, 429, 500, 503):
                continue   # model gone or busy: try the next one
            if not resp.ok:
                return None
            try:
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                out = json.loads(text)
                fit = max(0, min(100, int(out["fit"])))
                verdict = out["verdict"] if out["verdict"] in ("apply", "maybe", "skip") else "maybe"
                why = str(out["why_he"]).strip()[:200]
            except (KeyError, IndexError, ValueError, TypeError):
                return None
            return {"fit": fit, "verdict": verdict, "why": why, "model": model, "v": VERSION}
        return None

    def review(self, entry: dict) -> dict | None:
        description = "" if entry.get("origin") == "email" else self._fetch(entry.get("url", ""))
        prompt = PROMPT.format(profile=self.profile, title=entry.get("title", ""),
                               company=entry.get("company", ""),
                               location=entry.get("location") or entry.get("region", ""),
                               description=(description or "(not available)")[:DESCRIPTION_CHARS])
        return self._ask(prompt)


def candidates(entries: list[dict], wants_alert) -> list[dict]:
    """Alert candidates first, then the rest of the top tier, best score first."""
    alert = [e for e in entries if wants_alert(e)]
    hot = [e for e in entries if e.get("tier") == "hot" and e not in alert]
    return alert + sorted(hot, key=lambda e: e.get("score", 0), reverse=True)


def apply(entry: dict, review: dict) -> None:
    """Attach a review to an entry: shown in the app and in alerts."""
    entry["ai"] = {k: review[k] for k in ("fit", "verdict", "why")}
    label = {"apply": "🤖 מתאים", "maybe": "🤖 אולי", "skip": "🤖 לא מתאים"}[review["verdict"]]
    note = f"{label} ({review['fit']}): {review['why']}"
    entry["reasons"] = [r for r in entry.get("reasons", []) if not r.startswith("🤖")] + [note]


def review_all(entries: list[dict], cache: dict, reviewer: Reviewer, wants_alert) -> int:
    """Attach cached reviews to every entry and review up to max_per_run new candidates.
    Returns the number of new reviews. Never raises."""
    for e in entries:
        if (r := cache.get(e["key"])) and r.get("v") == VERSION:
            apply(e, r)
    if not reviewer.enabled or not reviewer.profile:
        return 0
    todo = [e for e in candidates(entries, wants_alert) if e["key"] not in cache][:reviewer.max_per_run]
    done = 0
    for i, e in enumerate(todo):
        if i:
            reviewer._sleep(reviewer.pause)   # stay under the free tier's requests per minute
        try:
            r = reviewer.review(e)
        except Exception as exc:   # never break the run
            print(f"AI review: failed for {e.get('company')} ({type(exc).__name__})")
            continue
        if r:
            cache[e["key"]] = r
            apply(e, r)
            done += 1
    return done


def vetoed(entry: dict) -> bool:
    """The LLM found a clear blocker: keep the job in the app, but don't alert."""
    return (entry.get("ai") or {}).get("verdict") == "skip"
