{ pkgs ? import <nixpkgs> { } }:

pkgs.mkShell {
  packages = [
    # PDF inspection and text extraction (pdftotext -bbox-layout, pdfinfo, pdffonts)
    pkgs.poppler-utils
    # Database CLI
    pkgs.sqlite
    # Fetching ECOS reports and poking at JSON by hand
    pkgs.curl
    pkgs.jq

    (pkgs.python3.withPackages (ps: [
      # PDF parsing with coordinates
      ps.pdfplumber
      ps.pymupdf
      # Data handling and ECOS/NatureServe/IUCN API access
      ps.pandas
      ps.requests
      # Scientific-name matching for synonyms and spelling variants
      ps.rapidfuzz
      # Figures
      ps.matplotlib
      # Tests for the extraction checks
      ps.pytest
    ]))
  ];
}
