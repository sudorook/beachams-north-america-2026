#!/usr/bin/env python3
"""Build the static report site from the project database.

Output (default site/):
  index.html           summary figures
  species.html         searchable table of every book account
  species/V-PAGE.html  one page per account
  methods.html         sources, definitions, hand decisions, limitations
  style.css, site.js, img/

Every number on the site is computed here from the database; nothing is
typed in by hand. Requires only the Python standard library.

Usage: build_site.py [--db FILE] [--out DIR]
"""

import argparse
import csv
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from html import escape as e, unescape
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
CUTOFF = "2000-04-01"

# Outcome classes in display order: (key in the database, label, CSS class).
# Colors are categorical slots assigned in this fixed order (see style.css).
OUTCOMES = [
    ("delisted: recovered", "Delisted: recovered", "s1"),
    ("downlisted", "Downlisted to Threatened", "s2"),
    ("uplisted", "Uplisted to Endangered", "s3"),
    ("delisted: extinct", "Delisted: extinct", "s4"),
    ("delisted: error or revision", "Delisted: data error or taxonomic revision", "s5"),
    ("no longer listed, no delisting recorded", "No longer listed, no delisting recorded", "s6"),
]
UNCHANGED = "unchanged"
LABEL = {key: label for key, label, _ in OUTCOMES} | {UNCHANGED: "Unchanged"}
CLASS = {key: cls for key, _, cls in OUTCOMES} | {UNCHANGED: "s0"}

# Cohort entities outside restructured taxa, one row per entity.
HEADLINE = """
SELECT c.entity_id, c.outcome, min(c.outcome_date) AS outcome_date,
       min(b.taxon_group) AS taxon_group, min(c.book_id) AS book_id
FROM cohort_entity c
JOIN taxon_outcome t USING (book_id, taxon)
JOIN book_entry b ON b.id = c.book_id
WHERE c.in_cohort AND NOT t.restructured
GROUP BY c.entity_id
"""


def pct(n: int, total: int) -> str:
    if not total:
        return "0%"
    share = 100 * n / total
    return f"{share:.0f}%" if share >= 10 or share == 0 else f"{share:.1f}%"


def page(title: str, body: str, depth: int = 0, active: str = "") -> str:
    up = "../" * depth
    nav = "".join(
        f'<a href="{up}{href}"{" aria-current=page" if href == active else ""}>{label}</a>'
        for href, label in [("index.html", "Summary"), ("species.html", "All species"),
                            ("methods.html", "Methods and sources")])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<link rel="stylesheet" href="{up}style.css">
</head><body>
<header class="site"><div class="wrap">
<a class="brand" href="{up}index.html">Beacham's North America Guide<span class="long">, <i>25 years on</i></span></a>
<button class="menu" type="button" aria-label="Menu" aria-expanded="false" aria-controls="nav">
<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path d="M3 6h18M3 12h18M3 18h18"
 fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>
