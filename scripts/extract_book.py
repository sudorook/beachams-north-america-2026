#!/usr/bin/env python3
"""Extract the species summary blocks from the Beacham's Guide PDFs into SQLite.

Each species account opens with a two-column summary table:

    Status           Endangered
    Listed           April 28, 1976
    Family           Vespertilionidae (Bats)
    Description      Small, uniform gray bat.
    ...

`pdftotext -layout` preserves that alignment, so the block is parsed by column
position: labels start at the column of "Status", values at the column of the
status value, and continuation lines are indented to the value column.

Requires only the Python standard library and `pdftotext` (poppler-utils).

Usage: extract_book.py [--books DIR] [--db FILE]
"""

import argparse
import csv
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GROUPS = [
    "Mammals", "Birds", "Reptiles", "Amphibians", "Fishes", "Snails",
    "Mussels and Clams", "Arachnids and Crustaceans", "Insects", "Lichens",
    "Fern Allies", "True Ferns", "Conifers", "Dicots", "Monocots",
]

# Summary labels mapped to database columns. Anything else goes to `other`.
FIELD_COLUMNS = {
    "status": "status_raw",
    "listed": "listed_raw",
    "delisted": "delisted_raw",
    "reclassified": "reclassified_raw",
    "family": "family",
    "description": "description",
    "habitat": "habitat",
    "habitats": "habitat",
    "food": "food",
    "reproduction": "reproduction",
    "threats": "threats",
    "range": "range",
    "host plant": "host_plant",
    "host plants": "host_plant",
}

# A summary row: a known label, then its value. The book has a few quirks:
# a stray "Þ" before the label, a colon after it, or only one space between.
LABEL_RE = re.compile(r"Þ?([A-Z][a-z]+(?: [A-Za-z][a-z]+)?):? +(?=\S)")
# A block normally opens with Status; one entry lost that row and opens with Listed.
START_RE = re.compile(r"(?<![^ ])Þ?(?:Status|Listed):? +(?=\S)")
PAGE_STATUS_RE = re.compile(r"^\s*Status:? +(Endangered|Threatened)\s*$")
FOOTER_RE = re.compile(
    r"^\s*(?:(\d+)\s+)?Beacham’s Guide to the Endangered Species of North America(?:\s+(\d+))?\s*$"
)
GAP_RE = re.compile(r" {3,}")
MAX_BLANKS = 3  # consecutive blank lines that end a summary block


def volume_number(path: Path) -> int:
    m = re.search(r"Vol\. (\d)", path.parent.name)
    if not m:
        raise ValueError(f"cannot tell volume number from {path.parent.name!r}")
    return int(m.group(1))


def pdf_pages(pdf: Path) -> list[list[str]]:
    out = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [page.split("\n") for page in out.split("\f")]


def page_group(lines: list[str]) -> str | None:
    """Taxon group named by a divider page or a running header."""
    nonblank = [ln for ln in lines if ln.strip()]
    for ln in nonblank[:2]:
        for part in re.split(r" {2,}", ln.strip()):
            if part in GROUPS:
                return part
    return None


def printed_page(lines: list[str]) -> int | None:
    for ln in lines:
        m = FOOTER_RE.match(ln)
        if m:
            return int(m.group(1) or m.group(2)) if (m.group(1) or m.group(2)) else None
    return None


def first_segment(text: str) -> str:
    """Text up to the first wide gap, which separates it from the other column."""
    return GAP_RE.split(text.strip(), maxsplit=1)[0].strip()


def join_lines(parts: list[str]) -> str:
    """Join wrapped lines, undoing end-of-line hyphenation."""
    text = ""
    for part in parts:
        if not text:
            text = part
        elif text.endswith("-") and part[:1].islower():
            text = text[:-1] + part
        else:
            text += " " + part
    return text


