#!/usr/bin/env python3
"""Consistency checks on book_ecos, cohort_entity and taxon_outcome.

Usage: check_outcomes.py [--db FILE] [--sample N]
Exits non-zero if a check fails. Also prints N random cohort entities with
their Federal Register history, for reading against the ECOS species page.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (description, SQL returning the offending rows; none expected)
CHECKS = [
    ("every book account has at least one taxon matched to ECOS",
     "SELECT b.volume, b.printed_page, b.common_name FROM book_entry b "
     "WHERE NOT EXISTS (SELECT 1 FROM book_ecos m WHERE m.book_id = b.id "
     "                  AND m.species_id IS NOT NULL)"),
    ("no book taxon is left unmatched",
     "SELECT book_id, taxon FROM book_ecos WHERE species_id IS NULL"),
    ("every matched book taxon has a row in taxon_outcome",
     "SELECT DISTINCT m.book_id, m.taxon FROM book_ecos m WHERE NOT EXISTS "
     "(SELECT 1 FROM taxon_outcome t WHERE t.book_id = m.book_id AND t.taxon = m.taxon)"),
    ("cohort entities have exactly one outcome; others have none",
     "SELECT entity_id, in_cohort, outcome FROM cohort_entity "
     "WHERE (in_cohort = 1) <> (outcome IS NOT NULL)"),
    ("an entity has the same outcome under every book taxon it is linked to",
     "SELECT entity_id FROM cohort_entity GROUP BY entity_id "
     "HAVING count(DISTINCT coalesce(outcome, '')) > 1"),
    # ECOS leaves the delisting date empty for a few entities; the final
    # delisting rule in the Federal Register then gives the date.
    ("delisted cohort entities were delisted after the cutoff, per ECOS",
     "SELECT c.entity_id, e.common_name, e.delisting_date, c.outcome_date "
     "FROM cohort_entity c JOIN ecos_entity e USING (entity_id) "
     "WHERE c.outcome LIKE 'delisted%' "
     "AND coalesce(e.delisting_date, c.outcome_date, '') < '2000-04-01'"),
    ("entities ECOS shows as delisted are classed as delisted or pre-cutoff",
     "SELECT c.entity_id, e.common_name, c.status_2000, c.outcome FROM cohort_entity c "
     "JOIN ecos_entity e USING (entity_id) WHERE c.category_now = 'Delisted' "
     "AND c.status_2000 IS NOT NULL AND c.status_2000 NOT IN ('Delisted', 'Experimental', "
     "'Similarity of Appearance') AND c.outcome NOT LIKE 'delisted%'"),
    ("reclassified entities cite the rule that reclassified them",
     "SELECT c.entity_id, e.common_name, c.outcome FROM cohort_entity c "
     "JOIN ecos_entity e USING (entity_id) "
     "WHERE c.outcome IN ('downlisted', 'uplisted') AND c.outcome_rule IS NULL"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Check matches and outcomes.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--sample", type=int, default=0)
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    failed = 0
    for description, sql in CHECKS:
        bad = con.execute(sql).fetchall()
        print(f"{'ok  ' if not bad else 'FAIL'}  {description}")
        for row in bad[:10]:
            print(f"        {row}")
        if len(bad) > 10:
            print(f"        ... and {len(bad) - 10} more")
        failed += bool(bad)

    if args.sample:
        print(f"\n{args.sample} random cohort entities:")
        for eid, name, sci, desc, s2000, now, outcome in con.execute(
            "SELECT c.entity_id, e.common_name, e.scientific_name, e.entity_desc, "
            "c.status_2000, c.status_now, c.outcome FROM cohort_entity c "
            "JOIN ecos_entity e USING (entity_id) WHERE c.in_cohort "
            "GROUP BY c.entity_id ORDER BY random() LIMIT ?", (args.sample,)
        ):
            print(f"\n  {name} ({sci}) [{desc}]\n    2000: {s2000}   now: {now}   -> {outcome}")
            for date, kind, option, cite in con.execute(
                "SELECT pub_date, action_type, action_option, citation FROM ecos_action "
                "WHERE entity_id = ? AND pub_type = 'Final' AND action_type IN "
                "('Listing', 'Downlisting', 'Uplisting', 'Delisting') ORDER BY pub_date", (eid,)
            ):
                print(f"    {date}  {kind} {option or ''}  ({cite})")
    con.close()
    print("\nOK" if not failed else f"\n{failed} check(s) FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
