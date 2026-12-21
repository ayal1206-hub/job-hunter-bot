"""Send alerts through the Telegram Bot API."""

import html
import time

import requests

API = "https://api.telegram.org/bot{token}/sendMessage"
EMPLOYMENT = {"student": "משרת סטודנט", "part": "משרה חלקית", "full": "משרה מלאה"}


def _alert_reason(entry: dict) -> str | None:
    from .pipeline import alert_reason   # late import: pipeline imports scoring, not telegram
    return alert_reason(entry)


def mark_closed(token: str, chat_id: str, message_id: int) -> bool:
    """Replace an alert's buttons with a note that the position has closed."""
    resp = requests.post(f"https://api.telegram.org/bot{token}/editMessageReplyMarkup", json={
        "chat_id": chat_id, "message_id": message_id,
        "reply_markup": {"inline_keyboard": [[{"text": "⛔ המשרה נסגרה, הקישור כבר לא מוביל אליה",
                                               "callback_data": "nr|noop"}]]}}, timeout=20)
    return resp.ok


def format_hot(entry: dict, app_url: str | None = None) -> str:
    """Immediate alert for a 🔥 job."""
    where = entry["location"] or {"south": "דרום", "center": "מרכז", "north": "צפון"}.get(entry["region"], "")
    lines = [
        f"🔥 <b>{html.escape(entry['title'])}</b>",
        f"🏢 {html.escape(entry['company'])}" + (f"  ·  📍 {html.escape(where)}" if where else ""),
        "✅ " + html.escape(" · ".join(entry["reasons"])),
        *([f"🎯 {html.escape(why)}"] if (why := _alert_reason(entry)) else []),
        "📄 CV: " + ("Tech (English)" if entry["cv"] == "tech" else "General (Hebrew)"),
        f'<a href="{html.escape(entry["url"], quote=True)}">View and apply</a>',
    ]
    if app_url:
        lines.append(f'<a href="{html.escape(app_url, quote=True)}">All jobs</a>')
    return "\n".join(lines)


class Telegram:
    def __init__(self, token: str | None, chat_id: str | None):
        self.token = token
        self.chat_id = chat_id

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, text: str, reply_markup: dict | None = None) -> int | None:
        if not self.enabled:
            print("--- (dry run, Telegram not configured) ---")
            print(text)
            return None
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        resp = requests.post(API.format(token=self.token), json=payload, timeout=20)
        if resp.status_code == 429:
            retry = resp.json().get("parameters", {}).get("retry_after", 5)
            time.sleep(retry)
            return self.send(text, reply_markup)
        resp.raise_for_status()
        return (resp.json().get("result") or {}).get("message_id")
        time.sleep(1)  # stay well under Telegram's rate limits
