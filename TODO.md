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

6. Add a biological status measure, since ESA status is a legal category
   that rarely changes: NatureServe rank, IUCN category, and the latest FWS
   5-year review recommendation.

7. Code the Threats text into fixed categories (the six used by Leu et al.,
   or the IUCN threat scheme).

8. Figures:

   - Outcome by taxon group, by threat category, and by years listed
   - Timeline of delistings and reclassifications
   - Share of today's list that was already listed in April 2000 (from ECOS
     listing dates)

9. Species images for the report: use Wikimedia Commons where it has one, and
   record the licence and author for attribution. Do not reuse the guide's
   photographs, which are copyrighted.

10. Report:

   - Per-species table and aggregate results
   - Extinctions in the cohort compared with Greenwald et al., including how
     many were probably gone before listing
   - How FWS makes listing and delisting decisions, and what that means for
     reading the results. The list is not a sample of all species, so it
     cannot give speciation, discovery or global extinction rates.

## Scope decisions still open

- The entries already delisted by 2000 (e.g. American Peregrine Falcon)
- Species managed by NMFS rather than FWS (salmon, marine species)
- Species listed only outside the U.S. (e.g. Northern Swift Fox in Canada)
- Experimental populations and similarity-of-appearance listings
