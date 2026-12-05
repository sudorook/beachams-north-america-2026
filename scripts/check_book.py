#!/usr/bin/env python3
"""Check the extracted book entries against the guide's own Master Index.

The Master Index (end of volume 6) lists every species account as
"name . . . volume:page". Every such page must have exactly one extracted
entry, and every entry must sit on an indexed page.

Usage: check_book.py [--books DIR] [--db FILE]
Exits non-zero if the entries and the index disagree.
"""

import argparse
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# "... . 3:1643" is a species account; "... . 3:1637–1647" is a family range.
REF_RE = re.compile(r"\. (\d):(\d+)(–\d+)?")
INDEX_PAGE_RE = re.compile(r"^\s*Master Index\s*$", re.M)


def index_targets(books: Path) -> set[tuple[int, int]]:
    pdfs = list(books.glob("*Vol. 6*/*.pdf"))
    if len(pdfs) != 1:
        raise SystemExit(f"expected one volume 6 PDF under {books}, found {len(pdfs)}")
    text = subprocess.run(
        ["pdftotext", "-layout", str(pdfs[0]), "-"],
        check=True, capture_output=True, text=True,
    ).stdout
    targets = set()
    for page in text.split("\f"):
        if not INDEX_PAGE_RE.search(page):
            continue
        for m in REF_RE.finditer(page):
            if not m.group(3):
                targets.add((int(m.group(1)), int(m.group(2))))
    return targets


def main() -> int:
    ap = argparse.ArgumentParser(description="Check book entries against the Master Index.")
    ap.add_argument("--books", type=Path, default=ROOT / "books")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    rows = con.execute(
        "SELECT volume, printed_page, title_raw, scientific_name, review_reason FROM book_entry"
    ).fetchall()
    con.close()

    targets = index_targets(args.books)
    pages = [(v, p) for v, p, *_ in rows]
    by_page = {(v, p): title for v, p, title, *_ in rows}

    missing = sorted(targets - set(pages))
    unindexed = sorted(set(pages) - targets)
    repeated = sorted({k for k in pages if pages.count(k) > 1})

    print(f"index accounts: {len(targets)}   extracted entries: {len(rows)}")
    for vol, page in missing:
        print(f"  MISSING   {vol}:{page} is indexed but has no entry")
    for key in unindexed:
        print(f"  UNINDEXED {key[0]}:{key[1]} {by_page[key]}")
    for vol, page in repeated:
        print(f"  REPEATED  {vol}:{page} has more than one entry")

    names: dict[str, int] = {}
    for *_, sci, _ in rows:
        names[sci] = names.get(sci, 0) + 1
    for sci, n in sorted(names.items(), key=lambda kv: str(kv[0])):
        if n > 1:
            print(f"  note: scientific name printed on {n} accounts: {sci}")

    flagged = sum(1 for r in rows if r[4])
    print(f"flagged for manual review: {flagged}")

    ok = not (missing or unindexed or repeated)
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