def parse_block(lines: list[str], start: int, label_col: int, value_col: int):
    """Read label/value pairs starting at the first summary row.

    Returns (fields, truncated, end) where fields is an ordered list of
    (label, value), truncated says a value lost text to a column gap, and end
    is the index of the first line after the block.
    """
    fields: list[tuple[str, list[str]]] = []
    truncated = False
    blanks = 0
    end = start
    for i in range(start, len(lines)):
        ln = lines[i]
        seg = ln[max(label_col - 1, 0):]
        if not seg.strip():
            blanks += 1
            if blanks >= MAX_BLANKS:
                break
            continue
        offset = max(label_col - 1, 0)
        indent = offset + len(seg) - len(seg.lstrip())
        body = seg.strip()

        if abs(indent - label_col) <= 1:
            m = LABEL_RE.match(body)
            if not m or m.group(1).lower() not in FIELD_COLUMNS:
                break  # body text of the account, not a summary row
            row_value_col = indent + m.end()
            if abs(row_value_col - value_col) > 2:
                if len(fields) != 1:
                    break
                # The first row was set tight ("Status Endangered"); the
                # second row shows where the value column really is.
                value_col = row_value_col
            raw = body[m.end():]
            fields.append((m.group(1), [first_segment(raw)]))
        elif value_col - 2 <= indent <= value_col + 8 and fields:
            raw = body
            fields[-1][1].append(first_segment(raw))
        else:
            break
        if GAP_RE.search(raw.strip()):
            truncated = True
        blanks = 0
        end = i + 1
    return [(label, join_lines(parts)) for label, parts in fields], truncated, end


def title_lines(lines: list[str], status_idx: int, label_col: int) -> list[str]:
    """Name lines directly above the summary block, in the same column."""
    offset = max(label_col - 4, 0)
    titles: list[str] = []
    i = status_idx - 1
    while i >= 0 and not lines[i][offset:].strip():
        i -= 1
    while i >= 0 and len(titles) < 5:
        ln = lines[i]
        seg = ln[offset:]
        if not seg.strip() or FOOTER_RE.match(ln):
            break
        # A right-hand block must not pick up left-column text on the same line.
        titles.append(first_segment(seg))
        i -= 1
    return titles[::-1]


# "Genus epithet", but not a Spanish common name such as "Palo de Rosa".
SCI_START_RE = re.compile(r"^[A-Z][a-z]+ (?!(?:de|del|la|las|los|el|y) )(?:[a-z]|\(|×)")
SCI_CONT_RE = re.compile(r"^(?:[a-z]|var\.|ssp\.|subsp\.)")


def join_name(parts: list[str]) -> str:
    """Join wrapped name lines; a line-end hyphen in a name is a real hyphen."""
    text = ""
    for part in parts:
        text = part if not text else text + ("" if text.endswith("-") else " ") + part
    return text


def split_names(titles: list[str]) -> tuple[str | None, list[str]]:
    """(common_name, scientific_names) from the title lines.

    A few accounts cover two subspecies and print both scientific names.
    """
    if any(t.lower() == "no common name" for t in titles):
        rest = [t for t in titles if t.lower() != "no common name"]
        return None, [join_name(rest)] if rest else []
    common: list[str] = []
    names: list[list[str]] = []
    for line in titles:
        if names and SCI_CONT_RE.match(line):
            names[-1].append(line)
        elif SCI_START_RE.match(line):
            names.append([line])
        elif names:
            # Not a name continuation: treat it as a wrapped tail anyway.
            names[-1].append(line)
        else:
            common.append(line)
    if not names and common:
        # Nothing looked like a binomial; the scientific name is printed last.
        names = [[common.pop()]]
    scientific = [join_name(n).rstrip(",;") for n in names]
    return (join_name(common).rstrip(";,") or None), scientific


def normalise_status(raw: str | None) -> str | None:
    """Collapse the status text to one category, or None if it needs a human."""
    if not raw:
        return None
    low = raw.lower()
    if low in ("endangered", "threatened", "delisted"):
        return raw.capitalize()
    if low.startswith("recovered"):
        return "Delisted"
    if low.startswith("experimental population"):
        return "Experimental"
    if low.startswith("similarity of appearance"):
        return "Similarity of Appearance"
    has_e = "endangered" in low
    has_t = "threatened" in low
    if has_e and has_t:
        return "Mixed"
    if has_e:
        return "Endangered"
    if has_t:
        return "Threatened"
    return None


DATE_RE = re.compile(r"([A-Z][a-z]+),? ?(\d{1,2}), ?(\d{4})")


