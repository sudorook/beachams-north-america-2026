#!/usr/bin/env python3
"""Check that every external link in the built site answers.

Collects the http(s) links from site/ and records one row per URL in the
table `link_check`. Written to be a polite client:

  - one connection per host at a time, one request per second per host;
  - HEAD requests (a one-byte ranged GET only where HEAD is refused);
  - Wikimedia Commons file pages are checked 50 at a time through its API
    instead of one page load each;
  - Retry-After is honoured, and a host that keeps answering 403 or 429 is
    left alone for the rest of the run;
  - results are kept, so a second run only asks about links not yet checked
    (--recheck asks again about the ones that failed).

ECOS species pages (/ecp/species/N) answer 200 for any number, so a 200
there proves little; those ids come from the ECOS snapshot itself and are
recorded as 'soft'.

Usage: check_links.py [--db FILE] [--site DIR] [--recheck] [--host HOST ...]
Exit status is 1 if any checked link is broken.
"""

import argparse
import http.client
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "beachams-report/0.1 (link check; python-urllib)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
PAUSE = 1.0
COMMONS_PAUSE = 10.0  # between 50-title API requests; Commons answers 429 to faster clients
GIVE_UP_AFTER = 4  # consecutive refusals (403/429) or connection failures per host
LINK_RE = re.compile(r'(?:href|src)="(https?://[^"]+)"')
SOFT_RE = re.compile(r"^https://ecos\.fws\.gov/ecp/species/\d+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS link_check (
    url        TEXT PRIMARY KEY,
    host       TEXT NOT NULL,
    status     INTEGER,  -- HTTP status; NULL if the host could not be reached
    final_url  TEXT,     -- after redirects, when different
    note       TEXT,
    checked_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def unescape(url: str) -> str:
    return url.replace("&amp;", "&").replace("&quot;", '"').replace("&#x27;", "'")


def request(url: str, method: str) -> tuple[int, str, str | None]:
    """(status, final URL, Retry-After) without raising on HTTP errors."""
    headers = {"User-Agent": USER_AGENT}
    if method == "GET":
        headers["Range"] = "bytes=0-0"
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.status, resp.url, None
    except urllib.error.HTTPError as exc:
        return exc.code, exc.url or url, exc.headers.get("Retry-After")


class Store:
    def __init__(self, path: Path):
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.executescript(SCHEMA)
        self.lock = threading.Lock()

    def save(self, url: str, status: int | None, final: str | None = None,
             note: str | None = None) -> None:
        host = urllib.parse.urlsplit(url).netloc
        with self.lock, self.con:
            self.con.execute("INSERT OR REPLACE INTO link_check VALUES (?,?,?,?,?,?)",
                             (url, host, status, final if final != url else None, note, now()))


def check_commons(urls: list[str], store: Store) -> None:
    """File pages, 50 per API request."""
    pages = {}
    for url in urls:
        path = urllib.parse.urlsplit(url).path
        if path.startswith("/wiki/"):
            pages[urllib.parse.unquote(path[6:]).replace("_", " ")] = url
        else:
            store.save(url, None, note="not checked: not a Commons page link")
    titles = list(pages)
    for start in range(0, len(titles), 50):
        batch = titles[start:start + 50]
        query = urllib.parse.urlencode({"action": "query", "format": "json",
                                        "titles": "|".join(batch)})
        try:
            req = urllib.request.Request(f"{COMMONS_API}?{query}",
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                reply = json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"  commons.wikimedia.org: stopping, {exc}; run again later", flush=True)
            return
        renamed = {n["from"]: n["to"] for n in reply.get("query", {}).get("normalized", [])}
        state = {p["title"]: p for p in reply.get("query", {}).get("pages", {}).values()}
        for title in batch:
            page = state.get(renamed.get(title, title))
            if page is None:
                store.save(pages[title], None, note="not checked: no answer for this title")
            elif "missing" in page or "invalid" in page:
                store.save(pages[title], 404, note="Commons API: page missing")
            else:
                store.save(pages[title], 200, note="Commons API: page exists")
        time.sleep(COMMONS_PAUSE)


def check_host(host: str, urls: list[str], store: Store) -> None:
    if host == "commons.wikimedia.org":
        return check_commons(urls, store)
    refused = unreachable = 0
    for i, url in enumerate(urls):
        try:
            status, final, retry = request(url, "HEAD")
            if status in (403, 405, 501):
                time.sleep(PAUSE)
                status, final, retry = request(url, "GET")
        except (ValueError, http.client.InvalidURL) as exc:
            store.save(url, None, note=f"not checked: malformed URL ({exc})"[:200])
            continue
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            unreachable += 1
            if unreachable >= GIVE_UP_AFTER:
                reason = getattr(exc, "reason", exc)
                for rest in urls[i - unreachable + 1:]:
                    store.save(rest, None, note=f"not checked: host unreachable ({reason})")
                print(f"  {host}: unreachable, {len(urls) - i + unreachable - 1} links not checked",
                      flush=True)
                return
            time.sleep(PAUSE * 5)
            continue
        unreachable = 0
        if status in (403, 429):
            refused += 1
            if refused >= GIVE_UP_AFTER:
                print(f"  {host}: answering {status}; leaving it alone, "
                      f"{len(urls) - i} links not checked", flush=True)
                return
            wait = min(int(retry) if retry and retry.isdigit() else 60 * refused, 600)
            time.sleep(wait)
            continue  # not recorded; a later run asks again
        refused = 0
        note = "soft: ECOS answers 200 for any species id" if SOFT_RE.match(url) else None
        store.save(url, 206 if status == 206 else status, final, note)
        if (i + 1) % 200 == 0:
            print(f"  {host}: {i + 1} of {len(urls)}", flush=True)
        time.sleep(PAUSE)


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the site's external links.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--site", type=Path, default=ROOT / "site")
    ap.add_argument("--recheck", action="store_true", help="ask again about failed links")
    ap.add_argument("--host", action="append", help="only these hosts")
    args = ap.parse_args()

    urls = set()
    for page in args.site.rglob("*.html"):
        urls.update(unescape(u) for u in LINK_RE.findall(page.read_text(encoding="utf-8")))
    store = Store(args.db)
    if args.recheck:
        with store.con:
            store.con.execute("DELETE FROM link_check WHERE status IS NULL OR status >= 400")
    # Forget links the site no longer contains.
    with store.con:
        store.con.executemany("DELETE FROM link_check WHERE url = ?", [
            (u,) for (u,) in store.con.execute("SELECT url FROM link_check").fetchall()
            if u not in urls])
    known = {u for (u,) in store.con.execute("SELECT url FROM link_check")}
    by_host: dict[str, list[str]] = {}
    for url in sorted(urls - known):
        host = urllib.parse.urlsplit(url).netloc
        if not args.host or host in args.host:
            by_host.setdefault(host, []).append(url)
    for host, todo in by_host.items():
        print(f"{host}: {len(todo)} links to check", flush=True)

    threads = [threading.Thread(target=check_host, args=(h, u, store)) for h, u in by_host.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rows = store.con.execute(
        "SELECT host, sum(status BETWEEN 200 AND 299 AND note IS NOT 'soft: ECOS answers 200 "
        "for any species id'), sum(note LIKE 'soft:%'), sum(status >= 400), sum(status IS NULL) "
        "FROM link_check GROUP BY host ORDER BY host").fetchall()
    print(f"\n{'host':58} {'ok':>5} {'soft':>5} {'broken':>6} {'unchecked':>9}")
    for host, ok, soft, broken, unchecked in rows:
        print(f"{host:58} {ok or 0:>5} {soft or 0:>5} {broken or 0:>6} {unchecked or 0:>9}")
    pending = len(urls - {u for (u,) in store.con.execute("SELECT url FROM link_check")})
    if pending:
        print(f"{pending} links in the site have no result yet; run again")
    broken = store.con.execute(
        "SELECT status, url FROM link_check WHERE status >= 400 ORDER BY url").fetchall()
    for status, url in broken:
        print(f"BROKEN {status} {url}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
