import json

import requests

from jobbot import ai_review

CFG = {"ai": {"profile": "Second-year CS student, Java and C++.", "max_per_run": 2, "pause_seconds": 0,
              "models": ["gone-model", "good-model"]}}


class Resp:
    def __init__(self, status, payload=None):
        self.status_code, self._payload = status, payload
        self.ok = 200 <= status < 300

    def json(self):
        return self._payload


def gemini(out):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]}


def entry(key, **kw):
    return {"key": key, "title": "Student Developer", "company": "Acme", "url": f"https://x/{key}",
            "origin": "board", "tier": "hot", "score": 90, "reasons": ["student"], **kw}


def make(posts, fetch=lambda url: "Java, C++, student position"):
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        return posts.pop(0)
    return ai_review.Reviewer("key", CFG, post=post, fetch=fetch, sleep=lambda s: None), calls


def test_falls_back_to_next_model_and_parses():
    r, calls = make([Resp(404), Resp(200, gemini({"fit": 88, "verdict": "apply", "why_he": "דורשים Java"}))])
    out = r.review(entry("a"))
    assert out["fit"] == 88 and out["verdict"] == "apply" and out["model"] == "good-model"
    assert "gone-model" in calls[0][0] and "good-model" in calls[1][0]
    assert "Java, C++" in calls[1][1]["json"]["contents"][0]["parts"][0]["text"]


def test_bad_output_is_ignored():
    r, _ = make([Resp(200, {"candidates": []})])
    assert r.review(entry("a")) is None


def test_network_error_is_ignored():
    def boom(*a, **k):
        raise requests.ConnectionError()
    r = ai_review.Reviewer("key", {"ai": {**CFG["ai"], "models": ["m"]}}, post=boom,
                           fetch=lambda u: "", sleep=lambda s: None)
    assert r.review(entry("a")) is None


def test_review_all_uses_cache_limits_and_vetoes():
    good = Resp(200, gemini({"fit": 30, "verdict": "skip", "why_he": "דורשים 3 שנות ניסיון"}))
    r, calls = make([good, Resp(200, gemini({"fit": 70, "verdict": "maybe", "why_he": "סביר"}))])
    cache = {"cached": {"fit": 90, "verdict": "apply", "why": "מעולה", "v": ai_review.VERSION}}
    entries = [entry("cached"), entry("alert1"), entry("alert2"), entry("hot3")]
    n = ai_review.review_all(entries, cache, r, wants_alert=lambda e: e["key"].startswith("alert"))
    assert n == 2 and len(calls) == 2                      # limited to max_per_run, cache not re-asked
    assert entries[0]["ai"]["verdict"] == "apply"          # cached review attached
    assert ai_review.vetoed(entries[1]) and not ai_review.vetoed(entries[2])
    assert entries[1]["reasons"][-1].startswith("🤖 לא מתאים (30)")
    assert "hot3" not in cache                             # over the limit: next run


def test_no_key_changes_nothing():
    r = ai_review.Reviewer(None, CFG)
    entries = [entry("a")]
    assert ai_review.review_all(entries, {}, r, wants_alert=lambda e: True) == 0
    assert "ai" not in entries[0] and not ai_review.vetoed(entries[0])


def test_email_jobs_are_not_fetched():
    fetched = []
    r, _ = make([Resp(200, gemini({"fit": 60, "verdict": "maybe", "why_he": "x"}))],
                fetch=lambda u: fetched.append(u) or "")
    r.review(entry("e", origin="email"))
    assert fetched == []
