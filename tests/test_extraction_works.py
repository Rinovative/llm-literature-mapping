"""Tests of the extraction step: prepare, per-item checks and ingest on a tiny synthetic project with three-page PDFs.

Responsibilities:
  - Check that prepare writes the page files and the task with the vocabulary, the work context and the relation
    candidates (OpenAlex `cites` targets and batch peers with their `cited` flags), and its refusals: folders inside the
    project, unknown or repeated keys, a missing PDF or sha256 mismatch, an existing page or task file each on its own and
    one work per kind of judgement
  - Check per kind of U+FFFE and unloadable character that the page file shows it so that a copied quote loads in YAML
    and gets the quote check's status: `verified_normalized` across a joined word or a shown hyphen, `needs_review`
    across a U+FFFD where the fuzzy stage accepts the passage, else `unverified`; for a U+FFFE that ends a page, that
    the next page's first character decides alike and a quote copied across the page break gets the same status
  - Check one full ingest with every written field kind, a typed relation beside the `cites` relation to the same target
    and the outcomes verified, verified_normalized, needs_review, accepted, refused (an implementation gap) and
    unanswered, and a folder that still loads; and that an answer written only from the structure the instructions state
    ingests without a refusal
  - Check one refusal per reason group (vocabulary, role and target, quote, page) with report rows that stay intact, that
    a page below 1 refuses only its item, the refusal of the whole call for a work or PDF that changed since prepare, for
    an implementation id another work holds and for an answer file outside the task or structure, and that a report that
    cannot be published leaves every record byte-identical

Design principles:
  - The project and the prepared task folder are built once per module from small dictionaries and in-test PDFs; every
    test that writes gets its own copy, so no fixture file and no real content is versioned
  - A failed publication is simulated by replacing `common.files.write_new_text`, so no test depends on folder permissions

This module does NOT:
  - Test the quote matching stages (test_evidence_quotes), the page-text cache (test_evidence_text) or the quote
    back-fill (test_extraction_quotes)
"""

import hashlib
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from src import common, evidence
from src.extraction import extraction_inputs as inputs
from src.extraction import extraction_works as works
from src.project import project_schema as schema
from src.project import project_store as store

ALPHA = "2020_Alpha_Network"
BETA = "2021_Beta_Network"
GAMMA = "2019_Gamma_Network"
DASH = chr(0x2013)  # the "not applicable" matrix code
PAGES = (
    "The model conserves the total mass of all particles exactly. Momentum is conser-",
    "ved by the pairwise update in each step. Energy drifts slowly over long rollouts in every test case.",
    "The graph network learns the particle interactions from simulation data.",
)
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "inclusion_criteria": ["learned surrogate of a physical simulation"],
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "tiers": [
        {"key": "K1", "label": "Core", "description": "core work", "core": True},
        {"key": "V", "label": "Other", "description": "o", "core": False},
    ],
    "matrix": {
        "key": "cq",
        "label": "Conserved",
        "columns": [{"key": "mass", "label": "Mass"}, {"key": "energy", "label": "Energy"}, {"key": "momentum", "label": "Momentum"}],
        "codes": [{"code": "R", "meaning": "fixed identity"}, {"code": "?", "meaning": "open"}, {"code": DASH, "meaning": "not applicable"}],
    },
}
TAXONOMY: dict[str, list[dict[str, Any]]] = {
    "guiding_questions": [{"id": "Q1", "name": "How to keep mass?", "task": "Keep mass", "description": "d"}],
    "topic_clusters": [{"key": "time", "label": "Time", "short": "T"}, {"key": "space", "label": "Space", "short": "S"}],
    "method_groups": [],
    "building_blocks": [{"id": "A1", "name": "Pair update", "description": "d", "appended": False}],
    "method_families": [{"code": "GNN", "label": "Graph network"}],
    "physics": [{"code": "G", "label": "Granular"}],
    "keywords": [],
}
OPENALEX = {"status": "unverified", "source": {"artifact": "openalex", "ref": "W1"}}
LEGACY = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/B1"}}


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


