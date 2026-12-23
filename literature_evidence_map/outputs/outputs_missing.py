"""The works of a project without a PDF, as a list for a reference manager and as a page of links to click through.

Responsibilities:
  - Write `outputs/<name>-without-pdf.bib`, the entries of those works (`outputs_bib.render`), which Zotero imports
  - Write `outputs/<name>-without-pdf.html` beside it: the works by publisher, so that one login serves a group, the
    largest group first and those without a publisher last, in each the core works first, each with a link to its page
    and a box to tick; a button opens the next `_AT_ONCE` pages of a group that are not ticked yet and ticks them
  - Publish both under the project lock like the outputs of a build (`outputs_build.publish`)

Design principles:
  - The page opens what the user clicks and nothing else: it downloads no PDF and needs no login, and the pages open in
    the user's own browser, where their access to a publisher counts
  - Self-contained and offline until a link is opened; the ticks stay in the browser
  - A work without a DOI and address leads to the page its search hit names (`records/candidates/`), without one to a
    search for its title

This module does NOT:
  - Look for a PDF (`sources_fetch`) or talk to Zotero (`sources_zotero_find`)

"""

import datetime as dt
import html
import json
import os
import urllib.parse
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import outputs_bib as bib
from . import outputs_build as build
from . import outputs_checks as checks

_WEB = ("https://", "http://")
_AT_ONCE = 5  # pages a click opens: enough to keep going, few enough for a browser and a publisher
_TEXTS = MappingProxyType(
    {
        "de": {
            "heading": "PDFs zu holen",
            "intro": "Pro Verlag einmal anmelden, dann die Seiten öffnen und auf jeder das Zotero-Symbol im Browser anklicken oder das PDF "
            "herunterladen. Öffnet sich nur eine Seite, erlaube Pop-ups für diese Datei.",
            "next": "Nächste {} öffnen",
            "search": "ohne DOI: Suche nach dem Titel",
            "done": "alle Arbeiten haben ein PDF",
            "other": "Ohne Verlagsangabe",
        },
        "en": {
            "heading": "PDFs to obtain",
            "intro": "Sign in once per publisher, then open the pages and click the Zotero button of your browser on each, or download the PDF. "
            "If only one page opens, allow pop-ups for this file.",
            "next": "Open the next {}",
            "search": "no DOI: search for the title",
            "done": "every work has a PDF",
            "other": "Publisher not known",
        },
    }
)
_PAGE = """<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>{title}</title><style>
:root{{color-scheme:light dark;--line:#8886}}
body{{font:16px/1.45 "Segoe UI",Arial,sans-serif;max-width:900px;margin:auto;padding:20px 16px 60px}}
h1{{font-size:24px;margin:0}}h2{{font-size:18px;margin:0}}
section{{margin-top:26px}}header{{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between}}
button{{font:inherit;padding:6px 12px;cursor:pointer}}
ul{{list-style:none;padding:0;margin:8px 0}}li{{display:flex;gap:10px;padding:7px 0;border-top:1px solid var(--line)}}
li.ticked{{opacity:.5}}small{{display:block;opacity:.75}}
</style></head><body><h1>{title}</h1><p>{intro}</p>
{groups}
<script>
const id={project}+'/',store={{
 get(k){{try{{return localStorage.getItem(k)}}catch{{return null}}}},
 set(k,v){{try{{localStorage.setItem(k,v)}}catch{{}}}}
}};
function tick(box,on){{box.checked=on;box.closest('li').classList.toggle('ticked',on);store.set(id+box.value,on?'1':'')}}
for(const box of document.querySelectorAll('input'))tick(box,store.get(id+box.value)==='1');
document.addEventListener('change',e=>tick(e.target,e.target.checked));
document.addEventListener('click',e=>{{
 const button=e.target.closest('button');if(!button)return;
 for(const box of [...button.closest('section').querySelectorAll('input:not(:checked)')].slice(0,{at_once})){{
  const page=window.open(box.closest('li').querySelector('a').href,'_blank');
  if(!page)break; // the browser blocks pop-ups: the work stays to do
  page.opener=null;tick(box,true);
 }}
}});
</script></body></html>
"""


def _hit_pages(folder: Path, project: store.Project) -> dict[str, str]:
    """Return by work key the first page address among the locations of the search hits a work holds, empty without a ledger."""
    if not os.path.lexists(folder / common.paths.CANDIDATES):
        return {}
    ledger, holders = candidates.load(folder, project.exclusions), candidates.holders(project.works)
    pages: dict[str, str] = {}
    for hit in ledger.candidates.values():
        page = next((place.landing_url for place in hit.locations if (place.landing_url or "").startswith(_WEB)), None)
        if page is not None and (key := holders.of(hit)) is not None:
            pages.setdefault(key, page)
    return pages


