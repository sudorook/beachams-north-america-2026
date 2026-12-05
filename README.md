# Beacham's Guide 25 Years On

View the status of all the species listed in *Beacham's Guide to the Endangered
Species of North America* (Gale, 2001) and compare to their current status.

The guide covers species classified as Endangered or Threatened by the U.S.
Fish and Wildlife Service (FWS) before April 2000.

## Setup

The six volume PDFs go under `books/`, one directory per volume, as named by
the publisher ("... Vol. 1_ Mammals, Birds, Reptiles ..." and so on). They are
copyrighted and are not part of this repository.

    nix-shell

## Usage

    python3 scripts/extract_book.py   # PDFs -> data/beacham.sqlite (table book_entry)
    python3 scripts/check_book.py     # compare entries with the guide's Master Index

`extract_book.py` reads the summary table that opens each species account
(status, date listed, family, threats, range and so on). Rows it could not
reduce to a single status and date, such as species listed as several
populations, have a `review_reason` and need checking by hand.
