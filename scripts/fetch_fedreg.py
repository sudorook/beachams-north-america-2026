#!/usr/bin/env python3
"""Fetch the Federal Register record of the final rules ECOS cites.

For every final listing, reclassification or delisting rule (and listing
withdrawal) published since 1994 for a species in the book, this looks the
document up in the Federal Register API (which starts in 1994) and stores
its title, action line and official summary in the table `fedreg_doc`.

For rules that changed a status after April 2000 the full text is also
saved from govinfo.gov under data/fedreg/, for `explain_outcomes.py`.

The API has no lookup by citation, so documents are found by publication
date and agency, then matched on volume and first page. The API's 1994
records carry no page numbers; those are matched on the title instead, and
only when the titles agree closely. One request per second; the run is
resumable.

Usage: fetch_fedreg.py [--db FILE] [--out DIR] [--limit N]
"""

import argparse
import difflib
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://www.federalregister.gov/api/v1/documents.json"
USER_AGENT = "beachams-report/0.1 (research script; python-urllib)"
PAUSE = 1.0
FIRST_API_DATE = "1994-01-01"
CUTOFF = "2000-04-01"
FIELDS = ["document_number", "title", "type", "volume", "start_page", "end_page",
          "abstract", "action", "dates", "html_url", "pdf_url", "publication_date"]
AGENCIES = ["fish-and-wildlife-service", "national-oceanic-and-atmospheric-administration"]
RULE_ACTIONS = ("Listing", "Downlisting", "Uplisting", "Delisting", "Revision of Entity",
                "Experimental Pop Designation (10j)", "4e")
