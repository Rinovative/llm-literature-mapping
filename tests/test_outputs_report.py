"""Tests of the check report of a build: its content, the draw and the comparison with the previous build.

Responsibilities:
  - Check the headings, the counts and a drawn statement with its quote and page of the report of the two-work project
    of test_outputs_xlsx, in English and in German, that it holds no record hash, and that the same input and stamp give
    the same text
  - Check the BibTeX section (the mark in both languages, works without publication data, a `@misc` fallback with its
    intended type and missing fields and one with its unsupported type, works from OpenAlex alone)
  - Check that the report shows the counts of what is filled and open that `status` prints (works without PDF,
    candidates and those a work holds, PDFs waiting in `inbox/` and `fetched/`), that a stored slide
    text is an open item and can be drawn like every statement, and that the draw takes every quoted
    statement under its own slot (an implementation's transfer)
  - Check the hint section after the open items: every name of each hint (beyond the ten `status` shows), in English and
    German, texts for each hint name of `status`, `none` for a project without gaps; and that the refused
    classifications are listed with their problems and the core works without slide texts are counted and listed only when the outputs name `pptx`
  - Check that the report lists a work whose record changed since the hashes it is given and none otherwise, that an
    earlier build without works is an empty baseline, and that without an earlier build every work is stated as new

Design principles:
  - The report is rendered from a loaded project without the lock

This module does NOT:
  - Test the counts and statuses the report reuses (the status, checks and graph data tests do) or the build's lock,
    files and state (test_outputs_build)
"""

from pathlib import Path
from typing import get_args

from test_outputs_status import _add_candidates_and_inbox, _fill_gaps
from test_outputs_xlsx import ALPHA, BETA, SOURCE, UNVERIFIED, _edit_work, _exclude, _work, _write_project

from literature_evidence_map.outputs import outputs_bib as bib
from literature_evidence_map.outputs import outputs_checks as checks
from literature_evidence_map.outputs import outputs_report as report
from literature_evidence_map.outputs import outputs_status as status
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

FIRST, SECOND = "2026-12-19_1405", "2026-12-19_1406"


def _render(folder: Path, stamp: str, previous: dict[str, str] | None = None) -> str:
    loaded = store.load_project(folder)
    diagnostics = bib.render(checks.shown_project(loaded).works, loaded.settings.language)[1]
    return report.render_report(folder, loaded, stamp, bib=diagnostics, previous=previous)


def _quoted(page: int, quote: str) -> dict[str, object]:
    """Return a locator whose quote the code has not confirmed, on the page."""
    return {"page": page, "quote": quote, "status": "needs_review", "source": SOURCE}


