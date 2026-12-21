"""Tests of the check report of a build: its content, the draw and the comparison with the previous report.

Responsibilities:
  - Check the headings, the counts, a drawn statement with its quote and page, and the record list of the report of the
    two-work project of test_outputs_xlsx, in English and in German, and that the same input and stamp give the same text
  - Check the BibTeX section (the mark in both languages, works without publication data, a `@misc` fallback with its
    intended type and missing fields and one with its unsupported type, works from OpenAlex alone) before the record
    section, which stays last
  - Check that the report shows every count `status` prints (works without PDF, candidates and those a work holds, PDFs
    waiting in `inbox/` and `fetched/`), that a stored slide text is an open item and can be drawn like every statement,
    and that the draw takes every quoted statement under its own slot (an implementation's transfer)
  - Check that the next report lists a work whose record changed and none otherwise, that an earlier report without
    works is an empty baseline, and that a missing or unreadable previous report states every work as new

Design principles:
  - The report is rendered from a loaded project without the lock; earlier reports are files the test writes or renders

This module does NOT:
  - Test the counts and statuses the report reuses (the status, checks and graph data tests do) or the build's lock and files
"""

from pathlib import Path

import pytest
from test_outputs_status import _add_candidates_and_inbox
from test_outputs_xlsx import ALPHA, BETA, SOURCE, UNVERIFIED, _edit_work, _write_project

from llm_literature_mapping.common import common_paths as paths
from llm_literature_mapping.outputs import outputs_bib as bib
from llm_literature_mapping.outputs import outputs_checks as checks
from llm_literature_mapping.outputs import outputs_report as report
from llm_literature_mapping.project import project_store as store

FIRST, SECOND = "2026-12-19_1405", "2026-12-19_1406"


def _render(folder: Path, stamp: str) -> str:
    loaded = store.load_project(folder)
    diagnostics = bib.render(checks.shown_project(loaded).works, loaded.settings.language)[1]
    return report.render_report(folder, loaded, stamp, bib=diagnostics)


def _keep(folder: Path, stamp: str) -> str:
    """Render the report of the stamp and file it under `reports/`, as a build does."""
    text = _render(folder, stamp)
    (folder / paths.REPORTS).mkdir(exist_ok=True)
    (folder / paths.REPORTS / report.report_name(stamp)).write_text(text, encoding="utf-8")
    return text


def _quoted(page: int, quote: str) -> dict[str, object]:
    """Return a locator whose quote the code has not confirmed, on the page."""
    return {"page": page, "quote": quote, "status": "needs_review", "source": SOURCE}


def test_the_report_holds_counts_open_items_drawn_statements_and_records(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    text = _render(folder, FIRST)
    assert text.startswith(f"# Build check report {FIRST}\n")
    assert "- works: 2 (1 with PDF, 1 without PDF); excluded works: 0\n- resources: 0\n" in text
    assert "- evidence items: verified 1, unverified 1, missing 2" in text
    assert "- candidates: no ledger\n" in text
    assert f"- unverified (1): {BETA} (1)" in text
    assert f"- not found in OpenAlex or Crossref (1): {BETA}" in text
    assert f". `{ALPHA}` · `implementations[I1].how` · verified · page 4\n   - text: How I1.\n   - quote: The model conserves mass.\n" in text
    assert "No earlier report found or readable: all works are new." in text
    records = text.rpartition("\n## ")[2].splitlines()[1:]
    assert [line.split(":")[0] for line in records] == [f"- {ALPHA}", f"- {BETA}"]
    assert _render(folder, FIRST) == text


def test_the_report_shows_every_count_status_prints(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _add_candidates_and_inbox(folder)
    assert "- candidates: 2 (1 held by a work)\n- PDFs not yet imported: inbox/ 1, records/fetched/ 0\n" in _render(folder, FIRST)


def test_the_report_follows_the_project_language(tmp_path: Path) -> None:
    text = _render(_write_project(tmp_path / "project", language="de"), FIRST)
    assert text.startswith(f"# Prüfbericht des Builds {FIRST}\n")
    assert "- Werke: 2 (1 mit PDF, 1 ohne PDF); ausgeschlossene Werke: 0\n" in text
    assert "- Kandidaten: keine Kandidatenliste\n" in text
    assert f"- ungeprüft (1): {BETA} (1)" in text
    assert "## Datensätze\n" in text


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
    assert text.rpartition("\n## ")[2].startswith("Records\n")  # the record section stays last
    german = _render(_write_project(tmp_path / "de", language="de"), FIRST)
    assert "- Publikationsdaten: aus der Datenbank, nicht gegen das PDF geprüft\n- ohne Publikationsdaten (2): " in german


def test_a_changed_work_is_listed_against_the_previous_report(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _keep(folder, FIRST)
    assert "- new (0): none\n- changed (0): none\n" in _render(folder, SECOND)
    _edit_work(folder, ALPHA, lambda work: work["claims"]["result"].update(text="It works differently."))
    text = _render(folder, SECOND)
    assert f"- new (0): none\n- changed (1): {ALPHA}\n" in text
    assert "all works are new" not in text


def test_an_earlier_report_without_works_is_an_empty_baseline(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    settings = store.load_project(folder).settings
    store.write_record(folder / "records" / "project.yaml", settings.model_copy(update={"exclusions": [ALPHA, BETA]}))
    _keep(folder, FIRST)
    store.write_record(folder / "records" / "project.yaml", settings)
    assert f"- new (2): {ALPHA}, {BETA}\n- changed (0): none\n" in _render(folder, SECOND)


@pytest.mark.parametrize("content", [None, b"\xff\xfe"])
def test_a_missing_or_unreadable_previous_report_makes_every_work_new(tmp_path: Path, content: bytes | None) -> None:
    folder = _write_project(tmp_path / "project")
    if content is not None:
        (folder / paths.REPORTS).mkdir()
        (folder / paths.REPORTS / report.report_name(FIRST)).write_bytes(content)
    assert "all works are new" in _render(folder, SECOND)
