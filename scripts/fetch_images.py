#!/usr/bin/env python3
"""Find a freely usable photograph for each book taxon and download a thumbnail.

Sources, in order:

  1. Wikimedia Commons: a photograph filed in the category named for the
     taxon ("Category:Myotis grisescens"), tried under the book's name and
     then the current ECOS name. The category is what ties the picture to
     the taxon; a text search would return look-alikes. Within the category,
     files named after the taxon are preferred, and maps, artwork and
     museum specimens are skipped.
  2. FWS ECOS: the species photograph, only when ECOS credits it to a U.S.
     federal agency (such works are in the public domain).

The guide's own photographs are copyrighted and are never used.

Creates the table `species_image` and saves thumbnails under data/images/.
Each row records the file page, author and licence for attribution. The run
is resumable: taxa already looked up are skipped unless --refresh is given.

Usage: fetch_images.py [--db FILE] [--out DIR] [--refresh] [--limit N]
"""

import argparse
import html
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
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
ECOS = "https://ecos.fws.gov"
USER_AGENT = "beachams-report/0.1 (research script; python-urllib)"
THUMB_WIDTH = 480
PAUSE = 1.0  # seconds between Commons requests; faster draws HTTP 429
PHOTO_RE = re.compile(r"\.jpe?g$", re.I)  # maps and diagrams are mostly PNG or SVG
# Maps, drawings and specimen sheets are not what the report wants to show.
NOT_A_PHOTO_RE = re.compile(
    r"(?:map|range|area|distribution|drawing|illustration|logo|icon|herbarium|specimen|"
    r"skull|skeleton|stamp|painting|art project|museum|engraving|plate|print|diagram|"
    r"tracks?|fossil|taxiderm|mounted|coat of arms|sign|statue|sculpture|naturalis|"
    r"book|page|fig\.?|tab\.?)(?![a-z])", re.I)
FEDERAL_RE = re.compile(r"fish (?:and|&) wildlife|usfws|\bfws\b|\bnoaa\b|\bnmfs\b|\busgs\b|"
                        r"national park service|\bnps\b|\busda\b|forest service|\bblm\b|"
                        r"bureau of land management|\bnctc\b", re.I)
ALT_RE = re.compile(r"\(=?[^)]*\)")

SCHEMA = """
CREATE TABLE IF NOT EXISTS species_image (
    book_id    INTEGER NOT NULL REFERENCES book_entry(id),
    taxon      TEXT NOT NULL,
    source     TEXT,     -- 'Wikimedia Commons', 'FWS ECOS', or NULL if none found
    file_page  TEXT,     -- page describing the image
    image_url  TEXT,     -- thumbnail that was downloaded
    author     TEXT,
    licence    TEXT,
    local_file TEXT,     -- file name under data/images/
    category   TEXT,     -- Commons category the photograph was taken from
    PRIMARY KEY (book_id, taxon)
);
"""


def get(url: str, retries: int = 6) -> bytes:
    """Fetch a URL, backing off when the server asks us to slow down."""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 502, 503) or attempt == retries - 1:
                raise
            wait = exc.headers.get("Retry-After", "")
            time.sleep(min(int(wait) if wait.isdigit() else 15 * (attempt + 1), 120))
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def plain(text: str | None) -> str | None:
    """Commons metadata is HTML; reduce it to text."""
    if not text:
        return None
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return " ".join(text.split())[:200] or None


def commons_photo(name: str, words: set[str]) -> dict | None:
    """Best photograph in the Commons category named for the taxon.

    `words` are name parts (genus, epithets, common-name words); files whose
    title contains more of them rank higher, then category order decides.
    """
    query = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "categorymembers",
        "gcmtitle": f"Category:{name}", "gcmtype": "file", "gcmlimit": "50",
        "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": str(THUMB_WIDTH),
    })
    pages = json.loads(get(f"{COMMONS_API}?{query}")).get("query", {}).get("pages", {})
    ranked = []
    for order, page in enumerate(sorted(pages.values(), key=lambda p: p["title"])):
        title = page["title"].removeprefix("File:")
        info = (page.get("imageinfo") or [{}])[0]
        spaced = re.sub(r"[_\-.]+", " ", title)
        if not PHOTO_RE.search(title) or NOT_A_PHOTO_RE.search(spaced) or "thumburl" not in info:
            continue
        low = spaced.lower()
        ranked.append((-sum(w in low for w in words), order, info))
    for _, _, info in sorted(ranked, key=lambda r: r[:2]):
        meta = info.get("extmetadata", {})
        return {
            "source": "Wikimedia Commons", "category": name,
            "file_page": info.get("descriptionurl"),
            "image_url": info["thumburl"],
            "author": plain(meta.get("Artist", {}).get("value")),
            "licence": plain(meta.get("LicenseShortName", {}).get("value")),
        }
    return None


def candidate_names(taxon: str, ecos_names: list[str]) -> list[str]:
    """Category names to try: the book's name, the ECOS names, then the species
    alone when the taxon is a subspecies or variety."""
    names = [taxon] + [" ".join(ALT_RE.sub(" ", name).split()) for name in ecos_names]
    names += [" ".join(n.split()[:2]) for n in list(names)]
    return list(dict.fromkeys(names))


