"""Tests of the `store` command's update of a project on a tiny synthetic project with a fake transport and no network request.

Responsibilities:
  - Check the update of existing works: a given section replaced, a section not given unchanged, a quote with page
    verified, a quote the PDF does not hold unverified, and a quote of a work without PDF `no_text`
  - Check that a page is a hint: a quote on another page verified there, a page outside the document no refusal and no
    hint; a quote on a PDF without usable text `no_text` before its length is judged
  - Check that a replaced section drops the stored checks and alternatives of its paths and keeps the others
  - Check that a stored classification moves the work's PDF into its cluster folder, where a later quote is checked
  - Check a given place (statement and relation quote) kept, `page <n>` without one, further passages located and
    counted in the given order (an unfound one `unverified` with its place), and a further passage without quote and a
    blank place refused
  - Check a new work by DOI and by OpenAlex id (metadata as OpenAlex gives it, key and PDF name from that record, the
    given PDF filed with its sha256, its publication data from Crossref with the agreeing OpenAlex supplement, the
    found OpenAlex answer reused), one whose publication lookup times out (stored without publication data, with a
    warning), a new work no provider resolves (stored with title and year, unidentified) and one without title or
    without author refused
  - Check a PDF given with the key of a work without PDF (filed under `<key>.pdf` with its sha256, a statement located
    in it), its refusal for a work with a PDF, and the title warning the command prints for a PDF whose title is not on
    its first pages (none when it is)
  - Check that a given PDF is staged at the project's write slot and linked from there (no PDF and no slot file after a
    failed publication) and that a second PDF whose bytes changed after planning refuses the call before the first PDF
    or any record is written
  - Check that a foreign entry where a stored PDF moves to or where a new PDF is written refuses the call naming that
    path before any PDF, record or exclusion is written, and that the same call files both once the place is free
  - Check the ids of relations and implementations allocated next to the stored ones, a quote without page found on
    its page, and the refusal of a reference to an unknown work, a cluster outside the project's list, an unknown key
    of an entry, a display or an implementation and a given locator status, each reason listed and every record left
    unchanged; and the refusal of two new works with one PDF, of a given file that is no PDF and of a YAML syntax error
  - Check the exclusion of a candidate id and a work key through the command line
  - Check the `slide` section: its statements located like the others, footnote and figures stored as given (captions
    unchecked), a given slide replacing the stored one whole, `slide: null` removing it, and a fourth figure group refused

Design principles:
  - The project folder is written by `write_record` from small dictionaries and the PDFs are built in the test, so no
    fixture file and no real content is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the quote check, the key rule, the lookups' parsing or the store's validators themselves (their own tests)
"""

import hashlib
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from llm_literature_mapping import cli, common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_pdfs as pdfs
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.project import project_update as update

ALPHA, BETA = "2020_Smith_Diffusion_models", "2019_Lee_Graph_networks"
QUOTE = "The graph network predicts denoised image samples accurately"
NOWHERE = "a sentence the paper never prints anywhere"
FURTHER = "image samples accurately in every test case"  # a second passage of page 2
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
TAXONOMY = ("guiding_questions", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "edges/1"}}
NEW_DOI = "https://api.openalex.org/works/doi:10.1000/new"
NEW_ID = "https://api.openalex.org/works/W5"
NEW_CROSSREF = "https://api.crossref.org/works/10.1000/new"


def _pdf(page_texts: list[str]) -> bytes:
    """Build a PDF with one Helvetica line per page."""
    count = len(page_texts)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    font = "<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 300] /Contents {3 + count + i} 0 R /Resources {font} >>".encode() for i in range(count)
    )
    for content in page_texts:
        stream = f"BT /F1 10 Tf 20 150 Td ({content}) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


