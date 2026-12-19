"""Check report of a build: the short Markdown file the owner reads to spot-check the outputs (docs/PLAN.md D2).

Responsibilities:
  - Render `reports/build-<stamp>.md` of a loaded project in its language (`render_report`): every count `status`
    prints, from its own calculation on the caller's load (`outputs_status.project_status`); the shown works with an
    «unverified» or «missing» item, a stored slide text included (`outputs_checks.slide_statements`), and those whose
    bibliography was not found; 10 statements drawn with a quote for the owner to check against the PDF; the `.bib`
    section (its values from the database, not checked against the PDF, and the build's `outputs_bib.BibDiagnostics`,
    the works without publication data, the `@misc` fallbacks with intended type and missing fields or with the
    unsupported publication type and the works from OpenAlex alone); and the works new or changed since the previous
    report
  - Name the report (`report_name`) and read the previous one, the newest earlier `build-*.md` of the folder

Design principles:
  - The items of a work are those of the graph projection (`outputs_graph_data.project_graph`) and its stored slide
    texts, each with the status every output marks it by (`outputs_checks.item_status`); the aggregate counts are those
    of `status`, which has no slide texts among its evidence items
  - Every primary quote of a statement can be drawn, under the statement's own slot (an implementation's `how` and
    `transfer` are two); the draw is a sort by the hash of build stamp, work key, slot, page and quote, so the same
    input and stamp give the same report
  - The only state across builds is the report itself: it ends with `- <key>: <hash>` for every shown work, the hash being
    that of the stored record; an earlier report without works is an empty baseline, a missing or unreadable one means
    every work is new
  - Excluded works are left out like in every output (`outputs_checks.shown_project`)

This module does NOT:
  - Write the report, take the project lock or choose the stamp (`outputs_build` does), or verify a quote

Notes:
  The record section is the last `## ` section of the report, so the parser needs no heading of a language; its record
  lines are the `- <key>: <hash>` lines of that section, and a report without a `## ` section is unreadable.

"""

import hashlib
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType

from llm_literature_mapping.project import project_checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_bib as bib_module
from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_status as status

FOLDER = "reports"  # `<project>/reports/`, where `build-<stamp>.md` is written beside the other reports
SAMPLE = 10  # statements drawn for the owner to check
_HASH_CHARS = 10
_RECORD = re.compile(rf"^- (\S+): ([0-9a-f]{{{_HASH_CHARS}}})$", re.MULTILINE)  # a line of the record section
_OPEN: tuple[checks.Status, ...] = ("unverified", "missing")
_WORDS: Mapping[str, tuple[str, str]] = MappingProxyType(  # key: (German, English)
    {
        "title": ("Prüfbericht des Builds", "Build check report"),
        "counts": ("Zahlen", "Counts"),
        "works": ("Werke", "works"),
        "with_pdf": ("mit PDF", "with PDF"),
        "without_pdf": ("ohne PDF", "without PDF"),
        "excluded": ("ausgeschlossene Werke", "excluded works"),
        "resources": ("Ressourcen", "resources"),
        "evidence": ("Evidenzpunkte", "evidence items"),
        "refused": ("Klassifikation abgelehnt", "classification refused"),
        "no_texts": ("Kernwerke ohne Folientexte", "core works without slide texts"),
        "candidates": ("Kandidaten", "candidates"),
        "held": ("von einem Werk gehalten", "held by a work"),
        "no_ledger": ("keine Kandidatenliste", "no ledger"),
        "waiting": ("noch nicht importierte PDFs", "PDFs not yet imported"),
        "open": ("Offene Punkte", "Open items"),
        "none": ("keine", "none"),
        "sample": ("Aussagen zur Prüfung am PDF", "Statements to check against the PDF"),
        "page": ("Seite", "page"),
        "text": ("Text", "text"),
        "quote": ("Zitat", "quote"),
        "bib_values": ("Publikationsdaten", "publication data"),
        "no_publication": ("ohne Publikationsdaten", "without publication data"),
        "fallback": ("@misc statt des vorgesehenen Typs", "@misc instead of the intended type"),
        "openalex_only": ("nur aus OpenAlex", "from OpenAlex alone"),
        "changes": ("Seit dem letzten Bericht neue oder geänderte Werke", "Works new or changed since the previous report"),
        "all_new": (
            "Kein früherer Bericht gefunden oder lesbar: alle Werke gelten als neu.",
            "No earlier report found or readable: all works are new.",
        ),
        "new": ("neu", "new"),
        "changed": ("geändert", "changed"),
        "records": ("Datensätze", "Records"),
    },
)


def report_name(stamp: str) -> str:
    """Return the file name of the report of the build with this stamp (`<YYYY-MM-DD_HHMM>`)."""
    return f"build-{stamp}.md"


def _flat(text: str | None) -> str:
    """Return the text on one line."""
    return " ".join((text or "").split())


def _hash(work: schema.Work) -> str:
    """Return the short hash of a work's stored record."""
    return hashlib.sha256(work.model_dump_json().encode("utf-8")).hexdigest()[:_HASH_CHARS]


def _previous(folder: Path, name: str) -> dict[str, str] | None:
    """Return the record hashes of the newest report before `name` (empty for one without works), None when there is none or it is unreadable."""
    earlier = sorted(path for path in (folder / FOLDER).glob("build-*.md") if path.name < name)
    if not earlier:
        return None
    try:
        text = earlier[-1].read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    _, found, section = text.rpartition("\n## ")
    return dict(_RECORD.findall(section)) if found else None