def _work(key: str, legacy_id: str, pdf: bytes | None, **fields: object) -> dict[str, Any]:
    metadata: dict[str, Any] = {"title": f"{legacy_id} title", "citation_label": legacy_id, "authors": ["A. Author"], "year": int(key[:4])}
    if pdf is not None:
        metadata |= {"doi": f"10.1000/{legacy_id}", "pdf": {"name": f"{key}.pdf", "sha256": hashlib.sha256(pdf).hexdigest()}}
    return {"key": key, "legacy_id": legacy_id, "metadata": metadata, "classification": {"core": False}, "display": {"title": key}, **fields}


def _write_work(project: Path, data: dict[str, Any]) -> None:
    store.write_record(project / "works" / f"{data['key']}.yaml", schema.Work.model_validate(data))


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a folder with the project (three works), the cache and the task folder prepared for ALPHA and BETA."""
    root = tmp_path_factory.mktemp("base")
    project = root / "project"
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (project / name).mkdir(parents=True)
    (root / "cache").mkdir()
    store.write_record(project / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name, entries in TAXONOMY.items():
        (project / "taxonomy" / f"{name}.yaml").write_text(yaml.safe_dump(entries), encoding="utf-8")
    alpha, beta = _pdf(PAGES), _pdf(PAGES[2:])
    (project / "pdfs" / f"{ALPHA}.pdf").write_bytes(alpha)
    (project / "pdfs" / f"{BETA}.pdf").write_bytes(beta)
    cites = {"id": "r1", "role": "cites", "target": GAMMA, "detail": "cites", "citing": OPENALEX}
    _write_work(project, _work(ALPHA, "W1", alpha, relations=[cites]))
    _write_work(project, _work(BETA, "W2", beta))
    _write_work(project, _work(GAMMA, "W3", None, classification={"core": True, "tier": "K1"}))
    works.prepare_extraction(project, [ALPHA, BETA], root / "tasks", root / "cache")
    return root


@pytest.fixture
def root(base: Path, tmp_path: Path) -> Path:
    """Return a writable copy of the module's folder."""
    return Path(shutil.copytree(base, tmp_path / "root"))


def _answer(root: Path, entries: list[dict[str, Any]]) -> None:
    (root / "tasks" / works.ANSWER_FILE).write_text(yaml.safe_dump({"works": entries}), encoding="utf-8")


def _ingest(root: Path) -> works.ExtractionReport:
    return works.ingest_extraction(root / "project", root / "tasks", root / "cache")


def _records(root: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (root / "project" / "works").iterdir()}


def _edit_alpha(root: Path, change: Callable[[dict[str, Any]], object]) -> None:
    data = store.load_project(root / "project").works[ALPHA].model_dump(mode="json")
    change(data)
    _write_work(root / "project", data)


def _evidence(page: int, quote: str, text: str = "Stated.") -> dict[str, Any]:
    return {"text": text, "page": page, "place": "Section 2", "quote": quote}


def _unwritable(path: Path, _text: str) -> None:
    msg = f"{path} is not writable"
    raise PermissionError(msg)


def test_prepare_writes_the_page_files_and_the_task(base: Path) -> None:
    task = works.ExtractionTask.model_validate(store.read_yaml(base / "tasks" / works.TASK_FILE))
    vocabulary = task.vocabulary
    assert (task.project, task.inclusion_criteria) == ("Demo", SETTINGS["inclusion_criteria"])  # the project judged against
    assert (task.language, [tier.key for tier in vocabulary.tiers], [cluster.key for cluster in vocabulary.clusters]) == (
        "en",
        ["K1", "V"],
        ["time", "space"],
    )
    assert ([q.id for q in vocabulary.questions], [b.id for b in vocabulary.blocks], [p.code for p in vocabulary.physics]) == (["Q1"], ["A1"], ["G"])
    assert [family.code for family in vocabulary.method_tags] == ["GNN"]
    assert vocabulary.matrix is not None
    assert [code.code for code in vocabulary.matrix.codes] == ["R", "?", DASH]
    assert set(vocabulary.roles) == {"extends", "uses", "compares"}
    alpha, beta = task.works
    assert (alpha.key, alpha.pages, alpha.page_file, alpha.doi, alpha.authors) == (ALPHA, 3, f"{ALPHA}.pages.txt", "10.1000/W1", ["A. Author"])
    assert [(c.key, c.cited) for c in alpha.candidates] == [(GAMMA, True), (BETA, False)]  # key order, the peer not cited
    assert [(c.key, c.cited) for c in beta.candidates] == [(ALPHA, False)]
    pages = (base / "tasks" / f"{ALPHA}.pages.txt").read_text(encoding="utf-8")
    assert pages.index("=== page 1 ===") < pages.index("=== page 2 ===") < pages.index("=== page 3 ===") < pages.index("graph network")