class FakeApi:
    """Answer each URL, the API key removed, from a dictionary, 404 for any other, and record every URL as sent."""

    def __init__(self, answers: dict[str, Any]) -> None:
        """Keep the answers by URL without the key."""
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL as sent and answer it."""
        self.calls.append(url)
        answer = self.answers.get(re.sub(r"[?&]api_key=[^&]*$", "", url))
        return (404, b"not found") if answer is None else (200, json.dumps(answer).encode())


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project with Alpha (a PDF, a claim, a display description and relation r3) and Beta (no PDF), and a cache folder beside it."""
    folder = tmp_path / "project"
    for name in ("records/taxonomy", "records/works", "records/resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    store.write_record(folder / "records" / "taxonomy" / "topic_clusters.yaml", [schema.TopicCluster(key="c1", label="Cluster one", short="C1")])
    data = _pdf(["Diffusion models by A. Smith", f"{QUOTE} in every test case."])
    (folder / "pdfs" / f"{ALPHA}.pdf").write_bytes(data)
    pdf = {"name": f"{ALPHA}.pdf", "sha256": hashlib.sha256(data).hexdigest()}
    alpha = {
        "key": ALPHA,
        "legacy_id": ALPHA,
        "metadata": {"title": "Diffusion models", "citation_label": "Smith (2020)", "pdf": pdf},
        "classification": {"core": True},
        "display": {"title": "Diffusion models", "description": "kept"},
        "claims": {"use": {"text": "old", "locator": UNVERIFIED}},
        "relations": [{"id": "r3", "role": "cites", "target": BETA, "detail": "d", "citing": UNVERIFIED}],
    }
    beta = {"key": BETA, "legacy_id": BETA, "metadata": {"title": "Graph networks", "citation_label": "Lee (2019)"}, "classification": {"core": True}}
    for work in (alpha, beta | {"display": {"title": "Graph networks"}}):
        store.write_record(folder / "records" / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    return folder


def _file(project: Path, data: dict[str, Any], name: str = "update.yaml") -> Path:
    path = project.parent / name
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _store(project: Path, data: dict[str, Any], answers: dict[str, Any] | None = None) -> update.Stored:
    return update.store_files(project, project.parent / "cache", [_file(project, data)], env={}, transport=FakeApi(answers or {}))


def _records(project: Path) -> dict[str, bytes]:
    """Return every file of the project but the lock file (`records/.lock`), which a writer creates once."""
    files = [path for path in project.rglob("*") if path.is_file() and not path.name.startswith(".")]
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in files}


def test_a_given_section_replaces_the_stored_one_and_each_quote_gets_its_status(project: Path) -> None:
    before = store.load_project(project).works[ALPHA]
    claims = {"result": {"text": "accurate", "quote": QUOTE, "page": 2}, "limit": {"text": "none", "quote": NOWHERE}}
    stored = _store(project, {"works": [{"key": ALPHA, "claims": claims}, {"key": BETA, "claims": {"result": {"text": "t", "quote": QUOTE}}}]})
    works = store.load_project(project).works
    alpha, beta = works[ALPHA].claims, works[BETA].claims
    assert alpha.result is not None
    assert alpha.limit is not None
    assert beta.result is not None
    assert (alpha.result.locator.status, alpha.result.locator.page, alpha.result.locator.source.ref) == ("verified", 2, f"{ALPHA}.pdf")
    assert alpha.limit.locator.status == "unverified"
    assert alpha.use is None  # the section is replaced whole
    assert works[ALPHA].display == before.display  # a section not given stays
    assert beta.result.locator.status == "no_text"
    assert stored.lines == (f"stored {ALPHA}", f"stored {BETA}")
    assert stored.statuses == {"no_text": 1, "unverified": 1, "verified": 1}


def test_a_stored_classification_moves_the_pdf_into_its_cluster_folder_where_the_quote_check_finds_it(project: Path) -> None:
    _store(project, {"works": [{"key": ALPHA, "classification": {"core": True, "contribution": "procedure", "cluster": "c1"}}]})
    assert pdfs.pdf_files(project) == {f"{ALPHA}.pdf": project / "pdfs" / "01_C1" / f"{ALPHA}.pdf"}
    assert sorted(path.name for path in (project / "pdfs").iterdir()) == ["01_C1"]
    _store(project, {"works": [{"key": ALPHA, "claims": {"result": {"text": "t", "quote": QUOTE, "page": 2}}}]})
    result = store.load_project(project).works[ALPHA].claims.result
    assert result is not None
    assert result.locator.status == "verified"  # the page texts read from the PDF in its folder (`extraction_inputs.pdf_pages`)


def test_a_page_is_a_hint_and_one_outside_the_document_counts_as_none(project: Path) -> None:
    claims = {
        "result": {"text": "t", "quote": QUOTE, "page": 1},  # the quote stands on page 2
        "limit": {"text": "t", "quote": QUOTE, "page": 5},  # the PDF has two pages
        "use": {"text": "t", "quote": NOWHERE, "page": 1},
        "setup": {"text": "t", "quote": NOWHERE, "page": 5},
    }
    _store(project, {"works": [{"key": ALPHA, "claims": claims}]})
    stored = store.load_project(project).works[ALPHA].claims
    located = {name: (getattr(stored, name).locator.status, getattr(stored, name).locator.page) for name in claims}
    assert located == {"result": ("verified", 2), "limit": ("verified", 2), "use": ("unverified", 1), "setup": ("unverified", None)}


def test_a_quote_on_a_pdf_without_usable_text_is_no_text_whatever_its_length(project: Path) -> None:
    (project.parent / "scan.pdf").write_bytes(_pdf([" "]))
    new = {"title": "Scanned Diffusion Survey", "year": 2001, "authors": ["Bo Park"]}
    stored = _store(project, {"works": [{"new": new, "pdf": "scan.pdf", "claims": {"result": {"text": "t", "quote": "short"}}}]})
    assert stored.statuses == {"no_text": 1}


def test_a_replaced_section_drops_the_checks_and_alternatives_of_its_paths_and_keeps_the_others(project: Path) -> None:
    binding = {"pdf_sha256": "a" * 64, "pages_sha256": "b" * 64, "extractor": "text"}
    check = {"outcome": "confirmed", "digest": "c" * 64, "evidence": binding, "worker": "w", "checker": "c", "run": "r1"}
    checks = [check | {"field": "claims.use.text"}, check | {"field": "display.description"}]
    alternatives = [{"field": "relations[r3].detail", "value": "other", "source": {"artifact": "agent", "ref": "a"}}]
    alpha = store.load_project(project).works[ALPHA].model_dump(mode="json") | {"checks": checks, "alternatives": alternatives}
    store.write_record(project / "records" / "works" / f"{ALPHA}.yaml", schema.Work.model_validate(alpha))
    _store(project, {"works": [{"key": ALPHA, "claims": {"result": {"text": "t"}}, "relations": []}]})  # the paths of both resolve no more
    work = store.load_project(project).works[ALPHA]
    assert ([check.field for check in work.checks], work.alternatives) == (["display.description"], [])


@pytest.mark.parametrize("new", [{"doi": "10.1000/new"}, {"openalex": "W5"}], ids=["doi", "openalex-id"])
def test_a_new_work_by_doi_or_openalex_id_takes_the_provider_metadata_its_key_and_files_its_pdf(project: Path, new: dict[str, str]) -> None:
    data = _pdf(["Image Synthesis with Graph Networks by Ann Kim", f"{QUOTE}."])
    (project.parent / "kim.pdf").write_bytes(data)
    answer = {
        "id": "https://openalex.org/W5",
        "doi": "https://doi.org/10.1000/NEW",
        "title": "Image Synthesis with Graph Networks",
        "publication_year": 2022,
        "authorships": [{"author": {"display_name": "Ann Kim"}}],
        "type": "article",
        "primary_location": {"source": {"display_name": "J. Flow", "type": "journal", "host_organization_name": "Flow Press"}},
    }
    registered = {"message": {"DOI": "10.1000/new", "type": "journal-article", "container-title": ["J. Flow"], "volume": "5"}}
    entry = {"new": new, "pdf": "kim.pdf", "claims": {"result": {"text": "t", "quote": QUOTE, "page": 2}}}
    api = FakeApi({NEW_DOI: answer, NEW_ID: answer, NEW_CROSSREF: registered})
    stored = update.store_files(project, project.parent / "cache", [_file(project, {"works": [entry]})], env={}, transport=api)
    key = "2022_Kim_Image_Synthesis"
    work = store.load_project(project).works[key]
    assert work.metadata.publication == schema.Publication(
        providers=["crossref", "openalex"], type="journal-article", container="J. Flow", container_kind="journal", volume="5", publisher="Flow Press"
    )
    assert sum(call.startswith("https://api.openalex.org") for call in api.calls) == 1  # the found answer is reused
    assert stored.warnings == ()
    assert (work.metadata.title, work.metadata.authors, work.metadata.year, work.metadata.doi) == (answer["title"], ["Ann Kim"], 2022, "10.1000/new")
    assert work.metadata.identified_from == schema.SourceRef(artifact="openalex", ref="W5")
    assert work.metadata.pdf is not None
    assert work.metadata.pdf.sha256 == hashlib.sha256(data).hexdigest()
    assert (project / "pdfs" / work.metadata.pdf.name).read_bytes() == data
    assert work.claims.result is not None
    assert work.claims.result.locator.status == "verified"
    assert stored.lines == (f"new {key} (identified from openalex)",)


def test_a_new_work_whose_publication_lookup_times_out_is_stored_without_it_and_with_a_warning(project: Path) -> None:
    answer = {"id": "https://openalex.org/W5", "doi": "https://doi.org/10.1000/new", "title": "Image Synthesis with Graph Networks"}
    api = FakeApi({NEW_DOI: answer | {"publication_year": 2022, "authorships": [{"author": {"display_name": "Ann Kim"}}]}})

    def timing_out(url: str) -> tuple[int, bytes]:
        if url == NEW_CROSSREF:  # identification answers from OpenAlex; only the publication lookup asks Crossref
            raise TimeoutError(url)
        return api(url)

    path = _file(project, {"works": [{"new": {"doi": "10.1000/new"}}]})
    stored = update.store_files(project, project.parent / "cache", [path], env={}, transport=timing_out)
    key = "2022_Kim_Image_Synthesis"
    assert stored.lines == (f"new {key} (identified from openalex)",)
    assert store.load_project(project).works[key].metadata.publication is None
    (warning,) = stored.warnings
    assert warning.startswith(f"{key}: no publication data, the lookup failed: ")
    assert "TimeoutError" in warning


def test_a_pdf_given_with_the_key_of_a_work_without_pdf_is_attached_and_one_with_a_pdf_refused(project: Path) -> None:
    data = _pdf(["Graph networks by J. Lee", f"{QUOTE}."])
    (project.parent / "lee.pdf").write_bytes(data)
    before = _records(project)
    with pytest.raises(ValueError, match=f"work {ALPHA} holds the PDF {ALPHA}.pdf"):
        _store(project, {"works": [{"key": ALPHA, "pdf": "lee.pdf"}]})
    assert _records(project) == before
    stored = _store(project, {"works": [{"key": BETA, "pdf": "lee.pdf", "claims": {"result": {"text": "t", "quote": QUOTE}}}]})
    work = store.load_project(project).works[BETA]
    assert work.metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(data).hexdigest())
    assert (project / "pdfs" / f"{BETA}.pdf").read_bytes() == data
    assert work.claims.result is not None
    locator = work.claims.result.locator
    assert (locator.status, locator.page, locator.source.ref) == ("verified", 2, f"{BETA}.pdf")
    assert (stored.lines, stored.warnings) == ((f"stored {BETA}",), ())