<nav id="nav">{nav}</nav></div></header>
<main class="wrap">
{body}
</main>
<footer class="wrap">An independent follow-up study. Not affiliated with or endorsed by Gale
or the publishers of <i>Beacham's Guide</i>. Legal status from the U.S. Fish and Wildlife Service
ECOS database. See <a href="{up}methods.html">methods and sources</a>.</footer>
<div id="tip" role="tooltip" hidden></div>
<script src="{up}site.js"></script>
</body></html>
"""


def outcome_href(key: str) -> str:
    """The species list, filtered to one outcome."""
    return "species.html?r=" + quote(key)


def legend(keys: list[str]) -> str:
    items = "".join(f'<li><span class="sw {CLASS[k]}"></span>'
                    f'<a href="{outcome_href(k)}">{e(LABEL[k])}</a></li>' for k in keys)
    return f'<ul class="legend">{items}</ul>'


def table(headers: list[str], rows: list[list], numeric_from: int = 1) -> str:
    head = "".join(f"<th>{e(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(
            f'<td{" class=num" if i >= numeric_from else ""}>{e(str(v))}</td>'
            for i, v in enumerate(row)) + "</tr>"
        for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def table_view(headers: list[str], rows: list[list]) -> str:
    return f"<details class=tv><summary>Show as table</summary>{table(headers, rows)}</details>"


def stacked_rows(rows: list[tuple[str, int, dict[str, int]]], keys: list[str],
                 unit: str) -> str:
    """Horizontal bars, one per row: share of `total` in each outcome class.

    rows are (label, total, {outcome: count}). Bar length is the share of the
    row's total, on a common scale, so rows of different size compare.
    """
    top = max((sum(counts.values()) / total for _, total, counts in rows if total), default=0)
    scale = 1 / (top * 1.25) if top else 1  # the longest bar leaves room for its label
    out = []
    for label, total, counts in rows:
        changed = sum(counts.values())
        segments = "".join(
            f'<span class="seg {CLASS[k]}" style="width:{100 * counts[k] / total * scale:.3f}%" '
            f'tabindex="0" data-tip="{e(label)} · {e(LABEL[k])}: {counts[k]} of {total} '
            f'{unit} ({pct(counts[k], total)})"></span>'
            for k in keys if counts.get(k))
        out.append(
            f'<div class="row"><div class="rl">{e(label)}</div>'
            f'<div class="track">{segments}'
            f'<span class="val">{pct(changed, total)} <small>{changed} of {total}</small></span>'
            f"</div></div>")
    return f'<div class="bars">{"".join(out)}</div>'


def build_index(con: sqlite3.Connection) -> str:
    entities = con.execute(HEADLINE).fetchall()
    total = len(entities)
    by_outcome: dict[str, int] = {}
    for _, outcome, *_ in entities:
        by_outcome[outcome] = by_outcome.get(outcome, 0) + 1
    changed_keys = [k for k, _, _ in OUTCOMES if by_outcome.get(k)]
    unchanged = by_outcome.get(UNCHANGED, 0)
    accounts = con.execute("SELECT count(*) FROM book_entry").fetchone()[0]
    restructured = con.execute(
        "SELECT b.common_name, t.entities_now, b.volume, b.printed_page FROM taxon_outcome t "
        "JOIN book_entry b ON b.id = t.book_id WHERE t.restructured ORDER BY b.id").fetchall()
    outside = con.execute(
        "SELECT count(*) FROM taxon_outcome WHERE result LIKE 'not Endangered%'").fetchone()[0]

    def n(key: str) -> int:
        return by_outcome.get(key, 0)

    tiles = "".join(
        f'<a class="tile" href="{href}"><div class="tl">{e(label)}</div>'
        f'<div class="tv2">{value}</div><div class="ts">{e(sub)}</div></a>'
        for label, value, sub, href in [
            ("Listing entities followed", f"{total:,}",
             f"Endangered or Threatened in April 2000, from {accounts:,} book accounts",
             "species.html"),
            ("Status changed", f"{total - unchanged}",
             pct(total - unchanged, total) + " of entities; see each species for the reason",
             "species.html?r=changed"),
            ("Delisted as recovered", f"{n('delisted: recovered')}",
             pct(n("delisted: recovered"), total) + " of entities",
             outcome_href("delisted: recovered")),
            ("Delisted as extinct", f"{n('delisted: extinct')}",
             pct(n("delisted: extinct"), total) + " of entities",
             outcome_href("delisted: extinct")),
        ])

    # Figure 1: the whole cohort as one segmented bar.
    parts = [(UNCHANGED, unchanged)] + [(k, n(k)) for k in changed_keys]
    blocks = "".join(
        f'<a class="blk {CLASS[k]}" style="flex:{v} 1 0" href="{outcome_href(k)}" '
        f'data-tip="{e(LABEL[k])}: {v:,} of {total:,} entities ({pct(v, total)}). '
        f'Select to list them.">'
        f'{"<b>" + pct(v, total) + "</b>" if v / total > 0.04 else ""}</a>'
        for k, v in parts)
    fig1 = (f'<div class="segbar" role="img" aria-label="Outcome of {total:,} listing entities">'
            f"{blocks}</div>" + legend([k for k, _ in parts])
            + table_view(["Outcome", "Entities", "Share"],
                         [[LABEL[k], v, pct(v, total)] for k, v in parts]))

    # Figure 2: by taxon group.
    groups: dict[str, dict[str, int]] = {}
    for _, outcome, _, group, _ in entities:
        groups.setdefault(group, {}).setdefault(outcome, 0)
        groups[group][outcome] += 1
    group_rows = sorted(
        ((g, sum(c.values()), {k: c.get(k, 0) for k in changed_keys}) for g, c in groups.items()),
        key=lambda r: -sum(r[2].values()) / r[1])
    fig2 = (legend(changed_keys) + stacked_rows(group_rows, changed_keys, "entities")
            + table_view(["Group", "Entities"] + [LABEL[k] for k in changed_keys],
                         [[g, t] + [c[k] for k in changed_keys] for g, t, c in group_rows]))

    # Figure 3: by threat named in the book.
    threats: dict[str, dict[str, int]] = {}
    outcome_of = {eid: outcome for eid, outcome, *_ in entities}
    for eid, category in con.execute(
        "SELECT DISTINCT c.entity_id, t.category FROM cohort_entity c "
        "JOIN book_threat t ON t.book_id = c.book_id WHERE c.in_cohort"
    ):
        if eid in outcome_of and category != "Not coded":
            threats.setdefault(category, {}).setdefault(outcome_of[eid], 0)
            threats[category][outcome_of[eid]] += 1
    threat_rows = sorted(
        ((t, sum(c.values()), {k: c.get(k, 0) for k in changed_keys}) for t, c in threats.items()),
        key=lambda r: -sum(r[2].values()) / r[1])
    fig3 = (legend(changed_keys) + stacked_rows(threat_rows, changed_keys, "entities")
            + table_view(["Threat named in 2001", "Entities"] + [LABEL[k] for k in changed_keys],
                         [[t, n_] + [c[k] for k in changed_keys] for t, n_, c in threat_rows]))

    # Figure 4: when the changes were published.
    years: dict[int, dict[str, int]] = {}
    undated = 0
    for _, outcome, when, *_ in entities:
        if outcome == UNCHANGED or outcome not in CLASS:
            continue
        if not when:
            undated += 1
            continue
        years.setdefault(int(when[:4]), {}).setdefault(outcome, 0)
        years[int(when[:4])][outcome] += 1
    span = range(2000, max(years) + 1)
    peak = max(sum(years.get(y, {}).values()) for y in span)
    cols = ""
    for y in span:
        counts = years.get(y, {})
        segs = "".join(
            f'<span class="seg {CLASS[k]}" style="height:{100 * counts[k] / peak:.2f}%" '
            f'tabindex="0" data-tip="{y} · {e(LABEL[k])}: {counts[k]}"></span>'
            for k in changed_keys if counts.get(k))
        tick = f"<i>{y}</i>" if y % 5 == 0 else "<i></i>"
        cols += f'<div class="col"><div class="stack">{segs}</div>{tick}</div>'
    note4 = (f" {undated} change{'s' if undated != 1 else ''} with no dated rule in ECOS "
             f"{'are' if undated != 1 else 'is'} not shown." if undated else "")
    fig4 = (legend(changed_keys)
            + f'<div class="cols"><div class="yax"><span>{peak}</span><span>0</span></div>'
              f'<div class="plot">{cols}</div></div>'
            + table_view(["Year"] + [LABEL[k] for k in changed_keys],
                         [[y] + [years.get(y, {}).get(k, 0) for k in changed_keys]
                          for y in span if years.get(y)]))

    # Figure 5: how much of today's list dates from before the cutoff.
    old, new = con.execute(
        "SELECT sum(listing_date < ?), sum(listing_date >= ?) FROM ecos_entity "
        "WHERE status IN ('Endangered', 'Threatened') AND listing_date IS NOT NULL",
        (CUTOFF, CUTOFF)).fetchone()
    today = old + new
    fig5 = (
        f'<div class="segbar" role="img" aria-label="Entities listed today by listing date">'
        f'<span class="blk s1" style="flex:{old} 1 0" tabindex="0" data-tip="Listed before April '
        f'2000: {old:,} of {today:,} ({pct(old, today)})"><b>{pct(old, today)}</b></span>'
        f'<span class="blk s2" style="flex:{new} 1 0" tabindex="0" data-tip="Listed since April '
        f'2000: {new:,} of {today:,} ({pct(new, today)})"><b>{pct(new, today)}</b></span></div>'
        '<ul class="legend"><li><span class="sw s1"></span>Listed before April 2000</li>'
        '<li><span class="sw s2"></span>Listed since April 2000</li></ul>'
        + table_view(["Listing date", "Entities", "Share"],
                     [["Before April 2000", old, pct(old, today)],
                      ["Since April 2000", new, pct(new, today)]]))

    restructured_rows = "".join(
        f'<tr><td><a href="species/{v}-{p}.html">{e(name)}</a></td><td>{e(now or "")}</td></tr>'
        for name, now, v, p in restructured)

    return page("Beacham's Guide to the Endangered Species of North America, 25 years on", f"""