def _files(root: Path) -> list[Path]:
    """Return the paths below the root outside the page-text cache, which a PDF read may fill before a refusal."""
    return sorted(path for path in root.rglob("*") if path.relative_to(root).parts[0] != "cache")


@pytest.mark.parametrize(
    ("raw", "shown", "status"),
    [
        ("ope\uffferator", "operator", "verified_normalized"),  # pdfium's shape: no break after the mark
        ("ope\ufffe\r\nrator", "operator", "verified_normalized"),
        ("cafe\u0301\ufffehaus", "caf\u00e9haus", "verified_normalized"),  # composed before the letter test
        ("Navier\ufffeStokes", "Navier-Stokes", "verified_normalized"),
        ("Navier\ufffe \r\n\tStokes", "Navier-Stokes", "verified_normalized"),  # the spaces and the break go
        ("\ufffe".join("ABCDEFGHIJKL"), "-".join("ABCDEFGHIJKL"), "verified_normalized"),
        ("GOOP\ufffe3D", "GOOP\ufffd3D", "needs_review"),
        ("t0 + \ufffet", "t0 + \ufffdt", "needs_review"),  # an unmapped formula glyph
        ("x\x11y", "x\ufffdy", "needs_review"),
        ("\u00bd\ufffeexample", "\u00bd\ufffdexample", "needs_review"),  # a number sign, not a letter
    ],
)
def test_a_quote_copied_from_the_page_file_loads_and_gets_the_check_status(raw: str, shown: str, status: str) -> None:
    page = f"The learned model uses {raw} in every rollout of the benchmark."
    rendered = inputs.render_pages([page]).removeprefix("=== page 1 ===\n").removesuffix("\n")
    assert rendered == f"The learned model uses {shown} in every rollout of the benchmark."
    quote = " ".join(rendered.split())  # the whole passage, copied as an agent writes it
    assert yaml.safe_load(f'quote: "{quote}"') == {"quote": quote}
    assert evidence.quotes.verify_quote(quote, [page], 1).status == status


@pytest.mark.parametrize(
    ("ending", "following", "shown"),
    [
        ("Navier\ufffe", "stokes follows", "Navier"),  # lowercase on the next page: a syllable break, the mark goes
        ("Navier\ufffe \r\n\t", "\n Stokes follows", "Navier-"),  # an uppercase letter: a hyphen, the trailing whitespace goes
        ("GOOP\ufffe", "3D follows", "GOOP\ufffd"),  # a digit: the mark stays, shown as U+FFFD
        ("GOOP\ufffe", " \n", "GOOP\ufffd"),  # an empty next page
        ("GOOP\ufffe", "", "GOOP\ufffd"),  # the last page
    ],
)
def test_a_page_final_mark_is_shown_by_the_first_character_of_the_next_page(ending: str, following: str, shown: str) -> None:
    pages = [f"The {ending}", following] if following else [f"The {ending}"]
    assert inputs.render_pages(pages).startswith(f"=== page 1 ===\nThe {shown}\n")