def test_the_report_holds_counts_open_items_and_drawn_statements_but_no_record_hash(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    text = _render(folder, FIRST)
    assert text.startswith(f"# Build check report {FIRST}\n")
    assert "- works: 2 (1 with PDF, 1 without PDF); excluded works: 0\n- resources: 0\n" in text
    assert "- evidence items: verified 1, unverified 1, missing 2" in text
    assert "- candidates: no ledger\n" in text
    assert f"- unverified (1): {BETA} (1)" in text
    assert f"- not found in OpenAlex or Crossref (1): {BETA}" in text
    assert f". `{ALPHA}` · `implementations[I1].how` · verified · page 4\n   - text: How I1.\n   - quote: The model conserves mass.\n" in text
    assert text.endswith("\nNo earlier build recorded: all works are new.\n")
    hashes = report.record_hashes(store.load_project(folder))
    assert list(hashes) == [ALPHA, BETA]
    assert not any(value in text for value in hashes.values())
    assert _render(folder, FIRST) == text


def test_the_report_shows_the_counts_of_candidates_and_waiting_pdfs(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _add_candidates_and_inbox(folder)
    assert "- candidates: 2 (1 held by a work)\n- PDFs not yet imported: inbox/ 1, records/fetched/ 0\n" in _render(folder, FIRST)


def test_the_report_follows_the_project_language(tmp_path: Path) -> None:
    text = _render(_write_project(tmp_path / "project", language="de"), FIRST)
    assert text.startswith(f"# Prüfbericht des Builds {FIRST}\n")
    assert "- Werke: 2 (1 mit PDF, 1 ohne PDF); ausgeschlossene Werke: 0\n" in text
    assert "- Kandidaten: keine Kandidatenliste\n" in text
    assert f"- ungeprüft (1): {BETA} (1)" in text
    assert "Kein früherer Build festgehalten: alle Werke gelten als neu.\n" in text


def _add_works(folder: Path, count: int) -> list[str]:
    """Add works that no block, link or keyword reaches and return their keys."""
    keys = [f"2022_Extra{number:02d}" for number in range(count)]
    for key in keys:
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(_work(key, key, [], legacy_id=key)))
    return keys


def test_the_report_lists_every_name_of_each_hint_after_the_open_items(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    keys = _add_works(folder, 12)  # more names than the ten `status` shows
    text = _render(folder, FIRST)
    assert text.index("## Open items") < text.index("## Hints") < text.index("## Statements to check")
    section = text.partition("## Hints\n")[2].partition("\n\n")[0].splitlines()
    assert section == [
        f"- works without a building block (12): {', '.join(keys)}",
        "- keywords no work carries (1): grid",
        f"- works without a link to another work (14): {ALPHA}, {BETA}, {', '.join(keys)}",
    ]
    german = _write_project(tmp_path / "de", language="de")
    _add_works(german, 12)
    assert f"## Hinweise\n- Werke ohne Baustein (12): {', '.join(keys)}\n" in _render(german, FIRST)


def test_every_hint_of_status_has_its_texts() -> None:
    assert set(report._HINTS) == set(get_args(status.HintName))


def test_a_project_without_gaps_has_no_hint_in_the_report(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _fill_gaps(folder)
    assert "## Hints\n- none\n" in _render(folder, FIRST)


def test_the_refused_classifications_are_listed_and_the_slide_texts_only_with_pptx(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    text = _render(folder, FIRST)
    assert f"- classification refused (2): {ALPHA} (" in text
    assert "slide texts" not in text
    settings = store.load_project(folder).settings
    store.write_record(folder / "records" / "project.yaml", settings.model_copy(update={"outputs": ["xlsx", "pptx"]}))
    text = _render(folder, FIRST)
    assert "classification refused: 2; core works without slide texts: 2\n" in text
    assert f"- core works without slide texts (2): {ALPHA}, {BETA}\n" in text


def test_a_slide_text_is_an_open_item_and_can_be_drawn(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    results = {"text": "Results hold.", "locator": _quoted(2, "Results hold here.")}
    slide = {"problem": {"text": "Problem.", "locator": UNVERIFIED}, "results": results, "footnote": "No statement."}
    _edit_work(folder, BETA, lambda work: work.update(slide=slide))
    text = _render(folder, FIRST)
    assert "- evidence items: verified 1, unverified 2, missing 3\n" in text  # the count `status` prints, slide texts included
    assert f"- unverified (1): {BETA} (2)\n- missing (2): {ALPHA} (2), {BETA} (1)\n" in text  # I3 and the results; the problem
    assert f". `{BETA}` · `slide.results` · unverified · page 2\n   - text: Results hold.\n   - quote: Results hold here.\n" in text


def test_the_draw_takes_every_quoted_statement_under_its_own_slot(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    transfer = {"text": "Transfers.", "locator": _quoted(7, "It transfers.")}
    _edit_work(folder, ALPHA, lambda work: work["implementations"][1].update(transfer=transfer))  # I2, whose how has no quote
    text = _render(folder, FIRST)
    assert f". `{ALPHA}` · `implementations[I2].transfer` · unverified · page 7\n   - text: Transfers.\n   - quote: It transfers.\n" in text


def test_the_bibtex_section_lists_the_works_without_data_on_the_fallback_and_from_openalex_alone(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    chapter = {"providers": ["openalex"], "type": "book-chapter", "container": "Book"}
    _edit_work(folder, ALPHA, lambda work: work["metadata"].update(publication=chapter))
    _edit_work(folder, BETA, lambda work: work["metadata"].update(publication={"providers": ["crossref"], "type": "dissertation"}))
    text = _render(folder, FIRST)
    section = (
        "## BibTeX\n- publication data: from the database, not checked against the PDF\n- without publication data (0): none\n"
        f"- @misc instead of the intended type (2): {ALPHA} (@incollection: author, publisher), {BETA} (dissertation)\n"
        f"- from OpenAlex alone (1): {ALPHA}\n"
    )
    assert section in text
    german = _render(_write_project(tmp_path / "de", language="de"), FIRST)
    assert "- Publikationsdaten: aus der Datenbank, nicht gegen das PDF geprüft\n- ohne Publikationsdaten (2): " in german


def test_a_changed_work_is_listed_against_the_previous_build(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    previous = report.record_hashes(store.load_project(folder))
    assert "- new (0): none\n- changed (0): none\n" in _render(folder, SECOND, previous)
    _edit_work(folder, ALPHA, lambda work: work["claims"]["result"].update(text="It works differently."))
    text = _render(folder, SECOND, previous)
    assert f"- new (0): none\n- changed (1): {ALPHA}\n" in text
    assert "all works are new" not in text


def test_an_earlier_build_without_works_is_an_empty_baseline(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _exclude(folder, ALPHA, BETA)
    previous = report.record_hashes(store.load_project(folder))
    _exclude(folder)
    assert f"- new (2): {ALPHA}, {BETA}\n- changed (0): none\n" in _render(folder, SECOND, previous)