<h1>What became of the species in Beacham's Guide to the Endangered Species of North America?</h1>
<p class="lede"><i>Beacham's Guide to the Endangered Species of North America</i> (2001)
described every species listed as Endangered or Threatened under the U.S. Endangered Species
Act before April 2000. This report follows each of them to the present, using the legal
status recorded by the U.S. Fish and Wildlife Service.</p>

<div class="tiles">{tiles}</div>

<section><h2>Status today</h2>
<p>Each listing entity (a species, subspecies or population listed in its own right) that
was Endangered or Threatened in April 2000, by its status today. Select an outcome to list its species; each species page gives the reason
for the change, quoted from the rule that made it.</p>
{fig1}</section>

<section><h2>Change by taxonomic group</h2>
<p>Share of each group's entities whose legal status has changed since April 2000.
Groups are the guide's own sections.</p>
{fig2}</section>

<section><h2>Change by threat named in the guide</h2>
<p>Share of entities with a changed status, by the threats the 2001 guide gave for the
species. A species usually has several threats and is counted under each. The categories
are this report's coding of the guide's text, not an agency classification.</p>
{fig3}</section>

<section><h2>When the changes came</h2>
<p>Final rules changing the status of a cohort entity, by year of publication in the
Federal Register.{note4}</p>
{fig4}</section>

<section><h2>Today's list is mostly the 2000 list</h2>
<p>All {today:,} entities ECOS lists as Endangered or Threatened today, domestic and
foreign, by listing date. Population segments drawn after 2000 that kept an older listing
date count as listed before 2000.</p>
{fig5}</section>

{review_section(con)}
<section><h2>Listings that were redrawn</h2>
<p>For {len(restructured)} species the 2000 listing was later divided into new population
segments, so there is no like-for-like comparison. They are left out of the figures above.</p>
<table><thead><tr><th>Species</th><th>Entities today</th></tr></thead>
<tbody>{restructured_rows}</tbody></table>
<p>A further {outside} accounts in the guide were not Endangered or Threatened in April 2000
(already delisted, experimental populations, or listed only for similarity of appearance).
They appear in the <a href="species.html">species table</a> but not in the figures.</p>
</section>
""", active="index.html")


def taxon_status(con: sqlite3.Connection) -> dict[int, tuple[str, str, str]]:
    """Per book account: (status in 2000, status now, result), from ECOS."""
    out = {}
    for book_id, s2000, now, result in con.execute(
        "SELECT c.book_id, "
        " group_concat(DISTINCT CASE WHEN c.status_2000 IS NOT NULL THEN c.status_2000 END), "
        " group_concat(DISTINCT CASE WHEN c.category_now IN ('Listed', 'Delisted') "
        "              THEN c.status_now END), "
        " (SELECT group_concat(DISTINCT result) FROM taxon_outcome t WHERE t.book_id = c.book_id) "
        "FROM cohort_entity c GROUP BY c.book_id"
    ):
        out[book_id] = (
            (s2000 or "Not listed").replace(",", ", "),
            (now or "Not listed").replace(",", ", "),
            (result or "").replace(",", "; "))
    return out


def build_species_table(con: sqlite3.Connection, status: dict) -> str:
    rows = []
    results, groups = set(), []
    changed_keys = {key for key, _, _ in OUTCOMES}
    years = dict(con.execute(
        "SELECT book_id, group_concat(DISTINCT substr(outcome_date, 1, 4)) FROM cohort_entity "
        "WHERE in_cohort AND outcome <> 'unchanged' AND outcome_date IS NOT NULL GROUP BY book_id"))
    for book_id, volume, printed, common, sci, group in con.execute(
        "SELECT id, volume, printed_page, common_name, scientific_name, taxon_group "
        "FROM book_entry ORDER BY id"
    ):
        s2000, now, result = status.get(book_id, ("", "", "unmatched"))
        parts = [r.strip() for r in result.split(";")]
        results.update(parts)
        changed = any(r in changed_keys for r in parts)
        when = f" ({years[book_id].replace(',', ', ')})" if changed and book_id in years else ""
        if group not in groups:
            groups.append(group)
        rows.append(
            f'<tr data-g="{e(group)}" data-r="{e("|".join(parts))}"'
            f'{" data-c=1" if changed else ""}>'
            f'<td><a href="species/{volume}-{printed}.html">{e(common or sci)}</a></td>'
            f"<td><i>{e(sci)}</i></td><td>{e(group)}</td><td>{e(s2000)}</td>"
            f"<td>{e(now)}</td><td>{e(result[:1].upper() + result[1:] + when)}</td></tr>")
    options_g = "".join(f"<option>{e(g)}</option>" for g in groups)
    options_r = "".join(
        f'<option value="{e(r)}">{e(r[:1].upper() + r[1:])}</option>' for r in sorted(results))
    return page("All species", f"""