def test_the_page_after_a_page_final_mark_is_rendered_as_alone() -> None:
    following = "stokes\ufffe3D and Navier\ufffeStokes follow"
    alone = inputs.render_pages([following]).removeprefix("=== page 1 ===\n")
    assert inputs.render_pages(["Navier\ufffe", following]).endswith(f"=== page 2 ===\n{alone}")


def test_a_page_final_mark_read_across_the_page_break_verifies_with_the_quote_check() -> None:
    pages = ["The solver of Navier\ufffe", "Stokes equations follows here.", "In other\ufffe", "words the model is stable."]
    rendered = inputs.render_pages(pages)
    assert "of Navier-\n=== page 2 ===\nStokes equations" in rendered
    assert "In other\n=== page 4 ===\nwords" in rendered
    assert evidence.quotes.verify_quote("of Navier-Stokes equations", pages, 1).status == "verified_normalized"
    assert evidence.quotes.verify_quote("In otherwords the model is stable", pages, 3).status == "verified_normalized"


@pytest.mark.parametrize(
    ("pages", "quote", "status"),
    [
        (  # whitespace that str.strip removes at both page edges, not only spaces, tabs and line breaks
            [
                "The solver of Navier\U0000fffe\N{NO-BREAK SPACE}\N{LINE SEPARATOR}",
                "\N{PARAGRAPH SEPARATOR}\N{IDEOGRAPHIC SPACE}Stokes equations follow here.",
            ],
            "The solver of Navier-Stokes equations follow here.",
            "verified_normalized",
        ),
        (  # a lowercase character that is no word character: the quote check's pattern keeps the mark
            ["The solver of Navier\U0000fffe", "\N{CIRCLED LATIN SMALL LETTER A} marks the first case here."],
            "The solver of Navier\N{REPLACEMENT CHARACTER}\N{CIRCLED LATIN SMALL LETTER A} marks the first case here.",
            "needs_review",
        ),
    ],
)
def test_a_quote_copied_across_a_page_final_mark_gets_the_check_status(pages: list[str], quote: str, status: str) -> None:
    first, second = re.split(r"=== page \d ===\n", inputs.render_pages(pages))[1:]
    assert " ".join(f"{first.rstrip()}{second.lstrip()}".split()) == quote  # copied across the page break, its edges dropped
    assert evidence.quotes.verify_quote(quote, pages, 1).status == status


def _remove_pdf(root: Path) -> None:
    (root / "project" / "pdfs" / f"{ALPHA}.pdf").unlink()


def _replace_pdf(root: Path) -> None:
    (root / "project" / "pdfs" / f"{ALPHA}.pdf").write_bytes(_pdf(PAGES[:1]))


def _existing(name: str) -> Callable[[Path], None]:
    """Return a setup that places one earlier output file `name` in the task folder `new`."""

    def place(root: Path) -> None:
        (root / "new").mkdir()
        (root / "new" / name).write_text("earlier\n", encoding="utf-8")

    return place