def _quotes(work: schema.Work, path: str, text: str) -> Iterator[tuple[str, str, schema.Locator]]:
    """Yield slot, text and locator of every primary quote of the work's item, an implementation's `how` and `transfer` each under its own slot."""
    value = schema.resolve_field(work, path)
    slots = [(path, text)]
    if isinstance(value, schema.Implementation):  # its two statements, the primary locators of `project_checks`
        statements = (("how", value.how), ("transfer", value.transfer))
        slots = [(f"{path}.{name}", statement.text) for name, statement in statements if statement is not None]
    for slot, said in slots:
        yield from ((slot, said, locator) for locator in project_checks.primary_locators(work, slot) if _flat(locator.quote))


def _keys(keys: list[str], none: str) -> str:
    return ", ".join(keys) or none


def render_report(folder: Path, loaded: store.Project, stamp: str, *, bib: bib_module.BibDiagnostics) -> str:
    """Return the check report of the loaded project `folder` holds, for the build with this stamp.

    Parameters
    ----------
    folder : Path
        The project folder, whose `reports/` holds the earlier reports; the caller holds its lock.
    loaded : store.Project
        The project as `store.load_project(folder)` returned it, also the load of the counts.
    stamp : str
        The build stamp (`<YYYY-MM-DD_HHMM>`), which names the report and seeds the draw.
    bib : bib_module.BibDiagnostics
        The diagnostics of the build's `.bib`, rendered from the same load.

    Returns
    -------
    str
        The Markdown text in the project's language.

    Raises
    ------
    ValueError
        If the candidate ledger is invalid (`outputs_status.project_status`).

    """
    language = loaded.settings.language
    words, labels = {key: pair[0 if language == "de" else 1] for key, pair in _WORDS.items()}, checks.STATUS_LABELS[language]
    works = checks.shown_project(loaded).works
    state = status.project_status(folder, project=loaded)
    items = [(item.owner, item.path, item.text) for item in graph_data.project_graph(loaded).evidence if item.owner in works]
    items += [(key, path, statement.text) for key, work in works.items() for path, statement in checks.slide_statements(work)]
    marks = [(key, checks.item_status(works[key], path)) for key, path, _ in items]
    evidence = ", ".join(f"{labels[name]} {state.evidence[name]}" for name in labels)
    held = words["no_ledger"] if state.candidates is None else f"{state.candidates[0]} ({state.candidates[1]} {words['held']})"
    lines = [
        f"# {words['title']} {stamp}",
        "",
        f"## {words['counts']}",
        f"- {words['works']}: {state.works} ({state.with_pdf} {words['with_pdf']}, {state.without_pdf} {words['without_pdf']}); "
        f"{words['excluded']}: {state.excluded}",
        f"- {words['resources']}: {state.resources}",
        f"- {words['evidence']}: {evidence}",
        f"- {words['refused']}: {len(state.refused_classifications)}; {words['no_texts']}: {len(state.without_slide_texts)}",
        f"- {words['candidates']}: {held}",
        f"- {words['waiting']}: {', '.join(f'{name}/ {count}' for name, count in state.waiting.items())}",
        "",
        f"## {words['open']}",
    ]
    for name in _OPEN:
        per_work = Counter(key for key, mark in marks if mark == name)
        lines.append(f"- {labels[name]} ({len(per_work)}): {_keys([f'{key} ({count})' for key, count in sorted(per_work.items())], words['none'])}")
    lines.append(f"- {checks.BIBLIOGRAPHY_LABELS[language]} ({len(state.not_found)}): {_keys(list(state.not_found), words['none'])}")
    quotes = [(key, slot, said, locator) for key, path, text in items for slot, said, locator in _quotes(works[key], path, text)]
    drawn = sorted(quotes, key=lambda quote: hashlib.sha256(f"{stamp}/{quote[0]}/{quote[1]}/{quote[3].page}/{quote[3].quote}".encode()).digest())
    lines += ["", f"## {words['sample']}"]
    for number, (key, slot, said, locator) in enumerate(drawn[:SAMPLE], 1):
        lines += [
            f"{number}. `{key}` · `{slot}` · {labels[checks.item_status(works[key], slot)]} · {words['page']} {locator.page or '-'}",
            f"   - {words['text']}: {_flat(said)}",
            f"   - {words['quote']}: {_flat(locator.quote)}",
        ]
    lines += ["", "## BibTeX", f"- {words['bib_values']}: {bib_module.MARK[language]}"]
    fallbacks = [f"{key} (@{kind}: {', '.join(missing)})" if missing else f"{key} ({kind})" for key, kind, missing in bib.fallbacks]
    for word, keys in (("no_publication", list(bib.without_publication)), ("fallback", fallbacks), ("openalex_only", list(bib.openalex_only))):
        lines.append(f"- {words[word]} ({len(keys)}): {_keys(keys, words['none'])}")
    records = {key: _hash(loaded.works[key]) for key in works}
    previous = _previous(folder, report_name(stamp))
    lines += ["", f"## {words['changes']}"]
    if previous is None:
        lines.append(words["all_new"])
    else:
        new = [key for key in records if key not in previous]
        changed = [key for key, value in records.items() if key in previous and previous[key] != value]
        lines.append(f"- {words['new']} ({len(new)}): {_keys(new, words['none'])}")
        lines.append(f"- {words['changed']} ({len(changed)}): {_keys(changed, words['none'])}")
    lines += ["", f"## {words['records']}", *(f"- {key}: {value}" for key, value in records.items())]
    return "\n".join(lines) + "\n"