<h1>All {len(rows):,} accounts in the guide</h1>
<p>Status in April 2000 and today is the Endangered Species Act status recorded by ECOS.
An account covering several listed populations shows each status. For a species whose status
changed, its page gives the reason, quoted from the rule that made the change.</p>
<div class="filters">
<input id="q" type="search" placeholder="Search by name" aria-label="Search by name">
<select id="fg" aria-label="Group"><option value="">All groups</option>{options_g}</select>
<select id="fr" aria-label="Outcome"><option value="">All outcomes</option>
<option value="changed">Any status change</option>{options_r}</select>
<span id="count"></span></div>
<table id="species"><thead><tr><th>Common name</th><th>Scientific name (2001)</th>
<th>Group</th><th>April 2000</th><th>Today</th><th>Outcome</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table>
""", active="species.html")


# Latest five-year review per entity, with the recommendation read from it.
LATEST_REVIEW = """
SELECT d.entity_id, d.url, max(d.doc_date) AS doc_date, r.recommendation, r.delist_reason,
       r.method, r.evidence, r.note
FROM ecos_document d LEFT JOIN review_recommendation r ON r.url = d.url
WHERE d.doc_type = 'Five Year Review' AND d.url IS NOT NULL GROUP BY d.entity_id
"""


def review_section(con: sqlite3.Connection) -> str:
    """Summary-page section: what the latest reviews of unchanged entities recommend."""
    if not has_table(con, "review_recommendation"):
        return ""
    rows = con.execute(
        f"SELECT coalesce(l.recommendation, 'No five-year review on file'), count(*) "
        f"FROM ({HEADLINE}) b LEFT JOIN ({LATEST_REVIEW}) l USING (entity_id) "
        f"WHERE b.outcome = 'unchanged' GROUP BY 1 ORDER BY 2 DESC").fetchall()
    total = sum(n for _, n in rows)
    pending = con.execute(
        f"SELECT be.volume, be.printed_page, e.common_name, e.scientific_name, c.status_now, "
        f"l.recommendation, l.delist_reason, l.doc_date "
        f"FROM ({HEADLINE}) b JOIN cohort_entity c USING (entity_id) "
        f"JOIN ecos_entity e USING (entity_id) JOIN book_entry be ON be.id = c.book_id "
        f"JOIN ({LATEST_REVIEW}) l USING (entity_id) WHERE b.outcome = 'unchanged' "
        f"AND l.recommendation IN ('Delist', 'Downlist to threatened', 'Uplist to endangered') "
        f"GROUP BY c.entity_id ORDER BY l.recommendation, l.doc_date").fetchall()
    pending_rows = "".join(
        f'<tr><td><a href="species/{v}-{pg}.html">{e(common or sci)}</a></td><td>{e(now or "")}</td>'
        f"<td>{e(rec)}{' (' + e(why) + ')' if why else ''}</td><td>{e(date or '')}</td></tr>"
        for v, pg, common, sci, now, rec, why, date in pending)
    return f"""
<section><h2>What the latest five-year reviews recommend</h2>
<p>A second, separate measure. Every five years the agency reviews each listed species and
recommends keeping, changing or removing its status. A recommendation changes nothing by itself;
that takes a rule. These are the recommendations of the latest review for the {total:,} entities
whose status has not changed since April 2000, read from the review documents.</p>
{table(["Recommendation in latest review", "Entities", "Share"],
       [[rec, n, pct(n, total)] for rec, n in rows])}
<h3>Recommended changes not yet made</h3>
<p>{len(pending)} entities are still listed as they were in 2000 although their latest review
recommends a change.</p>
<table><thead><tr><th>Entity</th><th>Status today</th><th>Recommendation</th><th>Review dated</th>
</tr></thead><tbody>{pending_rows}</tbody></table>
<p class="src">"Not determined" means the recommendation could not be read reliably from the
document; see methods.</p>
</section>"""


def tidy(text: str) -> str:
    """Typewriter conventions of the Federal Register's plain text, as characters."""
    text = re.sub(r"\[([a-zA-Z]+)\]", lambda m: unescape(f"&{m.group(1)};")
                  if unescape(f"&{m.group(1)};") != f"&{m.group(1)};" else m.group(0), text)
    return text.replace("``", "\u201c").replace("''", "\u201d")


def long_date(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%B %-d, %Y")


def has_table(con: sqlite3.Connection, name: str) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone())


def cite_key(citation: str | None) -> tuple[int, int] | None:
    parts = (citation or "").split()
    if len(parts) >= 3 and parts[0].isdigit() and parts[2].isdigit():
        return int(parts[0]), int(parts[2])
    return None


def review_reading(rec: tuple) -> str:
    """The recommendation read from a five-year review, with the words it rests on."""
    name, why, evidence, note = rec
    if name == "Not determined":
        return f"<br>Recommendation: not determined ({e(note or 'not found')})."
    out = f"<br>Recommendation: <b>{e(name)}{' (' + e(why) + ')' if why else ''}</b>."
    if evidence:
        out += (f"<details><summary>As printed in the review</summary>"
                f"<blockquote class=\"form\">{e(evidence)}</blockquote></details>")
    return out


def rule_source(doc: dict) -> str:
    """Citation line for a Federal Register document, linking the govinfo copies."""
    links = [f'<a href="{e(doc[k])}">{label}</a>'
             for k, label in (("pdf_url", "PDF"), ("text_url", "text")) if doc[k]]
    return (f'<p class="src">Source: {e(doc["title"] or "")}. '
            f'{doc["volume"]} FR {doc["start_page"]}, {long_date(doc["pub_date"])}'
            + (f' (Federal Register document {e(doc["document_number"])})' if doc["document_number"] else "")
            + (". Official copy at govinfo.gov: " + ", ".join(links) if links else "") + ".</p>")


