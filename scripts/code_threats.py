#!/usr/bin/env python3
"""Code the book's free-text Threats summaries into fixed categories.

The categories are this project's own, loosely following the top level of
the IUCN threats classification. They describe what the 2001 guide said
threatened each species; they are not an FWS classification and say nothing
about threats today. A summary can fall into several categories.

Coding is by keyword (see RULES), so it is reproducible and can be audited:
`book_threat.matched` records the words that put an entry in a category.

Creates the table `book_threat`. Usage: code_threats.py [--db FILE]
"""

import argparse
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (category, keyword patterns). Patterns are regular expressions matched on
# word boundaries against the lower-cased summary.
RULES = [
    ("Invasive species, predation, competition, disease", [
        r"alien", r"feral", r"introduced", r"non-?native", r"exotic", r"invasi\w+",
        r"pigs?", r"goats?", r"rats?", r"mongoose\w*", r"predat\w+", r"predators?",
        r"competi\w+", r"diseases?", r"hybridi[sz]\w+", r"parasit\w+", r"brows\w+",
        r"herbivor\w+", r"deer", r"cowbirds?", r"slugs", r"insects?", r"weeds?",
        r"(?:brown )?tree snakes?",
    ]),
    ("Residential and commercial development", [
        r"development", r"developments", r"urbani[sz]\w+", r"urban", r"residential",
        r"commercial", r"housing", r"resorts?", r"industrial",
        # "road construction" and "dam construction" belong to other categories
        r"(?<!road )(?<!highway )(?<!dam )(?<!levee )(?<!reservoir )construction",
        r"subdivisions?",
    ]),
    ("Agriculture and grazing", [
        r"agricultur\w+", r"farming", r"graz\w+", r"overgraz\w+", r"livestock", r"cattle",
        r"sheep", r"pastures?", r"crop\w*", r"ranch\w+", r"conversion", r"cultivation",
        r"plowing", r"orchards?", r"vineyards?",
    ]),
    ("Water management and altered fire regimes", [
        r"dams?", r"impound\w+", r"diversions?", r"channeli[sz]\w+", r"groundwater",
        r"pumping", r"reservoirs?", r"dredg\w+", r"hydrolog\w+", r"water (?:withdrawal|projects?|"
        r"development|depletion|levels?|table|use|diversion)", r"dewatering", r"drainage",
        r"draining", r"flood control", r"fire suppression", r"fires?", r"wildfires?",
        r"burning", r"succession", r"levee\w*", r"aquifer\w*", r"stream ?flow\w*",
        r"hydroelectric", r"spring discharge", r"dying springs", r"oxygenated water",
    ]),
    ("Pollution and siltation", [
        r"pollut\w+", r"siltation", r"sediment\w+", r"pesticides?", r"herbicides?",
        r"insecticides?", r"contamina\w+", r"chemicals?", r"toxic\w*", r"ecotoxicity",
        r"runoff", r"water quality", r"oil spills?", r"nutrients?", r"wastes?", r"sewage",
        r"effluent\w*", r"eutrophication", r"dumping", r"spills?",
    ]),
    ("Human disturbance and recreation", [
        r"recreation\w*", r"off-road", r"vehicles?", r"trampling", r"hikers?", r"hiking",
        # "habitat disturbance" is habitat loss, not disturbance of the animal
        r"(?<!habitat )disturbances?", r"disruption by humans", r"military", r"vandalism", r"foot traffic", r"boat\w*", r"tourism",
        r"cave (?:exploration|visitation)", r"beach (?:use|cleaning)",
    ]),
    ("Hunting, fishing and collecting", [
        r"collect\w+", r"overcollect\w+", r"hunting", r"overhunting", r"poach\w+",
        r"shooting", r"trapping", r"harvest\w*", r"overharvest\w*", r"overfishing",
        r"fishing", r"overutili[sz]\w+", r"exploitation", r"overexploitation", r"whaling",
        r"trade", r"human predation", r"persecution", r"killing", r"poisoning", r"bycatch",
        r"nets?", r"entanglement",
    ]),
    ("Mining and energy", [
        r"mining", r"quarr\w+", r"oil", r"gas", r"coal", r"gravel", r"mineral\w*",
        r"drilling", r"geothermal", r"strip-?mining", r"sand (?:mining|removal)",
    ]),
    ("Logging and forestry", [
        r"logging", r"timber\w*", r"deforestation", r"forestry", r"clear-?cut\w*",
        r"clearing", r"silvicultur\w+", r"woodcutting",
    ]),
    ("Roads and utility corridors", [
        r"roads?", r"highways?", r"rights?-of-way", r"pipelines?", r"power ?lines?",
        r"roadside", r"mowing", r"maintenance", r"railroad\w*",
    ]),
    ("Small population or restricted range", [
        r"low numbers?", r"limited numbers?", r"limited (?:distribution|range)",
        r"restricted (?:distribution|range)", r"small (?:population|numbers?|range)\w*",
        r"stochastic\w*", r"inbreeding", r"genetic\w*", r"few (?:individuals|plants|populations)",
        r"low (?:population|reproducti\w+|genetic\w*)", r"poor reproduction", r"rarity",
        r"single population", r"limited (?:population|gene pool)\w*", r"extinction",
        r"narrow (?:range|endemic)", r"reduced (?:range|population)\w*",
        r"restricted habitat", r"lack of reproduction",
    ]),
    ("Storms, drought and other natural events", [
        r"hurricanes?", r"droughts?", r"volcanic", r"storms?", r"climat\w+", r"flooding",
        r"floods?", r"landslides?", r"natural (?:disasters?|events?|catastrophes?)", r"erosion",
        r"tsunamis?", r"sea level", r"freez\w+",
    ]),
    ("Habitat loss, cause not specified", [
        r"habitat (?:destruction|loss|degradation|alteration|modification|disturbance|"
        r"damage|decline|fragmentation|reduction|conversion)", r"loss of (?:\w+ )?habitat",
        r"destruction of (?:\w+ )?habitat", r"loss of (?:\w+ )?wetlands?",
        r"degradation of (?:\w+ )?habitat", r"(?:destruction|loss|alteration|modification|"
        r"fragmentation|curtailment|deterioration)(?:,? (?:and|or) \w+|, \w+, or \w+)? of "
        r"(?:\w+ ){0,2}habitat", r"diminished habitat", r"habitat disruption",
    ]),
]
COMPILED = [
    (category, re.compile(r"\b(?:" + "|".join(patterns) + r")\b"))
    for category, patterns in RULES
]

