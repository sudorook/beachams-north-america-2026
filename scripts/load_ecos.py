#!/usr/bin/env python3
"""Load the ECOS snapshot (data/ecos/*.json) into the project database.

Tables, holding the ECOS values verbatim apart from ISO dates:

  ecos_entity  one row per listing entity: a species, or one population of it
  ecos_action  one row per Federal Register action per entity; the dated
               record of listings, reclassifications and delistings
  ecos_document  five-year reviews, recovery plans and status assessments
  ecos_image   FWS photographs with their stated source

ECOS defines `listing_date` as the effective date of the listing in Title 50
of the Code of Federal Regulations. `pub_date` in ecos_action is the Federal
Register publication date. The two are different quantities.

Usage: load_ecos.py [--db FILE] [--ecos DIR]
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = """
DROP TABLE IF EXISTS ecos_entity;
CREATE TABLE ecos_entity (
    entity_id        INTEGER PRIMARY KEY,  -- ECOS Listed Species ID
    species_id       INTEGER NOT NULL,     -- ECOS Species ID (profile number)
    common_name      TEXT,
    scientific_name  TEXT NOT NULL,
    status_category  TEXT,                 -- Listed, Delisted, Not Listed, ...
    status           TEXT,                 -- ESA Listing Status
    alt_status       TEXT,                 -- Proposed ESA Listing Status
    listing_date     TEXT,                 -- effective date, ISO 8601
    agency           TEXT,                 -- FWS, NMFS, or both
    is_dps           INTEGER,
    entity_abbrev    TEXT,
    entity_desc      TEXT,                 -- population or area covered
    is_foreign       INTEGER,
    country          TEXT,                 -- Domestic, Foreign, or both
    species_group    TEXT,
    tsn              INTEGER,              -- ITIS Taxonomic Serial Number
    family           TEXT,
    kingdom          TEXT,
    delisting_date   TEXT,
    delisting_reason TEXT
);
CREATE INDEX ecos_entity_species ON ecos_entity(species_id);

DROP TABLE IF EXISTS ecos_action;
CREATE TABLE ecos_action (
    action_id     INTEGER NOT NULL,  -- Federal Register Publication Action ID
    entity_id     INTEGER NOT NULL REFERENCES ecos_entity(entity_id),
    pub_id        INTEGER,
    pub_date      TEXT,              -- publication date, ISO 8601
    citation      TEXT,              -- e.g. "71 FR 55212 55214"
    pub_type      TEXT,              -- Final, Proposed, Notice, ...
    action_type   TEXT,              -- Listing, Downlisting, Delisting, ...
    action_option TEXT,
    title         TEXT,
    url           TEXT,
    PRIMARY KEY (action_id, entity_id)
);
CREATE INDEX ecos_action_entity ON ecos_action(entity_id);

DROP TABLE IF EXISTS ecos_document;
CREATE TABLE ecos_document (
    entity_id  INTEGER NOT NULL REFERENCES ecos_entity(entity_id),
    doc_type   TEXT NOT NULL,        -- Five Year Review, Recovery Plan, ...
    qualifier  TEXT,                 -- Final, Draft, version
    title      TEXT,
    doc_date   TEXT,                 -- ISO 8601
    url        TEXT
);
CREATE INDEX ecos_document_entity ON ecos_document(entity_id);

