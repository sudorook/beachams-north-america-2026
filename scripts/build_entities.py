#!/usr/bin/env python3
"""Link each book taxon to its ECOS listing entities and classify outcomes.

Run after match_ecos.py. Creates the table `cohort_entity`: one row per book
taxon per ECOS entity of the species it was matched to.

Everything here is Endangered Species Act legal status as recorded by ECOS.
The status in April 2000 is not taken from the book: it is rebuilt from the
final rules ECOS records in the Federal Register, so that "then" and "now"
come from one source with one set of definitions. The book's printed status
is carried alongside for comparison only.

Status in April 2000 (`status_2000`), from final rules published before the
cutoff, applied in date order:
    Listing (Endangered|Threatened)   -> that category
    Downlisting                       -> Threatened
    Uplisting                         -> Endangered
    Delisting                         -> Delisted
    Experimental Pop Designation      -> Experimental (if not otherwise listed)
    4e                                -> Similarity of Appearance (likewise)
An ECOS delisting date before the cutoff overrides the replay (Delisted).
An entity with no such rule before the cutoff did not exist as a listed
entity then (`status_2000` is NULL). Its ECOS listing date is not used for
this: population segments drawn after 2000 (humpback whale, loggerhead sea
turtle) carry the listing date of the entity they replaced.

Outcome, for entities Endangered or Threatened in April 2000 (`in_cohort`):
    delisted: recovered | delisted: extinct | delisted: error or revision
    downlisted | uplisted | unchanged
    replaced by new entities        ECOS no longer carries the entity; the
                                    species now has entities created later
    no longer listed, no delisting  ECOS no longer carries the entity as
      recorded                      listed and records no delisting

The table `taxon_outcome` summarizes each book taxon. A taxon is
`restructured` when FWS or NMFS redrew its 2000 listing into new population
segments afterwards: either no entity of 2000 survives in ECOS (green sea
turtle), or a segment created later carries a listing date from before the
cutoff, inherited from the listing it was carved out of (humpback whale,
gray wolf). Restructured taxa are reported in their own class with their
present-day entities and are left out of the headline outcome counts.

Usage: build_entities.py [--db FILE] [--cutoff YYYY-MM-DD]
"""

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUTOFF = "2000-04-01"  # the guide covers species listed before April 2000

SCHEMA = """
DROP TABLE IF EXISTS cohort_entity;
CREATE TABLE cohort_entity (
    book_id          INTEGER NOT NULL REFERENCES book_entry(id),
    taxon            TEXT NOT NULL,     -- scientific name as printed in the book
    entity_id        INTEGER NOT NULL REFERENCES ecos_entity(entity_id),
    species_id       INTEGER NOT NULL,
    status_2000      TEXT,              -- from ECOS final rules; NULL = not yet an entity
    status_2000_rule TEXT,              -- citation of the rule that set it
    book_status      TEXT,              -- as printed in the book, for comparison
    in_cohort        INTEGER NOT NULL,  -- 1 if Endangered or Threatened in April 2000
    status_now       TEXT,              -- ECOS ESA Listing Status at download
    category_now     TEXT,              -- ECOS Status Category at download
    outcome          TEXT,              -- NULL when not in the cohort
    outcome_date     TEXT,              -- publication date of the deciding rule
    outcome_rule     TEXT,              -- its Federal Register citation
    delisting_reason TEXT,              -- ECOS wording
    PRIMARY KEY (book_id, taxon, entity_id)
);
"""

