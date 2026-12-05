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

2. Resolve the entries flagged in `book_entry.review_reason`: species listed
   as several populations (salmon, sea turtles, gray wolf), accounts covering
   two subspecies, and listings with a reclassification note.

3. Pull current and historical status from FWS ECOS (listed, delisted and
   reclassified reports). Build the April 2000 cohort from ECOS as well and
   reconcile it with the book. Match on scientific name, then synonyms, then
   by hand. Not Wikipedia.

4. Store status as dated events, not two snapshots:

   - `entity`: ECOS species ID, book name, current name, synonyms
   - `status_event`: date, action, reason, Federal Register citation

5. Classify each entity's outcome: delisted (recovered), delisted (extinct),
   delisted (data error or taxonomic revision), downlisted, uplisted,
   unchanged, split or merged.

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