def build_species_pages(con: sqlite3.Connection, out: Path, status: dict) -> int:
    con.row_factory = None
    docs: dict[tuple[int, int], dict] = {}
    if has_table(con, "fedreg_doc"):
        cur = con.execute("SELECT * FROM fedreg_doc WHERE document_number IS NOT NULL")
        cols = [c[0] for c in cur.description]
        docs = {(r[0], r[1]): dict(zip(cols, r)) for r in cur}
    reviews = {url: (author, office, pages) for url, author, office, pages in con.execute(
        "SELECT url, author, lead_office, pages FROM review_source")
    } if has_table(con, "review_source") else {}
    recs = {url: (rec, why, evidence, note) for url, rec, why, evidence, note in con.execute(
        "SELECT url, recommendation, delist_reason, evidence, note FROM review_recommendation")
    } if has_table(con, "review_recommendation") else {}
    excerpts: dict[int, list[tuple[str, int]]] = {}
    if has_table(con, "outcome_excerpt"):
        for entity_id, text, cut in con.execute(
            "SELECT entity_id, excerpt, truncated FROM outcome_excerpt ORDER BY entity_id, position"
        ):
            excerpts.setdefault(entity_id, []).append((text, cut))
    images = {
        book_id: (source, file_page, author, license, local, taxon, category)
        for book_id, source, file_page, author, license, local, taxon, category in con.execute(
            "SELECT book_id, source, file_page, author, license, local_file, taxon, category "
            "FROM species_image WHERE local_file IS NOT NULL GROUP BY book_id")
    } if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'species_image'").fetchone() else {}
    threats: dict[int, list[str]] = {}
    for book_id, category in con.execute(
        "SELECT book_id, category FROM book_threat WHERE category <> 'Not coded' ORDER BY category"
    ):
        threats.setdefault(book_id, []).append(category)

    count = 0
    for (book_id, volume, printed, common, sci, group, status_raw, listed_raw, family,
         threat_text, range_, corrected) in con.execute(
        "SELECT id, volume, printed_page, common_name, scientific_name, taxon_group, "
        "status_raw, listed_raw, family, threats, range, corrected FROM book_entry ORDER BY id"
    ).fetchall():
        s2000, now, result = status.get(book_id, ("", "", "unmatched"))
        figure = ""
        if book_id in images:
            source, file_page, author, license, local, taxon, category = images[book_id]
            credit = ", ".join(filter(None, [author, license]))
            # A subspecies or variety with no category of its own shows the species.
            broader = (f" Filed under the species <i>{e(category)}</i>; it may show "
                       f"another subspecies or variety."
                       if category and len(taxon.split()) > 2 and len(category.split()) == 2
                       else "")
            figure = (f'<figure><img src="../img/{e(local)}" alt="{e(category or common or sci)}">'
                      f'<figcaption>{e(credit)}. <a href="{e(file_page or "")}">{e(source)}</a>.'
                      f"{broader}</figcaption></figure>")

        entity_rows, histories, documents, reasons = [], [], [], []
        listed_why: dict[tuple[int, int], str] = {}
        for (entity_id, species_id, ecos_common, ecos_sci, desc, e2000, enow, outcome, when,
             cite, reason, agency) in con.execute(
            "SELECT c.entity_id, c.species_id, e.common_name, e.scientific_name, e.entity_desc, "
            "c.status_2000, c.status_now, c.outcome, c.outcome_date, c.outcome_rule, "
            "c.delisting_reason, e.agency FROM cohort_entity c JOIN ecos_entity e USING (entity_id) "
            "WHERE c.book_id = ? GROUP BY c.entity_id ORDER BY c.status_2000 IS NULL, c.entity_id",
            (book_id,)
        ):
            what = LABEL.get(outcome, outcome or "")
            if when:
                what += f" ({when[:4]})"
            if reason:
                what += f". ECOS: {reason}"
            entity_rows.append(
                f'<tr><td><a href="https://ecos.fws.gov/ecp/species/{species_id}">'
                f"<i>{e(ecos_sci)}</i></a><br>{e(ecos_common or '')}</td>"
                f"<td>{e(desc or 'Wherever found')}</td><td>{e(agency or '')}</td>"
                f"<td>{e(e2000 or 'Not yet a listed entity')}</td><td>{e(enow or '')}</td>"
                f"<td>{e(what)}</td></tr>")
            rules = con.execute(
                "SELECT pub_date, pub_type, action_type, action_option, citation, url "
                "FROM ecos_action WHERE entity_id = ? AND ((pub_type = 'Final' AND action_type IN "
                "('Listing', 'Downlisting', 'Uplisting', 'Delisting', "
                "'Experimental Pop Designation (10j)', '4e', 'Revision of Entity')) "
                "OR pub_type = 'Withdrawal') GROUP BY pub_date, citation, action_type "
                "ORDER BY pub_date", (entity_id,)).fetchall()
            items = []
            for d, pub_type, kind, opt, cit, url in rules:
                kind = f"Withdrawal ({kind.lower()})" if pub_type == "Withdrawal" else kind
                doc = docs.get(cite_key(cit) or (0, 0))
                # ECOS builds its link from the citation, and a few of its page
                # numbers are wrong; the Federal Register record's own PDF is safer.
                url = (doc or {}).get("pdf_url") or url
                item = (f"<li>{e(d or '')}: {e(kind)}{' (' + e(opt) + ')' if opt else ''}, "
                        + (f'<a href="{e(url)}">{e(cit or "rule")}</a>' if url else e(cit or "")))
                if doc and doc["abstract"]:
                    item += (f"<details><summary>The rule's summary</summary>"
                             f"<blockquote>{e(tidy(doc['abstract']))}</blockquote>"
                             f"{rule_source(doc)}</details>")
                    # Why the entity was listed: its first final listing rule.
                    if kind == "Listing" and e2000 and outcome == UNCHANGED and not any(
                            k == "Listing" and (dd or "") < (d or "") for dd, _, k, *_ in rules):
                        listed_why[cite_key(cit)] = (
                            f"<blockquote>{e(tidy(doc['abstract']))}</blockquote>{rule_source(doc)}")
                items.append(item + "</li>")
            if items:
                histories.append(f"<h3>{e(desc or 'Wherever found')}</h3><ul>{''.join(items)}</ul>")

            doc = docs.get(cite_key(cite) or (0, 0))
            if not doc and outcome and outcome != UNCHANGED:
                # No rule recorded for the change: a withdrawn listing explains it.
                doc = next((docs[cite_key(cit)] for d, pub_type, _, _, cit, _ in reversed(rules)
                            if pub_type == "Withdrawal" and (d or "") >= "2000-04-01"
                            and cite_key(cit) in docs), None)
            if outcome and outcome != UNCHANGED and doc:
                block = (f"<h3>{e(ecos_common or ecos_sci)}: {e(desc or 'wherever found')}</h3>"
                         f"<p>{e(LABEL.get(outcome, outcome))}; see the document published "
                         f"{long_date(doc['pub_date'])}"
                         + (f". ECOS records the reason as: {e(reason)}" if reason else "") + ".</p>")
                if doc["abstract"]:
                    block += (f"<p class=\"qlabel\">The rule's summary:</p>"
                              f"<blockquote>{e(tidy(doc['abstract']))}</blockquote>")
                if excerpts.get(entity_id):
                    block += ("<p class=\"qlabel\">From the rule's findings:</p>" + "".join(
                        f"<blockquote>{e(tidy(text))}{' […]' if cut else ''}</blockquote>"
                        for text, cut in excerpts[entity_id]))
                reasons.append(block + rule_source(doc))
            for doc_type, title, date, url in con.execute(
                "SELECT doc_type, title, max(doc_date), url FROM ecos_document WHERE entity_id = ? "
                "AND doc_type IN ('Five Year Review', 'Recovery Plan') GROUP BY doc_type",
                (entity_id,)
            ):
                src = reviews.get(url)
                by = (f"{src[0]}{', ' + src[1] if src[1] else ''}. " if src else "")
                documents.append(
                    f'<li>Latest {e(doc_type.lower())}: {e(by)}{e(date or "undated")}. '
                    f'<a href="{e((url or "").replace(" ", "%20"))}">{e(title or doc_type)}</a>'
                    + (f". {src[2]} pp." if src and src[2] else "")
                    + (review_reading(recs[url]) if doc_type == "Five Year Review" and url in recs
                       else "") + "</li>")

        match = con.execute(
            "SELECT group_concat(DISTINCT method), group_concat(DISTINCT note) FROM book_ecos "
            "WHERE book_id = ?", (book_id,)).fetchone()
        notes = []
        if match and match[0] and match[0] not in ("scientific name",):
            notes.append(f"Matched to ECOS by {e(match[0])}"
                         + (f": {e(match[1])}" if match[1] else "") + ".")
        if corrected:
            notes.append(f"Corrected from the printed guide: {e(corrected)}.")
        threat_tags = "".join(f"<li>{e(t)}</li>" for t in threats.get(book_id, []))
        documents = list(dict.fromkeys(documents))

        body = f"""
<p class="crumb"><a href="../species.html">All species</a> / {e(group or "")}</p>
<h1>{e(common or sci)}</h1>
<p class="sci"><i>{e(sci)}</i>{" · " + e(family) if family else ""}</p>
<div class="sp">{figure}
<div>
<dl class="facts">
<dt>April 2000</dt><dd>{e(s2000)}</dd>
<dt>Today</dt><dd>{e(now)}</dd>
<dt>Outcome</dt><dd>{e(result[:1].upper() + result[1:])}</dd>
</dl>
<h2>As printed in the 2001 guide</h2>
<dl class="facts">
<dt>Printed status</dt><dd>{e(status_raw or "")}</dd>
<dt>Printed listing date</dt><dd>{e(listed_raw or "")}</dd>
<dt>Range</dt><dd>{e(range_ or "")}</dd>
<dt>Threats</dt><dd>{e(threat_text or "")}</dd>
</dl>
{"<ul class=tags>" + threat_tags + "</ul>" if threat_tags else ""}
<p class="src">Quoted from the summary that opens the account in <i>Beacham's Guide to the Endangered Species of North America</i> (Gale, 2001), volume {volume}, page {printed}.</p>
</div></div>
<h2>Listing entities in ECOS</h2>
<table><thead><tr><th>Entity</th><th>Population or area</th><th>Agency</th><th>April 2000</th>
<th>Today</th><th>Outcome</th></tr></thead><tbody>{"".join(entity_rows)}</tbody></table>
{"<h2>Why the status changed</h2><p class=src>Quoted from the Federal Register document that made the change."
  "</p>" + "".join(reasons) if reasons else ""}
{"<h2>Why it was listed</h2><p class=src>The summary of the final listing rule, quoted.</p>"
  + "".join(listed_why.values()) if listed_why and not reasons else ""}
{"<h2>Final rules</h2>" + "".join(histories) if histories else ""}
{"<h2>Documents</h2><ul>" + "".join(documents) + "</ul>" if documents else ""}
{"<p class=src>" + " ".join(notes) + "</p>" if notes else ""}
"""
        (out / "species" / f"{volume}-{printed}.html").write_text(
            page(common or sci, body, depth=1))
        count += 1
    return count