def test_a_failed_publication_of_a_pdf_leaves_neither_the_pdf_nor_the_slot_file(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (project.parent / "lee.pdf").write_bytes(_pdf(["Graph networks by J. Lee", f"{QUOTE}."]))
    before = _records(project)

    link = os.link
    sources: list[Path] = []

    def failing(source: str, target: str | Path) -> None:
        if Path(target).parent == project / "pdfs":  # the cache and the records link as usual
            sources.append(Path(source))
            msg = f"cannot link {source} to {target}"
            raise OSError(msg)
        link(source, target)

    monkeypatch.setattr(common.files.os, "link", failing)  # after the bytes are staged at the slot
    with pytest.raises(OSError, match="cannot link"):
        _store(project, {"works": [{"key": BETA, "pdf": "lee.pdf"}]})
    assert sources == [project / common.paths.SLOT]  # staged at the project's reserved slot, not at a random sibling file
    assert not (project / "pdfs" / f"{BETA}.pdf").exists()
    assert not (project / common.paths.SLOT).exists()
    assert _records(project) == before


def test_a_second_pdf_whose_bytes_changed_after_planning_refuses_the_call_before_the_first_is_written(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gamma = "2021_Ng_Diffusion_graphs"  # a second work without PDF, beside Beta
    metadata = {"title": "Diffusion graphs", "citation_label": "Ng (2021)"}
    work = {"key": gamma, "legacy_id": gamma, "metadata": metadata, "classification": {"core": True}, "display": {"title": "Diffusion graphs"}}
    store.write_record(project / "records" / "works" / f"{gamma}.yaml", schema.Work.model_validate(work))
    (project.parent / "lee.pdf").write_bytes(_pdf(["Graph networks by J. Lee", f"{QUOTE}."]))
    source = project.parent / "ng.pdf"
    source.write_bytes(_pdf(["Diffusion graphs by T. Ng", f"{QUOTE}."]))
    before = _records(project)
    validate = store.validate_records

    def validating_then_changing(
        settings: schema.ProjectSettings, taxonomy: store.Taxonomy, works: Mapping[str, schema.Work], resources: Mapping[str, schema.Resource]
    ) -> None:  # the last check of the records, after both PDFs are planned
        validate(settings, taxonomy, works, resources)
        source.write_bytes(_pdf(["Diffusion graphs by T. Ng", "another page 2."]))

    monkeypatch.setattr(store, "validate_records", validating_then_changing)
    with pytest.raises(ValueError, match=r"ng\.pdf: sha256 .* the file changed after planning"):
        _store(project, {"works": [{"key": BETA, "pdf": "lee.pdf"}, {"key": gamma, "pdf": "ng.pdf"}]})
    assert not (project / "pdfs" / f"{BETA}.pdf").exists()  # the first PDF, unchanged, is not filed either
    assert _records(project) == before


@pytest.mark.parametrize("blocked", [f"01_C1/{ALPHA}.pdf", f"{BETA}.pdf"], ids=["stored-pdf-moves-there", "new-pdf-place"])
def test_a_blocked_filing_place_refuses_the_call_before_the_first_write_and_the_free_one_files(project: Path, blocked: str) -> None:
    (project.parent / "lee.pdf").write_bytes(_pdf(["Graph networks by J. Lee", f"{QUOTE}."]))
    (project / "pdfs" / blocked).mkdir(parents=True)  # a foreign entry where a PDF goes
    classified = {"key": ALPHA, "classification": {"core": True, "contribution": "procedure", "cluster": "c1"}}  # moves Alpha's PDF to 01_C1/
    data = {"works": [classified, {"key": BETA, "pdf": "lee.pdf"}], "exclude": [BETA]}
    before = _records(project)
    with pytest.raises(ValueError, match=f"cannot be filed.*: pdfs/{re.escape(blocked)}$"):
        _store(project, data)
    assert _records(project) == before  # no PDF, record or exclusion written
    (project / "pdfs" / blocked).rmdir()
    _store(project, data)
    assert pdfs.pdf_files(project) == {f"{ALPHA}.pdf": project / "pdfs" / "01_C1" / f"{ALPHA}.pdf", f"{BETA}.pdf": project / "pdfs" / f"{BETA}.pdf"}
    assert store.load_project(project).settings.exclusions == [BETA]


def test_a_filed_pdf_whose_title_is_not_on_its_first_pages_is_stored_with_a_warning(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project.parent / "other.pdf").write_bytes(_pdf(["Noise schedules for image diffusion", "nothing else"]))
    path = _file(project, {"works": [{"key": BETA, "pdf": "other.pdf"}]})
    assert cli.main(["store", "--project", str(project), "--cache", str(project.parent / "cache"), str(path)]) == 0
    assert store.load_project(project).works[BETA].metadata.pdf is not None  # filed anyway
    warnings = [line for line in capsys.readouterr().out.splitlines() if line.startswith("warning: ")]
    assert len(warnings) == 1
    assert warnings[0].startswith(f"warning: {BETA}: ")
    assert "'Graph networks'" in warnings[0]


def test_a_new_work_no_provider_resolves_is_stored_with_title_and_year_and_refused_without_title_or_author(project: Path) -> None:
    with pytest.raises(ValueError, match="needs title and year"):
        _store(project, {"works": [{"new": {"doi": "10.1000/unknown"}}]})
    with pytest.raises(ValueError, match="at least one author"):
        _store(project, {"works": [{"new": {"doi": "10.1000/unknown", "title": "Old Diffusion Survey", "year": 2001}}]})
    stored = _store(project, {"works": [{"new": {"doi": "10.1000/unknown", "title": "Old Diffusion Survey", "year": 2001, "authors": ["Bo Park"]}}]})
    work = store.load_project(project).works["2001_Park_Old_Diffusion"]
    assert (work.metadata.title, work.metadata.year, work.metadata.identified_from) == ("Old Diffusion Survey", 2001, None)
    assert stored.lines == ("new 2001_Park_Old_Diffusion (unidentified)",)


def test_two_new_works_with_one_pdf_and_a_given_file_that_is_no_pdf_refuse_the_call(project: Path) -> None:
    before = _records(project)
    (project.parent / "kim.pdf").write_bytes(_pdf(["Graph Networks by Ann Kim"]))
    (project.parent / "notes.txt").write_text("notes, no PDF\n", encoding="utf-8")
    twice = [{"new": {"title": title, "year": 2001, "authors": ["Bo Park"]}, "pdf": "kim.pdf"} for title in ("First Survey", "Second Survey")]
    with pytest.raises(ValueError, match="its PDF is the PDF of the work of"):
        _store(project, {"works": twice})
    with pytest.raises(ValueError, match="does not start with %PDF-"):  # also without a section that needs its page texts
        _store(project, {"works": [{"new": {"title": "Notes", "year": 2001, "authors": ["Bo Park"]}, "pdf": "notes.txt"}]})
    assert _records(project) == before


def test_list_items_get_ids_next_to_the_stored_ones_and_a_quote_without_page_is_found(project: Path) -> None:
    relations = [
        {"role": "extends", "target": BETA, "detail": "builds on", "quote": QUOTE},
        {"id": "r3", "role": "cites", "target": BETA, "detail": "d"},
    ]
    implementation = {"name": "GNN", "question": "q", "task": "t", "how": {"text": "message passing"}}
    _store(project, {"works": [{"key": ALPHA, "relations": relations, "implementations": [implementation]}]})
    work = store.load_project(project).works[ALPHA]
    assert [relation.id for relation in work.relations] == ["r4", "r3"]
    assert (work.relations[0].citing.status, work.relations[0].citing.page) == ("verified", 2)
    assert [item.legacy_id for item in work.implementations] == [f"{ALPHA}-i1"]


def test_a_refused_entry_lists_every_reason_and_leaves_every_record_unchanged(project: Path) -> None:
    before = _records(project)
    entries = [
        {"key": ALPHA, "display": {"description": "changed"}, "relations": [{"role": "cites", "target": "2000_Nobody_Here", "detail": "d"}]},
        {"key": BETA, "classification": {"core": True, "contribution": "procedure", "cluster": "c9"}},
        {"key": "2030_Missing_Work"},
    ]
    with pytest.raises(ValueError, match="nothing was written") as refused:
        _store(project, {"works": entries})
    for reason in ("'2000_Nobody_Here' is not", "cluster 'c9' is no cluster", "'2030_Missing_Work' is no work"):
        assert reason in str(refused.value)
    locator = {"status": "verified", "page": 1, "place": "page 1", "quote": QUOTE, "source": {"artifact": "agent", "ref": "a"}}
    implementation = {"name": "GNN", "question": "q", "task": "t", "how": {"text": "h"}, "colour": "red"}
    for entry, reason in (
        ({"key": ALPHA, "colour": "red"}, "colour"),
        ({"key": BETA, "display": {"colour": "red"}}, "colour"),  # the record model is the display's validator
        ({"key": ALPHA, "implementations": [implementation]}, "colour"),
        ({"key": BETA, "classification": {"core": True, "method_short": "GNN", "method_short_locator": locator}}, "method_short_locator"),
    ):
        with pytest.raises(ValueError, match=reason):
            _store(project, {"works": [entry]})
    assert _records(project) == before


def test_a_given_place_and_further_passages_are_stored_with_the_statuses_of_the_quote_check(project: Path) -> None:
    supporting = [{"quote": FURTHER, "page": 2, "place": "Sec. 4"}, {"quote": NOWHERE, "page": 1, "place": "Abstract"}]
    result = {"text": "t", "quote": QUOTE, "page": 2, "place": "Table 1", "supporting": supporting}
    claims = {"result": result, "limit": {"text": "t", "quote": QUOTE}}
    relations = [{"role": "extends", "target": BETA, "detail": "d", "quote": QUOTE, "place": "Sec. 2"}]
    stored = _store(project, {"works": [{"key": ALPHA, "claims": claims, "relations": relations}]})
    work = store.load_project(project).works[ALPHA]
    assert work.claims.result is not None
    assert work.claims.limit is not None
    located = [(item.status, item.page, item.place) for item in (work.claims.result.locator, *work.claims.result.supporting)]
    assert located == [("verified", 2, "Table 1"), ("verified", 2, "Sec. 4"), ("unverified", 1, "Abstract")]  # in the given order
    assert (work.claims.limit.locator.place, work.relations[0].citing.place) == ("page 2", "Sec. 2")  # no place: the page
    assert stored.statuses == {"unverified": 1, "verified": 4}  # further passages are counted like primary quotes


def test_a_further_passage_without_quote_and_a_blank_place_are_refused(project: Path) -> None:
    before = _records(project)
    for statement, reason in (
        ({"text": "t", "quote": QUOTE, "supporting": [{"page": 2, "place": "Sec. 4"}]}, r"supporting\.0\.quote"),
        ({"text": "t", "quote": QUOTE, "supporting": [{"quote": " ", "page": 2}]}, r"supporting\.0\.quote"),
        ({"text": "t", "quote": QUOTE, "place": " "}, r"result\.place"),
    ):
        with pytest.raises(ValueError, match=reason):
            _store(project, {"works": [{"key": ALPHA, "claims": {"result": statement}}]})
    assert _records(project) == before


def test_a_yaml_syntax_error_refuses_the_call_naming_the_file(project: Path) -> None:
    broken = project.parent / "broken.yaml"
    broken.write_text("works: [\n", encoding="utf-8")
    with pytest.raises(ValueError, match="nothing was written") as refused:
        update.store_files(project, project.parent / "cache", [broken], env={}, transport=FakeApi({}))
    assert f"- {broken}: " in str(refused.value)


def test_the_slide_section_locates_its_statements_replaces_the_stored_slide_and_null_removes_it(project: Path) -> None:
    figures = [[{"page": 1, "caption": "Figure 1: a caption nobody checks at store time"}, {"page": 2, "caption": "Fig. 2"}]]
    slide = {"problem": {"text": "p", "quote": QUOTE, "page": 2}, "core": {"text": "c"}, "footnote": "f", "figures": figures}
    stored = _store(project, {"works": [{"key": ALPHA, "slide": slide}]})
    first = store.load_project(project).works[ALPHA].slide
    assert first is not None
    assert first.problem is not None
    assert first.core is not None
    assert (first.problem.locator.status, first.problem.locator.page, first.core.locator.status) == ("verified", 2, "unverified")
    assert (first.results, first.scope, first.footnote) == (None, None, "f")
    assert [[(item.page, item.caption) for item in group] for group in first.figures] == [[(1, figures[0][0]["caption"]), (2, "Fig. 2")]]
    assert stored.statuses == {"unverified": 1, "verified": 1}
    _store(project, {"works": [{"key": ALPHA, "slide": {"scope": {"text": "s"}}}]})
    second = store.load_project(project).works[ALPHA].slide
    assert second is not None
    assert (second.problem, second.footnote, second.figures, second.scope is not None) == (None, None, [], True)  # replaced whole
    _store(project, {"works": [{"key": ALPHA, "display": {"title": "Diffusion models"}}]})  # a slide not given stays
    assert store.load_project(project).works[ALPHA].slide == second
    _store(project, {"works": [{"key": ALPHA, "slide": None}]})
    assert store.load_project(project).works[ALPHA].slide is None
    with pytest.raises(ValueError, match="nothing was written"):
        _store(project, {"works": [{"key": ALPHA, "slide": {"figures": [[{"page": 1, "caption": "Figure 1"}]] * 4}}]})


def test_the_command_excludes_a_candidate_and_a_work(project: Path) -> None:
    candidates.create(project)
    found = {"id": "W77", "title": "Unrelated", "discoveries": [{"run": "q1", "route": "query", "query": "diffusion models"}]}
    store.write_record(candidates.file(project, "W77"), schema.Candidate.model_validate(found))
    path = _file(project, {"exclude": ["W77", BETA]})
    assert cli.main(["store", "--project", str(project), "--cache", str(project.parent / "cache"), str(path)]) == 0
    assert [exclusion.candidate for exclusion in candidates.load(project).exclusions] == ["W77"]
    assert store.load_project(project).settings.exclusions == [BETA]