STATUS_CHANGES = ("Downlisting", "Uplisting", "Delisting", "Revision of Entity")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fedreg_doc (
    volume          INTEGER NOT NULL,
    start_page      INTEGER NOT NULL,
    pub_date        TEXT NOT NULL,
    document_number TEXT,     -- NULL if the API has no document at this citation
    title           TEXT,
    doc_type        TEXT,
    action          TEXT,     -- the rule's ACTION line
    abstract        TEXT,     -- the rule's SUMMARY, as published
    dates           TEXT,
    html_url        TEXT,     -- federalregister.gov
    pdf_url         TEXT,     -- govinfo.gov
    text_url        TEXT,     -- govinfo.gov plain text
    text_file       TEXT,     -- file name under data/fedreg/, if downloaded
    PRIMARY KEY (volume, start_page)
);
"""


def get(url: str, retries: int = 5) -> bytes:
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 502, 503) or attempt == retries - 1:
                raise
            wait = int(exc.headers.get("Retry-After") or 0) or 30 * (attempt + 1)
            print(f"  HTTP {exc.code}, waiting {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def parse_citation(citation: str | None) -> tuple[int, int] | None:
    """'88 FR 71644 71682' -> (88, 71644)."""
    parts = (citation or "").split()
    if len(parts) >= 3 and parts[1] == "FR" and parts[0].isdigit() and parts[2].isdigit():
        return int(parts[0]), int(parts[2])
    return None


def norm_title(title: str | None) -> str:
    title = re.sub(r"^ETWP\s*[;:]?\s*", "", title or "")
    title = re.sub(r"^Endangered and Threatened Wildlife and Plants\s*[;:]?\s*", "", title)
    return " ".join(re.findall(r"[a-z0-9]+", title.lower()))


def by_title(ecos_title: str, results: list[dict]) -> dict:
    """The document that day whose title is closest to ECOS's, if close enough.

    Used when no document starts on the cited page: 1994 records have no
    page numbers, and a few ECOS citations give a different first page.
    """
    want = norm_title(ecos_title)
    best, score = {}, 0.0
    for d in results:
        have = norm_title(d.get("title"))
        # Unpaged 1994 records are also untyped; keep proposals out by title.
        if ("propos" in have) != ("propos" in want):
            continue
        ratio = difflib.SequenceMatcher(None, want, have).ratio()
        if ratio > score:
            best, score = d, ratio
    return best if score >= 0.8 else {}


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch Federal Register records of final rules.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "fedreg")
    ap.add_argument("--limit", type=int, default=0, help="stop after N API requests")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    marks = ",".join("?" * len(RULE_ACTIONS))
    wanted: dict[str, dict[tuple[int, int], bool]] = {}  # date -> citation -> wants full text
    titles: dict[tuple[int, int], str] = {}
    for pub_date, citation, pub_type, action_type, title in con.execute(
        f"SELECT DISTINCT a.pub_date, a.citation, a.pub_type, a.action_type, a.title "
        f"FROM ecos_action a "
        f"JOIN ecos_entity e USING (entity_id) "
        f"WHERE e.species_id IN (SELECT species_id FROM book_ecos) AND a.pub_date >= ? "
        f"AND ((a.pub_type = 'Final' AND a.action_type IN ({marks})) OR a.pub_type = 'Withdrawal')",
        (FIRST_API_DATE, *RULE_ACTIONS),
    ):
        key = parse_citation(citation)
        if not key:
            continue
        full = pub_date >= CUTOFF and (action_type in STATUS_CHANGES or pub_type == "Withdrawal")
        titles[key] = title or ""
        per_date = wanted.setdefault(pub_date, {})
        per_date[key] = per_date.get(key, False) or full

    # Whatever rule set an entity's outcome is read in full, however ECOS files it.
    for pub_date, citation in con.execute(
        "SELECT DISTINCT outcome_date, outcome_rule FROM cohort_entity "
        "WHERE outcome <> 'unchanged' AND outcome_date >= ?", (FIRST_API_DATE,)
    ):
        key = parse_citation(citation)
        if key:
            wanted.setdefault(pub_date, {})[key] = True

    done = set(con.execute("SELECT volume, start_page FROM fedreg_doc"))
    requests = 0
    for pub_date in sorted(wanted):
        missing = [k for k in wanted[pub_date] if k not in done]
        if not missing:
            continue
        if args.limit and requests >= args.limit:
            break
        requests += 1
        query = [("per_page", "200"), ("conditions[publication_date][is]", pub_date)]
        query += [("conditions[agencies][]", a) for a in AGENCIES]
        query += [("fields[]", f) for f in FIELDS]
        reply = json.loads(get(f"{API}?{urllib.parse.urlencode(query)}"))
        time.sleep(PAUSE)
        found = {(d.get("volume"), d.get("start_page")): d for d in reply.get("results", [])}
        with con:
            for volume, page in missing:
                d = found.get((volume, page)) or by_title(titles[volume, page], reply.get("results", []))
                pdf = d.get("pdf_url")
                text = pdf.replace("/pdf/", "/html/").replace(".pdf", ".htm") if pdf else None
                con.execute(
                    "INSERT OR REPLACE INTO fedreg_doc VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                    (volume, page, pub_date, d.get("document_number"), d.get("title"),
                     d.get("type"), d.get("action"), d.get("abstract"), d.get("dates"),
                     d.get("html_url"), pdf, text))
        if requests % 50 == 0:
            print(f"  {requests} dates looked up", flush=True)

    # Full text of the rules that changed a status after the cutoff.
    full = {k for per_date in wanted.values() for k, want in per_date.items() if want}
    for volume, page, number, text_url in con.execute(
        "SELECT volume, start_page, document_number, text_url FROM fedreg_doc "
        "WHERE text_url IS NOT NULL AND text_file IS NULL ORDER BY pub_date"
    ).fetchall():
        if (volume, page) not in full:
            continue
        name = f"{number}.htm"
        try:
            (args.out / name).write_bytes(get(text_url))
        except urllib.error.URLError as exc:
            print(f"  no text for {volume} FR {page}: {exc}")
            continue
        finally:
            time.sleep(PAUSE)
        with con:
            con.execute("UPDATE fedreg_doc SET text_file = ? WHERE volume = ? AND start_page = ?",
                        (name, volume, page))

    total, matched, texts = con.execute(
        "SELECT count(*), count(document_number), count(text_file) FROM fedreg_doc").fetchone()
    print(f"{total} citations, {matched} found in the Federal Register API, "
          f"{texts} with full text")
    return 0


if __name__ == "__main__":
    sys.exit(main())
