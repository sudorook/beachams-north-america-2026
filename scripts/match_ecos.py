#!/usr/bin/env python3
"""Load the ECOS snapshot and match each book taxon to an ECOS species.

Creates two tables in the project database:

  ecos_entity  one row per ECOS listing entity (a species, or one population
               of it), exactly as downloaded by fetch_ecos.py
  book_ecos    one row per taxon named in a book account, with the ECOS
               species it corresponds to and how the match was made

Matching never guesses silently. Each row records its method, and anything
not matched by an exact rule is left unmatched for a manual decision in
corrections/book_to_ecos.csv. The rules, in order:

  scientific name             the book's name is the ECOS name
  ecos synonym                the book's name is a "(=...)" synonym in ECOS
  common name + listing date  renamed taxa: the common name and the listing
                              date both agree exactly, for one ECOS species

Usage: match_ecos.py [--db FILE] [--ecos FILE] [--manual FILE]
"""

import argparse
import csv
import itertools
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RANK_RE = re.compile(r"\b(?:ssp|subsp|var)\.?(?=\s)")
ALT_RE = re.compile(r"\(=\s*([^)]*)\)")


def clean(name: str) -> str:
    """Lower-case a scientific name and drop rank markers and punctuation."""
    name = RANK_RE.sub(" ", name.lower())
    name = re.sub(r"[^a-z×\- ]", " ", name)
    return " ".join(name.split())


def name_variants(ecos_name: str) -> set[str]:
    """Every reading of an ECOS name such as "Oncorhynchus (=Salmo) clarki".

    ECOS writes a synonym for the preceding word as "(=synonym)". Each word
    may be read as itself or as its synonym.
    """
    tokens: list[list[str]] = []
    pos = 0
    for m in ALT_RE.finditer(ecos_name):
        tokens += [[w] for w in ecos_name[pos:m.start()].split()]
        alt = m.group(1).strip()
        if tokens and alt:
            tokens[-1].append(alt)
        pos = m.end()
    tokens += [[w] for w in ecos_name[pos:].split()]
    if len(tokens) > 8:
        return {clean(ALT_RE.sub(" ", ecos_name))}
    return {clean(" ".join(combo)) for combo in itertools.product(*tokens)} - {""}


def clean_common(name: str | None) -> str:
    if not name:
        return ""
    name = name.lower().replace("’", "'").replace("‘", "'")
    return " ".join(re.sub(r"[^a-z' ]", " ", name.replace("-", " ")).split())


def iso_date(value: str | None) -> str | None:
    return datetime.strptime(value, "%m-%d-%Y").date().isoformat() if value else None


