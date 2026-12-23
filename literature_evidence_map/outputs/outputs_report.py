"""Check report of a build: the short Markdown file the owner reads to spot-check the outputs (REFERENCE.md section 6).

Responsibilities:
  - Render `records/reports/build.md` of a loaded project in its language (`render_report`): every count `status`
    prints but the works per tier, cluster and guiding question, the relations per role and the other files of the import
    folders, from its own calculation on the caller's load (`outputs_status.project_status`); the shown works with an
    «unverified» or «missing» item, a stored slide text included (`outputs_checks.slide_statements`), those whose
    bibliography was not found, the refused classifications with their problems and, only when the outputs name `pptx`,
    the core works without slide texts; every hint of `status` with all its names (`outputs_status.project_hints`) in a
    section of its own after the open items; 10 statements drawn with a quote for the owner to check against the PDF; the `.bib`
    section (its values from the database, not checked against the PDF, and the build's `outputs_bib.BibDiagnostics`,
    the works without publication data, the `@misc` fallbacks with intended type and missing fields or with the
    unsupported publication type and the works from OpenAlex alone); and the works new or changed since the previous
    build
  - Give the short hash of each work's stored record (`record_hashes`), which the next build compares

Design principles:
  - The items of a work are those of the graph projection and its stored slide texts, listed once by
    `outputs_status.evidence_items`, each with the status every output marks it by (`outputs_checks.item_status`); the
    aggregate counts are those of `status`, which counts the same items and the resources' items, which the lists and
    the draw leave out
  - Every primary quote of a statement can be drawn, under the statement's own slot (an implementation's `how` and
    `transfer` are two); the draw is a sort by the hash of build stamp, work key, slot, page and quote, so the same
    input and stamp give the same report
  - The report holds no checksums and is never read back: the caller passes the previous build's record hashes; an empty
    mapping is a previous build without works, None means every work is new
  - Excluded works are left out like in every output (`outputs_checks.shown_project`)

This module does NOT:
  - Write the report or the hashes, take the project lock or choose the stamp (`outputs_build` does), or verify a quote

"""

import hashlib
from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType

from literature_evidence_map.project import project_checks
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import outputs_bib as bib_module
from . import outputs_checks as checks
from . import outputs_status as status

SAMPLE = 10  # statements drawn for the owner to check
_HASH_CHARS = 10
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
        "hints": ("Hinweise", "Hints"),
        "none": ("keine", "none"),
        "sample": ("Aussagen zur Prüfung am PDF", "Statements to check against the PDF"),
        "page": ("Seite", "page"),
        "text": ("Text", "text"),
        "quote": ("Zitat", "quote"),
        "bib_values": ("Publikationsdaten", "publication data"),
        "no_publication": ("ohne Publikationsdaten", "without publication data"),
        "fallback": ("@misc statt des vorgesehenen Typs", "@misc instead of the intended type"),
        "openalex_only": ("nur aus OpenAlex", "from OpenAlex alone"),
        "changes": ("Seit dem letzten Build neue oder geänderte Werke", "Works new or changed since the previous build"),
        "all_new": (
            "Kein früherer Build festgehalten: alle Werke gelten als neu.",
            "No earlier build recorded: all works are new.",
        ),
        "new": ("neu", "new"),
        "changed": ("geändert", "changed"),
    },
)
_HINTS: Mapping[status.HintName, tuple[str, str]] = MappingProxyType(  # name: (German, English); `{limit}` is `status.LARGE_GROUP`
    {
        "works_without_block": ("Werke ohne Baustein", "works without a building block"),
        "blocks_without_work": ("Bausteine ohne Werk", "building blocks without a work"),
        "groups_without_work": ("Methodengruppen, deren Bausteine kein Werk nutzt", "method groups whose building blocks no work uses"),
        "questions_without_implementation": ("Leitfragen ohne zugeordnete Umsetzung", "guiding questions without an assigned implementation"),
        "clusters_without_work": ("Cluster und Unterthemen ohne Werk", "clusters and sub-themes without a work"),
        "keywords_without_work": ("Schlagwörter, die kein Werk trägt", "keywords no work carries"),
        "methods_without_family": ("Methoden ohne Familie", "methods without a family"),
        "blocks_over_limit": ("Bausteine mit mehr als {limit} Werken", "building blocks with more than {limit} works"),
        "clusters_over_limit": ("Cluster und Unterthemen mit mehr als {limit} Werken", "clusters and sub-themes with more than {limit} works"),
        "clusters_without_first_tier": ("Cluster ohne Werk der ersten Stufe", "clusters without a work of the first tier"),
        "tier_repeats_area": (
            "Stufe sagt nichts über den Bereich hinaus: Werke mit der häufigsten Stufe ihres Bereichs",
            "tier says nothing beyond area: works with the most frequent tier of their area",
        ),
        "works_without_link": ("Werke ohne Verbindung zu einem anderen Werk", "works without a link to another work"),
        "no_code_or_weights_links": ("Werke, von denen keines einen Code- oder Gewichtslink hat", "works, none with a code or weights link"),
        "unquoted_numbers": ("Aussagen mit einer Zahl, die keines ihrer Zitate enthält", "statements naming a number none of their quotes holds"),
    },
)