@pytest.mark.parametrize(
    ("keys", "out", "setup", "refusal"),
    [
        ([ALPHA], "project/tasks", None, (ValueError, "must lie outside the project folder")),
        (["2020_Unknown_Work"], "new", None, (ValueError, r"unknown \['2020_Unknown_Work'\]")),
        ([ALPHA, ALPHA], "new", None, (ValueError, "known and distinct")),
        ([ALPHA], "new", _remove_pdf, (FileNotFoundError, "is missing")),
        ([ALPHA], "new", _replace_pdf, (ValueError, "has sha256")),
        ([BETA], "tasks", None, (FileExistsError, "output files exist")),
        ([BETA], "new", _existing(f"{BETA}.pages.txt"), (FileExistsError, rf"output files exist: \['[^']*/{BETA}\.pages\.txt'\]$")),
        ([BETA], "new", _existing(works.TASK_FILE), (FileExistsError, r"output files exist: \['[^']*/extraction\.task\.yaml'\]$")),
    ],
)
def test_prepare_refuses_invalid_inputs(
    root: Path, keys: list[str], out: str, setup: Callable[[Path], None] | None, refusal: tuple[type[Exception], str]
) -> None:
    if setup is not None:
        setup(root)
    before = _files(root)
    error, reason = refusal
    with pytest.raises(error, match=reason):
        works.prepare_extraction(root / "project", keys, root / out, root / "cache")
    assert _files(root) == before


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda data: data["claims"].update(result={"text": "R.", "locator": LEGACY}), "claims.result"),
        (lambda data: data["matrix"]["cells"].update(mass="R"), "matrix.cells.mass"),
        (
            lambda data: data["implementations"].append(
                {"legacy_id": "X1", "name": "N", "question": "Q", "task": "T", "how": {"text": "H.", "locator": LEGACY}}
            ),
            "implementations",
        ),
        (
            lambda data: data["relations"].append({"id": "r2", "role": "extends", "target": GAMMA, "detail": "d", "citing": LEGACY}),
            r"relations\[r2\]",
        ),
        (lambda data: data["classification"].update(cluster="time"), "classification.cluster"),
    ],
)
def test_prepare_refuses_a_work_with_a_judgement(root: Path, change: Callable[[dict[str, Any]], object], field: str) -> None:
    _edit_alpha(root, change)
    with pytest.raises(ValueError, match=rf"judgements already.*{ALPHA}: {field}"):
        works.prepare_extraction(root / "project", [ALPHA], root / "new", root / "cache")
    assert not (root / "new").exists()


def test_ingest_writes_every_accepted_field_kind(root: Path) -> None:
    beta = (root / "project" / "works" / f"{BETA}.yaml").read_bytes()
    implementation = {
        "name": "Pair update",
        "question": "Q1",
        "specific_question": "Which pairs?",
        "task": "Granular flow",
        "blocks": ["A1"],
        "physics": ["G"],
        "transfer_physics": ["G"],
        "how": _evidence(3, "The graph network learns the particle interactions", "Learns the interactions."),
        "transfer": "Carries over.",
    }
    answer = {
        "key": ALPHA,
        "tier": "K1",
        "cluster": "time",
        "also_clusters": ["space"],
        "method_tags": ["GNN"],
        "result": _evidence(1, "The model conserves the total mass of all particles", "Mass is kept."),
        "limit": _evidence(1, "Energy drifts slowly over long rollouts in every test case", "Energy drifts."),
        "scope": _evidence(1, "Momentum is conserved by the pairwise update in each step", "Pairwise momentum."),
        "cells": {
            "mass": {"code": "R", "page": 1, "place": "Abstract", "quote": "conserves the total mass of all particles exactly"},
            "energy": {"code": "?"},
            "momentum": {"code": DASH},
        },
        "implementations": [{**implementation, "blocks": ["A9"]}, implementation],
        "relations": [{**_relation(BETA, "uses"), "detail": "Uses its data."}, _relation(GAMMA, "extends")],  # GAMMA: the cites target
    }
    _answer(root, [answer])
    report = _ingest(root)
    assert {(row.work, row.item): row.outcome for row in report.items} == {
        (ALPHA, "classification.tier"): "accepted",
        (ALPHA, "classification.cluster"): "accepted",
        (ALPHA, "classification.also_clusters"): "accepted",
        (ALPHA, "classification.method_tags"): "accepted",
        (ALPHA, "claims.result"): "verified",
        (ALPHA, "claims.limit"): "needs_review",
        (ALPHA, "matrix.scope"): "verified_normalized",
        (ALPHA, "matrix.cells.mass"): "verified",
        (ALPHA, "matrix.cells.energy"): "accepted",
        (ALPHA, "matrix.cells.momentum"): "accepted",
        (ALPHA, "implementations[1]"): "refused",
        (ALPHA, "implementations[2]"): "verified",
        (ALPHA, "relations[1]"): "verified",
        (ALPHA, "relations[2]"): "verified",
        (BETA, "work"): "unanswered",
    }
    assert report.totals() == {"verified": 5, "verified_normalized": 1, "needs_review": 1, "accepted": 6, "refused": 1, "unanswered": 1}
    work = store.load_project(root / "project").works[ALPHA]
    pdf = schema.SourceRef(artifact="pdf", ref=f"{ALPHA}.pdf")
    classification = work.classification
    assert (classification.tier, classification.core, classification.cluster, classification.also_clusters, classification.method_tags) == (
        "K1",
        True,
        "time",
        ["space"],
        ["GNN"],
    )
    quote = "The model conserves the total mass of all particles"
    result = schema.Statement(text="Mass is kept.", locator=schema.Locator(page=1, place="Section 2", quote=quote, status="verified", source=pdf))
    assert work.claims.result == result
    assert work.claims.limit is not None
    assert (work.claims.limit.locator.status, work.claims.limit.locator.page) == ("needs_review", 2)
    assert work.matrix.scope is not None
    assert (work.matrix.scope.locator.status, work.matrix.scope.locator.page) == ("verified_normalized", 1)
    assert work.matrix.cells == {"mass": "R", "energy": "?", "momentum": DASH}
    cell = schema.Locator(page=1, place="Abstract", quote="conserves the total mass of all particles exactly", status="verified", source=pdf)
    assert work.matrix.locators == {"mass": cell}
    (written,) = work.implementations
    assert (written.legacy_id, written.question, written.task, written.physics) == (f"{ALPHA}-i2", "How to keep mass?", "Granular flow", ["G"])
    assert written.assignments == [schema.Assignment(block="A1", task="Keep mass")]
    assert written.how.locator.status == "verified"
    assert written.transfer is not None
    assert written.transfer.locator == schema.Locator(status="unverified", source=schema.SourceRef(artifact="agent", ref="extraction"))
    assert [(relation.id, relation.role, relation.target) for relation in work.relations] == [
        ("r1", "cites", GAMMA),
        ("r2", "uses", BETA),
        ("r3", "extends", GAMMA),
    ]
    assert (work.relations[1].detail, work.relations[1].citing.page, work.relations[1].citing.source) == ("Uses its data.", 3, pdf)
    assert (root / "project" / "works" / f"{BETA}.yaml").read_bytes() == beta
    text = (root / "tasks" / works.REPORT_FILE).read_text(encoding="utf-8")
    assert text == works.render_extraction_report(report)
    assert "| implementations[1] |" in text


