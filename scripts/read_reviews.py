#!/usr/bin/env python3
"""Read the status recommendation out of each downloaded five-year review.

A five-year review ends with the agency's recommendation: keep the listing
as it is, reclassify, or delist. A recommendation changes nothing by
itself; that takes a separate rule. This script records the recommendation
and the words it was read from, in the table `review_recommendation`.

The reviews come in two forms, and each is read differently:

  form       A list of options ("Downlist to Threatened", "No change is
             needed", ...) under a heading such as "Recommended
             Classification", with the chosen one marked X. The marked
             option is taken; if only one option is printed, that one.
  statement  A sentence in the review's conclusion, such as "we conclude
             that the species remains an endangered species" or "we
             recommend downlisting".

Anything else is recorded as 'Not determined' rather than guessed: scans
with no text layer, forms whose mark did not survive in the text (some are
drawn, not typed), and forms with several options marked.

The evidence column holds the lines or sentence the reading rests on,
copied from the review.

Usage: read_reviews.py [--db FILE] [--dir DIR] [--show N] [--only CATEGORY]
"""

import argparse
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NO_CHANGE = "No change"
DOWNLIST = "Downlist to threatened"
UPLIST = "Uplist to endangered"
DELIST = "Delist"
UNKNOWN = "Not determined"

SCHEMA = """
DROP TABLE IF EXISTS review_recommendation;
CREATE TABLE review_recommendation (
    url            TEXT PRIMARY KEY REFERENCES review_pdf(url),
    recommendation TEXT NOT NULL,
    delist_reason  TEXT,           -- extinction, recovery or error, when the form marks one
    method         TEXT NOT NULL,  -- 'form', 'statement' or 'none'
    evidence       TEXT,           -- the lines or sentence read, verbatim
    note           TEXT
);
"""

HEADER_RE = re.compile(
    r"recommended\s+classification|recommendation\s+resulting\s+from|status\s+recommendation", re.I)
OPTIONS = [
    (DOWNLIST, re.compile(r"down[lh]ist|reclassify\s+from\s+endangered\s+to\s+threatened", re.I)),
    (UPLIST, re.compile(r"uplist|reclassify\s+from\s+threatened\s+to\s+endangered", re.I)),
    (NO_CHANGE, re.compile(r"no\s+change", re.I)),
    (DELIST, re.compile(r"de-?list", re.I)),
]
REASONS = [
    ("extinction", re.compile(r"extinct", re.I)),
    ("recovery", re.compile(r"recover|does\s+not\s+meet\s+the\s+definition", re.I)),
    ("error", re.compile(r"in\s+error|statutory\s+definition\s+of\s+a\s+species", re.I)),
]
# A typed mark standing alone before the option text: X, x, a tick or a filled box.
MARK_RE = re.compile(r"(?<![A-Za-z0-9])[Xx✓✔☒☑√■](?![A-Za-z0-9])")
FORM_LINES = 22

