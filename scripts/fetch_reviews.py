#!/usr/bin/env python3
"""Download the latest five-year review for each entity in the cohort.

ECOS lists the review documents (table `ecos_document`); the PDFs are saved
under data/reviews/ and described in the table `review_pdf`, including how
much text `pdftotext` finds, so scanned reviews without a text layer can be
told apart from the rest.

One request per second; the run is resumable.

Usage: fetch_reviews.py [--db FILE] [--out DIR] [--limit N]
"""

import argparse
import hashlib
import http.client
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "beachams-report/0.1 (research script; python-urllib)"
PAUSE = 1.0
# Fewer words per page than this means a scan with no usable text layer.
MIN_WORDS_PER_PAGE = 50

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_pdf (
    url       TEXT PRIMARY KEY,
    file      TEXT,     -- file name under data/reviews/; NULL if the download failed
    bytes     INTEGER,
    pages     INTEGER,
    words     INTEGER,  -- words found by pdftotext
    has_text  INTEGER,  -- 1 if the text layer looks complete
    note      TEXT
);
"""


def get(url: str, retries: int = 4) -> bytes:
    for attempt in range(retries):
        req = urllib.request.Request(url.replace(" ", "%20"), headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503) or attempt == retries - 1:
                raise
            wait = int(exc.headers.get("Retry-After") or 0) or 30 * (attempt + 1)
            print(f"  HTTP {exc.code}, waiting {wait}s", flush=True)
            time.sleep(wait)
        except (http.client.IncompleteRead, ConnectionError, TimeoutError) as exc:
            # A dropped connection mid-file: wait and ask for the file again.
            if attempt == retries - 1:
                raise urllib.error.URLError(f"interrupted: {exc!r}"[:150])
            time.sleep(15 * (attempt + 1))
    raise RuntimeError("unreachable")


def describe(path: Path) -> tuple[int, int]:
    """(pages, words) of a PDF, by pdfinfo and pdftotext."""
    info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
    pages = next((int(line.split()[1]) for line in info.splitlines()
                  if line.startswith("Pages:")), 0)
    text = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                          capture_output=True, text=True, errors="replace").stdout
    return pages, len(text.split())


def main() -> int:
    ap = argparse.ArgumentParser(description="Download the latest five-year reviews.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "reviews")
    ap.add_argument("--limit", type=int, default=0, help="stop after N downloads")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    urls = [u for (u,) in con.execute(
        "SELECT DISTINCT url FROM (SELECT d.url, max(d.doc_date) FROM ecos_document d "
        "JOIN cohort_entity c USING (entity_id) WHERE d.doc_type = 'Five Year Review' "
        "AND d.url IS NOT NULL GROUP BY d.entity_id) ORDER BY url")]
    done = {u for (u,) in con.execute("SELECT url FROM review_pdf WHERE file IS NOT NULL")}
    fetched = 0
    for url in urls:
        if url in done:
            continue
        if args.limit and fetched >= args.limit:
            break
        fetched += 1
        name = hashlib.sha1(url.encode()).hexdigest()[:12] + ".pdf"
        try:
            data = get(url)
        except (urllib.error.URLError, TimeoutError) as exc:
            row = (url, None, None, None, None, None, f"download failed: {exc}"[:200])
        else:
            (args.out / name).write_bytes(data)
            if data[:5] != b"%PDF-":
                row = (url, name, len(data), None, None, 0, "not a PDF")
            else:
                pages, words = describe(args.out / name)
                row = (url, name, len(data), pages, words,
                       int(pages > 0 and words / pages >= MIN_WORDS_PER_PAGE), None)
        with con:
            con.execute("INSERT OR REPLACE INTO review_pdf VALUES (?,?,?,?,?,?,?)", row)
        if fetched % 100 == 0:
            print(f"  {fetched} downloaded", flush=True)
        time.sleep(PAUSE)

    total, ok, text, size = con.execute(
        "SELECT count(*), count(file), sum(has_text), sum(bytes) FROM review_pdf").fetchone()
    print(f"{len(urls)} reviews listed; {ok} of {total} downloaded "
          f"({(size or 0) / 1e6:.0f} MB), {text or 0} with a text layer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
