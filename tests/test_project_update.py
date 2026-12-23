"""Tests of the `store` command's update of a project on a tiny synthetic project with a fake transport and no network request.

Responsibilities:
  - Check the update of existing works: a given claim replaced, one not given unchanged, a quote with page verified, a
    quote the PDF does not hold unverified, and a quote of a work without PDF `no_text`
  - Check for each section that a given field leaves every other one, what null clears and that the work's line names it,
    and the refusal of a null for a whole section, a required field and an unknown column
  - Check that relations and implementations are appended beside the stored ones, that a replacing list names what it
    removed, and the refusal of a list given both ways, a relation or implementation held already and an added item with an id
  - Check `update_relations`: only the given fields of a relation change, its quote gets a status, and the refusal of an
    unknown id, one given twice, an empty change, a page without quote and a repeated relation
  - Check `identify`: a stored work takes the provider's bibliography and keeps the rest, its title where the PDF holds it
    and its own display title; the given authors and year of a work no provider knows; and each refusal writing nothing
  - Check resources: a new one named by its key, its link quotes checked against the works they name (one of the same
    call, one without PDF), a stored one merged, its links appended or replaced, and each refusal writing nothing
  - Check that a page is a hint: a quote on another page verified there, a page outside the document no refusal and no
    hint; a quote on a PDF without usable text `no_text` before its length is judged
  - Check that the stored checks and alternatives of exactly the changed fields go, each named, and the others stay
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
  - Check the warning for a given claim that names a number none of its quotes holds (a supporting quote holds it, a
    small whole number is none), the claim stored anyway
  - Check that the command names the place, status and beginning of every quote it could not confirm, and the warning for
    a given assignment whose block and question no method group connects
  - Check that a given PDF is staged at the project's write slot and linked from there (no PDF and no slot file after a
    failed publication) and that a second PDF whose bytes changed after planning refuses the call before the first PDF
    or any record is written
  - Check that a foreign entry where a stored PDF moves to or where a new PDF is written refuses the call naming that
    path before any PDF, record or exclusion is written, and that the same call files both once the place is free
  - Check the ids of relations and implementations allocated next to the stored ones, a quote without page found on
    its page, and the refusal of a reference to an unknown work, a cluster outside the project's list, an unknown key
    of an entry, a display or an implementation and a given locator status, each reason listed and every record left
    unchanged; and the refusal of two new works with one PDF, of a given file that is no PDF and of a YAML syntax error
  - Check the exclusion of a candidate, a work and a resource with and without a reason, the reason recorded first kept,
    and the refusal of an id that names nothing
  - Check that a new conference paper takes the year its proceedings title holds, in its key and label too, and that a
    journal and a title with no, several or a later year change nothing
  - Check the `slide` section: its statements located like the others, footnote and figures stored as given (captions
    unchecked), a given field merged into the stored slide, `slide: null` removing it, and a fourth figure group refused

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

from literature_evidence_map import cli, common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_pdfs as pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update
from literature_evidence_map.sources import sources_publication as publication

ALPHA, BETA = "2020_Smith_Diffusion_models", "2019_Lee_Graph_networks"
QUOTE = "The graph network predicts denoised image samples accurately"
NOWHERE = "a sentence the paper never prints anywhere"
FURTHER = "image samples accurately in every test case"  # a second passage of page 2
APPROACH = {"name": "Decoder", "question": "q", "task": "t", "how": {"text": "h"}}
SETTINGS = {
    "schema_version": 3,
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
    store.write_record(folder / "records" / "exclusions.yaml", [])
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


@pytest.fixture
def full(project: Path) -> Path:
    """Return the project with a matrix of columns a and b, every section of Alpha filled and the resource demo-set, whose link l2 names Alpha."""
    matrix = {
        "key": "m",
        "label": "M",
        "columns": [{"key": "a", "label": "A"}, {"key": "b", "label": "B"}],
        "codes": [{"code": code, "meaning": code} for code in "BM"],
    }
    store.write_record(project / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"matrices": [matrix]}))
    statement = {"text": "old", "locator": UNVERIFIED}
    implementation = {"legacy_id": "I7", "name": "GNN", "question": "q", "task": "t", "how": statement, "transfer": statement}
    named = {"method_short": "GNN", "method_short_locator": UNVERIFIED}
    sections = {
        "classification": {"core": True, "contribution": "procedure", "cluster": "c1"} | named,
        "display": {"title": "Diffusion models", "description": "kept", "deck_slide": 3},
        "claims": {"use": statement, "limit": statement},
        "links": {"code": [{"label": "Code", "url": "https://example.org/code"}], "note": "n"},
        "matrix": {
            "scope": statement,
            "cells": {"a": "B", "b": "M"},
            "labels": {"a": "Alpha", "b": "Beta"},
            "locators": {"a": UNVERIFIED, "b": UNVERIFIED},
            "supporting": {"a": [UNVERIFIED]},
        },
        "slide": {"problem": statement, "footnote": "f"},
        "implementations": [implementation],
    }
    _rewrite(project, sections)
    link = {"id": "l2", "work": ALPHA, "role": "uses", "reason": "old", "locator": UNVERIFIED}
    resource = {"key": "demo-set", "kind": "dataset", "name": "Demo", "description": "d", "provider": "p", "tags": ["x"], "work_links": [link]}
    store.write_record(project / "records" / "resources" / "demo-set.yaml", schema.Resource.model_validate(resource))
    return project


def _rewrite(project: Path, fields: dict[str, Any], key: str = ALPHA) -> None:
    """Write a work's record (Alpha's by default) with these fields in place of the stored ones."""
    work = store.load_project(project).works[key].model_dump(mode="json") | fields
    store.write_record(project / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(work))


def _check(path: str) -> dict[str, Any]:
    binding = {"pdf_sha256": "a" * 64, "pages_sha256": "b" * 64, "extractor": "text"}
    return {"field": path, "outcome": "confirmed", "digest": "c" * 64, "evidence": binding, "worker": "w", "checker": "c", "run": "r1"}


@pytest.mark.parametrize(
    ("section", "given", "changed"),
    [
        ("classification", {"contribution": "dataset"}, {"contribution": "dataset"}),
        ("display", {"deck_slide": 4}, {"deck_slide": 4}),
        ("links", {"note": "new"}, {"note": "new"}),
        ("matrix", {"cells": {"a": "B"}}, {}),  # the stored code again: its quotes stay
        ("matrix", {"labels": {"b": "New"}}, {"labels": {"a": "Alpha", "b": "New"}}),
        ("slide", {"footnote": "new"}, {"footnote": "new"}),
    ],
    ids=["classification", "display", "links", "matrix-cell", "matrix-label", "slide"],
)
def test_a_given_field_leaves_every_other_field_of_the_work_unchanged(
    full: Path, section: str, given: dict[str, Any], changed: dict[str, Any]
) -> None:
    before = store.load_project(full).works[ALPHA].model_dump(mode="json")
    stored = _store(full, {"works": [{"key": ALPHA, section: given}]})
    assert store.load_project(full).works[ALPHA].model_dump(mode="json") == before | {section: before[section] | changed}
    assert stored.lines == (f"stored {ALPHA}",)  # nothing removed


def test_a_changed_matrix_code_drops_the_quotes_of_the_former_one_unless_a_new_one_is_given(full: Path) -> None:
    stored = _store(full, {"works": [{"key": ALPHA, "matrix": {"cells": {"a": "M", "b": "B"}, "quotes": {"b": {"quote": QUOTE}}}}]})
    matrix = store.load_project(full).works[ALPHA].matrix
    assert (matrix.cells, list(matrix.locators), matrix.supporting) == ({"a": "M", "b": "B"}, ["b"], {})
    assert matrix.locators["b"].quote == QUOTE
    assert stored.lines == (f"stored {ALPHA}: cleared matrix.locators.a, cleared matrix.supporting.a",)


def test_null_clears_optional_fields_claims_cells_and_link_lists_and_the_line_names_each(full: Path) -> None:
    entry = {
        "key": ALPHA,
        "classification": {"method_short": None},
        "display": {"description": None, "keywords": None},  # no keyword is stored, so none is cleared
        "claims": {"limit": None},
        "links": {"code": None},
        "matrix": {"scope": None, "cells": {"a": None}, "labels": {"b": None}, "quotes": {"b": None}},
        "slide": {"footnote": None},
    }
    stored = _store(full, {"works": [entry]})
    work = store.load_project(full).works[ALPHA]
    assert (work.classification.method_short, work.classification.method_short_locator, work.classification.contribution) == (None, None, "procedure")
    assert (work.display.description, work.display.deck_slide, work.claims.limit, work.links.code, work.links.note) == (None, 3, None, [], "n")
    assert work.claims.use is not None
    assert (work.matrix.scope, work.matrix.cells, work.matrix.labels) == (None, {"a": None, "b": "M"}, {"a": "Alpha"})
    assert (work.matrix.locators, work.matrix.supporting) == ({}, {})  # a cleared cell takes its quotes with it
    assert work.slide is not None
    assert (work.slide.footnote, work.slide.problem is not None) == (None, True)
    line, _, gone = stored.lines[0].partition(": ")
    assert line == f"stored {ALPHA}"
    assert set(gone.split(", ")) == {
        "cleared classification.method_short",
        "cleared classification.method_short_locator",
        "cleared display.description",
        "cleared claims.limit",
        "cleared links.code",
        "cleared matrix.scope",
        "cleared matrix.cells.a",
        "cleared matrix.labels.b",
        "cleared matrix.locators.a",
        "cleared matrix.locators.b",
        "cleared matrix.supporting.a",
        "cleared slide.footnote",
    }


def test_the_checks_and_alternatives_of_exactly_the_changed_fields_go_and_are_named(full: Path) -> None:
    paths = ["claims.use.text", "claims.limit", "classification", "matrix.cells.a", "matrix.cells.b", "relations[r3]", "relations"]
    source = {"artifact": "agent", "ref": "a"}
    alternatives = [{"field": path, "value": "other", "source": source} for path in ("classification.tier", "display.description", "matrix.cells.a")]
    _rewrite(full, {"checks": [_check(path) for path in paths], "alternatives": alternatives})
    entry = {
        "key": ALPHA,
        "classification": {"contribution": "dataset"},
        "display": {"description": "new"},
        "claims": {"limit": {"text": "new"}},
        "matrix": {"quotes": {"a": {"quote": QUOTE}}},  # the check of a cell also binds its quote, an alternative code does not
        "add_relations": [{"role": "uses", "target": BETA, "detail": "d"}],
    }
    stored = _store(full, {"works": [entry]})
    work = store.load_project(full).works[ALPHA]
    assert [check.field for check in work.checks] == ["claims.use.text", "matrix.cells.b", "relations[r3]"]
    assert [item.field for item in work.alternatives] == ["classification.tier", "matrix.cells.a"]
    dropped = [
        "check of claims.limit",
        "check of classification",
        "check of matrix.cells.a",
        "check of relations",
        "alternative of display.description",
    ]
    assert stored.lines == (f"stored {ALPHA}: " + ", ".join(f"dropped the {item}" for item in dropped),)


def test_added_relations_and_implementations_leave_the_stored_ones_and_get_new_ids(full: Path) -> None:
    before = store.load_project(full).works[ALPHA]
    added = {
        "add_relations": [{"role": "extends", "target": BETA, "detail": "builds on", "quote": QUOTE}],
        "add_implementations": [{"name": "Decoder", "question": "q", "task": "t", "how": {"text": "message passing"}}],
    }
    stored = _store(full, {"works": [{"key": ALPHA} | added]})
    work = store.load_project(full).works[ALPHA]
    assert (work.relations[:1], work.implementations[:1]) == (before.relations, before.implementations)
    assert [(item.id, item.citing.status) for item in work.relations[1:]] == [("r4", "verified")]
    assert [item.legacy_id for item in work.implementations[1:]] == [f"{ALPHA}-i1"]
    assert stored.lines == (f"stored {ALPHA}",)


def test_a_replacing_list_names_each_removed_item_and_each_field_a_kept_one_lost(full: Path) -> None:
    kept = {"legacy_id": "I7", "name": "GNN", "question": "q", "task": "t", "how": {"text": "new"}}
    stored = _store(full, {"works": [{"key": ALPHA, "implementations": [kept], "relations": []}]})
    assert stored.lines == (f"stored {ALPHA}: removed implementations[I7].transfer, removed relations[r3]",)
    stored = _store(full, {"works": [{"key": ALPHA, "implementations": []}]})
    assert stored.lines == (f"stored {ALPHA}: removed implementations[I7]",)
    relation = {"role": "extends", "target": BETA, "detail": "same family"}
    _store(full, {"works": [{"key": ALPHA, "relations": [relation | {"quote": QUOTE}]}]})
    (held,) = store.load_project(full).works[ALPHA].relations
    stored = _store(full, {"works": [{"key": ALPHA, "relations": [relation | {"id": held.id}]}]})  # sent again, its quote forgotten
    assert stored.lines == (f"stored {ALPHA}: removed relations[{held.id}].citing.quote",)
    approach = {"name": "GNN", "question": "q", "task": "t", "how": {"text": "h", "quote": QUOTE}}
    _store(full, {"works": [{"key": ALPHA, "implementations": [approach | {"how": approach["how"] | {"supporting": [{"quote": QUOTE}]}}]}]})
    (held,) = store.load_project(full).works[ALPHA].implementations
    stored = _store(full, {"works": [{"key": ALPHA, "implementations": [approach | {"legacy_id": held.legacy_id}]}]})
    assert stored.lines == (f"stored {ALPHA}: removed implementations[{held.legacy_id}].how.supporting",)


@pytest.mark.parametrize(
    ("section", "reason"),
    [
        ({"relations": [], "add_relations": []}, "relations replaces the stored list and add_relations appends to it"),
        ({"implementations": [], "add_implementations": []}, "implementations replaces the stored list"),
        ({"add_relations": [{"role": "cites", "target": BETA, "detail": "d"}]}, r"add_relations\[0\]: relation r3 has its role, target and detail"),
        ({"add_relations": [{"role": "uses", "target": BETA, "detail": "x"}] * 2}, r"add_relations\[1\]: relation add_relations\[0\] has"),
        ({"add_relations": [{"id": "r9", "role": "uses", "target": BETA, "detail": "x"}]}, "gets a new id"),
        ({"add_implementations": [APPROACH | {"name": " gnn "}]}, r"add_implementations\[0\]: implementation I7 has its name.* as `implementations`"),
        ({"add_implementations": [APPROACH] * 2}, r"add_implementations\[1\]: implementation add_implementations\[0\] has its name"),
        ({"relations": [], "update_relations": []}, "relations replaces the stored list and update_relations changes items of it"),
        ({"update_relations": [{"id": "r9", "detail": "x"}]}, r"update_relations\[0\]: 'r9' is no relation of the work"),
        ({"update_relations": [{"id": "r3", "detail": "x"}, {"id": "r3", "role": "uses"}]}, "update_relations names a relation twice"),
        ({"update_relations": [{"id": "r3"}]}, "gives no field to change"),
        ({"update_relations": [{"id": "r3", "detail": "x", "page": 2}]}, "page and place belong to a quote"),
        (
            {"update_relations": [{"id": "r3", "detail": "x"}], "add_relations": [{"role": "cites", "target": BETA, "detail": "x"}]},
            r"add_relations\[0\]: relation r3 has its role, target and detail",
        ),
        ({"claims": None}, "claims: "),  # only slide is ever null as a section
        ({"classification": {"core": None}}, r"classification\.core"),  # a required field
        ({"matrix": {"cells": {"c": None}}}, "'c' is not a column of a project matrix"),
    ],
    ids=[
        "relations-twice",
        "implementations-twice",
        "stored-relation",
        "same-relation-twice",
        "added-id",
        "stored-implementation",
        "same-implementation-twice",
        "relations-and-changes",
        "unknown-relation",
        "relation-changed-twice",
        "empty-change",
        "page-without-quote",
        "added-like-a-changed-one",
        "null-section",
        "null-core",
        "no-column",
    ],
)
def test_a_list_given_both_ways_a_repeated_item_and_a_wrong_null_are_refused(full: Path, section: dict[str, Any], reason: str) -> None:
    before = _records(full)
    with pytest.raises(ValueError, match=reason):
        _store(full, {"works": [{"key": ALPHA} | section]})
    assert _records(full) == before


def test_a_changed_relation_keeps_every_field_not_given_and_a_given_quote_gets_its_status(project: Path) -> None:
    relation = {"role": "cites", "target": BETA, "detail": "d", "citing": UNVERIFIED, "cited": UNVERIFIED | {"place": "Sec. 9"}}
    relations = [relation | {"id": f"r{number}", "detail": f"d{number}"} for number in (3, 4, 5)]
    _rewrite(project, {"relations": relations, "checks": [_check("relations[r3]"), _check("relations[r5]")]})
    before = store.load_project(project).works[ALPHA].relations
    changes = [{"id": "r4", "role": "uses", "quote": NOWHERE}, {"id": "r3", "quote": QUOTE, "page": 1, "place": "Sec. 2"}]
    added = [{"role": "extends", "target": BETA, "detail": "new"}]
    stored = _store(project, {"works": [{"key": ALPHA, "update_relations": changes, "add_relations": added}]})
    work = store.load_project(project).works[ALPHA]
    proven, changed, kept, new = work.relations
    assert (kept, new.id) == (before[2], "r6")
    assert proven == before[0].model_copy(update={"citing": proven.citing})  # the second locator too
    assert (proven.citing.status, proven.citing.page, proven.citing.place) == ("verified", 2, "Sec. 2")
    assert changed == before[1].model_copy(update={"role": "uses", "citing": changed.citing})
    assert changed.citing.quote == NOWHERE
    assert stored.lines == (f"stored {ALPHA}: dropped the check of relations[r3]",)
    assert stored.unconfirmed[0] == f'{ALPHA} update_relations[0]: unverified: "{NOWHERE}"'
    _store(project, {"works": [{"key": ALPHA, "update_relations": [{"id": "r3", "detail": "x"}]}]})
    assert store.load_project(project).works[ALPHA].relations[0] == proven.model_copy(update={"detail": "x"})  # its quote stays
    moved = _store(project, {"works": [{"key": ALPHA, "update_relations": [{"id": "r5", "target": ALPHA}]}]})
    assert store.load_project(project).works[ALPHA].relations[2].cited is None  # a place in the former target
    assert "cleared relations[r5].cited" in moved.lines[0]


def test_a_change_may_not_repeat_another_relation_but_one_repeated_before_still_takes_its_quote(project: Path) -> None:
    relation = {"role": "cites", "target": BETA, "citing": UNVERIFIED}
    _rewrite(project, {"relations": [relation | {"id": f"r{number}", "detail": detail} for number, detail in enumerate("aab", start=1)]})
    before = _records(project)
    with pytest.raises(ValueError, match=r"update_relations\[0\]: relation r1 has its role, target and detail already"):
        _store(project, {"works": [{"key": ALPHA, "update_relations": [{"id": "r3", "detail": "a"}]}]})
    assert _records(project) == before
    assert _store(project, {"works": [{"key": ALPHA, "update_relations": [{"id": "r1", "quote": QUOTE}]}]}).statuses == {"verified": 1}


ANSWER = {
    "id": "https://openalex.org/W5",
    "doi": "https://doi.org/10.1000/new",
    "title": "Image Synthesis with Graph Networks",
    "publication_year": 2022,
    "authorships": [{"author": {"display_name": "Ann Kim"}}],
}
REGISTERED = {"message": {"DOI": "10.1000/new", "type": "journal-article", "container-title": ["J. Flow"], "title": ["Image Synthesis"]}}


def test_identify_gives_a_stored_work_the_bibliography_of_a_new_one_and_keeps_the_rest(full: Path) -> None:
    metadata = {"title": "Graph networks", "citation_label": "Lee (2019)", "url": "https://example.org/lee", "identification": {"reason": "no match"}}
    relation = {"id": "r1", "role": "uses", "target": ALPHA, "detail": "d", "citing": UNVERIFIED}
    _rewrite(full, {"metadata": metadata, "relations": [relation], "checks": [_check("metadata.title"), _check("relations[r1]")]}, BETA)
    before = store.load_project(full).works[BETA]
    stored = _store(full, {"works": [{"key": BETA, "identify": {"doi": "10.1000/new"}}]}, {NEW_DOI: ANSWER, NEW_CROSSREF: REGISTERED})
    work = store.load_project(full).works[BETA]
    assert (work.key, work.legacy_id, work.classification, work.relations) == (BETA, BETA, before.classification, before.relations)
    assert work.metadata == schema.Metadata(
        title="Image Synthesis with Graph Networks",
        citation_label="Kim (2022)",
        authors=["Ann Kim"],
        year=2022,
        doi="10.1000/new",
        openalex_id="W5",
        url="https://example.org/lee",
        identified_from=schema.SourceRef(artifact="openalex", ref="W5"),
        publication=schema.Publication(providers=["crossref"], type="journal-article", container="J. Flow"),
    )
    assert work.display.title == work.metadata.title  # it equalled the old title
    assert stored.lines == (f"stored {BETA} (identified from openalex): dropped the check of metadata.title",)
    records = _records(full)
    with pytest.raises(ValueError, match="identify: its bibliography is from openalex W5 already"):
        _store(full, {"works": [{"key": BETA, "identify": {"authors": ["Jo Lee"], "year": 2019}}]})
    assert _records(full) == records


@pytest.mark.parametrize(
    ("title", "display", "expected"),
    [
        ("Diffusion models", "Diffusion models", ("Diffusion models", "Diffusion models")),
        ("Notes on sampling", "My name", (ANSWER["title"], "My name")),
    ],
    ids=["title-in-the-pdf", "title-not-in-the-pdf"],
)
def test_an_identified_work_keeps_a_title_its_pdf_holds_and_a_display_title_of_its_own(
    project: Path, title: str, display: str, expected: tuple[str, str]
) -> None:
    metadata = store.load_project(project).works[ALPHA].metadata.model_dump(mode="json")
    _rewrite(project, {"metadata": metadata | {"title": title}, "display": {"title": display}})
    stored = _store(project, {"works": [{"key": ALPHA, "identify": {"openalex": "W5"}}]}, {NEW_ID: ANSWER, NEW_DOI: ANSWER})
    work = store.load_project(project).works[ALPHA]
    assert (work.metadata.title, work.display.title) == expected
    assert "look whether the identity is this work's" in stored.warnings[-1]  # the PDF shows the provider's title in neither case
    assert work.metadata.pdf == schema.PdfFile.model_validate(metadata["pdf"])


def test_a_work_no_provider_knows_takes_the_given_authors_and_year_and_stays_unidentified(project: Path) -> None:
    metadata = {"title": "Graph networks", "citation_label": "Lee (2019)", "year": 2019, "publication_date": "2019-05-01", "doi": "10.1000/lost"}
    _rewrite(project, {"metadata": metadata}, BETA)
    stored = _store(project, {"works": [{"key": BETA, "identify": {"authors": ["Jo Lee", "Mia Orr"], "year": 2018}}]})
    work = store.load_project(project).works[BETA].metadata
    assert (work.title, work.authors, work.year, work.citation_label) == ("Graph networks", ["Jo Lee", "Mia Orr"], 2018, "Lee, Orr (2018)")
    assert (work.doi, work.identified_from) == ("10.1000/lost", None)
    assert stored.lines == (f"stored {BETA} (unidentified): cleared metadata.publication_date",)  # the date of the former year


def test_an_identification_without_publication_data_keeps_those_of_the_same_doi(project: Path) -> None:
    held = {"providers": ["crossref"], "type": "journal-article", "container": "J. Flow"}
    source = {"artifact": "pdf", "ref": "lee.pdf"}  # identified from its PDF alone, by no provider
    metadata = {"title": "Graph networks", "citation_label": "Lee (2019)", "doi": "10.1000/new", "publication": held, "identified_from": source}
    _rewrite(project, {"metadata": metadata}, BETA)
    _store(project, {"works": [{"key": BETA, "identify": {"doi": "10.1000/new"}}]}, {NEW_DOI: ANSWER})
    work = store.load_project(project).works[BETA].metadata
    assert (work.openalex_id, work.publication) == ("W5", schema.Publication.model_validate(held))


def test_an_identification_with_another_doi_drops_the_stored_openalex_id_and_names_it(project: Path) -> None:
    metadata = {"title": "Graph networks", "citation_label": "Lee (2019)", "doi": "10.1000/old", "openalex_id": "W9"}
    _rewrite(project, {"metadata": metadata}, BETA)
    registered = {"message": REGISTERED["message"] | {"author": [{"given": "Ann", "family": "Kim"}]}}
    stored = _store(project, {"works": [{"key": BETA, "identify": {"doi": "10.1000/new"}}]}, {NEW_CROSSREF: registered})
    work = store.load_project(project).works[BETA].metadata
    assert (work.doi, work.openalex_id) == ("10.1000/new", None)
    assert stored.lines == (f"stored {BETA} (identified from crossref): cleared metadata.openalex_id",)


@pytest.mark.parametrize(
    ("entries", "reason"),
    [
        ([{"key": BETA, "identify": {"openalex": "W5"}}], f"it is work {ALPHA} already"),
        ([{"key": BETA, "identify": {"doi": "10.1000/alias"}}], f"it is work {ALPHA} already"),  # the provider answers it with another DOI
        ([{"key": BETA, "identify": {"openalex": "W6"}}, {"new": {"openalex": "W6"}}], r"it is the work of .*works\[0\] already"),
        ([{"key": BETA, "identify": {"doi": "10.1000/unknown"}}], "no provider resolves it; give its authors and year"),
        ([{"new": {"openalex": "W6"}, "identify": {"openalex": "W6"}}], "identify names a stored work by its key"),
        ([{"key": BETA, "identify": {"openalex": "W6", "year": 2022}}], "identify gives one of doi, openalex and arxiv, or authors and year"),
        ([{"key": BETA, "identify": {"authors": ["Jo Lee"]}}], "identify gives one of doi, openalex and arxiv, or authors and year"),
    ],
    ids=["held-by-a-work", "held-under-the-given-doi", "twice-in-the-call", "unresolved", "with-new", "both-forms", "no-year"],
)
def test_a_refused_identification_names_its_reason_and_writes_nothing(project: Path, entries: list[dict[str, Any]], reason: str) -> None:
    metadata = store.load_project(project).works[ALPHA].metadata.model_dump(mode="json")
    _rewrite(project, {"metadata": metadata | {"openalex_id": "W5", "doi": "10.1000/alias"}})
    before = _records(project)
    other = ANSWER | {"id": "https://openalex.org/W6", "doi": None}
    answers = {NEW_ID: ANSWER, NEW_ID.replace("W5", "W6"): other, NEW_DOI.replace("/new", "/alias"): other | {"doi": ANSWER["doi"]}}
    with pytest.raises(ValueError, match=reason):
        _store(project, {"works": entries}, answers)
    assert _records(project) == before


def test_a_new_resource_gets_its_key_and_each_link_the_quote_status_of_the_work_it_names(project: Path) -> None:
    (project.parent / "kim.pdf").write_bytes(_pdf(["Image Survey by Ann Kim", "The benchmark was recorded on twelve test tracks."]))
    links = [
        {"work": ALPHA, "role": "uses", "reason": "a", "quote": QUOTE, "origin_url": "https://example.org/o"},
        {"work": ALPHA, "role": "uses", "reason": "b", "quote": NOWHERE},
        {"work": BETA, "role": "uses", "reason": "c", "quote": QUOTE},  # Beta has no PDF
        {"work": ALPHA, "role": "uses", "reason": "d"},
    ]
    key = "2001_Kim_Image_Survey"
    described = {"work": key, "reason": "introduces it", "quote": "The benchmark was recorded on twelve test tracks", "place": "Sec. 1"}
    product = {"category": "c", "configuration": "k", "model": "m", "price": {"text": "on request"}, "setup": {"text": "s"}}
    resource = {"new": {"name": "Tracks für Öl (v2)"}, "kind": "benchmark", "description": "d", "year": 2001}
    new = {"new": {"title": "Image Survey", "year": 2001, "authors": ["Ann Kim"]}, "pdf": "kim.pdf"}
    stored = _store(project, {"works": [new], "resources": [resource | {"described_by": described, "product": product, "work_links": links}]})
    record = store.load_project(project).resources["tracks-fuer-oel-v2"]
    assert stored.lines == (f"new {key} (unidentified)", "new resource tracks-fuer-oel-v2")
    assert stored.statuses == {"no_text": 1, "unverified": 3, "verified": 2}
    assert [(link.id, link.locator.status, link.locator.page, link.locator.source.ref) for link in record.work_links] == [
        ("l1", "verified", 2, f"{ALPHA}.pdf"),
        ("l2", "unverified", None, f"{ALPHA}.pdf"),
        ("l3", "no_text", None, "store"),
        ("l4", "unverified", None, f"{ALPHA}.pdf"),
    ]
    assert (record.name, record.year, record.work_links[0].origin_url) == ("Tracks für Öl (v2)", 2001, "https://example.org/o")
    assert record.described_by is not None
    locator = record.described_by.locator  # checked against the PDF this call files
    assert (locator.status, locator.page, locator.place, locator.source.ref) == ("verified", 2, "Sec. 1", _filed_name(project, key))
    assert record.product is not None
    assert record.product.setup is not None
    assert record.product.setup.locator.source.artifact == "agent"


def _filed_name(project: Path, key: str) -> str:
    """Return the PDF name of a stored work."""
    pdf = store.load_project(project).works[key].metadata.pdf
    assert pdf is not None
    return pdf.name


def test_a_stored_resource_merges_its_fields_and_appends_or_replaces_its_links(full: Path) -> None:
    path = full / "records" / "resources" / "demo-set.yaml"
    before = store.load_project(full).resources["demo-set"]
    checks = [schema.Check.model_validate(_check(name)) for name in ("provider", "work_links[l2]")]
    store.write_record(path, before.model_copy(update={"checks": checks}))
    link = {"work": BETA, "role": "uses", "reason": "new"}
    stored = _store(full, {"resources": [{"key": "demo-set", "provider": None, "description": "new", "add_work_links": [link]}]})
    record = store.load_project(full).resources["demo-set"]
    assert (record.name, record.tags, record.provider, record.description) == ("Demo", ["x"], None, "new")
    assert (record.work_links[0], record.work_links[1].id) == (before.work_links[0], "l3")
    assert [check.field for check in record.checks] == ["work_links[l2]"]
    assert stored.lines == ("stored resource demo-set: cleared provider, dropped the check of provider",)
    stored = _store(full, {"resources": [{"key": "demo-set", "work_links": [link | {"id": "l3"}]}]})
    assert [item.id for item in store.load_project(full).resources["demo-set"].work_links] == ["l3"]
    assert stored.lines == ("stored resource demo-set: removed work_links[l2], dropped the check of work_links[l2]",)


@pytest.mark.parametrize(
    ("resource", "reason"),
    [
        ({"new": {"name": "Other"}, "description": "d"}, "kind: Field required"),
        ({"new": {"name": "Other"}, "kind": "dataset"}, "description: Field required"),
        ({"new": {"name": "Demo Set"}, "kind": "dataset", "description": "d"}, "its key demo-set is taken by a stored resource"),
        ({"new": {"name": "東京"}, "kind": "dataset", "description": "d"}, "no ASCII letter or digit for a resource key"),
        ({"key": "other"}, "'other' is no resource of the project"),
        ({"key": "demo-set", "described_by": {"work": "2000_Nobody_Here", "reason": "r", "quote": QUOTE}}, "'2000_Nobody_Here' is not a work key"),
        ({"key": "demo-set", "work_links": [], "add_work_links": []}, "work_links replaces the stored list"),
        ({"key": "demo-set", "checks": []}, "checks: never given for a resource"),
        ({"key": "demo-set", "colour": "red"}, "colour: Extra inputs"),
    ],
    ids=["no-kind", "no-description", "taken-key", "no-key", "unknown-resource", "unknown-work", "links-twice", "own-field", "unknown-field"],
)
def test_a_refused_resource_names_its_reason_and_nothing_of_the_call_is_written(full: Path, resource: dict[str, Any], reason: str) -> None:
    before = _records(full)
    with pytest.raises(ValueError, match=reason):
        _store(full, {"works": [{"key": ALPHA, "display": {"description": "new"}}], "resources": [resource]})
    assert _records(full) == before


def test_a_given_claim_replaces_the_stored_one_and_each_quote_gets_its_status(project: Path) -> None:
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
    assert alpha.use == before.claims.use  # a claim not given stays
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
    assert work.metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(data).hexdigest(), source="lee.pdf")  # no path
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
    assert [item.id for item in store.load_project(project).exclusions] == [BETA]


def test_a_filed_pdf_whose_title_is_not_on_its_first_pages_is_stored_with_a_warning(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project.parent / "other.pdf").write_bytes(_pdf(["Noise schedules for image diffusion", "nothing else"]))
    path = _file(project, {"works": [{"key": BETA, "pdf": "other.pdf"}]})
    assert cli.main(["store", "--project", str(project), "--cache", str(project.parent / "cache"), str(path)]) == 0
    assert store.load_project(project).works[BETA].metadata.pdf is not None  # filed anyway
    warnings = [line for line in capsys.readouterr().out.splitlines() if line.startswith("warning: ")]
    assert len(warnings) == 1
    assert warnings[0].startswith(f"warning: {BETA}: ")
    assert "'Graph networks'" in warnings[0]


def test_a_claim_naming_a_number_none_of_its_quotes_holds_is_stored_with_a_warning(project: Path) -> None:
    claims = {
        "result": {"text": "It reaches 59 % in 12 runs.", "quote": "It reaches 58.97% on average."},  # 59 rounds from 58.97; 12 stands nowhere
        "limit": {"text": "It fails after 45 epochs.", "quote": QUOTE, "supporting": [{"quote": "Training stops after 45 epochs."}]},
        "use": {"text": "It serves 3 groups.", "quote": QUOTE},  # a whole number up to 10 is none
    }
    stored = _store(project, {"works": [{"key": ALPHA, "claims": claims}]})
    assert stored.warnings == (f"{ALPHA}: claim result names 12, which none of its quotes holds; add a `supporting` quote that does",)
    assert set(store.load_project(project).works[ALPHA].claims.model_dump(exclude_none=True)) == {"result", "limit", "use"}  # all stored anyway


def test_the_command_names_the_place_of_every_quote_it_could_not_confirm(full: Path, capsys: pytest.CaptureFixture[str]) -> None:
    long = "none of these words\nstands in the paper " + "x" * 60
    alpha = {
        "key": ALPHA,
        "claims": {"result": {"text": "t", "quote": QUOTE, "supporting": [{"quote": FURTHER}, {"quote": NOWHERE}]}, "limit": {"text": "t"}},
        "matrix": {"scope": {"text": "s", "quote": QUOTE}, "quotes": {"a": {"quote": long}}},
        "slide": {"core": {"text": "c", "quote": NOWHERE}},
        "add_implementations": [APPROACH | {"how": {"text": "h", "quote": NOWHERE}}],
        "add_relations": [
            {"role": "uses", "target": BETA, "detail": "d", "quote": QUOTE},
            {"role": "extends", "target": BETA, "detail": "d", "quote": NOWHERE},
        ],
    }
    beta = {"key": BETA, "relations": [{"role": "uses", "target": ALPHA, "detail": "d", "quote": QUOTE}]}  # no PDF
    resource = {
        "key": "demo-set",
        "described_by": {"work": BETA, "reason": "r", "quote": QUOTE},
        "add_work_links": [{"work": ALPHA, "role": "uses", "reason": "r", "quote": NOWHERE}],
    }
    path = _file(full, {"works": [alpha, beta], "resources": [resource]})
    assert cli.main(["store", "--project", str(full), "--cache", str(full.parent / "cache"), str(path)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert printed[printed.index("quote statuses: no_text 2, unverified 7, verified 4") + 1 :] == [
        f"{ALPHA} claims.limit: unverified: no quote",  # the test's file lists the slots sorted
        f'{ALPHA} claims.result.supporting[1]: unverified: "{NOWHERE}"',
        f'{ALPHA} matrix.quotes.a: unverified: "none of these words stands in the paper {"x" * 40}…"',
        f'{ALPHA} slide.core: unverified: "{NOWHERE}"',
        f'{ALPHA} add_implementations[0].how: unverified: "{NOWHERE}"',
        f'{ALPHA} add_relations[1]: unverified: "{NOWHERE}"',
        f'{BETA} relations[0]: no_text: "{QUOTE}"',
        f'demo-set described_by: no_text: "{QUOTE}"',
        f'demo-set add_work_links[0]: unverified: "{NOWHERE}"',
    ]


def test_a_given_assignment_no_method_group_connects_is_stored_with_a_warning(project: Path) -> None:
    taxonomy: dict[str, list[dict[str, Any]]] = {
        "guiding_questions": [{"id": f"Q{n}", "name": f"Question {n}", "task": "t", "description": "d"} for n in (1, 2, 3)],
        "building_blocks": [{"id": f"B{n}", "name": f"Block {n}", "description": "d"} for n in (1, 2, 3)],
        "method_groups": [{"id": f"G{n}", "name": f"Group {n}", "description": "d", "guides": [f"Q{n}"], "members": [f"B{n}"]} for n in (1, 2)],
    }
    taxonomy["method_groups"][1]["children"] = ["G3"]
    taxonomy["method_groups"].append({"id": "G3", "name": "Group 3", "description": "d", "guides": [], "members": ["B4"]})
    taxonomy["building_blocks"].append({"id": "B4", "name": "Block 4", "description": "d"})
    for name, entries in taxonomy.items():
        (project / "records" / "taxonomy" / f"{name}.yaml").write_text(yaml.safe_dump(entries), encoding="utf-8")

    def approach(name: str, *pairs: tuple[str, str]) -> dict[str, Any]:
        return APPROACH | {"name": name, "assignments": [{"block": block, "question": question} for block, question in pairs]}

    # connected, connected over a subgroup, not connected, named by no group
    given = approach("Encoder", ("B1", "Q1"), ("B4", "Q2"), ("B1", "Q2"), ("B3", "Q3"))
    stored = _store(project, {"works": [{"key": ALPHA, "implementations": [given]}]})
    (warning,) = stored.warnings
    assert warning.startswith(f"{ALPHA}: implementation 'Encoder' assigns B1 to Q2, ")
    stored = _store(project, {"works": [{"key": ALPHA, "add_implementations": [approach("Decoder", ("B3", "Q1"))]}]})
    (warning,) = stored.warnings  # the assignment stored before is not given again
    assert warning.startswith(f"{ALPHA}: implementation 'Decoder' assigns B3 to Q1, ")
    assert [len(item.assignments) for item in store.load_project(project).works[ALPHA].implementations] == [4, 1]  # all stored anyway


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


def test_the_slide_section_locates_its_statements_merges_into_the_stored_slide_and_null_removes_it(project: Path) -> None:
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
    assert second.scope is not None
    assert second.model_copy(update={"scope": None}) == first  # a field not given stays
    _store(project, {"works": [{"key": ALPHA, "display": {"title": "Diffusion models"}}]})  # a slide not given stays
    assert store.load_project(project).works[ALPHA].slide == second
    stored = _store(project, {"works": [{"key": ALPHA, "slide": None}]})
    assert store.load_project(project).works[ALPHA].slide is None
    assert stored.lines == (f"stored {ALPHA}: cleared slide",)
    with pytest.raises(ValueError, match="nothing was written"):
        _store(project, {"works": [{"key": ALPHA, "slide": {"figures": [[{"page": 1, "caption": "Figure 1"}]] * 4}}]})


def test_the_command_excludes_a_candidate_a_work_and_a_resource_and_keeps_each_recorded_reason(project: Path) -> None:
    found = {"id": "W77", "title": "Unrelated", "discoveries": [{"run": "q1", "route": "query", "query": "diffusion models"}]}
    candidates.record(project, candidates.load(project, ()), schema.Candidate.model_validate(found))
    resource = schema.Resource(key="demo-set", kind="dataset", name="Demo", description="d")
    store.write_record(project / "records" / "resources" / "demo-set.yaml", resource)
    path = _file(project, {"exclude": ["W77", {"id": BETA, "reason": "off topic"}, BETA]})
    assert cli.main(["store", "--project", str(project), "--cache", str(project.parent / "cache"), str(path)]) == 0
    stored = _store(project, {"exclude": [{"id": "W77", "reason": "a later reason"}, "demo-set"]})
    default = "excluded by the operating agent (store)"
    recorded = store.load_project(project).exclusions
    assert [(item.id, item.reason) for item in recorded] == [("W77", default), (BETA, "off topic"), ("demo-set", default)]
    assert stored.excluded == ("demo-set",)
    before = _records(project)
    for value, reason in (("W78", "'W78' is neither a candidate nor a work or resource"), ({"id": BETA}, "reason")):
        with pytest.raises(ValueError, match=reason):
            _store(project, {"exclude": [value]})
    assert _records(project) == before


CONFERENCE = "Proceedings of the 1995 International Conference on Flow Control"


@pytest.mark.parametrize(
    ("kind", "container", "online", "stored"),
    [
        ("proceedings-article", CONFERENCE, "2002-11-19", (1995, None)),
        ("proceedings-article", "Flow Control 1995 (FC 1995)", "2002-11-19", (1995, None)),  # one year, named twice
        ("proceedings-article", "Flow Control 1995 and 1996", "2002-11-19", (2002, "2002-11-19")),
        ("proceedings-article", "Flow Control 2004", "2002-11-19", (2002, "2002-11-19")),  # a later year
        ("proceedings-article", "Flow Control", "2002-11-19", (2002, "2002-11-19")),
        ("journal-article", CONFERENCE, "2002-11-19", (2002, "2002-11-19")),
    ],
    ids=["proceedings", "one-year-twice", "two-years", "later-year", "no-year", "journal"],
)
def test_a_new_conference_paper_takes_the_year_of_its_proceedings_for_its_key_and_label(
    project: Path, kind: str, container: str, online: str, stored: tuple[int, str | None]
) -> None:
    answer = {"id": "https://openalex.org/W5", "doi": "https://doi.org/10.1000/new", "title": "Image Synthesis with Graph Networks"}
    answer |= {"publication_year": 2002, "publication_date": online, "authorships": [{"author": {"display_name": "Ann Kim"}}]}
    registered = {"message": {"DOI": "10.1000/new", "type": kind, "container-title": [container]}}
    _store(project, {"works": [{"new": {"doi": "10.1000/new"}}]}, {NEW_DOI: answer, NEW_CROSSREF: registered})
    year, date = stored
    metadata = store.load_project(project).works[f"{year}_Kim_Image_Synthesis"].metadata
    assert (metadata.year, metadata.publication_date, metadata.citation_label) == (year, date, f"Kim ({year})")


def test_the_kind_proceedings_of_openalex_alone_also_dates_a_conference_paper() -> None:
    metadata = {"year": 2002, "publication_date": "1995-06-01", "publication": {"container_kind": "proceedings", "container": CONFERENCE}}
    assert publication.conference_dated(metadata) == metadata | {"year": 1995}  # a date of that year stays
    assert publication.conference_dated(metadata | {"year": 1995}) == metadata | {"year": 1995}
    assert publication.conference_dated({"year": 2002, "publication": None}) == {"year": 2002, "publication": None}
