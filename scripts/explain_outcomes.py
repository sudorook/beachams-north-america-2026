#!/usr/bin/env python3
"""Quote, for each entity whose status changed, the passage of the final
rule that gives the agency's reason.

Nothing here is paraphrased: every excerpt is a paragraph copied from the
rule's text as published in the Federal Register (data/fedreg/, fetched by
fetch_fedreg.py), so the site can show it as a quotation with its citation.

A rule often covers several species, so paragraphs are scored: ones that
state a finding ("we have determined", "no longer meets the definition",
"is extinct") and name the entity rank highest. Where a rule covers one
entity only, the name is not required. Entities for which no paragraph both
names the entity and states a finding get no excerpt; the rule's own
summary (fedreg_doc.abstract) is still shown for them.

Creates the table `outcome_excerpt`.

Usage: explain_outcomes.py [--db FILE] [--texts DIR] [--show N]
"""

import argparse
import html
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_EXCERPTS = 2
MAX_CHARS = 1100

SCHEMA = """
DROP TABLE IF EXISTS outcome_excerpt;
CREATE TABLE outcome_excerpt (
    entity_id INTEGER NOT NULL REFERENCES ecos_entity(entity_id),
    volume    INTEGER NOT NULL,
    start_page INTEGER NOT NULL,
    position  INTEGER NOT NULL,  -- order of the paragraph within the rule
    excerpt   TEXT NOT NULL,     -- verbatim paragraph
    truncated INTEGER NOT NULL,  -- 1 if cut at a sentence end to fit
    names_entity INTEGER NOT NULL
);
"""

# Statements of the agency's finding, weighted.
FINDINGS = [
    (re.compile(r"no longer meets? the definition", re.I), 4),
    (re.compile(r"\bwe (?:have )?(?:determined?|conclude[d]?|find|found)\b", re.I), 3),
    (re.compile(r"\b(?:NMFS|the Service|NOAA) (?:has |have )?(?:determined?|concludes?|finds?)\b", re.I), 3),
    (re.compile(r"\b(?:is|are) extinct\b|\bextinction\b", re.I), 2),
    (re.compile(r"\b(?:has|have) recovered\b|\bdue to recovery\b|\brecovery criteria\b", re.I), 2),
    (re.compile(r"\bmeets? the definition of an? (?:threatened|endangered)", re.I), 3),
    (re.compile(r"\b(?:original )?(?:data|classification|listing) (?:was|were) in error\b|"
                r"\bnot a (?:valid|distinct|listable)\b|\btaxonomic\b", re.I), 2),
    (re.compile(r"\bthreats? (?:to .{0,60})?(?:have|has) been (?:eliminated|reduced|removed)", re.I), 2),
    (re.compile(r"\bin danger of extinction\b|\blikely to become (?:an )?endangered\b", re.I), 1),
]
# Boilerplate that mentions findings without being one.
SKIP_RE = re.compile(
    r"^(?:Comment|Our Response|Response|Issue|\(\d+\) Comment|SUMMARY:|DATES:|"
    r"Why we need to publish|The basis for our action|What this (?:rule|document) does)|"
    r"Regulatory Flexibility|petition|Notice of Review|proposed rule|we proposed|"
    r"Paperwork Reduction|Executive Order|National Environmental Policy|peer review|"
    r"commenter|public comment|section 4\(a\)\(1\) of the Act|"
    r"The Act defines|defines an? [\"“]?endangered species|Authority:|§", re.I)


HEADING_RE = re.compile(r"^[A-Z][^.;:]{2,90}$")
DECISION_HEADING_RE = re.compile(r"determination|conclusion|finding|status (?:of|throughout)", re.I)


def paragraphs(path: Path) -> list[tuple[str, bool]]:
    """The rule's body as (paragraph, in a determination section) pairs.

    govinfo's text indents each paragraph by four spaces and sets headings
    flush left on a line of their own.
    """
    text = html.unescape(re.sub(r"<[^>]+>", "", path.read_text(encoding="utf-8", errors="replace")))
    text = re.sub(r"\n\s*\[\[Page \d+\]\]\s*\n", "\n", text)  # page breaks fall mid-paragraph
    lines = text.splitlines() + [""]
    out: list[tuple[str, bool]] = []
    current: list[str] = []
    deciding = False

    def flush() -> None:
        para = re.sub(r"\s+", " ", " ".join(current)).strip()
        if len(para) > 120:
            out.append((para, deciding))
        current.clear()

    for line, following in zip(lines, lines[1:]):
        stripped = line.strip()
        starts_next = not following.strip() or following.startswith("    ")
        if not stripped:
            flush()
        elif line.startswith("    "):
            flush()
            current.append(stripped)
        elif starts_next and HEADING_RE.match(stripped) and not line.endswith(" "):
            flush()
            deciding = bool(DECISION_HEADING_RE.search(stripped))
        else:
            current.append(stripped)
    flush()
    return out