def backfill_categories(con: sqlite3.Connection, taxa: dict) -> None:
    """Record the category for Commons rows saved before the column existed."""
    rows = con.execute(
        "SELECT book_id, taxon, file_page FROM species_image "
        "WHERE source = 'Wikimedia Commons' AND category IS NULL").fetchall()
    for start in range(0, len(rows), 50):
        batch = rows[start:start + 50]
        titles: dict[str, list[tuple[int, str]]] = {}
        for book_id, taxon, page in batch:
            title = urllib.parse.unquote(page.rsplit("/", 1)[1]).replace("_", " ")
            titles.setdefault(title, []).append((book_id, taxon))
        cats: dict[str, set[str]] = {}
        params = {"action": "query", "format": "json", "prop": "categories",
                  "cllimit": "max", "titles": "|".join(titles)}
        while True:
            reply = json.loads(get(f"{COMMONS_API}?{urllib.parse.urlencode(params)}"))
            time.sleep(PAUSE)
            for page in reply.get("query", {}).get("pages", {}).values():
                cats.setdefault(page["title"], set()).update(
                    c["title"].removeprefix("Category:") for c in page.get("categories", []))
            if "continue" not in reply:
                break
            params.update(reply["continue"])
        with con:
            for title, key in ((t, k) for t, keys in titles.items() for k in keys):
                names = candidate_names(key[1], [n for n, _ in taxa.get(key, [])])
                hit = next((n for n in names if n in cats.get(title, ())), None)
                if hit:
                    con.execute("UPDATE species_image SET category = ? "
                                "WHERE book_id = ? AND taxon = ?", (hit, *key))
    if rows:
        left = con.execute("SELECT count(*) FROM species_image WHERE source = "
                           "'Wikimedia Commons' AND category IS NULL").fetchone()[0]
        print(f"categories backfilled for {len(rows) - left} of {len(rows)} photographs")


def main() -> int:
    ap = argparse.ArgumentParser(description="Find and download species photographs.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "images")
    ap.add_argument("--refresh", action="store_true", help="look every taxon up again")
    ap.add_argument("--limit", type=int, default=0, help="stop after N lookups")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    if "category" not in [r[1] for r in con.execute("PRAGMA table_info(species_image)")]:
        con.execute("ALTER TABLE species_image ADD COLUMN category TEXT")
    if args.refresh:
        con.execute("DELETE FROM species_image")
    done = set(con.execute("SELECT book_id, taxon FROM species_image"))

    taxa: dict[tuple[int, str], list[tuple[str, int]]] = {}
    common: dict[int, str] = {}
    for book_id, taxon, ecos_name, species_id, common_name in con.execute(
        "SELECT m.book_id, m.taxon, e.scientific_name, e.species_id, b.common_name "
        "FROM book_ecos m JOIN ecos_entity e ON e.species_id = m.species_id "
        "JOIN book_entry b ON b.id = m.book_id "
        "GROUP BY m.book_id, m.taxon, e.species_id ORDER BY m.book_id"
    ):
        taxa.setdefault((book_id, taxon), []).append((ecos_name, species_id))
        common[book_id] = common_name or ""
    backfill_categories(con, taxa)

    looked_up = 0
    for (book_id, taxon), ecos in taxa.items():
        if (book_id, taxon) in done:
            continue
        if args.limit and looked_up >= args.limit:
            break
        looked_up += 1

        names = candidate_names(taxon, [name for name, _ in ecos])
        words = {w for w in re.findall(r"[a-z]{4,}", " ".join(names).lower())}
        words |= {w for w in re.findall(r"[a-z]{4,}", common[book_id].lower())}
        found = None
        for name in names:
            found = commons_photo(name, words)
            time.sleep(PAUSE)
            if found:
                break
        if not found:
            for _, species_id in ecos:
                row = con.execute(
                    "SELECT i.path, i.source, i.entity_id FROM ecos_image i "
                    "JOIN ecos_entity e USING (entity_id) WHERE e.species_id = ? "
                    "AND i.path IS NOT NULL", (species_id,)).fetchone()
                if row and row[1] and FEDERAL_RE.search(row[1]):
                    found = {
                        "source": "FWS ECOS", "file_page": f"{ECOS}/ecp/species/{species_id}",
                        "image_url": ECOS + row[0] if row[0].startswith("/") else row[0],
                        "author": row[1], "licence": "Public domain (U.S. federal government work)",
                    }
                    break

        local = None
        if found:
            suffix = ".jpg"
            local = f"{book_id}-{re.sub(r'[^a-z]+', '-', taxon.lower()).strip('-')}{suffix}"
            try:
                time.sleep(PAUSE)
                (args.out / local).write_bytes(get(found["image_url"]))
            except (urllib.error.URLError, TimeoutError) as exc:
                print(f"  download failed for {taxon}: {exc}")
                found, local = None, None
        found = found or {}
        with con:
            con.execute(
                "INSERT OR REPLACE INTO species_image VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (book_id, taxon, found.get("source"), found.get("file_page"),
                 found.get("image_url"), found.get("author"), found.get("licence"), local,
                 found.get("category")))
        if looked_up % 50 == 0:
            print(f"  {looked_up} looked up", flush=True)

    for source, n in con.execute(
        "SELECT coalesce(source, 'no image found'), count(*) FROM species_image "
        "GROUP BY 1 ORDER BY 2 DESC"
    ):
        print(f"  {n:5}  {source}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
