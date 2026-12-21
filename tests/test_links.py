from jobbot import links


def test_redirect_to_general_careers_page_is_not_a_job():
    pan = "https://jobs.paloaltonetworks.com/en/job/petah-tikva/software-engineer-graduate-program-bootcamp/47263/101948148512"
    assert not links.leads_to_job(pan, "https://jobs.paloaltonetworks.com/en/")
    assert not links.leads_to_job("https://www.upwind.io/careers/support-student-93-57f", "https://www.upwind.io/careers")
    assert not links.leads_to_job("https://www.exodigo.com/careers/x/75.478", "https://www.exodigo.com/careers/")


def test_redirect_to_the_same_job_elsewhere_is_fine():
    assert links.leads_to_job("https://vastdata.com/careers/co/tel-aviv/96.619/qa-automation-engineer/all",
                              "https://www.comeet.com/jobs/vastdata/43.001/qa-automation-engineer/96.619")
    assert links.leads_to_job("https://boards.greenhouse.io/x/jobs/12345", "https://job-boards.greenhouse.io/x/jobs/12345")
    assert links.leads_to_job("https://a.com/job/1", "https://a.com/job/1/")


def test_drop_closed_keeps_unknown_and_email_jobs(monkeypatch):
    status = {"https://a/1": True, "https://a/2": False, "https://a/3": None}
    monkeypatch.setattr(links, "check", lambda url: status[url])
    entries = [{"key": "k1", "origin": "board", "url": "https://a/1"},
               {"key": "k2", "origin": "board", "url": "https://a/2"},
               {"key": "k3", "origin": "board", "url": "https://a/3"},
               {"key": "k4", "origin": "email", "url": "https://a/4"}]
    kept, closed = links.drop_closed(entries)
    assert [e["key"] for e in kept] == ["k1", "k3", "k4"] and [e["key"] for e in closed] == ["k2"]


def test_alert_buttons_say_the_job_closed(monkeypatch):
    from jobbot import telegram
    sent = []

    class R:
        ok = True
    monkeypatch.setattr(telegram.requests, "post", lambda url, json, timeout: sent.append((url, json)) or R())
    assert telegram.mark_closed("T", "42", 7)
    url, body = sent[0]
    assert url.endswith("/editMessageReplyMarkup") and body["message_id"] == 7
    assert "נסגרה" in body["reply_markup"]["inline_keyboard"][0][0]["text"]
