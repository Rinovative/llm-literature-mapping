"""Tests of the `.bib` of a build and of `bib-subset`: entry types, values, bytes, cited keys and the subset file.

Responsibilities:
  - Check that each publication type gives its entry type with the container in its field (an OpenAlex proceedings
    container before the book types), that an unsupported or ambiguous type gives `@misc` and is listed with its
    provider type, and that an entry missing a required field falls back to `@misc` with every value and is listed
    with its intended type and missing fields
  - Check the author field (the bibliography's names as `Family, Given`, one without given part braced; display names,
    braced when they hold «and»), the one-pass escaping with UTF-8 kept, the bare DOI and the page range with any
    dash written `--`, and that the same works give the same bytes in key order
  - Check the cited keys of a BibTeX and a biblatex `.aux`, a `.tex` with its spaced and unbraced includes and a key
    list, the refusal of a wildcard before anything is written, the subset of `bib-subset` with an unknown key (exit
    1, the known entry written), and that a second subset of the name replaces the first, whose changes by hand are kept
    under another name

Design principles:
  - Works are validated records built here, the full `.bib` is rendered by the writer under test, and the project of
    the subset is a folder with a `project.yaml`, on a local file system by the test's mount table

This module does NOT:
  - Test the build's lock and publication of the `.bib` or the check report's section (test_outputs_build,
    test_outputs_report)
"""

import datetime as dt
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map import cli
from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.common import common_paths as paths
from literature_evidence_map.outputs import outputs_bib as bib
from literature_evidence_map.outputs import outputs_bib_subset as bib_subset
from literature_evidence_map.outputs import outputs_citations as citations
from literature_evidence_map.project import project_keys as keys
from literature_evidence_map.project import project_schema as schema

KEY, OTHER = "2020_Doe_Flow", "nd_Roe_Haze"
NOW = dt.datetime(2026, 12, 19, 14, 5, tzinfo=dt.UTC)


def _work(key: str = KEY, publication: dict[str, Any] | None = None, **metadata: object) -> schema.Work:
    """Return a work by Jane Doe from 2020 with the given publication data and metadata fields."""
    fields = {"title": "Flow of Pixels", "citation_label": "Doe (2020)", "authors": ["Jane Doe"], "year": 2020, "publication": publication}
    record = {"key": key, "legacy_id": key[:4], "metadata": fields | metadata, "classification": {"core": False}, "display": {"title": "Flow"}}
    return schema.Work.model_validate(record)


def _text(*works: schema.Work) -> str:
    return bib.render({work.key: work for work in works}, "en")[0].decode("utf-8")


@pytest.mark.parametrize(
    ("publication", "entry", "field"),
    [
        ({"providers": ["crossref"], "type": "journal-article", "container": "J"}, "article", "journal = {J}"),
        ({"providers": ["openalex"], "type": "article", "container": "J", "container_kind": "journal"}, "article", "journal = {J}"),
        ({"providers": ["crossref"], "type": "proceedings-article", "container": "P"}, "inproceedings", "booktitle = {P}"),
        ({"providers": ["openalex"], "type": "article", "container": "P", "container_kind": "proceedings"}, "inproceedings", "booktitle = {P}"),
        ({"providers": ["openalex"], "type": "book-chapter", "container": "P", "container_kind": "proceedings"}, "inproceedings", "booktitle = {P}"),
        ({"providers": ["crossref"], "type": "proceedings", "publisher": "Pub"}, "proceedings", "publisher = {Pub}"),
        ({"providers": ["crossref"], "type": "book", "publisher": "Pub"}, "book", "publisher = {Pub}"),
        ({"providers": ["openalex"], "type": "book", "publisher": "Pub"}, "book", "publisher = {Pub}"),
        ({"providers": ["crossref", "openalex"], "type": "monograph", "publisher": "Pub"}, "book", "publisher = {Pub}"),
        ({"providers": ["openalex"], "type": "book-chapter", "container": "B", "publisher": "Pub"}, "incollection", "booktitle = {B}"),
        ({"providers": ["crossref"], "type": "dissertation", "container": "U"}, "misc", "howpublished = {U}"),
        ({"providers": ["openalex"], "type": "article", "container": "arXiv", "container_kind": "repository"}, "misc", "howpublished = {arXiv}"),
    ],
)
def test_each_publication_type_gives_its_entry_type(publication: dict[str, Any], entry: str, field: str) -> None:
    data, diagnostics = bib.render({KEY: _work(publication=publication)}, "en")
    text = data.decode("utf-8")
    assert f"\n@{entry}{{{KEY},\n" in text
    assert f"\n  {field}" in text
    assert diagnostics.fallbacks == (((KEY, publication["type"], ()),) if entry == "misc" else ())  # an unsupported type with no fields


