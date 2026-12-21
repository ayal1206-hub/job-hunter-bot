"""Make sure every job link opens the job itself.

When a company closes a position, its link usually redirects to the general careers page
(Palo Alto Networks, Comeet sites, ...). Such jobs are dropped from the list, so a link in
the app or in an alert always opens a specific, open position."""

import concurrent.futures as cf
import re
from urllib.parse import urlsplit

import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (job-hunter-bot; personal job alerts)"}
_ID = re.compile(r"[0-9]{5,}|[0-9A-F]{2}\.[0-9A-F]{3}", re.I)   # numeric ids, Comeet uids (96.619)


def leads_to_job(url: str, final_url: str) -> bool:
    """False when the request for `url` ended on a general page instead of the job."""
    a, b = urlsplit(url), urlsplit(final_url)
    if (a.netloc, a.path.rstrip("/")) == (b.netloc, b.path.rstrip("/")):
        return True
    path = b.path.strip("/")
    if path.count("/") < 1 and not _ID.search(b.path + "?" + b.query):
        return False                                    # site root or /careers
    ids = set(_ID.findall(a.path + "?" + a.query))
    if ids and not ids & set(_ID.findall(b.path + "?" + b.query)):
        return False                                    # the job's id was lost on the way
    return True


def check(url: str) -> bool | None:
    """True: the job page. False: redirected to a general page or gone (404/410).
    None: unknown (rate limit, blocked, network) - the job is kept."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
    except requests.RequestException:
        return None
    if resp.status_code in (404, 410):
        return False
    if resp.status_code != 200:
        return None
    return leads_to_job(url, resp.url)


def drop_closed(entries: list[dict], workers: int = 8) -> tuple[list[dict], list[dict]]:
    """(kept, closed) for board jobs; email jobs are kept as they are."""
    board = [e for e in entries if e.get("origin") == "board"]
    with cf.ThreadPoolExecutor(workers) as pool:
        results = dict(zip((e["key"] for e in board), pool.map(lambda e: check(e["url"]), board)))
    closed = [e for e in board if results.get(e["key"]) is False]
    keys = {e["key"] for e in closed}
    return [e for e in entries if e["key"] not in keys], closed