STATEMENTS = [
    (NO_CHANGE, re.compile(
        r"\bwe\s+conclude\s+that\s+[^.]{0,200}?\bremains?\s+(?:an?\s+)?(?:endangered|threatened)\b[^.]*\.", re.I)),
    (NO_CHANGE, re.compile(
        r"[^.]*\b(?:we\s+recommend|it\s+is\s+recommended|recommends?)\b[^.]{0,200}?"
        r"\b(?:no\s+change|remain(?:s|ing)?\s+(?:listed|classified)|retain(?:ing|ed)?\b[^.]{0,40}status)\b[^.]*\.", re.I)),
    (NO_CHANGE, re.compile(
        r"[^.]*\b(?:thus|therefore|and|still|it)[,\s]+remains?\s+(?:an?\s+)?(?:endangered|threatened)\s+"
        r"(?:species|subspecies|variety|distinct population segment|DPS)\b[^.]*\.", re.I)),
    (NO_CHANGE, re.compile(
        r"[^.]*\bcontinues?\s+to\s+meet\s+the\s+definition\s+of\s+an?\s+(?:endangered|threatened)\b[^.]*\.", re.I)),
    (NO_CHANGE, re.compile(
        r"[^.]*\b(?:should\s+remain\s+(?:listed|classified)\s+as|no\s+change\s+in\s+(?:the\s+)?"
        r"(?:listing\s+|listed\s+)?(?:status|classification)\s+is\s+(?:warranted|recommended|needed))\b[^.]*\.", re.I)),
    (DOWNLIST, re.compile(
        r"[^.]*\bwe\s+recommend\b[^.]{0,120}?\b(?:downlist|reclassif\w+\s+[^.]{0,60}?to\s+threatened)[^.]*\.", re.I)),
    (UPLIST, re.compile(
        r"[^.]*\bwe\s+recommend\b[^.]{0,120}?\b(?:uplist|reclassif\w+\s+[^.]{0,60}?to\s+endangered)[^.]*\.", re.I)),
    (DELIST, re.compile(
        r"[^.]*\bwe\s+recommend\b[^.]{0,120}?\b(?:delist|remov\w+\s+[^.]{0,80}?from\s+the\s+(?:Federal\s+)?List)[^.]*\.", re.I)),
]
# Sentences about earlier reviews are not this review's recommendation.
EARLIER_RE = re.compile(r"\b(?:previous|prior|last|earlier|most\s+recent)\b|\b(?:19|20)\d\d\s+(?:status|5-year|five-year)\s+review", re.I)
# What may precede the heading words on their line: numbering, "The", "Status".
HEADING_PREFIX_RE = re.compile(r"^[\s\dIVXivx.()A-Ea-e]*(?:The\s+|Status\s+)?$")
# A recommendation hedged on future events is not a recommendation to act now.
CONDITIONAL_RE = re.compile(r"\bconsider(?:ed|ation)?\b|\bif\b|\bupon\b|\bonce\b|\bwhen\b", re.I)
CONCLUSION_RE = re.compile(r"^\s*(?:[IVX0-9.]+\s+)?(?:conclusions?|synthesis|status\s+recommendation)\b.{0,40}$", re.I | re.M)


def few_words(prefix: str, limit: int) -> bool:
    """True if at most `limit` words precede a match: a list item or heading, not prose."""
    return len(re.findall(r"[A-Za-z]{2,}", prefix)) <= limit


def option_in(line: str, start: int = 0):
    """(name, match) of the option a form line offers, if it reads as a list item."""
    for name, rx in OPTIONS:
        m = rx.search(line, start)
        if m and few_words(line[start:m.start()], 2) and len(line.strip()) < 110:
            return name, m
    return None


def read_form(lines: list[str]) -> tuple[str, str | None, str, str | None] | None:
    """(recommendation, delist reason, evidence, note) from an options list, if any."""
    undecided = None
    for i, line in enumerate(lines):
        head = HEADER_RE.search(line)
        if not head or not HEADING_PREFIX_RE.match(line[:head.start()]) or EARLIER_RE.search(line):
            continue
        # The answer may follow on the heading's own line: "Recommended classification: Delist".
        inline = option_in(line, head.end())
        if inline and not MARK_RE.search(line[head.end():inline[1].start()]):
            reason = next((name for name, rx in REASONS if rx.search(line, inline[1].end())), None)
            return (inline[0], reason if inline[0] == DELIST else None, line.strip(),
                    "stated on the heading line")
        found: dict[str, bool] = {}
        reasons: list[str] = []
        used = [line.strip()]
        blank_run = 0
        for raw in lines[i + 1:i + FORM_LINES]:
            if not raw.strip():
                blank_run += 1
                if blank_run >= 4 and found:
                    break
                continue
            blank_run = 0
            hit = option_in(raw)
            reason = next(((name, m) for name, rx in REASONS if (m := rx.search(raw))), None)
            if hit:
                name, m = hit
                found[name] = found.get(name, False) or bool(MARK_RE.search(raw[:m.start()]))
                used.append(raw.strip())
            elif reason and found and few_words(raw[:reason[1].start()], 3):
                if MARK_RE.search(raw[:reason[1].start()]):
                    reasons.append(reason[0])
                    used.append(raw.strip())
            elif not found:
                used.append(raw.strip())
                if len(used) > 9:
                    break  # prose, not a form
        if not found:
            continue
        used = [u for u in used if u == used[0] or any(rx.search(u) for _, rx in OPTIONS + REASONS)]
        evidence = "\n".join(used)
        marked = [name for name, is_marked in found.items() if is_marked]
        if DELIST in marked and len(marked) == 1:
            return DELIST, reasons[0] if len(set(reasons)) == 1 else None, evidence, None
        if len(marked) == 1:
            return marked[0], None, evidence, None
        if not marked and reasons and len(set(reasons)) == 1 and DELIST in found:
            return DELIST, reasons[0], evidence, "reason marked, not the delist line"
        if not marked and len(found) == 1 and len(used) == 2:
            name = next(iter(found))
            reason = next((r for r, rx in REASONS if rx.search(used[1])), None)
            return name, reason if name == DELIST else None, evidence, "only one option printed"
        undecided = (UNKNOWN, None, evidence,
                     "several options marked" if marked else "no typed mark on any option")
    return undecided