def test_an_entry_missing_a_required_field_falls_back_to_misc_and_is_listed() -> None:
    chapter = _work(publication={"providers": ["crossref"], "type": "book-chapter", "container": "Book", "volume": "2"})
    undated = _work(OTHER, {"providers": ["openalex"], "type": "article", "container": "J", "container_kind": "journal"}, year=None)
    data, diagnostics = bib.render({OTHER: undated, KEY: chapter, "2021_Poe_Sand": _work("2021_Poe_Sand")}, "en")
    text = data.decode("utf-8")
    assert f"@misc{{{KEY},\n  author = {{Jane Doe}},\n  title = {{{{Flow of Pixels}}}},\n  howpublished = {{Book}},\n  year = {{2020}},\n" in text
    assert "  volume = {2}\n}" in text
    assert f"@misc{{{OTHER},\n" in text
    assert diagnostics.fallbacks == ((KEY, "incollection", ("publisher",)), (OTHER, "article", ("year",)))
    assert (diagnostics.without_publication, diagnostics.openalex_only) == (("2021_Poe_Sand",), (OTHER,))


def test_authors_are_family_given_from_the_bibliography_and_display_names_otherwise() -> None:
    families = [("van der Berg", "Jan"), ("García Márquez", "Ana"), ("OpenAI", None)]
    names = [{"family": family, "given": given} for family, given in families]
    byline = {"status": "unverified", "source": {"artifact": "pdf", "ref": f"{KEY}.pdf"}}
    structured = _work(
        authors=["Jan van der Berg", "Ana García Márquez", "OpenAI"],
        citation_label=keys.citation_label([family for family, _ in families], 2020),
        pdf={"name": f"{KEY}.pdf"},
        bibliography={"version": "other", "names": names, "byline": byline},
    )
    assert "  author = {van der Berg, Jan and García Márquez, Ana and {OpenAI}},\n" in _text(structured)
    unsplit = _work(authors=["Jane Doe", "Research and Development Group"])
    assert "  author = {Jane Doe and {Research and Development Group}},\n" in _text(unsplit)


def test_text_is_escaped_in_one_pass_and_utf8_is_kept() -> None:
    title = "Ünïcode  flow & 50% {x}_y$ #1 ~ ^ \\ok"
    work = _work(title=title, publication={"providers": ["crossref"], "type": "journal-article", "container": "A & B"})
    data = bib.render({KEY: work}, "en")[0]
    escaped = r"Ünïcode flow \& 50\% \textbraceleft{}x\textbraceright{}\_y\$ \#1 \textasciitilde{} \textasciicircum{} \textbackslash{}ok"
    assert f"  title = {{{{{escaped}}}}},\n".encode() in data
    assert b"  journal = {A \\& B},\n" in data


def test_the_doi_is_bare_and_a_page_range_takes_the_range_dash() -> None:
    numbering = {"volume": "3", "issue": "2", "pages": "10-20", "article_number": "e7"}
    publication = {"providers": ["crossref"], "type": "journal-article", "container": "J", **numbering}
    work = _work(doi="https://doi.org/10.1000/ABC_1", publication=publication)
    assert _text(work).endswith(
        f"@comment{{{KEY}: from the database, not checked against the PDF}}\n@article{{{KEY},\n  author = {{Jane Doe}},\n"
        "  title = {{Flow of Pixels}},\n  journal = {J},\n  year = {2020},\n  volume = {3},\n  number = {2},\n  pages = {10--20},\n"
        "  eid = {e7},\n  doi = {10.1000/abc_1}\n}\n"
    )
    for pages in ("10--20", "10\N{EN DASH}20", "10\N{EM DASH}20"):
        assert "  pages = {10--20},\n" in _text(_work(publication={**publication, "pages": pages}))
    assert "  pages = {7},\n" in _text(_work(publication={**publication, "pages": "7"}))