def _link(work: schema.Work, page: str | None) -> str:
    """Return where to look for the PDF: the DOI, the work's address, the page of its search hit, else a search for its title."""
    data = work.metadata
    if data.doi:
        return f"https://doi.org/{urllib.parse.quote(schema.normalize_doi(data.doi), safe='/')}"
    if (data.url or "").startswith(_WEB):
        return data.url or ""
    if page is not None:
        return page
    return f"https://scholar.google.com/scholar?q={urllib.parse.quote_plus(data.title)}"


def _group(work: schema.Work, other: str) -> str:
    """Return the publisher of the stored publication data, else the prefix of the DOI, which one publisher holds."""
    publication, doi = work.metadata.publication, work.metadata.doi
    if publication is not None and publication.publisher:
        return publication.publisher
    return f"DOI {schema.normalize_doi(doi).partition('/')[0]}" if doi else other


def render_page(title: str, name: str, works: Iterable[schema.Work], language: schema.Language, pages: Mapping[str, str]) -> str:
    """Return the page of links for the works without a PDF (module Responsibilities); `pages` as `_hit_pages` gives them."""
    texts = _TEXTS[language]
    groups: dict[str, list[schema.Work]] = {}
    for work in works:
        groups.setdefault(_group(work, texts["other"]), []).append(work)
    sections = []
    for publisher, group in sorted(groups.items(), key=lambda item: (item[0] == texts["other"], -len(item[1]), item[0])):
        rows = []
        for work in sorted(group, key=lambda work: (not work.classification.core, work.metadata.citation_label, work.key)):
            link = _link(work, pages.get(work.key))
            note = f" · {texts['search']}" if link.startswith("https://scholar.google.com/") else ""
            rows.append(
                f'<li><input type="checkbox" value="{html.escape(work.key)}" aria-label="{html.escape(work.metadata.title)}"><div>'
                f'<a href="{html.escape(link)}" target="_blank" rel="noopener">{html.escape(work.metadata.title)}</a>'
                f"<small>{html.escape(work.metadata.citation_label + note)}</small></div></li>"
            )
        button = f"<button>{html.escape(texts['next'].format(_AT_ONCE))}</button>"
        head = f"<header><h2>{html.escape(publisher)} ({len(group)})</h2>{button}</header>"
        sections.append(f"<section>{head}<ul>{''.join(rows)}</ul></section>")
    heading = html.escape(f"{texts['heading']} · {title}")
    body = "\n".join(sections) or f"<p>{html.escape(texts['done'])}</p>"
    project = json.dumps(name).replace("<", "\\u003c")
    return _PAGE.format(lang=language, title=heading, intro=html.escape(texts["intro"]), groups=body, project=project, at_once=_AT_ONCE)


def write_missing(path: Path, *, now: dt.datetime) -> tuple[int, tuple[Path, ...], tuple[Path, ...]]:
    """Write the list and the page of the shown works without a PDF, in place of the previous ones.

    Parameters
    ----------
    path : Path
        Project folder on a local file system; its real path is locked and written into.
    now : datetime.datetime
        The time that names a kept file.

    Returns
    -------
    tuple[int, tuple[Path, ...], tuple[Path, ...]]
        The number of works, the written files, and where earlier ones changed by hand are kept.

    Raises
    ------
    ValueError
        If the project does not load or a path of the files holds no regular file.
    common.locks.LockError
        If another writer holds the project lock, or the project lies on no local file system.

    """
    folder = Path(os.path.realpath(path))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, build.HELD):
        project = store.load_project(folder)
        shown = checks.shown_project(project)
        settings = shown.settings
        works = {key: work for key, work in shown.works.items() if work.metadata.pdf is None}
        stem = f"{settings.name}-without-pdf"
        contents = {
            build.own_target(folder, common.paths.OUTPUTS, f"{stem}.bib"): bib.render(works, settings.language)[0],
            build.own_target(folder, common.paths.OUTPUTS, f"{stem}.html"): render_page(
                settings.title, settings.name, works.values(), settings.language, _hit_pages(folder, project)
            ).encode("utf-8"),
        }
        kept = [build.publish(folder, build.read_state(folder), target, data, now) for target, data in contents.items()]
    return len(works), tuple(contents), tuple(old for old in kept if old is not None)