def _relation(target: str, role: str, page: int = 3) -> dict[str, Any]:
    return {
        "target": target,
        "role": role,
        "detail": "d",
        "page": page,
        "place": "p",
        "quote": "learns the particle interactions from simulation data",
    }


def test_an_answer_written_from_the_stated_structure_ingests(root: Path) -> None:
    task = works.ExtractionTask.model_validate(store.read_yaml(root / "tasks" / works.TASK_FILE))
    stated = (group.split(", ") for group in re.findall(r"\{(.*?)\}", " ".join(task.instructions)))
    work, evidence, bare_cell, cell, implementation, how, relation = stated  # in the order the instructions state them
    values: dict[str, Any] = {
        "key": ALPHA,
        "tier": "K1",
        "cluster": "time",
        "also_clusters": ["space"],
        "method_tags": ["GNN"],
        "page": 3,
        "quote": "The graph network learns the particle interactions",
        "code": "R",
        "question": "Q1",
        "blocks": ["A1"],
        "physics": ["G"],
        "transfer_physics": ["G"],
        "target": BETA,
        "role": "uses",
    }

    def written(names: list[str], **parts: object) -> dict[str, Any]:
        """Return an answer part with exactly the stated names; a name without a value here is free text."""
        return {name: parts[name] if name in parts else values.get(name, "Stated.") for name in names}

    quoted = written(evidence)
    entry = written(
        work,
        result=quoted,
        limit=quoted,
        scope=quoted,
        cells={"energy": written(bare_cell, code="?"), "mass": written(cell)},
        implementations=[written(implementation, how=written(how))],
        relations=[written(relation)],
    )
    _answer(root, [entry])
    assert _ingest(root).totals() == {"verified": 6, "verified_normalized": 0, "needs_review": 0, "accepted": 5, "refused": 0, "unanswered": 1}