def test_the_same_works_give_the_same_bytes_in_key_order() -> None:
    works = {OTHER: _work(OTHER, year=None), KEY: _work()}
    first, second = bib.render(works, "de")[0], bib.render(dict(reversed(works.items())), "de")[0]
    assert first == second
    text = first.decode("utf-8")
    assert text.startswith(f"{bib.HEADER}\n\n@comment{{{KEY}: aus der Datenbank, nicht gegen das PDF geprüft}}\n")
    assert text.index(f"@misc{{{KEY},") < text.index(f"@misc{{{OTHER},")
    assert "\r" not in text
    assert text.endswith("}\n")


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"main.aux": "\\citation{a,b}\n\\@input{chap.aux}\n\\bibdata{refs}\n", "chap.aux": "\\citation{c}\n\\citation{a}\n"}, ["a", "b", "c", "a"]),
        ({"main.aux": "\\abx@aux@cite{0}{a}\n\\abx@aux@segm{0}{0}{a}\n\\abx@aux@cite{b}\n"}, ["a", "b"]),
        (
            {
                "main.tex": "\\cite{a}\n\\parencite*[see][p.~3]{b, c}\n% \\cite{hidden}\n50\\% \\textcite{d}\n\\input{part}\n\\includegraphics{x}\n",
                "part.tex": "\\nocite{e}\n",
            },
            ["a", "b", "c", "d", "e"],
        ),
        ({"main.tex": "\\include {methods}\n\\input results\n", "methods.tex": "\\cite{a}\n", "results.tex": "\\cite{b}\n"}, ["a", "b"]),
        ({"main.txt": "a, b\nc"}, ["a", "b", "c"]),
    ],
)
def test_cited_keys_are_read_from_aux_tex_and_lists(tmp_path: Path, files: dict[str, str], expected: list[str]) -> None:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert citations.read_keys(tmp_path / next(iter(files))) == expected


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a project folder on a local file system by the test's mount table, and its full `.bib` beside it."""
    folder = tmp_path / "project"
    (folder / paths.RECORDS).mkdir(parents=True)
    (folder / paths.PROJECT_FILE).write_text("", encoding="utf-8")
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(locks, "MOUNTS", mounts)
    (tmp_path / "demo.bib").write_bytes(bib.render({KEY: _work(), OTHER: _work(OTHER, year=None)}, "en")[0])
    return folder


@pytest.mark.parametrize(("name", "text"), [("paper.tex", "\\nocite{*}\n"), ("paper.aux", "\\abx@aux@nociteall\n"), ("paper.aux", "\\citation{*}\n")])
def test_a_wildcard_is_refused_before_anything_is_written(project: Path, name: str, text: str) -> None:
    (project.parent / name).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="wildcard"):
        bib_subset.write_subset(project, project.parent / "demo.bib", project.parent / name, now=NOW)
    assert not (project / "outputs").exists()


def test_bib_subset_writes_the_known_entries_and_exits_1_on_an_unknown_key(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project.parent / "paper.txt").write_text(f"{KEY} missing_key {KEY}", encoding="utf-8")
    assert cli.main(["bib-subset", "--project", str(project), str(project.parent / "demo.bib"), str(project.parent / "paper.txt")]) == 1
    (written,) = (project / "outputs").iterdir()
    assert written.name == "demo-paper-cited.bib"
    text = written.read_text(encoding="utf-8")
    assert text == f"{bib.HEADER}\n\n{_text(_work()).split(chr(10) * 2)[1]}"
    assert OTHER not in text
    assert capsys.readouterr().err.endswith("(1): missing_key\n")


def test_a_second_subset_replaces_the_first_and_keeps_one_changed_by_hand(project: Path) -> None:
    full, cited = project.parent / "demo.bib", project.parent / "paper.txt"
    cited.write_text(KEY, encoding="utf-8")
    path, unknown, kept = bib_subset.write_subset(project, full, cited, now=NOW)
    assert (path.name, unknown, kept) == ("demo-paper-cited.bib", (), None)
    cited.write_text(OTHER, encoding="utf-8")
    assert bib_subset.write_subset(project, full, cited, now=NOW) == (path, (), None)
    assert OTHER in path.read_text(encoding="utf-8")
    path.write_bytes(b"edited")
    _, _, kept = bib_subset.write_subset(project, full, cited, now=NOW)
    assert kept == path.with_name("demo-paper-cited_edited_2026-12-19_1405.bib")
    assert kept.read_bytes() == b"edited"
    assert OTHER in path.read_text(encoding="utf-8")