DROP TABLE IF EXISTS ecos_image;
CREATE TABLE ecos_image (
    entity_id  INTEGER PRIMARY KEY REFERENCES ecos_entity(entity_id),
    title      TEXT,
    image_date TEXT,                 -- as given; formats vary
    source     TEXT,                 -- "Image Source" as stated by ECOS
    path       TEXT                  -- relative to https://ecos.fws.gov
);
"""


def read_export(path: Path, expected: list[tuple[str, str]]) -> list[list]:
    """Rows of an export, after checking it has exactly the expected columns.

    Columns are checked as (table path, column id) because ids repeat across
    tables (both the entity and the publication action have an `id`).
    """
    report = json.loads(path.read_text())
    got = [(c["tablePath"], c["id"]) for c in report["meta"]["columns"]]
    if got != expected:
        raise SystemExit(f"{path.name}: unexpected columns\n  got      {got}\n  expected {expected}")
    return report["data"]


def value(cell):
    """ECOS wraps linked cells as {"value": ..., "url": ...}."""
    return cell["value"] if isinstance(cell, dict) else cell


def link(cell):
    return cell.get("url") if isinstance(cell, dict) else None


def iso(cell) -> str | None:
    text = value(cell)
    return datetime.strptime(text, "%m-%d-%Y").date().isoformat() if text else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Load the ECOS snapshot into SQLite.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--ecos", type=Path, default=ROOT / "data" / "ecos")
    args = ap.parse_args()

    S, T, D = "/species", "/species/taxonomy", "/species/delisting_info"
    P, I = "/species/fedreg_publication", "/species/speciesImage"
    DOC = "/species/document"

    entity_rows = read_export(args.ecos / "entities.json", [
        (S, "id"), (S, "sid"), (S, "cn"), (S, "sn"), (S, "status_category"),
        (S, "status"), (S, "alt_status"), (S, "listing_date"), (S, "agency"),
        (S, "dps"), (S, "abbrev"), (S, "desc"), (S, "is_foreign"), (S, "country"),
        (S, "gn"), (S, "species_last_updated"), (T, "tsn"), (T, "family"),
        (T, "group"), (T, "kingdom"), (D, "delisting_date"), (D, "delisting_reason"),
    ])
    entities = [
        (eid, sid, value(cn), value(sn), category, status, alt, iso(listed), agency,
         dps, abbrev, desc or None, foreign, country, group, value(tsn), family,
         kingdom, iso(delisted), reason)
        for (eid, sid, cn, sn, category, status, alt, listed, agency, dps, abbrev,
             desc, foreign, country, group, _updated, tsn, family, _tgroup, kingdom,
             delisted, reason) in entity_rows
    ]

    action_rows = read_export(args.ecos / "fedreg_actions.json", [
        (S, "id"), (S, "sid"), (P, "id"), (P, "pub_id"), (P, "pub_date"),
        (P, "pub_page"), (P, "pub_type"), (P, "action_type"), (P, "action_option"),
        (P, "pub_title"),
    ])
    # The join is a left join: entities with no publications come back as a
    # row of nulls, which is not an action.
    actions = {
        (action_id, eid): (action_id, eid, pub_id, iso(pub_date), page, pub_type,
                           action_type, option, value(title), link(title))
        for (eid, _sid, action_id, pub_id, pub_date, page, pub_type, action_type,
             option, title) in action_rows
        if action_id is not None
    }

    documents = sorted({
        (eid, doc_type, qualifier, value(title), iso(date), link(title))
        for eid, _sid, doc_type, qualifier, title, date in read_export(
            args.ecos / "documents.json", [
                (S, "id"), (S, "sid"), (DOC, "doc_type"), (DOC, "doc_type_qualifier"),
                (DOC, "title"), (DOC, "doc_date"),
            ])
        if doc_type is not None
    }, key=lambda d: (d[0], d[1], d[4] or ""))

    images = {}
    image_path = args.ecos / "images.json"
    if image_path.exists():
        for eid, _sid, title, date, source, url in read_export(image_path, [
            (S, "id"), (S, "sid"), (I, "image_title"), (I, "image_date"),
            (I, "image_citation"), (I, "image_url"),
        ]):
            images[eid] = (eid, title, value(date), source, value(url))

    con = sqlite3.connect(args.db)
    with con:
        con.executescript(SCHEMA)
        con.executemany(f"INSERT INTO ecos_entity VALUES ({', '.join('?' * 20)})", entities)
        con.executemany(f"INSERT INTO ecos_action VALUES ({', '.join('?' * 10)})",
                        actions.values())
        con.executemany("INSERT INTO ecos_document VALUES (?, ?, ?, ?, ?, ?)", documents)
        con.executemany("INSERT INTO ecos_image VALUES (?, ?, ?, ?, ?)", images.values())
    con.close()
    print(f"ecos_entity: {len(entities):,}   ecos_action: {len(actions):,}   "
          f"ecos_document: {len(documents):,}   ecos_image: {len(images):,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