@pytest.mark.parametrize(
    ("answer", "reasons"),
    [
        (
            {
                "tier": "X",
                "cluster": "time",
                "also_clusters": ["time"],
                "method_tags": ["CNN", "GNN", "GNN"],
                "cells": {"water": {"code": "?"}, "bad|key": {"code": "?"}, "mass": {"code": "R+Z"}},
                "implementations": [
                    {
                        "name": "N",
                        "question": "Q9",
                        "task": "T",
                        "blocks": ["A1", "A9"],
                        "physics": ["Z"],
                        "how": _evidence(3, "The graph network learns"),
                    }
                ],
            },
            {
                "classification.tier": "unknown tier",
                "classification.also_clusters": "cluster 'time' repeated in also_clusters",
                "classification.method_tags": r"unknown method tag \['CNN'\]; repeated method tag \['GNN'\]",
                "matrix.cells.water": "unknown column 'water'",
                "matrix.cells.bad|key": r"unknown column 'bad\|key'",
                "matrix.cells.mass": "unknown code 'Z'",
                "implementations[1]": r"unknown guiding question 'Q9'; unknown block \['A9'\]; unknown physics code \['Z'\]",
            },
        ),
        (
            {
                "relations": [
                    _relation(BETA, "cites"),
                    _relation(ALPHA, "uses"),
                    _relation("2018_Delta_Work", "uses"),
                    _relation(BETA, "uses"),
                    _relation(BETA, "uses"),
                ]
            },
            {
                "relations[1]": "role 'cites' is not one of",
                "relations[2]": f"target '{ALPHA}' is not a candidate",
                "relations[3]": "target '2018_Delta_Work' is not a candidate",
                "relations[5]": "listed before",
            },
        ),
        (
            {
                "result": _evidence(1, "Nothing like this sentence appears anywhere in the paper"),
                "cells": {"mass": {"code": "R"}, "energy": {"code": "?", "page": 1}},
            },
            {
                "claims.result": "quote unverified",
                "matrix.cells.mass": "needs page, place and quote",
                "matrix.cells.energy": "needs page, place and quote",
            },
        ),
        (
            {"limit": _evidence(9, "Energy drifts slowly over long rollouts"), "relations": [_relation(GAMMA, "extends", page=4)]},
            {"claims.limit": r"page 9 is outside 1\.\.3", "relations[1]": r"page 4 is outside 1\.\.3"},
        ),
    ],
    ids=["vocabulary", "role-and-target", "quote", "page"],
)
def test_ingest_refuses_items_per_reason_group(root: Path, answer: dict[str, Any], reasons: dict[str, str]) -> None:
    _answer(root, [{"key": ALPHA, **answer}])
    rows = {row.item: row for row in _ingest(root).items if row.work == ALPHA}
    for item, reason in reasons.items():
        assert rows[item].outcome == "refused", item
        assert re.search(reason, rows[item].reason), (item, rows[item].reason)
    store.load_project(root / "project")
    table = [line for line in (root / "tasks" / works.REPORT_FILE).read_text(encoding="utf-8").splitlines() if line.startswith(f"| {ALPHA} |")]
    assert len(table) == len(rows)
    assert all(len(re.findall(r"(?<!\\)\|", line)) == 8 for line in table), table  # the seven cells of the header


def test_ingest_refuses_a_page_below_one_only_for_its_item(root: Path) -> None:
    quote = "learns the particle interactions from simulation data"
    cell = {"code": "R", "page": -1, "place": "p", "quote": quote}
    _answer(root, [{"key": ALPHA, "tier": "K1", "result": _evidence(0, quote), "cells": {"mass": cell}, "relations": [_relation(GAMMA, "uses", 0)]}])
    rows = {row.item: (row.outcome, row.reason) for row in _ingest(root).items if row.work == ALPHA}
    assert rows == {
        "classification.tier": ("accepted", ""),
        "claims.result": ("refused", "page 0 is outside 1..3"),
        "matrix.cells.mass": ("refused", "page -1 is outside 1..3"),
        "relations[1]": ("refused", "page 0 is outside 1..3"),
    }
    work = store.load_project(root / "project").works[ALPHA]
    assert (work.classification.tier, work.claims.result, work.matrix.cells, len(work.relations)) == ("K1", None, {}, 1)


