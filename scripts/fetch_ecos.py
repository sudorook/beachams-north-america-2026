#!/usr/bin/env python3
"""Download a raw snapshot of the FWS ECOS species report.

ECOS is the U.S. Fish and Wildlife Service database of record for Endangered
Species Act listings, including species managed by NMFS. This saves the
responses untouched under data/ecos/, with a manifest of what was fetched and
when, so every later step works from a fixed, citable snapshot.

Requires only the Python standard library.

Usage: fetch_ecos.py [--out DIR]
"""

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://ecos.fws.gov/ecp/pullreports/catalog/species/report/species"

def export_url(columns: str, **params: str) -> str:
    query = {"format": "json", "limit": str(MAX_ROWS), "columns": columns, **params}
    return BASE + "/export?" + urllib.parse.urlencode(query)


# The server caps an export at this many rows (report_info.json, global.exportReportMaxResults).
MAX_ROWS = 200000

# (file name, URL, required). Table and column ids are those listed in
# report_info.json, which is the only documentation of them.
REQUESTS = [
    # Every table and column the report offers.
    ("report_info.json", BASE + ".json?pretty=true", True),
    # One row per listing entity, with identifiers, agency, taxonomy and delisting.
    ("entities.json", export_url(
        "/species@id,sid,cn,sn,status_category,status,alt_status,listing_date,agency,"
        "dps,abbrev,desc,is_foreign,country,gn,species_last_updated;"
        "/species/taxonomy@tsn,family,group,kingdom;"
        "/species/delisting_info@delisting_date,delisting_reason",
        sort="/species@id"), True),
    # One row per Federal Register action per entity: the dated history of
    # listings, reclassifications and delistings.
    ("fedreg_actions.json", export_url(
        "/species@id,sid;"
        "/species/fedreg_publication@id,pub_id,pub_date,pub_page,pub_type,"
        "action_type,action_option,pub_title",  # `url` is marked not exportable
        sort="/species@id;/species/fedreg_publication@pub_date"), True),
    # Five-year reviews, recovery plans and status assessments (title, date, link).
    ("documents.json", export_url(
        "/species@id,sid;"
        "/species/document@doc_type,doc_type_qualifier,title,doc_date",
        filter="/species/document@doc_type in ('Five Year Review','Recovery Plan',"
               "'Species Status Assessment Reports')",
        sort="/species@id"), True),
    # FWS photographs, with source and date.
    ("images.json", export_url(
        "/species@id,sid;"
        "/species/speciesImage@image_title,image_date,image_citation,image_url",
        sort="/species@id"), False),
]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "research-script"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.read()


def main() -> int:
    ap = argparse.ArgumentParser(description="Download a raw ECOS species snapshot.")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "ecos")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    manifest = []
    failed_required = False
    for name, url, required in REQUESTS:
        entry: dict[str, object] = {
            "file": name, "url": url,
            "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            body = fetch(url)
        except (urllib.error.URLError, TimeoutError) as exc:
            entry["error"] = str(exc)
            failed_required |= required
            print(f"FAILED {name}: {exc}" + ("" if required else " (optional)"))
        else:
            (args.out / name).write_bytes(body)
            entry["bytes"] = len(body)
            note = ""
            if "/export?" in url:
                rows = len(json.loads(body)["data"])
                entry["rows"] = rows
                note = f", {rows:,} rows"
                if rows >= MAX_ROWS:
                    note += "  WARNING: hit the row cap, result is truncated"
                    failed_required |= required
            print(f"saved  {name}: {len(body):,} bytes{note}")
        manifest.append(entry)

    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return 1 if failed_required else 0


if __name__ == "__main__":
    sys.exit(main())