def build_methods(con: sqlite3.Connection) -> str:
    def rows_from_csv(path: Path, columns: list[str]) -> list[list]:
        if not path.exists():
            return []
        with path.open(newline="") as fh:
            return [[row[c] for c in columns] for row in csv.DictReader(fh)]

    corrections = rows_from_csv(ROOT / "corrections" / "book_entry.csv",
                                ["volume", "page", "column", "value", "reason"])
    manual = rows_from_csv(ROOT / "corrections" / "book_to_ecos.csv",
                           ["volume", "page", "book_scientific_name", "note"])
    methods = con.execute(
        "SELECT method, count(*) FROM (SELECT DISTINCT book_id, taxon, method FROM book_ecos) "
        "GROUP BY 1 ORDER BY 2 DESC").fetchall()
    disagree = con.execute(
        "SELECT b.common_name, b.status, c.status_2000, c.status_2000_rule FROM cohort_entity c "
        "JOIN book_entry b ON b.id = c.book_id "
        "WHERE c.in_cohort AND b.status IN ('Endangered', 'Threatened') "
        "AND c.status_2000 <> b.status "
        "AND (SELECT count(*) FROM cohort_entity x WHERE x.book_id = c.book_id AND x.in_cohort) = 1 "
        "GROUP BY b.id ORDER BY b.id").fetchall()
    threat_counts = con.execute(
        "SELECT category, count(*) FROM book_threat GROUP BY 1 ORDER BY 2 DESC").fetchall()
    why = {"docs": 0, "cites": 0, "explained": 0, "changed": 0, "excerpted": 0}
    if has_table(con, "fedreg_doc"):
        why["cites"], why["docs"] = con.execute(
            "SELECT count(*), count(document_number) FROM fedreg_doc").fetchone()
        why["changed"], why["explained"] = con.execute(
            "SELECT count(*), count(f.abstract) FROM cohort_entity c LEFT JOIN fedreg_doc f "
            "ON c.outcome_rule || ' ' LIKE f.volume || ' FR ' || f.start_page || ' %' "
            "WHERE c.outcome <> 'unchanged' AND c.status_2000 IS NOT NULL").fetchone()
    if has_table(con, "outcome_excerpt"):
        why["excerpted"] = con.execute(
            "SELECT count(DISTINCT entity_id) FROM outcome_excerpt").fetchone()[0]
    reviews_html = ""
    if has_table(con, "review_source"):
        n, text, offices, day = con.execute(
            "SELECT count(*), sum(has_text), count(lead_office), max(retrieved) "
            "FROM review_source").fetchone()
        reviews_html = (
            f"<h2>Five-year reviews</h2><p>The latest five-year review for each entity was "
            f"downloaded from the address ECOS gives ({n} documents, retrieved by {day}). "
            f"{text} have a text layer; the other {n - text} are scans. Each is cited by agency, "
            f"lead office as printed in the review ({offices} state one), date and title. The "
            f"full list, with the address and SHA-256 checksum of every file, is "
            f'<a href="five_year_reviews.csv">five_year_reviews.csv</a>.</p>')
    if has_table(con, "review_recommendation"):
        counts = con.execute(
            "SELECT recommendation, sum(method = 'form'), sum(method = 'statement'), count(*) "
            "FROM review_recommendation GROUP BY 1 ORDER BY 4 DESC").fetchall()
        why_not = con.execute(
            "SELECT note, count(*) FROM review_recommendation WHERE recommendation = "
            "'Not determined' GROUP BY 1 ORDER BY 2 DESC").fetchall()
        reviews_html += (
            "<p>The recommendation is read by <code>scripts/read_reviews.py</code> in one of two "
            "ways. Most reviews end with a form listing the options with the chosen one marked; "
            "the marked option is taken. Others state the result in a sentence of their "
            "conclusion, such as “we conclude that the species remains an endangered species”. "
            "Where neither can be read with confidence the review is recorded as not determined, "
            "not guessed. Each species page shows the words the reading rests on. Every reading "
            "other than “no change” was checked by eye against those words; the “no change” "
            "readings were sampled.</p>"
            + table(["Recommendation", "Read from form", "Read from statement", "Reviews"],
                    [list(r) for r in counts])
            + "<p>Not determined, by reason:</p>"
            + table(["Reason", "Reviews"], [list(r) for r in why_not])
            + "<p>The summary page counts entities, not documents; one review can cover several "
            "entities. A recommendation is the reviewing office's; it is not a decision.</p>")
    links_html = ""
    if has_table(con, "link_check"):
        rows = con.execute(
            "SELECT host, sum(status BETWEEN 200 AND 299 AND coalesce(note, '') NOT LIKE 'soft:%'), "
            "sum(coalesce(note, '') LIKE 'soft:%'), sum(status >= 400), sum(status IS NULL), "
            "max(substr(checked_at, 1, 10)) FROM link_check GROUP BY host ORDER BY host").fetchall()
        links_html = (
            "<h2>Link check</h2><p>Every external link in this site is requested by "
            "<code>scripts/check_links.py</code>. ECOS species pages answer for any species "
            "number, so they are counted separately as unverifiable; their numbers come from "
            "the ECOS snapshot itself.</p>"
            + table(["Host", "Answered", "Unverifiable", "Broken", "Not checked", "Last checked"],
                    [[h, a or 0, sft or 0, br or 0, un or 0, d] for h, a, sft, br, un, d in rows]))
    species_level = con.execute(
        "SELECT count(*) FROM species_image WHERE category IS NOT NULL "
        "AND taxon LIKE '% % %' AND category NOT LIKE '% % %'").fetchone()[0] if con.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'species_image'").fetchone() else 0
    images = con.execute(
        "SELECT coalesce(source, 'No image found'), count(*) FROM species_image GROUP BY 1 "
        "ORDER BY 2 DESC").fetchall() if con.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'species_image'").fetchone() else []
    snapshot = con.execute("SELECT max(pub_date) FROM ecos_action").fetchone()[0]

    return page("Methods and sources", f"""
<h1>Methods and sources</h1>
<p>This is an independent follow-up study. It is not affiliated with or endorsed by Gale or
the publishers of <i>Beacham's Guide to the Endangered Species of North America</i>.</p>

<h2>Two sources, kept apart</h2>
<p><b>The guide</b> (Beacham, Castronova and Sessine, eds., Gale Group, 2001; six volumes)
supplies the list of species and what it said about each: range, threats and the status
it printed. Its text and photographs are copyrighted; only short factual summaries are
reproduced here.</p>
<p><b>ECOS</b>, the U.S. Fish and Wildlife Service's Environmental Conservation Online
System, supplies every Endangered Species Act status on this site, for April 2000 and for
today. It also covers species managed by the National Marine Fisheries Service. The most
recent Federal Register action in the snapshot used here is dated {e(snapshot or "")}.</p>
<p>No other classification is mixed in. IUCN Red List categories and NatureServe ranks use
different definitions and are not used anywhere on this site.</p>

<h2>What is being counted</h2>
<p>The unit is the <b>listing entity</b>: whatever is listed in its own right, which may be
a species, a subspecies, or one population of a vertebrate species. A guide account that
covers several listed populations (Chinook salmon, for instance) is followed as several
entities.</p>
<p><b>Status in April 2000</b> is rebuilt from the final rules ECOS records in the Federal
Register before 1 April 2000, not taken from the guide, so that both ends of the comparison
come from one source. The guide's printed status is shown on each species page for
comparison.</p>
<p><b>Outcome</b> compares that status with the ECOS status today: unchanged, downlisted,
uplisted, or delisted, with ECOS's own reason for a delisting (recovered, extinct, or
original data in error).</p>
<p><b>Dates.</b> The guide prints the date a rule was published. ECOS's "listing date" is
the date it took effect, usually about a month later. Dates of rules on this site are
publication dates.</p>

<h2>Limits</h2>
<ul>
<li>Legal status is slow to move and is not a population trend. "Unchanged" covers species
that have improved, declined, or may already be gone without a rule yet saying so.</li>
<li>Where a listing was redrawn into new population segments after 2000, the species is
reported separately and left out of the summary figures.</li>
<li>Latest five-year reviews are linked on species pages, but their recommendations are not
tabulated: ECOS provides the documents, not a field stating the recommendation.</li>
<li>Threat categories are a keyword coding of the guide's one-line summaries.</li>
</ul>

<h2>Matching the guide to ECOS</h2>
<p>Many scientific names have changed since 2001. Each taxon named in the guide was matched
to an ECOS species as follows.</p>
{table(["Method", "Taxa"], [[m, n] for m, n in methods])}
<details class="tv"><summary>The {len(manual)} matches made by hand</summary>
{table(["Vol.", "Page", "Name in the guide", "Evidence"], manual, numeric_from=9)}</details>

<h2>Where the guide and the listing rule disagree</h2>
<p>For these {len(disagree)} single-entity accounts the status printed in the guide differs
from the status set by the rule in force in April 2000.</p>
{table(["Species", "Printed in the guide", "By rule (ECOS)", "Rule"],
       [list(r) for r in disagree], numeric_from=9)}

<h2>Corrections to the guide</h2>
{table(["Vol.", "Page", "Field", "Corrected value", "Reason"], corrections, numeric_from=9)}

<h2>Threat categories</h2>
<p>Number of accounts whose threat summary falls in each category.</p>
{table(["Category", "Accounts"], [list(r) for r in threat_counts])}

<h2>Reasons for status changes</h2>
<p>Reasons are quoted, never paraphrased. For each final rule ECOS cites, the Federal Register
record (title and published summary) comes from the Federal Register API, and the full text of
rules that changed a status after April 2000 from govinfo.gov. Each quotation carries the rule's
title, citation and date, with links to the official copy.</p>
<ul>
<li>{why["docs"]} of {why["cites"]} final rules and withdrawals published since 1994 were found in
the API, which does not go back further; older rules are linked but not quoted.</li>
<li>{why["explained"]} of {why["changed"]} entities whose status changed have the rule's summary
on their page, and {why["excerpted"]} also have one or two paragraphs from the rule's findings.</li>
<li>The findings paragraphs are chosen by a fixed rule (<code>scripts/explain_outcomes.py</code>):
they must state a finding and, where a rule covers several entities, name the entity; paragraphs
in the rule's determination section rank first. They are a selection, not the whole reasoning;
the linked rule is the authority.</li>
<li>Five-year reviews and recovery plans are linked from each page but not quoted.</li>
</ul>
{reviews_html}
{links_html}

<h2>Photographs</h2>
<p>None of the guide's photographs are used. Photographs come from Wikimedia Commons, taken
from the category named for the taxon, or from ECOS where it credits a U.S. federal agency.
Author and license are shown under each image. Where Commons has no category for a subspecies
or variety, the photograph comes from the species category and may show another subspecies;
the caption says so ({species_level} taxa).</p>
{table(["Source", "Taxa"], [list(r) for r in images]) if images else ""}

<h2>Related work</h2>
<ul>
<li>Greenwald et al. 2019, <i>PeerJ</i>: extinctions among all species listed under the Act.</li>
<li>Haines et al. 2021, <i>Frontiers in Conservation Science</i>: the Act's recovery record.</li>
<li>Leu et al. 2019: threats coded from listing rules.</li>
<li>Davis et al. 2024, <i>Conservation Science and Practice</i>: tracking recovery between
reclassifications.</li>
</ul>
""", active="methods.html")


SOURCES = ROOT / "sources" / "five_year_reviews.csv"


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the static report site.")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "beacham.sqlite")
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    args = ap.parse_args()

    assets = ROOT / "scripts" / "site_assets"
    (args.out / "species").mkdir(parents=True, exist_ok=True)
    (args.out / "img").mkdir(exist_ok=True)
    for name in ("style.css", "site.js"):
        shutil.copyfile(assets / name, args.out / name)
    if SOURCES.exists():
        shutil.copyfile(SOURCES, args.out / SOURCES.name)

    con = sqlite3.connect(args.db)
    status = taxon_status(con)
    (args.out / "index.html").write_text(build_index(con))
    (args.out / "species.html").write_text(build_species_table(con, status))
    (args.out / "methods.html").write_text(build_methods(con))
    pages = build_species_pages(con, args.out, status)
    con.close()

    copied = 0
    for image in (args.db.parent / "images").glob("*.jpg"):
        shutil.copyfile(image, args.out / "img" / image.name)
        copied += 1
    print(f"site written to {args.out}: {pages} species pages, {copied} images")
    return 0


if __name__ == "__main__":
    sys.exit(main())