SCHEMA = """
DROP TABLE IF EXISTS book_threat;
CREATE TABLE book_threat (
    book_id  INTEGER NOT NULL REFERENCES book_entry(id),
    category TEXT NOT NULL,   -- 'Not coded' when no keyword matched
    matched  TEXT,            -- the words that matched, for auditing
    PRIMARY KEY (book_id, category)
);
"""


def code(text: str) -> list[tuple[str, str]]:
    low = text.lower()
    found = []
    for category, pattern in COMPILED:
        words = sorted({m.group(0) for m in pattern.finditer(low)})
        if words:
            found.append((category, ", ".join(words)))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="Code the book's threat summaries.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    rows = []
    uncoded = []
    for book_id, name, threats in con.execute(
        "SELECT id, coalesce(common_name, scientific_name), threats FROM book_entry"
    ):
        found = code(threats) if threats else []
        if not found:
            uncoded.append((name, threats))
            found = [("Not coded", None)]
        rows += [(book_id, category, words) for category, words in found]
    with con:
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO book_threat VALUES (?, ?, ?)", rows)

    for category, n in con.execute(
        "SELECT category, count(*) FROM book_threat GROUP BY 1 ORDER BY 2 DESC"
    ):
        print(f"  {n:5}  {category}")
    con.close()
    for name, threats in uncoded:
        print(f"  not coded: {name}: {threats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
