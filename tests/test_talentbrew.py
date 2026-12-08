from jobbot import sources

PAGE = """<ul class="section29__search-results-ul"><li>
<a class="section29__search-results-link" href="/en/job/tel-aviv/qa-student-cortex/47263/111" data-job-id="111">
  <h2 class="section29__search-results-job-title">QA Student &amp; Intern (Cortex)</h2>
  <div><span class="section29__result-location newLoc">Tel Aviv-Yafo, Israel</span></div></a></li>
<li><a class="section29__search-results-link" href="/en/job/southern-district/dev/47263/222" data-job-id="222">
  <h2 class="section29__search-results-job-title">Software Engineer (Be'er Sheva)</h2>
  <span class="section29__result-location">Be'er Sheva, Israel</span></a></li></ul>"""


class R:
    def __init__(self, text, code=200): self.text, self.status_code = text, code


def test_talentbrew_listing_pages(monkeypatch):
    calls = []
    def get(url, **kw):
        calls.append(url)
        return R(PAGE if url.endswith("/2") and len(calls) == 1 else "<ul></ul>")
    monkeypatch.setattr(sources.requests, "get", get)
    jobs = sources.fetch_talentbrew({"name": "PAN", "url": "https://jobs.example.com/en/location/israel-jobs/1/2/2"})
    assert [j.title for j in jobs] == ["QA Student & Intern (Cortex)", "Software Engineer (Be'er Sheva)"]
    assert jobs[0].url == "https://jobs.example.com/en/job/tel-aviv/qa-student-cortex/47263/111"
    assert jobs[1].location == "Be'er Sheva, Israel"
    assert calls == ["https://jobs.example.com/en/location/israel-jobs/1/2/2",
                     "https://jobs.example.com/en/location/israel-jobs/1/2/2/2"]
