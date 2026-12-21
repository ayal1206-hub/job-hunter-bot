"""Learn from "not relevant to me" feedback.

Every time a job is marked not relevant, the reason is recorded together with what the job
was: its field, company, region, job type and level. Repeated reasons become rules
("jobs in this field aren't for me"), which hide matching jobs from the app and stop
Telegram alerts for them. A single mark only pushes similar jobs down the list.

The same rules run in the app (docs/index.html, function learn) for marks made there; marks
made on Telegram alerts arrive here and are passed to the app inside jobs.json.
"""

import hashlib
import json
from pathlib import Path

import requests

# reason -> (job attribute it is about, how many marks make a rule)
REASONS = {
    "far":     ("region", 2),       # רחוק מדי
    "field":   ("field", 2),        # לא התחום שלי
    "company": ("company", 1),      # החברה לא מעניינת
    "hours":   ("employment", 2),   # שעות / היקף לא מתאים
    "req":     ("level", 3),        # דרישות שלא מתאימות לי
    "other":   (None, 0),           # אחר: recorded, no rule
}
REASON_LABELS = {"far": "רחוק מדי", "field": "לא התחום שלי", "company": "החברה לא מעניינת",
                 "hours": "שעות / היקף לא מתאים", "req": "הדרישות לא מתאימות", "other": "אחר"}
PENALTY = 2   # score points per earlier mark that matches, before it becomes a rule

FEEDBACK_PATH = Path("data/feedback.json")
ALERTS_PATH = Path("data/alerts.json")


def job_id(key: str) -> str:
    """Short stable id for a job, small enough for Telegram button data (64 bytes)."""
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def snapshot(e: dict) -> dict:
    """What feedback needs to remember about a job."""
    return {"field": e.get("field"), "company": e.get("company"), "region": e.get("region"),
            "employment": e.get("employment"), "level": e.get("level"), "title": e.get("title"),
            "url": e.get("url")}


def learn(feedback: list[dict]) -> list[dict]:
    """Rules from feedback items {reason, field, company, region, employment, level}."""
    # Each job counts once per reason: tapping twice on the same job is one mark.
    jobs: dict[tuple[str, str, str], set] = {}
    for item in feedback:
        attr, _ = REASONS.get(item.get("reason"), (None, 0))
        if attr and item.get(attr):
            k = (item["reason"], attr, item[attr])
            jobs.setdefault(k, set()).add(item.get("id") or item.get("title") or id(item))
    counts = {k: len(v) for k, v in jobs.items()}
    rules = []
    for (reason, attr, value), n in sorted(counts.items()):
        need = REASONS[reason][1]
        if attr == "region" and value == "south":
            need = max(need, 3)      # home region: be slower to hide it
        rules.append({"reason": reason, "attr": attr, "value": value, "count": n, "active": n >= need})
    return rules


def blocked_by(e: dict, rules: list[dict]) -> dict | None:
    """The first active rule that hides this job, if any."""
    return next((r for r in rules if r["active"] and e.get(r["attr"]) == r["value"]), None)


def penalty(e: dict, rules: list[dict]) -> int:
    return sum(PENALTY * r["count"] for r in rules if not r["active"] and e.get(r["attr"]) == r["value"])


# ---------- storage ----------

def load_feedback() -> dict:
    try:
        return json.loads(FEEDBACK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"offset": 0, "items": []}


def save_feedback(data: dict) -> None:
    FEEDBACK_PATH.parent.mkdir(exist_ok=True)
    data["items"] = data["items"][-500:]
    FEEDBACK_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_alerts() -> dict:
    try:
        return json.loads(ALERTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_alerts(alerts: dict) -> None:
    ALERTS_PATH.parent.mkdir(exist_ok=True)
    if len(alerts) > 1000:   # keep the newest
        alerts = dict(sorted(alerts.items(), key=lambda kv: kv[1].get("date", ""))[-1000:])
    ALERTS_PATH.write_text(json.dumps(alerts, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- Telegram buttons ----------

def reason_keyboard(key: str) -> dict:
    """Inline buttons under an alert: one tap = "not relevant, because ..."."""
    jid = job_id(key)
    b = lambda r: {"text": REASON_LABELS[r], "callback_data": f"nr|{r}|{jid}"}
    return {"inline_keyboard": [
        [{"text": "👎 לא רלוונטי לי, כי:", "callback_data": "nr|noop"}],
        [b("far"), b("field"), b("req")],
        [b("company"), b("hours"), b("other")],
    ]}


def collect_telegram_feedback(token: str, chat_id: str, alerts: dict, data: dict, today: str) -> int:
    """Read button taps since the last run (getUpdates) and record them.

    Works only while no webhook is set; once the Cloudflare worker receives updates it handles
    feedback itself, and this returns 0. Returns the number of new feedback items."""
    api = f"https://api.telegram.org/bot{token}"
    resp = requests.get(f"{api}/getUpdates", params={
        "offset": data.get("offset", 0), "timeout": 0,
        "allowed_updates": json.dumps(["callback_query"])}, timeout=20)
    if resp.status_code == 409:      # a webhook is set: someone else receives updates
        return 0
    resp.raise_for_status()
    new = 0
    for upd in resp.json().get("result", []):
        data["offset"] = upd["update_id"] + 1
        cq = upd.get("callback_query") or {}
        parts = (cq.get("data") or "").split("|")
        if len(parts) != 3 or parts[0] != "nr" or str((cq.get("message") or {}).get("chat", {}).get("id")) != str(chat_id):
            continue
        _, reason, jid = parts
        job = alerts.get(jid)
        if reason not in REASONS or not job:
            continue
        if any(i.get("id") == jid and i.get("reason") == reason for i in data["items"]):
            continue   # same tap again
        data["items"].append({**{k: job.get(k) for k in ("field", "company", "region", "employment", "level", "title")},
                              "reason": reason, "date": today, "via": "telegram", "id": jid})
        new += 1
        msg = cq.get("message") or {}
        try:   # replace the buttons with a note, so it's clear the mark was received
            requests.post(f"{api}/editMessageReplyMarkup", json={
                "chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                "reply_markup": {"inline_keyboard": [[{"text": f"✓ נלמד: {REASON_LABELS[reason]}",
                                                       "callback_data": "nr|noop"}]]}}, timeout=20)
        except (requests.RequestException, KeyError):
            pass
    return new
