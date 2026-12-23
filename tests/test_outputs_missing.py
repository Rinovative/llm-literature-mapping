"""Tests of `missing`: the list for a reference manager and the page of links of the works without a PDF.

Responsibilities:
  - Check that both files hold the shown works without a PDF only, and that a second run replaces them
  - Check the page's order (largest publisher first, core works first), its links (DOI, address, the page of the search
    hit, a search for the title) and that a title with markup stays text
  - Check in the browser that the button opens the next five pages of its group that are not ticked and ticks them, none
    when the browser blocks pop-ups, and that the ticks outlast a reload

Design principles:
  - The project is the two-work project of the workbook test, the works of the page are built here; content is invented
  - No request leaves the browser: every opened address is answered by the test

This module does NOT:
  - Test the entries of the `.bib` (test_bib) or the publication of an output (test_outputs_build)
"""

import re
from pathlib import Path

import pytest
from test_outputs_graph_page import browser as browser  # noqa: PLC0414 - the module's Chromium fixture
from test_outputs_xlsx import ALPHA, BETA, _write_project

from literature_evidence_map import cli
from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.outputs import outputs_missing as missing
from literature_evidence_map.project import project_schema as schema

TYPE_CHECKING = False
if TYPE_CHECKING:
    from playwright.sync_api import Browser, Route


def _work(number: int, title: str = "Work", publisher: str | None = None, *, core: bool = False, **metadata: object) -> schema.Work:
    publication = {"providers": ["crossref"], "type": "journal-article", "publisher": publisher} if publisher else None
    data = {"title": title, "citation_label": f"Doe ({2000 + number})", "publication": publication, **metadata}
    return schema.Work.model_validate(
        {"key": f"{2000 + number}_Doe_Work", "legacy_id": "x", "metadata": data, "classification": {"core": core}, "display": {"title": title}}
    )


def test_the_command_writes_a_list_and_a_page_of_the_works_without_a_pdf_in_place_of_the_previous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(locks, "MOUNTS", mounts)
    folder = _write_project(tmp_path / "project")  # Alpha with a PDF, Beta without
    for _ in range(2):
        assert cli.main(["missing", "--project", str(folder)]) == 0
        assert capsys.readouterr().out.startswith("works without a PDF: 1\nwrote ")
    files = sorted((folder / "outputs").iterdir())
    assert [path.name.partition("-without-pdf")[2] for path in files] == [".bib", ".html"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert (BETA in text, ALPHA in text) == (True, False)


def test_the_page_groups_by_publisher_with_core_works_first_and_links_each_work() -> None:
    works = [
        _work(1, "Address only", url="https://example.org/a"),
        _work(2, "By <b>DOI</b>", "Small Press", doi="10.1000/A<b>"),
        _work(3, "Later", "Big Press", doi="10.1000/c"),
        _work(4, "Core", "Big Press", core=True, doi="10.1000/d"),
        _work(5, "Nothing & known"),
        _work(7, "Hit only"),
        _work(6, "Prefix", doi="10.2000/f"),
    ]
    page = missing.render_page("Demo", "demo", works, "en", {"2007_Doe_Work": "https://example.org/hit", "2001_Doe_Work": "https://example.org/x"})
    assert re.findall(r"<h2>(.*?)</h2>", page) == ["Big Press (2)", "DOI 10.2000 (1)", "Small Press (1)", "Publisher not known (3)"]
    links = dict(re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', page))
    assert list(links.values())[:2] == ["Core", "Later"]
    assert links["https://doi.org/10.1000/a%3Cb%3E"] == "By &lt;b&gt;DOI&lt;/b&gt;"
    assert (links["https://example.org/a"], links["https://example.org/hit"]) == ("Address only", "Hit only")
    assert links["https://scholar.google.com/scholar?q=Nothing+%26+known"] == "Nothing &amp; known"
    assert "every work has a PDF" in missing.render_page("Demo", "demo", [], "en", {})


def test_the_button_opens_the_next_five_pages_that_are_not_ticked_and_remembers_them(browser: "Browser", tmp_path: Path) -> None:
    path = tmp_path / "missing.html"
    path.write_text(
        missing.render_page("Demo", "demo", [_work(n, publisher="Press", doi=f"10.1000/{n}") for n in range(1, 8)], "de", {}), encoding="utf-8"
    )
    context = browser.new_context()
    opened: list[str] = []

    def answer(route: "Route") -> None:
        opened.append(route.request.url)
        route.fulfill(body="page")

    context.route("https://doi.org/**", answer)
    page = context.new_page()
    page.goto(path.as_uri())
    page.check('input[value="2002_Doe_Work"]')
    page.evaluate("opener_ = window.open; window.open = () => null")  # a browser that blocks pop-ups
    page.click("button")
    assert page.locator("input:checked").count() == 1
    page.evaluate("window.open = opener_")
    page.click("button")
    page.wait_for_timeout(500)
    assert sorted(opened) == [f"https://doi.org/10.1000/{n}" for n in (1, 3, 4, 5, 6)]
    page.reload()
    ticked = page.eval_on_selector_all("input:checked", "boxes => boxes.map(b => b.value)")
    context.close()
    assert ticked == [f"200{n}_Doe_Work" for n in range(1, 7)]  # the one ticked by hand was not opened again
