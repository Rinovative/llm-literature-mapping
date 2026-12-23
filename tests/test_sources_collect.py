"""Tests of `collect` on invented reference lists, folders and projects with a fake transport and no network request.

Responsibilities:
  - Check the reading of a `.bib` (nested braces, LaTeX accents, symbols and Greek letters, `and others`, declared and
    undeclared strings, the path of a `file` field, an entry whose braces do not close), of a `.ris`, of the simple list
    and of another literature project (a filed, a missing and an excluded work's PDF), and that any other file is named
    with the advice to write the simple list
  - Check that works are joined over sources by id, through a chain of ids too, and by title but in no order across two
    different DOIs or two first authors, that a held and an excluded work are left out, and the counts of each source
  - Check that a Zotero item names the work of its id alone, else every work it matches, whichever others have the title too
  - Check the title lookup: found within a year, found only with another year or without the first author's surname as a
    whole word, not found, and a found id that names a held work or another entry's; a failed answer ends the call
    without a file and is asked again
  - Check that `store` takes the update file, also when several works name one PDF, that the setting `literature` serves a
    call without sources, that the PDFs no entry names are listed for `import`, whose command names their folder, and that
    the sources stay unchanged

Design principles:
  - The projects are written by `write_record`, the PDFs built by the helper of test_project_update; all content is invented
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the request client, the store's own checks or the import
"""

import itertools
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_project_update import SETTINGS, FakeApi, _pdf
from test_sources_identify import TAXONOMY

from literature_evidence_map import cli, common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update
from literature_evidence_map.sources import sources_collect as collect
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_zotero as zotero

HELD = "2018_Lee_Held_Work"


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