def parse_date(raw: str | None) -> tuple[str | None, bool]:
    """(ISO date, has_note) for the first date in the text.

    has_note is true when the text holds more than one plain date, such as
    "June 4, 1973 Endangered" for a species since reclassified.
    """
    if not raw:
        return None, False
    m = DATE_RE.search(raw)
    if not m:
        return None, True
    try:
        date = datetime.strptime(" ".join(m.groups()), "%B %d %Y").date().isoformat()
    except ValueError:
        return None, True
    rest = (raw[:m.start()] + raw[m.end():]).strip(" .")
    return date, bool(rest)


def extract_volume(pdf: Path) -> list[dict]:
    volume = volume_number(pdf)
    entries = []
    group = None
    for page_no, lines in enumerate(pdf_pages(pdf), start=1):
        group = page_group(lines) or group
        printed = printed_page(lines)
        idx = 0
        while idx < len(lines):
            m = START_RE.search(lines[idx])
            # Must be the first thing in its column, not a word in a sentence.
            if not m or (m.start() > 0 and lines[idx][max(m.start() - 3, 0):m.start()].strip()):
                idx += 1
                continue
            label_col, value_col = m.start(), m.end()
            fields, truncated, end = parse_block(lines, idx, label_col, value_col)
            labels = [label.lower() for label, _ in fields]
            # Salmon entries put every population, with its listing date,
            # inside the Status row and have no other rows.
            inline = any(k == "status" and "Listed" in v for (k, v) in
                         ((label.lower(), value) for label, value in fields))
            if labels and labels[0] == "listed":
                ok = "family" in labels  # stricter: "Listed:" also occurs in prose
            else:
                ok = "listed" in labels or "family" in labels or inline
            if not ok:
                idx += 1
                continue

            row = {
                "volume": volume, "pdf_page": page_no, "printed_page": printed,
                "taxon_group": group, "other": None,
            }
            other, reasons = [], []
            for label, value in fields:
                column = FIELD_COLUMNS.get(label.lower())
                if column is None:
                    other.append(f"{label}: {value}")
                elif row.get(column):
                    # A repeated label (e.g. a second Status after delisting).
                    other.append(f"{label}: {value}")
                else:
                    row[column] = value
            row["other"] = "; ".join(other) or None
            if not row.get("status_raw"):
                # The Status row was typeset elsewhere on the page.
                found = [m.group(1) for m in map(PAGE_STATUS_RE.match, lines) if m]
                if len(found) == 1:
                    row["status_raw"] = found[0]

            titles = title_lines(lines, idx, label_col)
            row["title_raw"] = " | ".join(titles)
            row["common_name"], scientific = split_names(titles)
            row["scientific_name"] = "; ".join(scientific) or None
            row["status"] = normalise_status(row.get("status_raw"))
            row["listed_date"], listed_note = parse_date(row.get("listed_raw"))
            row["delisted_date"], _ = parse_date(row.get("delisted_raw"))

            if truncated:
                reasons.append("summary spans two columns")
            if row["status"] in (None, "Mixed"):
                reasons.append("status not a single category")
            if inline:
                reasons.append("populations listed inside Status")
            elif not row.get("listed_raw"):
                reasons.append("no listing date")
            elif not row["listed_date"]:
                reasons.append("listing date not parsed")
            elif listed_note:
                reasons.append("listing date has a note")
            if not row["scientific_name"]:
                reasons.append("no scientific name")
            elif len(scientific) > 1:
                reasons.append("more than one taxon")
            elif not SCI_START_RE.match(row["scientific_name"]):
                reasons.append("scientific name looks wrong")
            if not row.get("threats"):
                reasons.append("no threats")
            if other:
                reasons.append("extra fields")
            if group is None:
                reasons.append("no taxon group")
            row["review_reason"] = "; ".join(reasons) or None
            entries.append(row)
            # Skip the block so a second Status row (a species listed as two
            # populations) is not read as another entry.
            idx = max(end, idx + 1)

    # Volumes 3-6 open mid-group with no divider page; take the group from
    # the first running header that follows.
    following = None
    for row in reversed(entries):
        if row["taxon_group"] is None:
            row["taxon_group"] = following
            if following is not None and row["review_reason"]:
                kept = [r for r in row["review_reason"].split("; ") if r != "no taxon group"]
                row["review_reason"] = "; ".join(kept) or None
        following = row["taxon_group"]
    return entries