def _flat(text: str | None) -> str:
    """Return the text on one line."""
    return " ".join((text or "").split())


def record_hashes(loaded: store.Project) -> dict[str, str]:
    """Return the short hash of the stored record of every shown work by its key."""
    shown = checks.shown_project(loaded).works
    return {key: hashlib.sha256(loaded.works[key].model_dump_json().encode("utf-8")).hexdigest()[:_HASH_CHARS] for key in shown}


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


def render_report(folder: Path, loaded: store.Project, stamp: str, *, bib: bib_module.BibDiagnostics, previous: Mapping[str, str] | None) -> str:
    """Return the check report of the loaded project `folder` holds, for the build with this stamp.

    Parameters
    ----------
    folder : Path
        The project folder; the caller holds its lock.
    loaded : store.Project
        The project as `store.load_project(folder)` returned it, also the load of the counts.
    stamp : str
        The build stamp (`<YYYY-MM-DD_HHMM>`), which the title shows and which seeds the draw.
    bib : bib_module.BibDiagnostics
        The diagnostics of the build's `.bib`, rendered from the same load.
    previous : Mapping[str, str] | None
        The `record_hashes` of the previous build, None when none is recorded.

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
    listed = status.evidence_items(loaded)
    items = [(key, path, text) for key, path, text, _ in listed if key in works]  # the lists name works; a resource counts only
    marks = [(key, mark) for key, _, _, mark in listed if key in works]
    evidence = ", ".join(f"{labels[name]} {state.evidence[name]}" for name in labels)
    held = words["no_ledger"] if state.candidates is None else f"{state.candidates[0]} ({state.candidates[1]} {words['held']})"
    no_texts = state.without_slide_texts  # None unless the outputs name pptx
    refused = [f"{key} ({'; '.join(problems)})" for key, problems in state.refused_classifications.items()]
    lines = [
        f"# {words['title']} {stamp}",
        "",
        f"## {words['counts']}",
        f"- {words['works']}: {state.works} ({state.with_pdf} {words['with_pdf']}, {state.without_pdf} {words['without_pdf']}); "
        f"{words['excluded']}: {state.excluded}",
        f"- {words['resources']}: {state.resources}",
        f"- {words['evidence']}: {evidence}",
        f"- {words['refused']}: {len(refused)}" + ("" if no_texts is None else f"; {words['no_texts']}: {len(no_texts)}"),
        f"- {words['candidates']}: {held}",
        f"- {words['waiting']}: {', '.join(f'{name}/ {count}' for name, count in state.waiting.items())}",
        "",
        f"## {words['open']}",
    ]
    for name in _OPEN:
        per_work = Counter(key for key, mark in marks if mark == name)
        lines.append(f"- {labels[name]} ({len(per_work)}): {_keys([f'{key} ({count})' for key, count in sorted(per_work.items())], words['none'])}")
    lines.append(f"- {checks.BIBLIOGRAPHY_LABELS[language]} ({len(state.not_found)}): {_keys(list(state.not_found), words['none'])}")
    lines.append(f"- {words['refused']} ({len(refused)}): {_keys(refused, words['none'])}")
    if no_texts is not None:
        lines.append(f"- {words['no_texts']} ({len(no_texts)}): {_keys(list(no_texts), words['none'])}")
    lines += ["", f"## {words['hints']}"]
    for hint in state.hints:
        label = _HINTS[hint.name][0 if language == "de" else 1].format(limit=status.LARGE_GROUP)
        lines.append(f"- {label} ({hint.count})" + (f": {', '.join(hint.names)}" if hint.names else ""))
    if not state.hints:
        lines.append(f"- {words['none']}")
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
    lines += ["", f"## {words['changes']}"]
    if previous is None:
        lines.append(words["all_new"])
    else:
        records = record_hashes(loaded)
        new = [key for key in records if key not in previous]
        changed = [key for key, value in records.items() if key in previous and previous[key] != value]
        lines.append(f"- {words['new']} ({len(new)}): {_keys(new, words['none'])}")
        lines.append(f"- {words['changed']} ({len(changed)}): {_keys(changed, words['none'])}")
    return "\n".join(lines) + "\n"