def read_statement(text: str) -> tuple[str, str] | None:
    """(recommendation, sentence) from the review's conclusion, if it states one."""
    flat_all = text
    starts = [m.start() for m in CONCLUSION_RE.finditer(flat_all)]
    scopes = [flat_all[s:s + 6000] for s in starts] or []
    for scope in scopes:
        flat = re.sub(r"\s+", " ", scope)
        hits = []
        for name, rx in STATEMENTS:
            for m in rx.finditer(flat):
                sentence = m.group(0).strip()
                if name != NO_CHANGE and CONDITIONAL_RE.search(sentence):
                    continue
                if not EARLIER_RE.search(sentence) and len(sentence) < 700:
                    hits.append((m.start(), name, sentence))
        names = {name for _, name, _ in hits}
        if len(names) == 1:
            _, name, sentence = min(hits)
            return name, sentence
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Read the recommendation of each five-year review.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--dir", type=Path, default=ROOT / "data" / "reviews")
    ap.add_argument("--show", type=int, default=0, help="print N random readings with evidence")
    ap.add_argument("--only", help="limit --show to one recommendation")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    for url, name, has_text in con.execute(
        "SELECT url, file, has_text FROM review_pdf WHERE file IS NOT NULL ORDER BY url"
    ).fetchall():
        if not has_text:
            row = (url, UNKNOWN, None, "none", None, "scan without a text layer")
        else:
            text = subprocess.run(["pdftotext", "-layout", str(args.dir / name), "-"],
                                  capture_output=True, text=True, errors="replace").stdout
            form = read_form(text.splitlines())
            statement = read_statement(text) if not form or form[0] == UNKNOWN else None
            if form and form[0] != UNKNOWN:
                row = (url, form[0], form[1], "form", form[2], form[3])
            elif statement:
                row = (url, statement[0], None, "statement", statement[1], None)
            elif form:
                row = (url, UNKNOWN, None, "none", form[2], form[3])
            else:
                row = (url, UNKNOWN, None, "none", None, "no recommendation found in the text")
        con.execute("INSERT INTO review_recommendation VALUES (?,?,?,?,?,?)", row)
    con.commit()

    for rec, method, n in con.execute(
        "SELECT recommendation, method, count(*) FROM review_recommendation "
        "GROUP BY 1, 2 ORDER BY 3 DESC"
    ):
        print(f"{n:6}  {rec} ({method})")
    for note, n in con.execute(
        "SELECT note, count(*) FROM review_recommendation WHERE recommendation = ? "
        "GROUP BY 1 ORDER BY 2 DESC", (UNKNOWN,)
    ):
        print(f"{n:6}  not determined: {note}")
    if args.show:
        where = "WHERE recommendation = ?" if args.only else ""
        for url, rec, reason, method, evidence, note in con.execute(
            f"SELECT * FROM review_recommendation {where} ORDER BY random() LIMIT ?",
            ((args.only, args.show) if args.only else (args.show,))
        ):
            print(f"\n== {rec}{' / ' + reason if reason else ''} [{method}] {note or ''}\n   {url}")
            print("   " + (evidence or "").replace("\n", "\n   "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