# One row per book taxon. `result` is the set of outcomes of its cohort
# entities, or the reason it has none.
TAXON_OUTCOME = """
DROP TABLE IF EXISTS taxon_outcome;
CREATE TABLE taxon_outcome AS
SELECT
    c.book_id,
    c.taxon,
    sum(c.in_cohort) AS cohort_entities,
    sum(c.status_2000 IS NULL AND c.category_now IN ('Listed', 'Delisted')) AS later_entities,
    CASE
        WHEN sum(c.in_cohort) > 0 THEN (
            SELECT group_concat(outcome, '; ') FROM (
                SELECT DISTINCT outcome FROM cohort_entity x
                WHERE x.book_id = c.book_id AND x.taxon = c.taxon AND x.in_cohort
                ORDER BY outcome))
        WHEN sum(c.status_2000 IS NOT NULL) > 0 THEN
            'not Endangered or Threatened in April 2000: ' || (
                SELECT group_concat(status_2000, '; ') FROM (
                    SELECT DISTINCT status_2000 FROM cohort_entity x
                    WHERE x.book_id = c.book_id AND x.taxon = c.taxon
                      AND x.status_2000 IS NOT NULL ORDER BY status_2000))
        ELSE 'restructured'
    END AS result,
    0 AS restructured,
    (SELECT group_concat(status_now || ' x' || n, '; ') FROM (
        SELECT status_now, count(*) AS n FROM cohort_entity x
        WHERE x.book_id = c.book_id AND x.taxon = c.taxon
          AND x.category_now IN ('Listed', 'Delisted')
        GROUP BY status_now ORDER BY status_now)) AS entities_now
FROM cohort_entity c
GROUP BY c.book_id, c.taxon;
"""

STATUS_ACTIONS = ("Listing", "Downlisting", "Uplisting", "Delisting",
                  "Experimental Pop Designation (10j)", "4e")


def replay(actions: list[tuple], cutoff: str) -> tuple[str | None, str | None]:
    """Status at the cutoff from (pub_date, action_type, option, citation) rows."""
    status = rule = None
    for pub_date, action, option, citation in actions:
        if pub_date is None or pub_date >= cutoff:
            continue
        new = None
        if action == "Listing" and option in ("Endangered", "Threatened"):
            new = option
        elif action == "Downlisting":
            new = "Threatened"
        elif action == "Uplisting":
            new = "Endangered"
        elif action == "Delisting":
            new = "Delisted"
        elif action == "Experimental Pop Designation (10j)" and status is None:
            new = "Experimental"
        elif action == "4e" and option == "Threatened" and status is None:
            new = "Similarity of Appearance"
        if new:
            status, rule = new, citation
    return status, rule


def last_rule(actions: list[tuple], cutoff: str, kinds: tuple[str, ...]):
    """(pub_date, citation) of the latest rule of the given kinds after the cutoff."""
    hits = [(d, c) for d, a, _, c in actions if d and d >= cutoff and a in kinds]
    return max(hits) if hits else (None, None)


def classify(status_2000: str | None, category_now: str | None, status_now: str | None,
             actions: list[tuple], cutoff: str, has_successors: bool):
    """(outcome, date, citation) for an entity that was in the cohort."""
    if category_now == "Delisted":
        when, cite = last_rule(actions, cutoff, ("Delisting",))
        if status_now == "Recovery":
            return "delisted: recovered", when, cite
        if status_now == "Extinction":
            return "delisted: extinct", when, cite
        return "delisted: error or revision", when, cite
    if category_now == "Listed" and status_now in ("Endangered", "Threatened"):
        if status_now == status_2000:
            return "unchanged", None, None
        if status_now == "Threatened":
            return ("downlisted", *last_rule(actions, cutoff, ("Downlisting", "Listing")))
        return ("uplisted", *last_rule(actions, cutoff, ("Uplisting", "Listing")))
    if has_successors:
        return "replaced by new entities", None, None
    return "no longer listed, no delisting recorded", None, None


