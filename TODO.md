# To-do

## Preparation

1. ~~Check that the guide hasn't been updated for present day.~~ It hasn't:
   only the 2001 set exists (the Gale eBook is the same edition).

2. ~~Look online for a similar survey to what you are attempting.~~ Nothing
   follows up Beacham's Guide itself. Outcomes for all ESA-listed species are
   well studied, so compare against, rather than repeat:

   - Greenwald et al. 2019 (PeerJ), extinctions among listed species
   - Haines et al. 2021 (Frontiers in Conservation Science), recovery record
   - Leu et al. 2019, threats coded from listing rules
   - Davis et al. 2024, tracking recovery between reclassifications
   - FWS Recovery Reports to Congress

## Project

1. ~~Extract the summary block of every species account into SQLite.~~
   `scripts/extract_book.py`; 1,248 entries, matching the Master Index
   (`scripts/check_book.py`).

2. ~~Match book taxa to FWS ECOS species and listing entities.~~
   `scripts/match_ecos.py` (86 manual rows in `corrections/book_to_ecos.csv`)
   and `scripts/build_entities.py`.

3. ~~Classify each entity's outcome since April 2000 from ECOS rules.~~
   Tables `cohort_entity` and `taxon_outcome`; `scripts/check_outcomes.py`.

4. Review by hand:

   - The 86 manual species matches.
   - Species whose listing was redrawn after 2000 (humpback whale, loggerhead
     and green sea turtles, gray wolf, Columbian white-tailed deer): the new
     population segments are recorded as later entities, not cohort outcomes.
   - Accounts whose printed status disagrees with the listing rule (e.g.
     Delta Smelt, printed Endangered, listed Threatened).
   - Sacramento Splittail: no longer listed, but ECOS records no delisting.

5. Confirm from the Federal Register that the book's dates are publication
   dates where ECOS (effective dates) differs.

6. ~~Code the Threats text into fixed categories.~~ `scripts/code_threats.py`.

7. ~~Species images from Wikimedia Commons, with licence and author.~~
   `scripts/fetch_images.py`.

8. ~~Report.~~ `scripts/build_site.py` builds a static site with summary
   figures, a species table, a page per account and a methods page.

9. Tabulate five-year review recommendations. ECOS links the review
   documents but has no field for the recommendation, so this means reading
   the latest review PDF for each entity.

10. ~~Quote the official reason for each status change.~~
    `scripts/fetch_fedreg.py`, `scripts/explain_outcomes.py`. Rules before
    1994 are not in the Federal Register API and are linked, not quoted.

11. ~~Check every external link.~~ `scripts/check_links.py`. The host of the
    five-year review and recovery plan PDFs
    (`ecosphere-documents-production-public.s3.amazonaws.com`) has not been
    checked yet.

12. Later, in separate labelled columns only: NatureServe ranks and IUCN
    categories.

## Scope decisions made

- One row per listed entity; multi-population accounts are split.
- Accounts not Endangered or Threatened in April 2000 are kept and labelled.
- NMFS-managed species are included.
- Redrawn listings are reported as restructured, outside the summary figures.