COLUMNS = [
    "volume", "pdf_page", "printed_page", "taxon_group", "title_raw",
    "common_name", "scientific_name", "status", "status_raw", "listed_date",
    "listed_raw", "delisted_date", "delisted_raw", "reclassified_raw", "family",
    "description", "habitat", "food", "reproduction", "host_plant", "threats",
    "range", "other", "review_reason", "corrected",
]

SCHEMA = """
CREATE TABLE book_entry (
    id               INTEGER PRIMARY KEY,
    volume           INTEGER NOT NULL,
    pdf_page         INTEGER NOT NULL,
    printed_page     INTEGER,
    taxon_group      TEXT,
    title_raw        TEXT,   -- name lines as printed, joined with ' | '
    common_name      TEXT,
    scientific_name  TEXT,   -- as printed; '; '-separated if the account covers two taxa
    status           TEXT,   -- normalised; NULL or 'Mixed' needs manual review
    status_raw       TEXT,
    listed_date      TEXT,   -- ISO 8601
    listed_raw       TEXT,
    delisted_date    TEXT,
    delisted_raw     TEXT,
    reclassified_raw TEXT,
    family           TEXT,
    description      TEXT,
    habitat          TEXT,
    food             TEXT,
    reproduction     TEXT,
    host_plant       TEXT,
    threats          TEXT,
    range            TEXT,
    other            TEXT,   -- repeated or unrecognised summary rows
    review_reason    TEXT,   -- non-NULL when the row should be checked by hand
    corrected        TEXT    -- columns changed by corrections/book_entry.csv, with the printed value
);
"""


# A correction to this column settles this review reason.
SETTLES = {"threats": "no threats", "scientific_name": "scientific name looks wrong"}


def apply_corrections(entries: list[dict], path: Path) -> int:
    """Apply hand corrections of errors in the book itself; returns the count."""
    if not path.exists():
        return 0
    by_page = {(e["volume"], e["printed_page"]): e for e in entries}
    applied = 0
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            key = (int(row["volume"]), int(row["page"]))
            column = row["column"]
            if key not in by_page or column not in COLUMNS:
                raise SystemExit(f"{path}: cannot apply correction {key} {column!r}")
            entry = by_page[key]
            printed = entry.get(column)
            note = f"{column} (printed: {printed if printed else 'nothing'})"
            entry["corrected"] = "; ".join(filter(None, [entry.get("corrected"), note]))
            entry[column] = row["value"]
            if entry["review_reason"] and column in SETTLES:
                kept = [r for r in entry["review_reason"].split("; ") if r != SETTLES[column]]
                entry["review_reason"] = "; ".join(kept) or None
            applied += 1
    return applied


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract Beacham's Guide species summaries into SQLite.")
    ap.add_argument("--books", type=Path, default=ROOT / "books")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--corrections", type=Path,
                    default=ROOT / "corrections" / "book_entry.csv")
    args = ap.parse_args()

    pdfs = sorted(args.books.glob("*/*.pdf"), key=volume_number)
    if not pdfs:
        print(f"no PDFs found under {args.books}", file=sys.stderr)
        return 1

    entries = []
    for pdf in pdfs:
        found = extract_volume(pdf)
        print(f"volume {volume_number(pdf)}: {len(found)} entries")
        entries.extend(found)

    corrected = apply_corrections(entries, args.corrections)
    print(f"corrections applied: {corrected}")

    args.db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(args.db)
    with con:
        con.execute("DROP TABLE IF EXISTS book_entry")
        con.executescript(SCHEMA)
        con.executemany(
            f"INSERT INTO book_entry ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in COLUMNS)})",
            [[e.get(c) for c in COLUMNS] for e in entries],
        )
    con.close()

    flagged = sum(1 for e in entries if e["review_reason"])
    print(f"total: {len(entries)} entries, {flagged} flagged for review -> {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
