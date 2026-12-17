"""Tests of the checked rule as the outputs apply it: the current bindings of the filed PDFs and the work an item cites.

Responsibilities:
  - Check that a filed PDF gives the binding of its page texts and that a work without PDF record, without sha256, with a
    missing file or with a sha256 mismatch has no binding but its reason, and that a missing cache folder is refused
  - Check that a work's own item takes its own binding, a resource's `described_by` the binding of the work it names and
    a resource's `work_links[<id>]` the binding of that link's work

Design principles:
  - One small PDF built in the test and written once per module; records are built in memory

This module does NOT:
  - Test the digest or the quote rule (test_project_checks owns them) or render an output
"""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from src.evidence import evidence_text as text
from src.outputs import outputs_checks as rule
from src.project import project_checks as checks
from src.project import project_schema as schema
from src.project import project_store as store

ALPHA, BETA, GAMMA, DELTA, EPSILON = "2020_Alpha_Network", "2021_Beta_Method", "2022_Gamma_Model", "2023_Delta_Test", "2024_Epsilon_Case"
BINDINGS = {
    ALPHA: schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="x"),
    BETA: schema.EvidenceBinding(pdf_sha256="c" * 64, pages_sha256="d" * 64, extractor="x"),
}
_VERIFIED = {"page": 1, "place": "Sec. 1", "quote": "q", "status": "verified", "source": {"artifact": "pdf", "ref": "x.pdf"}}


def _pdf(page_texts: tuple[str, ...]) -> bytes:
    """Build a PDF with one Helvetica line per page (the builder of test_evidence_text)."""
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


def _work(key: str, pdf: Mapping[str, Any] | None = None, **fields: object) -> schema.Work:
    metadata: dict[str, Any] = {"title": key, "citation_label": key} | ({"pdf": dict(pdf)} if pdf is not None else {})
    data = {"key": key, "legacy_id": f"P{key[:4]}", "metadata": metadata, "classification": {"core": True}, "display": {"title": key}}
    return schema.Work.model_validate(data | fields)


def _project(works: list[schema.Work]) -> store.Project:
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=1, refers=1)
    settings = schema.ProjectSettings(schema_version=2, name="t", title="T", language="en", search_allowed=False, edge_type_weights=weights)
    return store.Project(settings, store.Taxonomy((), (), (), (), (), (), ()), {work.key: work for work in works}, {})


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a folder with the project's `pdfs/` (Alpha filed, Delta and Epsilon present) and an empty `cache/`."""
    root = tmp_path_factory.mktemp("checks")
    (root / "project" / "pdfs").mkdir(parents=True)
    (root / "cache").mkdir()
    data = _pdf(("First page", "Second page"))
    for key in (ALPHA, DELTA, EPSILON):
        (root / "project" / "pdfs" / f"{key}.pdf").write_bytes(data)
    return root


def test_only_a_filed_pdf_that_matches_its_record_gives_a_binding(folder: Path) -> None:
    pdf = folder / "project" / "pdfs" / f"{ALPHA}.pdf"
    sha256 = hashlib.sha256(pdf.read_bytes()).hexdigest()
    works = [
        _work(ALPHA, {"name": f"{ALPHA}.pdf", "sha256": sha256}),
        _work(BETA),  # no PDF record
        _work(GAMMA, {"name": f"{GAMMA}.pdf", "sha256": sha256}),  # missing file
        _work(DELTA, {"name": f"{DELTA}.pdf", "sha256": "0" * 64}),  # sha256 mismatch
        _work(EPSILON, {"name": f"{EPSILON}.pdf"}),  # no sha256
    ]
    bindings, unbound = rule.current_bindings(folder / "project", _project(works), folder / "cache")
    assert dict(bindings) == {ALPHA: checks.binding(text.read_page_texts(pdf))}
    assert sorted(unbound) == sorted([BETA, GAMMA, DELTA, EPSILON])
    assert (unbound[BETA], unbound[EPSILON]) == ("no PDF declared", f"the record of PDF {EPSILON}.pdf has no sha256")
    assert unbound[GAMMA].endswith(f"{GAMMA}.pdf is missing")
    assert f"has sha256 {sha256}, the record names {'0' * 64}" in unbound[DELTA]


def test_a_missing_cache_folder_is_refused(folder: Path) -> None:
    with pytest.raises(FileNotFoundError, match="cache folder"):
        rule.current_bindings(folder / "project", _project([]), folder / "absent")


def _check(owner: schema.Work | schema.Resource, path: str, binding: schema.EvidenceBinding) -> schema.Check:
    digest = checks.item_digest(owner, path, binding)
    return schema.Check(field=path, outcome="confirmed", digest=digest, evidence=binding, worker="w", checker="c", run="run1")


def test_a_work_item_takes_its_own_binding() -> None:
    relation = {"id": "r1", "role": "cites", "target": BETA, "detail": "d", "citing": _VERIFIED}
    work = _work(ALPHA, relations=[relation])
    work = work.model_copy(update={"checks": [_check(work, "relations[r1]", BINDINGS[ALPHA])]})
    assert rule.checked(BINDINGS, work, "relations[r1]")
    assert not rule.checked({BETA: BINDINGS[ALPHA]}, work, "relations[r1]")  # the binding of another work


@pytest.mark.parametrize(("described", "linked", "expected"), [(ALPHA, BETA, True), (BETA, ALPHA, False)])
def test_a_resource_item_takes_the_binding_of_the_work_it_names(described: str, linked: str, *, expected: bool) -> None:
    """`described_by` names Alpha and the work link Beta; their checks use the bindings of `described` and `linked`."""
    data = {"key": "demo", "kind": "dataset", "name": "Demo", "description": "d"}
    data |= {"described_by": {"work": ALPHA, "reason": "describes", "locator": _VERIFIED}}
    data |= {"work_links": [{"id": "l1", "work": BETA, "role": "uses", "reason": "uses", "locator": _VERIFIED}]}
    resource = schema.Resource.model_validate(data)
    found = [_check(resource, "described_by", BINDINGS[described]), _check(resource, "work_links[l1]", BINDINGS[linked])]
    resource = resource.model_copy(update={"checks": found})
    assert rule.checked(BINDINGS, resource, "described_by") is expected
    assert rule.checked(BINDINGS, resource, "work_links[l1]") is expected
