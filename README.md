# Beacham's Guide to the Endangered Species of North America, 25 Years On

View the status of all the species listed in *Beacham's Guide to the Endangered
Species of North America* (Gale, 2001) and compare to their current status.

The guide covers species classified as Endangered or Threatened by the U.S.
Fish and Wildlife Service (FWS) before April 2000.

This covers the North American guide only. The publisher's separate
international set, *Beacham's Guide to International Endangered Species*, is
out of scope.

## Setup

The six volume PDFs go under `books/`, one directory per volume, as named by
the publisher ("... Vol. 1_ Mammals, Birds, Reptiles ..." and so on). They are
copyrighted and are not part of this repository.

    nix-shell

## Usage

    python3 scripts/extract_book.py    # PDFs -> book_entry
    python3 scripts/check_book.py      # compare entries with the guide's Master Index
    python3 scripts/fetch_ecos.py      # download the FWS ECOS snapshot to data/ecos/
    python3 scripts/load_ecos.py       # snapshot -> ecos_entity, ecos_action, ecos_image
    python3 scripts/match_ecos.py      # book taxa -> ECOS species (book_ecos)
    python3 scripts/build_entities.py  # listing entities, status in 2000, outcomes
    python3 scripts/check_outcomes.py  # consistency checks
    python3 scripts/code_threats.py    # code the guide's threat summaries
    python3 scripts/fetch_images.py    # photographs from Wikimedia Commons and ECOS (slow, resumable)
    python3 scripts/fetch_fedreg.py    # Federal Register summaries and rule texts (1994 on)
    python3 scripts/explain_outcomes.py  # quote each status change's reason from its rule
    python3 scripts/fetch_reviews.py   # latest five-year review PDFs -> data/reviews/ (about 1 GB)
    python3 scripts/read_reviews.py    # read each review's status recommendation
    python3 scripts/describe_reviews.py  # citation record -> sources/five_year_reviews.csv
    python3 scripts/build_site.py      # static report site -> site/index.html
    python3 scripts/check_links.py     # request every external link in the site (slow, resumable)

Everything goes into `data/beacham.sqlite`.

## Publishing

    scripts/publish.sh --dry-run   # build and stage, push nothing
    scripts/publish.sh             # push site/ to the gh-pages branch of origin

The site is published as a single commit that replaces the `gh-pages`
branch each time. Only the generated site is published; the PDFs and the
database stay local.

## Sources and definitions

- **The book** supplies the list of accounts, and each account's threats,
  range and description. `extract_book.py` reads the summary table that opens
  each account. Its printed status and dates are kept but not used for
  results: the book prints Federal Register publication dates, and its status
  disagrees with the listing rule for a few species.
- **ECOS**, the FWS database of record (it also covers species managed by
  NMFS), supplies all Endangered Species Act status, then and now. Status in
  April 2000 is rebuilt from the final rules ECOS records, so both ends of
  the comparison use one source. ECOS listing dates are effective dates.
- No other classification scheme (IUCN, NatureServe) is mixed into these
  tables.
- Species whose 2000 listing was later redrawn into new population segments
  are classed as restructured and kept out of the summary figures.
- Threat categories are this project's keyword coding of the guide's text.
- Reasons for status changes are quoted from the final rule in the Federal
  Register (summary from the Federal Register API, text from govinfo.gov),
  with the citation. Nothing is paraphrased.
- Five-year review recommendations are a second measure, reported apart from
  legal status. They are read from the review documents, with the wording
  shown, and recorded as not determined where the document is unclear.
- Photographs come from Wikimedia Commons or, where credited to a federal
  agency, ECOS. The guide's photographs are not used.

## Hand decisions

Kept as CSV under `corrections/`, each row with its reason:

- `book_entry.csv`: errors in the book itself.
- `book_to_ecos.csv`: taxa renamed or redefined since 2001, matched to ECOS
  species by hand.
