from jobbot import learning


def fb(reason, **job):
    return {"reason": reason, **job}


def test_repeated_reasons_become_rules():
    items = [fb("far", region="north", id="a"), fb("far", region="north", id="b"), fb("field", field="data"),
             fb("company", company="Acme"), fb("other", field="qa")]
    rules = {(r["attr"], r["value"]): r for r in learning.learn(items)}
    assert rules[("region", "north")]["active"]            # twice "too far" -> hide the north
    assert not rules[("field", "data")]["active"]           # once -> only pushed down
    assert rules[("company", "Acme")]["active"]             # one "company" mark is enough
    assert ("field", "qa") not in rules                     # "other" makes no rule


def test_home_region_needs_more_marks():
    south = [fb("far", region="south", id=str(i)) for i in range(3)]
    assert not learning.learn(south[:2])[0]["active"]
    assert learning.learn(south)[0]["active"]


def test_blocked_and_penalty():
    rules = learning.learn([fb("far", region="north", id="a"), fb("far", region="north", id="b"),
                            fb("field", field="data")])
    assert learning.blocked_by({"region": "north"}, rules)["reason"] == "far"
    assert learning.blocked_by({"region": "center", "field": "data"}, rules) is None
    assert learning.penalty({"region": "center", "field": "data"}, rules) == learning.PENALTY


def test_telegram_buttons_fit_and_round_trip(monkeypatch):
    key = "email:https://www.alljobs.co.il/Search/UploadSingle.aspx?JobID=8904096" + "x" * 200
    kb = learning.reason_keyboard(key)
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert all(len(d.encode()) <= 64 for d in datas)
    jid = learning.job_id(key)
    alerts = {jid: {"field": "qa", "company": "Acme", "region": "north", "employment": "student", "level": "student"}}

    class R:
        def __init__(self, payload, code=200): self.payload, self.status_code = payload, code
        def json(self): return self.payload
        def raise_for_status(self): pass

    edits = []
    updates = {"result": [
        {"update_id": 10, "callback_query": {"data": f"nr|far|{jid}", "message": {"chat": {"id": 42}, "message_id": 7}}},
        {"update_id": 11, "callback_query": {"data": f"nr|far|{jid}", "message": {"chat": {"id": 999}, "message_id": 8}}},
        {"update_id": 12, "callback_query": {"data": "nr|noop", "message": {"chat": {"id": 42}, "message_id": 7}}},
    ]}
    monkeypatch.setattr(learning.requests, "get", lambda *a, **k: R(updates))
    monkeypatch.setattr(learning.requests, "post", lambda url, json, timeout: edits.append(json) or R({}))
    data = {"offset": 0, "items": []}
    assert learning.collect_telegram_feedback("T", "42", alerts, data, "2026-12-06") == 1   # other chats ignored
    assert data["offset"] == 13
    assert data["items"][0]["reason"] == "far" and data["items"][0]["region"] == "north"
    assert edits[0]["reply_markup"]["inline_keyboard"][0][0]["text"] == "✓ נלמד: רחוק מדי"


def test_webhook_set_means_no_polling(monkeypatch):
    class R:
        status_code = 409
    monkeypatch.setattr(learning.requests, "get", lambda *a, **k: R())
    assert learning.collect_telegram_feedback("T", "42", {}, {"offset": 0, "items": []}, "d") == 0


def test_two_taps_on_one_job_are_one_mark():
    items = [fb("field", field="tech", id="j1"), fb("field", field="tech", id="j1")]
    rule = learning.learn(items)[0]
    assert rule["count"] == 1 and not rule["active"]
    assert learning.learn(items + [fb("field", field="tech", id="j2")])[0]["active"]