def _project(folder: Path, works: list[dict[str, Any]], **settings: object) -> Path:
    """Write a project whose works are given by key, title, DOI and PDF name."""
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(folder / "records/project.yaml", schema.ProjectSettings.model_validate(SETTINGS | settings))
    store.write_record(folder / "records/exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / f"records/taxonomy/{name}.yaml").write_text("[]\n", encoding="utf-8")
    for work in works:
        metadata = {"title": work["title"], "authors": ["Kim Lee"], "year": 2018, "citation_label": "Lee (2018)", "doi": work.get("doi")}
        metadata |= {"openalex_id": work.get("openalex"), "pdf": {"name": work["pdf"]} if "pdf" in work else None}
        record = {"key": work["key"], "legacy_id": work["key"], "metadata": metadata, "classification": {"core": True}}
        data = schema.Work.model_validate(record | {"display": {"title": work["title"]}})
        store.write_record(folder / f"records/works/{work['key']}.yaml", data)
    return folder


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project that holds one work without PDF, and a cache folder beside it."""
    (tmp_path / "cache").mkdir()
    return _project(tmp_path / "project", [{"key": HELD, "title": "Held Work", "doi": "10.1000/held", "openalex": "W1"}])


def _found(openalex: str, title: str, year: int, author: str = "Ann Kim", doi: str | None = None) -> dict[str, Any]:
    authorships = [{"author": {"display_name": author}}]
    return {"id": f"https://openalex.org/{openalex}", "doi": doi, "display_name": title, "publication_year": year, "authorships": authorships}


def _search(words: str) -> str:
    """Return the address of the lookup of a title by its words."""
    return http.request_url("api.openalex.org", "/works", {"filter": f"title.search:{words}", **collect._LOOKUP_PARAMS})


def _collect(project: Path, *sources: Path, answers: dict[str, list[dict[str, Any]]] | None = None) -> collect.Collected:
    api = FakeApi({_search(words): {"results": results} for words, results in (answers or {}).items()})
    return collect.collect(project, sources, project.parent / "cache", env={}, transport=api)


def _entries(project: Path) -> list[dict[str, Any]]:
    return yaml.safe_load((project / "records/reports/collect.yaml").read_text(encoding="utf-8"))["works"]


def _list(path: Path, *entries: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(list(entries)), encoding="utf-8")
    return path


def test_a_bib_file_gives_plain_titles_names_ids_and_the_named_pdf(project: Path, tmp_path: Path) -> None:
    (tmp_path / "files/1").mkdir(parents=True)
    (tmp_path / "files/1/needle: one.pdf").write_bytes(_pdf(["text"]))
    bib = tmp_path / "zotero.bib"
    bib.write_text(
        r"""@string{jf = "Journal, of Flow"}
@article{needle,
  title = {The {{DNA}} of {\"O}ttinger's Stra{\ss}e \& $\beta$-Flows, {Part} 2},
  author = {M{\"u}ller, J{\'o}zef and van der Berg, Ada and {Flow and Team} and Ho{\v{s}}ek, Jr, Eva and others},
  journal = jf # ", new series", year = 2019,
  doi = {https://doi.org/10.1000/A\_B},
  file = {Full Text:files/1/needle\: one.pdf:application/pdf;Page:files/1/page.html:text/html},
}
@misc{broken,
  title = {Never {closed},
}
@online{preprint, title = "A {"}Quoted{"} Preprint", author = "Kim, Ann", date = {2021-03-04},
  eprint = {2103.00001v2}, eprinttype = {arXiv}, file = {files/1/gone.pdf}}
""",
        encoding="utf-8",
    )
    collected = _collect(project, bib)
    names = ["Józef Müller", "Ada van der Berg", "Flow and Team", "Eva Hošek"]
    needle = {"doi": "10.1000/a_b", "title": "The DNA of Öttinger's Straße & β-Flows, Part 2", "year": 2019, "authors": names}
    preprint = {"arxiv": "2103.00001", "title": 'A "Quoted" Preprint', "year": 2021, "authors": ["Ann Kim"]}
    assert _entries(project) == [{"new": needle, "pdf": str(tmp_path / "files/1/needle: one.pdf")}, {"new": preprint}]
    (source,) = collected.sources
    assert source.counts == {"resolved": 2}
    assert [note.split(" is ")[0] for note in source.notes] == ["entry broken at line 9", 'no PDF at files/1/gone.pdf («A "Quoted" Preprint»)']


def test_greek_letters_of_a_latex_encoded_title_are_kept(project: Path, tmp_path: Path) -> None:
    bib = tmp_path / "zotero.bib"
    title = r"$\Gamma$-Convergence of $\varepsilon$-Nets: $\vartheta$, $\varphi$, $\varsigma$ and {$\Omega$} for $\sigma$"
    bib.write_text(f"@article{{greek, title = {{{title}}}, doi = {{10.1000/greek}}}}\n", encoding="utf-8")
    _collect(project, bib)
    assert _entries(project)[0]["new"]["title"] == "Γ-Convergence of ε-Nets: ϑ, φ, ς and Ω for σ"  # noqa: RUF001 - the letters under test


def test_declared_strings_are_resolved_and_an_undeclared_one_is_noted_with_its_entry(project: Path, tmp_path: Path) -> None:
    bib = tmp_path / "jabref.bib"
    bib.write_text(
        """@String{aStallman = "Stallman, R. M."}
@string{et = { and }}
@string{both = aStallman # et # "Kahle, B."}
@article{one, title = "Shared " # {Flows}, author = ASTALLMAN # et # {Kim, Ann}, month = jan # "~1", year = 2020, doi = {10.1000/one}}
@article{two, title = {More Flows}, author = both # et # aOther, year = 2021, doi = {10.1000/two}}
""",
        encoding="utf-8",
    )
    collected = _collect(project, bib)
    new = [entry["new"] for entry in _entries(project)]
    assert [(entry["title"], entry["authors"]) for entry in new] == [
        ("Shared Flows", ["R. M. Stallman", "Ann Kim"]),
        ("More Flows", ["R. M. Stallman", "B. Kahle"]),
    ]
    (note,) = collected.sources[0].notes  # none for the month
    assert "aOther" in note
    assert "two" in note


def test_a_file_field_names_its_path_in_the_second_part_or_alone(project: Path, tmp_path: Path) -> None:
    (tmp_path / "files").mkdir()
    for name in ("paper.pdf", "files/paper.pdf", "files/b: c.pdf", "files/alone.pdf"):
        (tmp_path / name).write_bytes(_pdf([name]))
    fields = [
        "paper.pdf:files/paper.pdf:application/pdf",  # Zotero, its label the name of another PDF beside the list
        r":files/b\: c.pdf:PDF",  # JabRef
        "files/alone.pdf",
        r"paper.pdf:C\:\\Users\\Ann\\paper.pdf:application/pdf",
        r":C:\Users\Ann\old.pdf:PDF",  # an older JabRef, nothing escaped
    ]
    bib = tmp_path / "refs.bib"
    entries = [f"@article{{k{n}, title = {{T{n}}}, doi = {{10.1000/{n}}}, file = {{{value}}}}}\n" for n, value in enumerate(fields)]
    bib.write_text("".join(entries), encoding="utf-8")
    collected = _collect(project, bib)
    paths = [tmp_path / "files/paper.pdf", tmp_path / "files/b: c.pdf", tmp_path / "files/alone.pdf"]
    assert [entry.get("pdf") for entry in _entries(project)] == [*map(str, paths), None, None]
    assert collected.sources[0].notes == [r"no PDF at C:\Users\Ann\paper.pdf («T3»)", r"no PDF at C:\Users\Ann\old.pdf («T4»)"]


def test_ids_join_before_titles_so_no_order_joins_works_with_different_dois(project: Path, tmp_path: Path) -> None:
    entries = [
        {"title": "Twin Flows", "authors": ["Ann Kim"], "doi": "10.1000/conference"},
        {"title": "Twin flows", "authors": ["Bo Park"], "arxiv": "1901.00001"},
        {"title": "Twin Flows", "year": 2020, "doi": "10.1000/journal", "arxiv": "1901.00001"},
    ]
    for order in itertools.permutations(entries):
        collected = _collect(project, _list(tmp_path / "simple.yaml", *order))
        works = {entry["new"]["doi"]: entry["new"]["authors"] for entry in _entries(project)}
        assert works == {"10.1000/conference": ["Ann Kim"], "10.1000/journal": ["Bo Park"]}
        assert collected.counts()["joined"] == 1


def test_a_title_joins_no_works_of_different_first_authors(project: Path, tmp_path: Path) -> None:
    names: list[dict[str, Any]] = [{}, {"authors": ["Ann Kim"]}, {"authors": ["Kim, Ann"]}, {"authors": ["Bo Park"]}]
    entries = [{"title": "Introduction", "year": 2020} | name for name in names]
    _collect(project, _list(tmp_path / "simple.yaml", *entries), answers={"introduction": []})
    assert [entry["new"]["authors"] for entry in _entries(project)] == [["Ann Kim"], ["Bo Park"]]


def test_a_chain_of_ids_reaches_a_held_work_and_a_found_id_every_entry_that_names_it(project: Path, tmp_path: Path) -> None:
    held = _project(tmp_path / "held", [{"key": HELD, "title": "Held Preprint", "doi": "10.48550/arXiv.1801.00001"}])
    journal = {"title": "Journal Title", "doi": "10.1000/journal"}
    both = {"title": "Reworded", "doi": "10.1000/journal", "arxiv": "1801.00001"}  # shows that the two before are one work
    assert _collect(held, _list(tmp_path / "simple.yaml", journal, both)).sources[0].counts == {"held": 1, "joined": 1}
    versions = [{"title": "First", "doi": "10.1000/a", "arxiv": "1901.00002"}, {"title": "Second", "doi": "10.1000/b", "arxiv": "1901.00002"}]
    simple = _list(tmp_path / "simple.yaml", *versions, {"title": "Third", "authors": ["Ann Kim"], "year": 2020})
    collected = _collect(project, simple, answers={"third": [_found("W9", "Third", 2020, doi="https://doi.org/10.1000/b")]})
    assert collected.sources[0].counts == {"resolved": 1, "joined": 2}
    assert [entry["new"]["doi"] for entry in _entries(project)] == ["10.1000/a"]


@pytest.mark.usefixtures("project")
def test_two_held_works_of_one_title_stay_two_and_the_pdf_goes_to_the_one_the_doi_names(tmp_path: Path) -> None:
    held = [{"key": "2020_Kim_Editorial", "title": "Editorial"}, {"key": "2021_Kim_Editorial", "title": "Editorial", "doi": "10.1000/ed"}]
    own = _project(tmp_path / "own", held)
    (tmp_path / "ed.pdf").write_bytes(_pdf(["Editorial"]))
    (tmp_path / "refs.bib").write_text("@article{e, title={Editorial}, doi={10.1000/ed}, file={ed.pdf}}\n", encoding="utf-8")
    assert _collect(own, tmp_path / "refs.bib").attached == 1
    assert _entries(own) == [{"key": "2021_Kim_Editorial", "pdf": str(tmp_path / "ed.pdf")}]


def test_a_zotero_item_names_the_work_of_its_id_else_every_work_of_its_title(tmp_path: Path) -> None:
    dois = {"2018_Lee_One": "10.1000/one", "2018_Lee_Two": None, "2018_Lee_Three": "10.1000/three"}
    works = store.load_project(_project(tmp_path / "own", [{"key": key, "title": "Twin Flows", "doi": doi} for key, doi in dois.items()])).works
    lee, kim = ([{"creatorType": "author", "name": name}] for name in ("Kim Lee", "Ann Kim"))
    names = [  # by item the works it names, whichever other one has the title too
        ({"title": "Twin flows", "DOI": "10.1000/one", "creators": lee}, {"2018_Lee_One"}),
        ({"title": "Twin flows", "DOI": "10.1000/new", "creators": lee}, {"2018_Lee_Two"}),
        ({"title": "Twin flows", "creators": lee}, set(dois)),
        ({"title": "Reworded", "DOI": "10.1000/three", "creators": lee}, {"2018_Lee_Three"}),
        ({"title": "Twin flows", "creators": kim}, set()),
    ]
    items = [zotero.Item(data, ()) for data, _ in names]
    assert collect.matches(works, items) == [(item, keys) for item, (_, keys) in zip(items, names, strict=True)]


def test_a_ris_file_and_a_simple_list_are_joined_by_id_and_title_and_two_dois_stay_two_works(project: Path, tmp_path: Path) -> None:
    ris = tmp_path / "list.ris"
    ris.write_text(
        "TY  - JOUR\nTI  - Graph Flows\nAU  - Kim, Ann\nAU  - Park, Bo, Jr\nPY  - 2020/05/01\nDO  - 10.1000/GRAPH\nER  - \n"
        "TY  - JOUR\nT1  - Editorial\nA1  - Kim, Ann\nY1  - 2020\nDO  - 10.1000/ed1\nER  - \n",
        encoding="utf-8",
    )
    simple = _list(
        tmp_path / "simple.yaml",
        {"title": "Graph flows.", "authors": ["Ann Kim"], "year": 2020, "arxiv": "2001.00001"},  # by title
        {"title": "Another wording", "arxiv": "arXiv:2001.00001v3"},  # by the id the entry before brought
        {"title": "Editorial", "authors": ["Ann Kim"], "year": 2021, "doi": "10.1000/ed2"},
        {"title": "Held work", "authors": ["Kim Lee"], "year": 2018},
    )
    collected = _collect(project, ris, simple)
    new = [entry["new"] for entry in _entries(project)]
    assert [entry["doi"] for entry in new] == ["10.1000/graph", "10.1000/ed1", "10.1000/ed2"]
    assert (new[0]["authors"], new[0]["year"]) == (["Ann Kim", "Bo Park"], 2020)
    assert [source.counts for source in collected.sources] == [{"resolved": 2}, {"joined": 2, "resolved": 1, "held": 1}]
    assert collected.counts() == {"read": 6, "joined": 2, "held": 1, "excluded": 0, "resolved": 3, "open": 0}


def test_a_title_counts_only_with_equal_letters_a_near_year_and_its_author_and_every_other_work_is_open(project: Path, tmp_path: Path) -> None:
    author = {"authors": ["Ann Kim"], "year": 2020}
    simple = _list(
        tmp_path / "simple.yaml",
        {"title": "Newton's Flows: a 3.5D view", **author},
        {"title": "Late Flows", **author},
        {"title": "Common Flows", **author},
        {"title": "Unknown Flows", **author},
        {"title": "Undated Flows", "authors": ["Ann Kim"]},
        {"title": "The held work, retitled", **author},
    )
    curly = "Newton\N{RIGHT SINGLE QUOTATION MARK}s flows - A 3.5D View"
    answers = {
        "newtons flows a 3.5d view": [_found("W8", "Newton's Flows", 2020), _found("W9", curly, 2021)],
        "late flows": [_found("W7", "Late Flows", 2022)],
        "common flows": [_found("W6", "Common Flows", 2020, author="Bo Park")],
        "unknown flows": [],
        "undated flows": [],
        "the held work retitled": [_found("W1", "The Held Work, Retitled", 2019)],  # the id the project holds
    }
    collected = _collect(project, simple, answers=answers)
    assert [entry["new"].get("openalex") for entry in _entries(project)] == ["W9", None, None, None]
    assert collected.sources[0].counts == {"resolved": 1, "open": 4, "held": 1}
    reasons = {entry.title: collect._reason(entry) for entry in collected.open}
    assert "year 2022 (W7)" in reasons["Late Flows"]
    assert "without Ann Kim among its authors (W6)" in reasons["Common Flows"]
    assert reasons["Unknown Flows"] == "OpenAlex has no work of this title"
    assert "not in collect.yaml: no year" in reasons["Undated Flows"]
    assert all(title in collected.path.read_text(encoding="utf-8") for title in reasons)


def test_the_first_authors_surname_is_a_whole_word_of_an_author_or_the_work_stays_open(project: Path, tmp_path: Path) -> None:
    names = {  # by title the author the list gives and the one OpenAlex gives
        "Part Flows": ("Ann Lee", "Bo Leeman"),
        "Bare Flows": ("Ann Kim", ""),
        "Foreign Flows": ("Юлия Петрова", "Ann Kim"),
        "Native Flows": ("Юлия Петрова", "ПЕТРОВА Ю."),
        "Folded Flows": ("Eva Hošek", "HOSEK Eva"),
        "Free Flows": ("", "Ann Kim"),
    }
    entries = [{"title": title, "year": 2020} | ({"authors": [given]} if given else {}) for title, (given, _) in names.items()]
    answers = {title.lower(): [_found(f"W{n}", title, 2020, author=found)] for n, (title, (_, found)) in enumerate(names.items(), start=20)}
    collected = _collect(project, _list(tmp_path / "simple.yaml", *entries), answers=answers)
    assert {entry["new"]["title"] for entry in _entries(project) if "openalex" in entry["new"]} == {"Native Flows", "Folded Flows", "Free Flows"}
    assert [(entry.title, entry.reason.split()[-1]) for entry in collected.open] == [
        ("Part Flows", "(W20)"),
        ("Bare Flows", "(W21)"),
        ("Foreign Flows", "(W22)"),
    ]


def test_another_project_gives_its_works_but_the_excluded_with_their_filed_pdfs(project: Path, tmp_path: Path) -> None:
    works = [
        {"key": "2018_Lee_Filed", "title": "Filed", "doi": "10.1000/filed", "pdf": "2018_Lee_Filed.pdf"},
        {"key": "2018_Lee_Missing", "title": "Missing", "openalex": "W3", "pdf": "2018_Lee_Missing.pdf"},
        {"key": "2018_Lee_Out", "title": "Out", "openalex": "W4"},
    ]
    other = _project(tmp_path / "other", works)
    (other / "pdfs/01_C").mkdir(parents=True)
    (other / "pdfs/01_C/2018_Lee_Filed.pdf").write_bytes(_pdf(["Filed"]))
    exclusion = tmp_path / "exclude.yaml"
    exclusion.write_text("exclude: [2018_Lee_Out]\n", encoding="utf-8")
    update.store_files(other, tmp_path / "cache", [exclusion], env={}, transport=FakeApi({}))
    filed = next((other / "pdfs").rglob("*.pdf"))
    before = {path: path.read_bytes() for path in other.rglob("*") if path.is_file()}
    collected = _collect(project, other)
    base = {"year": 2018, "authors": ["Kim Lee"]}
    assert _entries(project) == [
        {"new": {"doi": "10.1000/filed", "title": "Filed", **base}, "pdf": str(filed)},
        {"new": {"openalex": "W3", "title": "Missing", **base}},
    ]
    assert collected.sources[0].notes == ["the PDF 2018_Lee_Missing.pdf is missing"]
    assert {path: path.read_bytes() for path in other.rglob("*") if path.is_file()} == before


def test_a_candidate_the_project_excluded_is_left_out(project: Path, tmp_path: Path) -> None:
    discovery = schema.Discovery(run="r1", route="seed")
    candidates.record(project, candidates.load(project, ()), schema.Candidate(id="W5", doi="10.1000/no", title="Ruled Out", discoveries=[discovery]))
    exclusion = tmp_path / "exclude.yaml"
    exclusion.write_text("exclude: [W5]\n", encoding="utf-8")
    update.store_files(project, tmp_path / "cache", [exclusion], env={}, transport=FakeApi({}))
    collected = _collect(project, _list(tmp_path / "simple.yaml", {"title": "Ruled out", "doi": "10.1000/no"}))
    assert (collected.sources[0].counts, _entries(project), collected.commands) == ({"excluded": 1}, [], ())


def test_the_setting_serves_a_call_without_sources_and_the_update_file_passes_store(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "mine"
    (folder / "deep").mkdir(parents=True)
    for name in ("named", "loose", "held"):
        (folder / f"deep/{name}.pdf").write_bytes(_pdf([f"Named Flows by Ann Kim {name}"]))
    (folder / "refs.bib").write_text(
        "@article{a, title={Named Flows}, author={Kim, Ann and others}, year=2020, file={deep/named.pdf}}\n"
        "@article{b, title={Held Work}, doi={10.1000/held}, file={deep/held.pdf}}\n",
        encoding="utf-8",
    )
    (tmp_path / "refs.docx").write_bytes(b"PK")
    settings = schema.ProjectSettings.model_validate(SETTINGS | {"literature": ["../mine", str(tmp_path / "refs.docx"), "../nowhere"]})
    store.write_record(project / "records/project.yaml", settings)
    api = FakeApi({_search("named flows"): {"results": []}})
    monkeypatch.setattr(collect.collect, "__kwdefaults__", {**(collect.collect.__kwdefaults__ or {}), "transport": api})
    assert cli.main(["collect", "--project", str(project), "--cache", str(tmp_path / "cache")]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert printed[:7] == ["read: 2", "joined: 0", "held: 1", "excluded: 0", "resolved: 0", "open: 1", "PDFs for works held without one: 1"]
    assert printed[7] == "PDFs for import: 1"
    assert any(line.startswith(f"{tmp_path / 'refs.docx'}: not readable: write its works as a .yaml list") for line in printed)
    assert any(line.startswith(f"{tmp_path / 'nowhere'}: not readable: no such") for line in printed)
    assert printed[-1].endswith(f" {tmp_path / 'cache'} {folder}")  # the import names the folder, the report its PDFs
    report = (project / "records/reports/collect.md").read_text(encoding="utf-8")
    assert [name for name in ("held", "loose", "named") if f"{folder / 'deep' / name}.pdf" in report.partition("## PDFs")[2]] == ["loose"]
    assert "its author list ends in «and others»" in report
    stored = update.store_files(project, tmp_path / "cache", [project / "records/reports/collect.yaml"], env={}, transport=FakeApi({}))
    assert [line.split(":")[0] for line in stored.lines] == [f"stored {HELD}", "new 2020_Kim_Named_Flows (unidentified)"]
    assert store.load_project(project).works[HELD].metadata.pdf is not None  # by its entry, whatever its text says
    assert any(HELD in warning for warning in stored.warnings)  # the title is not on its first pages
    again = _collect(project)
    assert (again.sources[1].counts, _entries(project), again.attached, len(again.pdfs)) == ({"held": 2}, [], 0, 1)
    assert not _collect(project, folder / "refs.bib").commands


def test_a_pdf_of_several_works_goes_with_the_first_and_store_takes_the_file(project: Path, tmp_path: Path) -> None:
    for name in ("a.pdf", "copy.pdf"):
        (tmp_path / name).write_bytes(_pdf(["Proceedings by Ann Kim"]))
    entry = "@article{{{0}, title={{{0} Flows}}, author={{Kim, Ann}}, year=2020, file={{{1}}}}}\n"
    bib = tmp_path / "refs.bib"
    bib.write_text(entry.format("First", "a.pdf") + entry.format("Second", "copy.pdf"), encoding="utf-8")
    collected = _collect(project, bib, answers={"first flows": [], "second flows": []})
    assert [entry.get("pdf") for entry in _entries(project)] == [str(tmp_path / "a.pdf"), None]
    (note,) = collected.sources[0].notes
    assert all(name in note for name in ("copy.pdf", "First Flows", "Second Flows"))
    stored = update.store_files(project, tmp_path / "cache", [project / "records/reports/collect.yaml"], env={}, transport=FakeApi({}))
    assert len(stored.lines) == 2
    bib.write_text(entry.format("Third", "copy.pdf"), encoding="utf-8")  # the project holds the PDF now
    collected = _collect(project, bib, answers={"third flows": []})
    assert ["pdf" in entry for entry in _entries(project)] == [False]
    assert "First Flows" in collected.sources[0].notes[0]


def test_a_failed_answer_ends_the_call_without_a_file_and_is_asked_again(project: Path, tmp_path: Path) -> None:
    simple = _list(tmp_path / "simple.yaml", {"title": "Open Flows", "authors": ["Ann Kim"], "year": 2020})
    with pytest.raises(http.SourceError, match="without a results list"):
        collect.collect(project, [simple], tmp_path / "cache", env={}, transport=FakeApi({_search("open flows"): {"error": "busy"}}))
    assert not (project / "records/reports/collect.yaml").exists()
    assert _collect(project, simple, answers={"open flows": [_found("W2", "Open Flows", 2020)]}).counts()["resolved"] == 1


def test_a_call_without_any_source_is_refused(project: Path) -> None:
    with pytest.raises(ValueError, match=r"`literature` in records/project\.yaml names none"):
        _collect(project)