def _retitle(data: dict[str, Any]) -> None:
    data["metadata"]["title"] = "Edited title"


def _judge(data: dict[str, Any]) -> None:
    data["classification"]["method_tags"] = ["GNN"]


def _revise_pdf(root: Path) -> None:
    """Replace ALPHA's PDF by another one with the same page count and record its sha256."""
    pdf = _pdf((PAGES[1], PAGES[0], PAGES[2]))
    (root / "project" / "pdfs" / f"{ALPHA}.pdf").write_bytes(pdf)
    _edit_alpha(root, lambda data: data["metadata"]["pdf"].update(sha256=hashlib.sha256(pdf).hexdigest()))


def _collide(root: Path) -> None:
    """Let GAMMA hold the id that ALPHA's first implementation gets, and answer ALPHA with one implementation."""
    gamma = store.load_project(root / "project").works[GAMMA].model_dump(mode="json")
    gamma["implementations"] = [{"legacy_id": f"{ALPHA}-i1", "name": "N", "question": "Q", "task": "T", "how": {"text": "H.", "locator": LEGACY}}]
    _write_work(root / "project", gamma)
    how = _evidence(3, "The graph network learns the particle interactions")
    _answer(root, [{"key": ALPHA, "implementations": [{"name": "N", "question": "Q1", "task": "T", "blocks": ["A1"], "how": how}]}])


@pytest.mark.parametrize(
    ("change", "error", "reason"),
    [
        (lambda root: _edit_alpha(root, _judge), ValueError, f"judgements already.*{ALPHA}: classification.method_tags"),
        (_replace_pdf, ValueError, "has sha256"),
        (_revise_pdf, ValueError, "prepare it again"),
        (lambda root: _edit_alpha(root, _retitle), ValueError, "prepare it again"),
        (_collide, ValueError, rf"{ALPHA}-i1 held by {GAMMA}"),
        (lambda root: _answer(root, [{"key": GAMMA}]), ValueError, rf"works outside the task \['{GAMMA}'\]"),
        (lambda root: _answer(root, [{"key": BETA}, {"key": BETA}]), ValueError, rf"works answered twice \['{BETA}'\]"),
        (lambda root: _answer(root, [{"key": BETA, "relations": [{"target": ALPHA, "role": "uses"}]}]), ValueError, "Field required"),
    ],
    ids=["judgement", "pdf", "revised-pdf", "record", "implementation-id", "outside", "twice", "structure"],
)
def test_ingest_refuses_the_whole_call(root: Path, change: Callable[[Path], object], error: type[Exception], reason: str) -> None:
    _answer(root, [{"key": ALPHA, "tier": "K1"}, {"key": BETA, "tier": "V"}])
    change(root)
    before = _records(root)
    with pytest.raises(error, match=reason):
        _ingest(root)
    assert _records(root) == before
    assert not (root / "tasks" / works.REPORT_FILE).exists()


@pytest.mark.parametrize(("failure", "error"), [("existing", FileExistsError), ("unwritable", PermissionError)])
def test_ingest_leaves_every_record_when_the_report_cannot_be_published(
    root: Path, monkeypatch: pytest.MonkeyPatch, failure: str, error: type[Exception]
) -> None:
    _answer(root, [{"key": ALPHA, "tier": "K1", "result": _evidence(1, "The model conserves the total mass of all particles")}])
    if failure == "existing":
        (root / "tasks" / works.REPORT_FILE).write_text("earlier report\n", encoding="utf-8")
    else:
        monkeypatch.setattr(common.files, "write_new_text", _unwritable)
    before = _records(root)
    with pytest.raises(error, match=r"extraction_report\.md"):
        _ingest(root)
    assert _records(root) == before