SCHEMA = """
DROP TABLE IF EXISTS ecos_entity;
CREATE TABLE ecos_entity (
    id              INTEGER PRIMARY KEY,
    species_id      INTEGER NOT NULL,  -- ECOS species profile number
    common_name     TEXT,
    scientific_name TEXT NOT NULL,
    status          TEXT NOT NULL,     -- ECOS "ESA Listing Status", verbatim
    entity_desc     TEXT,              -- population or area the status covers
    listing_date    TEXT               -- ISO 8601
);
DROP TABLE IF EXISTS book_ecos;
CREATE TABLE book_ecos (
    book_id         INTEGER NOT NULL REFERENCES book_entry(id),
    taxon           TEXT NOT NULL,     -- scientific name as printed in the book
    species_id      INTEGER,           -- NULL when unmatched
    method          TEXT NOT NULL,     -- see the module docstring
    note            TEXT,
    PRIMARY KEY (book_id, taxon)
);
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Match book taxa to ECOS species.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--ecos", type=Path, default=ROOT / "data" / "ecos" / "species_all.json")
    ap.add_argument("--manual", type=Path, default=ROOT / "corrections" / "book_to_ecos.csv")
    args = ap.parse_args()

    report = json.loads(args.ecos.read_text())
    columns = [c["id"] for c in report["meta"]["columns"]]
    expected = ["cn", "sn", "status", "desc", "listing_date"]
    if columns[:5] != expected:
        raise SystemExit(f"unexpected ECOS columns {columns}; expected {expected}")

    entities = []
    primary: dict[str, set[int]] = {}   # name as ECOS prints it, synonyms dropped
    synonym: dict[str, set[int]] = {}   # any reading that uses a "(=...)" synonym
    species_names: dict[int, str] = {}
    by_common: dict[str, set[int]] = {}
    listing_dates: dict[int, set[str]] = {}
    for cn, sn, status, desc, listed, *_ in report["data"]:
        species_id = int(sn["url"].rsplit("/", 1)[1])
        entities.append((species_id, cn, sn["value"], status, desc or None, iso_date(listed)))
        species_names[species_id] = sn["value"]
        by_common.setdefault(clean_common(cn), set()).add(species_id)
        if listed:
            listing_dates.setdefault(species_id, set()).add(iso_date(listed))
        main_name = clean(ALT_RE.sub(" ", sn["value"]))
        primary.setdefault(main_name, set()).add(species_id)
        for variant in name_variants(sn["value"]) - {main_name}:
            synonym.setdefault(variant, set()).add(species_id)

    manual: dict[tuple[int, int, str], tuple[int | None, str]] = {}
    if args.manual.exists():
        with args.manual.open(newline="") as fh:
            for row in csv.DictReader(fh):
                key = (int(row["volume"]), int(row["page"]), row["book_scientific_name"])
                sid = int(row["ecos_species_id"]) if row["ecos_species_id"] else None
                if sid is not None and sid not in species_names:
                    raise SystemExit(f"{args.manual}: no ECOS species {sid} ({key})")
                manual[key] = (sid, row["note"])

    con = sqlite3.connect(args.db)
    book = con.execute(
        "SELECT id, volume, printed_page, common_name, scientific_name, listed_date "
        "FROM book_entry ORDER BY id"
    ).fetchall()

    matches = []
    used_manual = set()
    for book_id, volume, page, common, scientific, listed in book:
        taxa = scientific.split("; ")
        # Only usable when the account names one taxon: a shared common name
        # cannot tell two subspecies apart.
        same_name_and_date = {
            sid for sid in by_common.get(clean_common(common), ())
            if listed in listing_dates.get(sid, ())
        } if common and listed and len(taxa) == 1 else set()
        for taxon in taxa:
            key = (volume, page, taxon)
            name = clean(taxon)
            if key in manual:
                sid, note = manual[key]
                used_manual.add(key)
                matches.append((book_id, taxon, sid, "manual", note))
            elif len(primary.get(name, ())) == 1:
                matches.append((book_id, taxon, next(iter(primary[name])), "scientific name", None))
            elif len(synonym.get(name, ())) == 1:
                sid = next(iter(synonym[name]))
                matches.append((book_id, taxon, sid, "ecos synonym", species_names[sid]))
            elif len(same_name_and_date) == 1:
                sid = next(iter(same_name_and_date))
                matches.append((book_id, taxon, sid, "common name + listing date",
                                species_names[sid]))
            else:
                candidates = sorted(primary.get(name, set()) | synonym.get(name, set()))
                note = f"ambiguous: ECOS species {candidates}" if candidates else None
                matches.append((book_id, taxon, None, "unmatched", note))

    with con:
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO ecos_entity (species_id, common_name, scientific_name, status,"
            " entity_desc, listing_date) VALUES (?, ?, ?, ?, ?, ?)", entities)
        con.executemany("INSERT INTO book_ecos VALUES (?, ?, ?, ?, ?)", matches)

    counts: dict[str, int] = {}
    for *_, method, _ in matches:
        counts[method] = counts.get(method, 0) + 1
    print(f"ECOS entities: {len(entities)}   book taxa: {len(matches)}")
    for method in ("scientific name", "ecos synonym", "common name + listing date",
                   "manual", "unmatched"):
        print(f"  {method:27} {counts.get(method, 0)}")
    for key in sorted(set(manual) - used_manual):
        print(f"  warning: manual row matches no book taxon: {key}")

    unmatched = con.execute(
        "SELECT b.volume, b.printed_page, b.taxon_group, b.common_name, m.taxon, m.note "
        "FROM book_ecos m JOIN book_entry b ON b.id = m.book_id "
        "WHERE m.species_id IS NULL AND m.method = 'unmatched' ORDER BY b.id"
    ).fetchall()
    con.close()
    if unmatched:
        out = args.db.parent / "unmatched.csv"
        with out.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["volume", "page", "taxon_group", "common_name",
                             "book_scientific_name", "note"])
            writer.writerows(unmatched)
        print(f"unmatched taxa written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