def name_patterns(common: str | None, scientific: str | None) -> list[re.Pattern]:
    pats = []
    for name in (common or "").split(","):
        name = re.sub(r"\(=?[^)]*\)", " ", name).strip()
        name = re.sub(r"\s+(?:DPS|ESU)\b.*$", "", name)
        if len(name) > 5:
            # Rules write 'Bachman's warbler', ECOS sometimes 'Bachman's wood warbler'.
            pats.append(re.compile(re.escape(name).replace(r"\ ", r"\s+").replace("'", "['’]"), re.I))
    sci = re.sub(r"\(=?[^)]*\)", " ", scientific or "").split()
    if len(sci) >= 2:
        pats.append(re.compile(rf"{re.escape(sci[0])}\s+(?:\w+\s+)?{re.escape(sci[-1])}", re.I))
        pats.append(re.compile(rf"\b{re.escape(sci[0][0])}\.\s+(?:\w\.\s+)?{re.escape(sci[-1])}", re.I))
    return pats


def trim(paragraph: str) -> tuple[str, int]:
    if len(paragraph) <= MAX_CHARS:
        return paragraph, 0
    cut = paragraph.rfind(". ", 0, MAX_CHARS)
    return (paragraph[:cut + 1], 1) if cut > 300 else (paragraph[:MAX_CHARS].rsplit(" ", 1)[0], 1)


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract the stated reason for each status change.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--texts", type=Path, default=ROOT / "data" / "fedreg")
    ap.add_argument("--show", type=int, default=0, help="print N random entities' excerpts")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.executescript(SCHEMA)
    changed = con.execute(
        "SELECT c.entity_id, e.common_name, e.scientific_name, f.volume, f.start_page, f.text_file "
        "FROM cohort_entity c JOIN ecos_entity e USING (entity_id) "
        "JOIN fedreg_doc f ON c.outcome_rule LIKE f.volume || ' FR ' || f.start_page || ' %' "
        "   OR c.outcome_rule = f.volume || ' FR ' || f.start_page "
        "WHERE c.outcome <> 'unchanged' AND f.text_file IS NOT NULL "
        "GROUP BY c.entity_id").fetchall()
    per_rule: dict[tuple[int, int], int] = {}
    for _, _, _, volume, page, _ in changed:
        per_rule[volume, page] = per_rule.get((volume, page), 0) + 1

    cache: dict[str, list[tuple[str, bool]]] = {}
    with_excerpt = 0
    for entity_id, common, sci, volume, page, text_file in changed:
        paras = cache.setdefault(text_file, paragraphs(args.texts / text_file))
        names = name_patterns(common, sci)
        alone = per_rule[volume, page] == 1
        scored = []
        for pos, (para, deciding) in enumerate(paras):
            if SKIP_RE.search(para):
                continue
            finding = sum(w for rx, w in FINDINGS if rx.search(para))
            named = any(rx.search(para) for rx in names)
            if finding < 3 or not (named or alone):
                continue
            # The rule's Determination section outranks the rest; long
            # paragraphs are slightly penalised.
            score = finding + (3 if named else 0) + (3 if deciding else 0) - len(para) / 4000
            scored.append((score, pos, para, named))
        best = sorted(sorted(scored, reverse=True)[:MAX_EXCERPTS], key=lambda s: s[1])
        seen = set()
        for _, pos, para, named in best:
            text, cut = trim(para)
            if text in seen:
                continue
            seen.add(text)
            con.execute("INSERT INTO outcome_excerpt VALUES (?,?,?,?,?,?,?)",
                        (entity_id, volume, page, pos, text, cut, int(named)))
        with_excerpt += bool(best)
    con.commit()

    print(f"{len(changed)} changed entities with rule text, {with_excerpt} with an excerpt")
    if args.show:
        for entity_id, common, volume, page in con.execute(
            "SELECT DISTINCT x.entity_id, e.common_name, x.volume, x.start_page "
            "FROM outcome_excerpt x JOIN ecos_entity e USING (entity_id) "
            "ORDER BY random() LIMIT ?", (args.show,)
        ).fetchall():
            print(f"\n== {common} ({volume} FR {page})")
            for (text,) in con.execute(
                "SELECT excerpt FROM outcome_excerpt WHERE entity_id = ? ORDER BY position",
                (entity_id,)
            ):
                print("  >", text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