def main() -> int:
    ap = argparse.ArgumentParser(description="Build cohort entities and outcomes.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--cutoff", default=CUTOFF)
    args = ap.parse_args()
    cutoff = args.cutoff

    con = sqlite3.connect(args.db)
    actions: dict[int, list[tuple]] = {}
    marks = ", ".join("?" for _ in STATUS_ACTIONS)
    for entity_id, pub_date, action, option, citation in con.execute(
        f"SELECT entity_id, pub_date, action_type, action_option, citation FROM ecos_action "
        f"WHERE pub_type = 'Final' AND action_type IN ({marks}) "
        f"ORDER BY entity_id, pub_date, action_id", STATUS_ACTIONS
    ):
        actions.setdefault(entity_id, []).append((pub_date, action, option, citation))

    links = con.execute(
        "SELECT m.book_id, m.taxon, b.status_raw, e.entity_id, e.species_id, "
        "       e.status_category, e.status, e.delisting_date, e.delisting_reason, e.listing_date "
        "FROM book_ecos m JOIN book_entry b ON b.id = m.book_id "
        "JOIN ecos_entity e ON e.species_id = m.species_id ORDER BY m.book_id, e.entity_id"
    ).fetchall()

    state: dict[int, tuple[str | None, str | None]] = {}
    for _, _, _, eid, _, _, status_now, delisting_date, _, listing_date in links:
        status, rule = replay(actions.get(eid, []), cutoff)
        if delisting_date and delisting_date < cutoff:
            # ECOS's own delisting record settles it. A rule that delists one
            # population and keeps another appears as both actions on one day.
            status = "Delisted"
        elif (status is None and listing_date and listing_date < cutoff
              and status_now == "Experimental Population, Non-Essential"):
            status = "Experimental"  # designation rule not recorded by ECOS
        state[eid] = (status, rule)
    # Entities of a species that became listed entities only after the cutoff.
    successors: dict[int, set[int]] = {}
    for _, _, _, eid, species_id, category_now, *_ in links:
        if state[eid][0] is None and category_now in ("Listed", "Delisted"):
            successors.setdefault(species_id, set()).add(eid)

    rows = []
    for (book_id, taxon, book_status, entity_id, species_id, category_now, status_now,
         delisting_date, reason, _) in links:
        history = actions.get(entity_id, [])
        status_2000, rule = state[entity_id]
        in_cohort = status_2000 in ("Endangered", "Threatened")
        outcome = when = cite = None
        if in_cohort:
            outcome, when, cite = classify(status_2000, category_now, status_now, history,
                                           cutoff, species_id in successors)
            if outcome.startswith("delisted") and when is None:
                when = delisting_date  # ECOS effective date; no rule recorded
        rows.append((book_id, taxon, entity_id, species_id, status_2000, rule, book_status,
                     int(in_cohort), status_now, category_now, outcome, when, cite, reason))

    with con:
        con.executescript(SCHEMA)
        con.executemany(f"INSERT INTO cohort_entity VALUES ({', '.join('?' * 14)})", rows)
        con.executescript(TAXON_OUTCOME)
        con.execute(
            "UPDATE taxon_outcome SET restructured = 1, result = 'restructured' "
            "WHERE (cohort_entities = 0 AND later_entities > 0) OR EXISTS ("
            "  SELECT 1 FROM cohort_entity c JOIN ecos_entity e USING (entity_id) "
            "  WHERE c.book_id = taxon_outcome.book_id AND c.taxon = taxon_outcome.taxon "
            "    AND c.status_2000 IS NULL AND c.category_now IN ('Listed', 'Delisted') "
            "    AND e.status NOT LIKE 'Experimental%' AND e.listing_date < ?)", (cutoff,))

    print(f"book taxon / entity links: {len(rows)}")
    for label, sql in [
        ("status in April 2000 (ECOS)",
         "SELECT coalesce(status_2000, 'not yet an entity'), count(DISTINCT entity_id) "
         "FROM cohort_entity GROUP BY 1 ORDER BY 2 DESC"),
        ("outcome of cohort entities (restructured taxa excluded)",
         "SELECT c.outcome, count(DISTINCT c.entity_id) FROM cohort_entity c "
         "JOIN taxon_outcome t USING (book_id, taxon) "
         "WHERE c.in_cohort AND NOT t.restructured GROUP BY 1 ORDER BY 2 DESC"),
        ("book taxa by result",
         "SELECT result, count(*) FROM taxon_outcome GROUP BY 1 ORDER BY 2 DESC"),
    ]:
        print(label)
        for name, n in con.execute(sql):
            print(f"  {n:5}  {name}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
