"""Entry point: python -m jobbot.main [--check]

Every run:
  1. fetch jobs from the company boards (Greenhouse, Lever, Comeet)
  2. read job-alert emails (AllJobs, Drushim...) from Gmail, if configured
  3. keep student / junior / possible-fit roles in Israel, read each
     description and score it (see scoring.py)
  4. write docs/jobs.json - the list the Telegram mini app shows
  5. send an immediate Telegram alert only for new 🔥 jobs
"""

import argparse
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import yaml

from . import ai_review, learning, links
from .email_alerts import fetch_alert_emails, mark_as_read
from .pipeline import alert_reason, board_entries, email_entries, merge, signature, state
from .scoring import tier_emoji
from .sources import FETCHERS, SourceError
from .telegram import Telegram, format_hot, mark_closed

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
SEEN_PATH = ROOT / "seen.json"              # jobs already notified
JOBS_PATH = ROOT / "docs" / "jobs.json"     # what the mini app shows
FACTS_PATH = ROOT / "data" / "facts.json"   # cached description facts
AI_PATH = ROOT / "data" / "ai.json"         # cached LLM reviews (see ai_review.py)
REPORT_PATH = ROOT / "reports" / "check.txt"
SEEN_TTL_DAYS = 180


def load_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _load_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def load_seen() -> dict[str, str]:
    return _load_json(SEEN_PATH, {})


def save_seen(seen: dict[str, str]) -> None:
    cutoff = (date.today() - timedelta(days=SEEN_TTL_DAYS)).isoformat()
    _save_json(SEEN_PATH, dict(sorted((k, v) for k, v in seen.items() if v >= cutoff)))


def fetch_all(cfg: dict):
    jobs, failures = [], []
    for source, companies in (cfg.get("companies") or {}).items():
        fetch = FETCHERS[source]
        for company in companies or []:
            try:
                found = fetch(company)
                jobs.extend(found)
                print(f"[ok]   {source:<10} {company['name']:<20} {len(found)} jobs")
            except SourceError as exc:
                failures.append(f"{source}/{company['name']}: {exc}")
                print(f"[fail] {source:<10} {company['name']:<20} {exc}")
    return jobs, failures


def fetch_emails(cfg: dict):
    ecfg = cfg.get("email_alerts") or {}
    address, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not ecfg.get("enabled") or not (address and password):
        print("Email alerts: skipped (not configured)")
        return []
    try:
        alerts = fetch_alert_emails(address, password.replace(" ", ""), ecfg["senders"],
                                    ecfg.get("lookback_days", 3), ecfg.get("max_jobs_per_email", 10))
    except Exception as exc:  # IMAP problems must never break the run
        print(f"Email alerts: failed ({type(exc).__name__}: {exc})")
        return []
    print(f"Email alerts: {len(alerts)} emails, {sum(len(a.jobs) for a in alerts)} job links")
    LAST_ALERTS[:] = alerts
    return alerts


LAST_ALERTS: list = []   # alert emails read in this run, marked as read once the run has saved them


def mark_emails_read(cfg: dict) -> None:
    ecfg = cfg.get("email_alerts") or {}
    address, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not ecfg.get("mark_as_read") or not LAST_ALERTS or not (address and password):
        return
    try:
        n = mark_as_read(address, password.replace(" ", ""), LAST_ALERTS)
        print(f"Email alerts: marked {n} handled email(s) as read")
    except Exception as exc:  # never break the run
        print(f"Email alerts: could not mark as read ({type(exc).__name__}: {exc})")


CLOSED: list[dict] = []   # jobs whose link stopped leading to the job in this run


def build(cfg: dict, today: str) -> tuple[list[dict], list[str], int]:
    jobs, failures = fetch_all(cfg)
    facts_cache = _load_json(FACTS_PATH, {})
    fresh = board_entries(jobs, cfg, facts_cache, today) + email_entries(fetch_emails(cfg), cfg, today)
    live = {j.key for j in jobs}
    _save_json(FACTS_PATH, {k: v for k, v in facts_cache.items() if k in live})
    previous = _load_json(JOBS_PATH, {"jobs": []})["jobs"]
    entries = merge(previous, fresh, today, cfg)
    # A closed position's link redirects to the general careers page: drop it, so every link
    # opens the job itself.
    try:
        entries, closed = links.drop_closed(entries)
        CLOSED[:] = closed
        print(f"Links: {len(closed)} closed job(s) dropped" + "".join(f"\n  - {e['company']}: {e['title']}" for e in closed))
    except Exception as exc:   # never break the run
        print(f"Links: check failed ({type(exc).__name__}: {exc})")
    return entries, failures, len(jobs)


