#!/usr/bin/env python3
"""Record citation details for every downloaded five-year review.

For each PDF fetched by fetch_reviews.py this gathers what a reference
needs and writes it to the table `review_source` and to
sources/five_year_reviews.csv, which is kept in the repository:

  - author: the agency ECOS names for the entity (the reviews are agency
    documents; they carry no personal byline), and the lead office as
    printed in the review, when it states one;
  - title and date as ECOS lists them;
  - the URL downloaded, when it was retrieved, and the file's SHA-256;
  - pages, and whether the PDF has a usable text layer.

The PDF's own "Author" field is recorded too but is not used as the
author: it is whoever exported the file.

Usage: describe_reviews.py [--db FILE] [--dir DIR] [--csv FILE]
"""

import argparse
import csv
import hashlib
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENCY = {"FWS": "U.S. Fish and Wildlife Service", "NMFS": "National Marine Fisheries Service"}
OFFICE_RE = re.compile(
    r"Lead\s+(?:Region(?:al)?(?:\s+or\s+Headquarters)?(?:\s*/\s*Field)?|Field)\s+Office\s*:\s*(.+)", re.I)
# Title pages that name the office on a line of its own.
TITLE_OFFICE_RE = re.compile(
    r"^[ \t]*((?:[A-Z][\w.'’\-]*[ \t]+){1,6}(?:Fish and Wildlife|Ecological Services|Field|"
    r"Regional|Fisheries Science|Islands) (?:Field )?Office)[ \t]*$", re.M)
# Contact details that follow the office name on the same line.
CONTACT_RE = re.compile(r"\s*[,;(]?\s*(?:\(?\d{3}\)?[\s.\-/]\d{3}[\s.\-]\d{4}|\S+@\S+).*$")

SCHEMA = """
DROP TABLE IF EXISTS review_source;
CREATE TABLE review_source (
    url          TEXT PRIMARY KEY,
    author       TEXT NOT NULL,  -- agency
    lead_office  TEXT,           -- as printed in the review
    title        TEXT,           -- as ECOS lists it
    doc_date     TEXT,           -- as ECOS lists it
    entities     TEXT,           -- ECOS entity ids the review is the latest for
    species      TEXT,
    retrieved    TEXT,
    sha256       TEXT,
    pages        INTEGER,
    has_text     INTEGER,
    pdf_title    TEXT,
    pdf_author   TEXT            -- the PDF's metadata field; not a citation author
);
"""


def pdf_field(info: str, name: str) -> str | None:
    for line in info.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip() or None
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Citation details for downloaded reviews.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--dir", type=Path, default=ROOT / "data" / "reviews")
    ap.add_argument("--csv", type=Path, default=ROOT / "sources" / "five_year_reviews.csv")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    rows = con.execute(
        "SELECT r.url, r.file, r.pages, r.has_text, "
        " group_concat(DISTINCT d.title), max(d.doc_date), group_concat(DISTINCT d.entity_id), "
        " group_concat(DISTINCT e.common_name || ' (' || e.scientific_name || ')'), "
        " group_concat(DISTINCT e.agency) "
        "FROM review_pdf r JOIN ecos_document d ON d.url = r.url "
        "JOIN cohort_entity c ON c.entity_id = d.entity_id "
        "JOIN ecos_entity e ON e.entity_id = d.entity_id "
        "WHERE r.file IS NOT NULL AND d.doc_type = 'Five Year Review' "
        "GROUP BY r.url ORDER BY r.url").fetchall()
    for url, name, pages, has_text, title, date, entities, species, agencies in rows:
        path = args.dir / name
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True,
                              errors="replace").stdout
        head = subprocess.run(["pdftotext", "-l", "3", str(path), "-"], capture_output=True,
                              text=True, errors="replace").stdout
        office = None
        match = OFFICE_RE.search(head)
        if match:
            office = " ".join(CONTACT_RE.sub("", match.group(1)).split())[:120].rstrip(" ,;:") or None
        if not office:
            match = TITLE_OFFICE_RE.search(head)
            office = " ".join(match.group(1).split()) if match else None
        codes = [c for c in AGENCY if re.search(rf"\b{c}\b", agencies or "FWS")]
        author = " and ".join(AGENCY[c] for c in codes)
        retrieved = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
        con.execute(
            "INSERT INTO review_source VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (url, author, office, title, date, entities, species, retrieved,
             hashlib.sha256(path.read_bytes()).hexdigest(), pages, has_text,
             pdf_field(info, "Title"), pdf_field(info, "Author")))
    con.commit()

    args.csv.parent.mkdir(parents=True, exist_ok=True)
    cur = con.execute(
        "SELECT s.url, author, lead_office, title, doc_date, species, entities, retrieved, "
        "sha256, pages, has_text" + (
            ", r.recommendation, r.delist_reason, r.method AS read_from FROM review_source s "
            "LEFT JOIN review_recommendation r USING (url) "
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'review_recommendation'"
                           ).fetchone() else " FROM review_source s ")
        + "ORDER BY species, doc_date")
    with args.csv.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh, lineterminator="\n")
        out.writerow([c[0] for c in cur.description])
        out.writerows(cur)
    total, offices, text = con.execute(
        "SELECT count(*), count(lead_office), sum(has_text) FROM review_source").fetchone()
    print(f"{total} reviews described: {offices} state a lead office, "
          f"{text or 0} have a text layer; written to {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
