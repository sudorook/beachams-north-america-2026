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
     The site quotes the 2003 withdrawal notice; confirm that reading.
   - Humpback whale: the species page gives no reason for the change.
   - The two changed entities with no quoted rule summary.

5. Confirm from the Federal Register that the book's dates are publication
   dates where ECOS (effective dates) differs.

6. ~~Code the Threats text into fixed categories.~~ `scripts/code_threats.py`.

7. ~~Species images from Wikimedia Commons, with license and author.~~
   `scripts/fetch_images.py`.

8. ~~Report.~~ `scripts/build_site.py` builds a static site with summary
   figures, a species table, a page per account and a methods page.

9. ~~Tabulate five-year review recommendations.~~ `scripts/fetch_reviews.py`,
   `scripts/describe_reviews.py`, `scripts/read_reviews.py`; sources listed
   in `sources/five_year_reviews.csv`. Of 1,133 reviews, 990 were read. Left
   to read by eye: 13 scans without a text layer, 14 forms with no typed
   mark, 1 form with several marks. In another 115 no recommendation was
   found.

10. ~~Quote the official reason for each status change.~~
    `scripts/fetch_fedreg.py`, `scripts/explain_outcomes.py`. Rules before
    1994 are not in the Federal Register API and are linked, not quoted.

11. ~~Check every external link.~~ `scripts/check_links.py`. All 5,002
    links answered on 2026-12-05; ECOS species pages (1,254) answer for any
    species number, so they are counted as unverifiable.

12. Later, in separate labeled columns only: NatureServe ranks and IUCN
    categories.

13. Publish. `scripts/publish.sh` pushes `site/` to the `gh-pages` branch;
    so far run only with `--dry-run`. Still to do: create the GitHub
    repository, add the remote, push `master`, publish, enable Pages.

14. Check the mobile menu and title on a real phone. They were tested only
    in headless Firefox with one font; the title wraps at 320 pixels there.

15. Make the analysis reproducible from a clone: checksums for the six
    volume PDFs, an archived copy of the ECOS snapshot, a pinned nixpkgs, a
    tracked list of the chosen images, and one script that runs every step.

## Scope decisions made

- One row per listed entity; multi-population accounts are split.
- Accounts not Endangered or Threatened in April 2000 are kept and labeled.
- NMFS-managed species are included.
- Redrawn listings are reported as restructured, outside the summary figures.
- North America only; the separate international guide is out of scope.
- Review recommendations are a second measure, reported in their own
  section and never mixed into the legal status.