def run(cfg: dict) -> int:
    today = date.today().isoformat()
    entries, failures, scanned = build(cfg, today)
    telegram = Telegram(os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID"))

    # "Not relevant" taps on earlier alerts -> rules (see learning.py). The rules travel to the
    # app inside jobs.json and stop alerts for jobs they hide.
    feedback, alerted = learning.load_feedback(), learning.load_alerts()
    if telegram.enabled:
        try:
            n = learning.collect_telegram_feedback(telegram.token, telegram.chat_id, alerted, feedback, today)
            print(f"Feedback: {n} new 'not relevant' mark(s) from Telegram")
        except Exception as exc:   # never break the run
            print(f"Feedback: could not read Telegram ({type(exc).__name__}: {exc})")
    # Alerts for positions that have since closed: say so on the message itself. A job is
    # closed when its link now lands on a general page (CLOSED), or it left the list and its
    # link no longer opens it.
    if telegram.enabled:
        in_pool = {learning.job_id(e["key"]) for e in entries}
        closed_ids = {learning.job_id(e["key"]) for e in CLOSED}
        for jid, a in alerted.items():
            if not a.get("msg") or a.get("closed"):
                continue
            if jid not in closed_ids and (jid in in_pool or not a.get("url") or links.check(a["url"]) is not False):
                continue
            try:
                a["closed"] = mark_closed(telegram.token, telegram.chat_id, a["msg"]) and today
            except Exception as exc:
                print(f"Links: could not mark alert as closed ({type(exc).__name__})")
    learning.save_feedback(feedback)
    learning.save_alerts(alerted)   # both files always exist, for the commit step
    rules = learning.learn(feedback["items"])
    # LLM second opinion on the jobs that can alert, plus the new top tier (see ai_review.py).
    ai_cache = _load_json(AI_PATH, {})
    reviewer = ai_review.Reviewer(os.environ.get("GEMINI_API_KEY"), cfg)
    try:
        n = ai_review.review_all(entries, ai_cache, reviewer,
                                 lambda e: bool(alert_reason(e)) and not learning.blocked_by(e, rules))
        print(f"AI review: {n} new review(s)" + ("" if reviewer.enabled else " (skipped: no GEMINI_API_KEY)"))
    except Exception as exc:   # never break the run
        print(f"AI review: failed ({type(exc).__name__}: {exc})")
    live_keys = {e["key"] for e in entries}
    _save_json(AI_PATH, {k: v for k, v in ai_cache.items() if k in live_keys})
    data = state(entries, cfg)
    data["learned"] = {"rules": rules, "feedback": feedback["items"][-200:]}
    _save_json(JOBS_PATH, data)

    seen = load_seen()
    # Only the very best matches are sent (see alert_reason); the rest are in the app.
    # A repost of an already-alerted job (same title/company/place, new link) isn't sent again.
    hot = [e for e in entries if alert_reason(e) and e["key"] not in seen and "sig:" + signature(e) not in seen
           and not learning.blocked_by(e, rules) and not ai_review.vetoed(e)] if cfg.get("python_alerts", True) else []
    for e in hot:
        msg_id = telegram.send(format_hot(e, cfg.get("app_url")), reply_markup=learning.reason_keyboard(e["key"]))
        alerted[learning.job_id(e["key"])] = {**learning.snapshot(e), "date": today, "msg": msg_id}
        learning.save_alerts(alerted)
        seen[e["key"]] = seen["sig:" + signature(e)] = today
        save_seen(seen)  # save after each send so a crash never re-sends
    # Everything else is shown in the app; mark it so it never triggers an alert later.
    for e in entries:
        seen.setdefault(e["key"], today)
        seen.setdefault("sig:" + signature(e), today)
    save_seen(seen)
    mark_emails_read(cfg)   # only after the jobs are saved and alerts sent

    tiers = {t: sum(1 for e in entries if e["tier"] == t) for t in ("hot", "good", "long")}
    print(f"\nScanned {scanned} jobs -> {len(entries)} in the app "
          f"({tiers['hot']} hot, {tiers['good']} good, {tiers['long']} long shot); alerted {len(hot)}.")
    if failures:
        print(f"{len(failures)} board(s) failed:\n  " + "\n  ".join(failures))
    total_boards = sum(len(v or []) for v in (cfg.get("companies") or {}).values())
    return 1 if total_boards and len(failures) == total_boards else 0


def run_check(cfg: dict) -> None:
    """Report boards, in-area verdicts and scores; saved to reports/check.txt."""
    from . import sources
    sources.DEBUG_DIR = REPORT_PATH.parent / "debug"
    today = date.today().isoformat()
    entries, failures, _ = build(cfg, today)
    jobs_by_company: dict[str, list] = {}
    for e in entries:
        jobs_by_company.setdefault(e["company"], []).append(e)

    lines = [f"Check run {today}", ""]
    if failures:
        lines += [f"{len(failures)} board(s) failed:"] + [f"  {f}" for f in failures] + [""]
    lines.append("Jobs in the app, by company (score, tier, reasons):")
    for company, items in sorted(jobs_by_company.items()):
        lines.append(f"\n## {company}")
        for e in items:
            lines.append(f"{tier_emoji(e['tier'])} {e['score']:>3}  {e['title']}  [{e['location'] or e['region']}]"
                         f"  {e['employment']}, years={e['years']}  -> {' · '.join(e['reasons'])}")
    report = "\n".join(lines) + "\n"
    print(report)
    REPORT_PATH.parent.mkdir(exist_ok=True)
    REPORT_PATH.write_text(report, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Job Hunter Bot")
    parser.add_argument("--check", action="store_true", help="report boards and scores, no alerts")
    args = parser.parse_args()
    cfg = load_config()
    if args.check:
        run_check(cfg)
        return
    sys.exit(run(cfg))


if __name__ == "__main__":
    main()
