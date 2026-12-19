"""Tests of the one-time re-key of a project folder: final names for the works with a checked bibliography, references and PDFs.

Responsibilities:
  - Build one small project folder once per session that holds every reference kind once: an exclusion, a hierarchy
    evidence, an implementation id of the form `<key>-i<n>`, relation targets (a work and a building block) with legacy
    implementation ids on both ends, PDF source references, a resource's `described_by` and work link, and alternatives
    with selectors and values at every reference position beside values that merely equal an old name, an audit entry
    (readings with an old implementation id, an old work key of a gone item and an old PDF source), a resource origin
    URL equal to an old PDF name, the legacy sidecar and the PDF source list; its work Alpha holds four current
    bibliographic checks against its filed PDF, its work Beta has no PDF
  - Check the renaming of the checked work whose year changed with its file, PDF and every reference, alternative values
    that change only at reference positions, the retained work without PDF, the four checks copied verbatim and current
    against the renamed PDF, the reports and carried files, and the load of the result
  - Check the admission: a work with stale stamps, a missing declared PDF or no stamps keeps its names with the reason
    next to a renamed checked work, and so does a work whose PDF PDFium cannot read, whose page-text cache entry is
    refused, whose four stamps hold one stale or whose PDF record has no sha256 (its filed PDF is copied without a
    comparison); a retained key or PDF name stays reserved without regard to case, a key that fits its data is kept
    against a changed work with deterministic collision suffixes, and a checked surname without transliteration keeps
    its names with the status "checked, naming unresolved"; a bibliography verified by agent on page images is admitted
    also without usable text, while four current checks on mixed evidence keep the names
  - Check that an audit entry is copied as history, only the implementation selector of its path renamed, that
    `origin_url` stays, and that a PDF source path holding U+2028 is carried intact
  - Check the refusals, one per class (a statement or resource check, a re-keyed source, an invalid source, a sha256
    mismatch, also of bytes PDFium cannot read, an undeclared PDF, a folder under a declared PDF name, a PDF source row
    of no work or with another work's PDF, keys or PDF names that repeat without regard to case, a retained PDF name that
    is another retained work's bare name, a cache inside the source or missing, a copy whose PDF gives another binding,
    a copy that lost a stamp or does not load, a failed PDF copy or report write, an existing target, a target that
    resolves into the source or into another project, a target that appears during the build) and that a refusal or a
    failed publication
    leaves no target, no partial folder and an unchanged source (but for its permanent lock file), also for a target
    written with `..`
  - Check that the source's project lock is held through the publication, so a writer of the source refuses then, and
    that an empty target, what a crash between the claim and the rename leaves, refuses the next re-key
  - Check that every file and folder of the copy, the PDF copy and the carried sidecar included, is fsynced before its
    rename, and the target's parent and each new folder above it after the rename (a spy on `os.fsync`)

Design principles:
  - The mount table names the root as ext4, so the source's lock is taken wherever the tests run
  - Folders are written by `write_record` from validated dictionaries; tests that need another source copy the template
  - Every filed PDF has the same bytes, so one binding, computed once per session into the session's page-text cache, is
    the current binding of every checked work

This module does NOT:
  - Test the key rule itself (test_project_keys owns it), the check digest (test_project_checks) or the store's
    validation (test_project_store)
"""

import dataclasses
import hashlib
import os
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel
from test_outputs_xlsx import _pdf

from llm_literature_mapping import common
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_rekey as rekey
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

OLD, NEW = "2019_Smith_Alpha_network", "2020_Smith_Alpha_network"  # the checked data says 2020, the key 2019
OLD_PDF, NEW_PDF = f"{OLD}_for_flows.pdf", f"{NEW}_for_flows.pdf"
BETA = "2021_Jones_Beta_method"  # its key fits its data, but it has no PDF
PDF_BYTES = _pdf(("Alpha network for flows",))
SHA = hashlib.sha256(PDF_BYTES).hexdigest()
GRAPH = {"artifact": "graph", "ref": "x"}
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/B023"}}
FROM_PDF = {"status": "unverified", "source": {"artifact": "pdf", "ref": OLD_PDF}}
FROM_NEW_PDF = {"status": "unverified", "source": {"artifact": "pdf", "ref": NEW_PDF}}
# The alternatives of ALPHA as (field, value, value after the re-keying): a string changes only at a reference position.
ALPHA_ALTERNATIVES: list[tuple[str, object, object]] = [
    ("metadata.title", OLD_PDF, OLD_PDF),
    ("metadata.title", OLD, OLD),
    ("legacy_id", f"{OLD}-i1", f"{OLD}-i1"),  # the work's own legacy id is no implementation id
    ("metadata.pdf.name", OLD_PDF, NEW_PDF),
    ("metadata.pdf", {"name": OLD_PDF}, {"name": NEW_PDF}),
    ("metadata", {"pdf": {"name": OLD_PDF}, "pdf.name": OLD_PDF}, {"pdf": {"name": NEW_PDF}, "pdf.name": OLD_PDF}),  # a key is one step
    ("claims.result", {"text": "t", "locator": FROM_PDF}, {"text": "t", "locator": FROM_NEW_PDF}),
    ("claims.result.locator.source.ref", OLD_PDF, NEW_PDF),  # the record's source there is a PDF
    (f"implementations[{OLD}-i1].how.locator.source.ref", OLD_PDF, OLD_PDF),  # the record's source there is the graph
    (f"implementations[{OLD}-i1].how", [OLD, {"work": OLD}, "other"], [OLD, {"work": OLD}, "other"]),  # no schema field holds a key there
    (f"implementations[{OLD}-i1].target", OLD, OLD),  # an implementation's target is a link, not a work
    (f"implementations[{OLD}-i1].legacy_id", f"{OLD}-i1", f"{NEW}-i1"),
    (f"implementations[{OLD}-i1]", {"legacy_id": f"{OLD}-i1", "name": OLD_PDF}, {"legacy_id": f"{NEW}-i1", "name": OLD_PDF}),
    (
        "relations",
        [
            {"role": "extends", "target": OLD, "legacy": {"from_implementation": f"{OLD}-i1", "to_implementation": f"{OLD}-i1"}},
            {"role": "uses_block", "target": OLD},  # a building-block target that equals a work key
        ],
        [
            {"role": "extends", "target": NEW, "legacy": {"from_implementation": f"{NEW}-i1", "to_implementation": f"{NEW}-i1"}},
            {"role": "uses_block", "target": OLD},
        ],
    ),
]
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
BLOCKS = [
    {"id": "A1", "name": "B1", "description": "d", "appended": False, "hierarchy": [{"child": "A2", "detail": "d", "evidence": [f"{OLD}-i1", "I2"]}]},
    {"id": "A2", "name": "B2", "description": "d", "appended": False},
]
TAXONOMY: dict[str, tuple[type[BaseModel], list[dict[str, Any]]]] = {
    "guiding_questions": (schema.GuidingQuestion, []),
    "topic_clusters": (schema.TopicCluster, []),
    "method_groups": (schema.MethodGroup, []),
    "building_blocks": (schema.BuildingBlock, BLOCKS),
    "method_families": (schema.CodeLabel, []),
    "physics": (schema.CodeLabel, []),
    "keywords": (schema.KeywordGroup, []),
}
REPORTS = {
    "legacy_unmapped.json": '{"papers[L-x].dateKey": 1}\n',
    "pdf_sources.tsv": "".join(
        map(store.pdf_sources_row, [store.PDF_SOURCES_HEADER, (OLD, OLD_PDF, "legacy/alpha.pdf", SHA), (BETA, "", "legacy/beta.pdf", "")])
    ),
}
ALL_PATHS = ", ".join(sorted(schema.BIBLIOGRAPHIC_PATHS))
LEE = "2019_Lee_Gamma_model"  # its checked data (`_lee`) give 2020_Lee_Gamma_model
REPEATED = "declared by more than one work, compared without regard to case"
BARE = "the bare PDF name of another retained work without PDF"


def _implementation(legacy_id: str) -> dict[str, Any]:
    return {"legacy_id": legacy_id, "name": "I", "question": "q", "task": "t", "how": {"text": "Uses a grid.", "locator": UNVERIFIED}}


def _work(key: str, label: str, year: int, title: str, metadata: dict[str, Any] | None = None, **fields: object) -> dict[str, Any]:
    data = {"title": title, "citation_label": label, "year": year} | (metadata or {})
    return {"key": key, "legacy_id": f"L-{key}", "metadata": data, "classification": {"core": False}, "display": {"title": title}} | fields


def _bibliography(pdf: str, family: str, year: int) -> dict[str, Any]:
    """Return metadata with the filed PDF and a published title-page bibliography of one author whose locators cite it."""

    def locator(quote: str) -> dict[str, Any]:
        return {"page": 1, "place": "title page", "quote": quote, "status": "verified", "source": {"artifact": "pdf", "ref": pdf}}

    locators = {"title": locator("t"), "byline": locator(family), "year": locator(str(year))}
    bibliography = {"version": "published", "names": [{"family": family}], **locators}
    return {"citation_label": f"{family} ({year})", "authors": [family], "pdf": {"name": pdf, "sha256": SHA}, "bibliography": bibliography}


def _lee(key: str, family: str = "Lee") -> dict[str, Any]:
    """Return a work whose checkable data (2020, `Gamma model`, the family) give `2020_<family>_Gamma_model`, its PDF `<key>.pdf`."""
    return _work(key, f"{family} (2020)", 2020, "Gamma model", _bibliography(f"{key}.pdf", family, 2020))


def _stamped(data: dict[str, Any], binding: schema.EvidenceBinding) -> dict[str, Any]:
    """Return the work data with the four bibliographic checks against the binding."""
    work, evidence = schema.Work.model_validate(data), binding.model_dump(mode="json")
    stamp = {"outcome": "confirmed", "evidence": evidence, "worker": "w", "checker": "c", "run": "title"}
    made = [stamp | {"field": path, "digest": checks.item_digest(work, path, binding)} for path in sorted(schema.BIBLIOGRAPHIC_PATHS)]
    return data | {"checks": made}


ALPHA = _work(
    OLD,
    "Smith (2020)",
    2020,
    "Alpha network for flows",
    metadata=_bibliography(OLD_PDF, "Smith", 2020),
    claims={"result": {"text": "It works.", "locator": FROM_PDF}},
    implementations=[_implementation(f"{OLD}-i1")],
    relations=[
        {
            "id": "r1",
            "role": "extends",
            "target": BETA,
            "detail": "d",
            "citing": UNVERIFIED,
            "legacy": {"kind": "edge", "from_implementation": f"{OLD}-i1", "to_implementation": "I2"},
        },
        {"id": "r2", "role": "uses_block", "target": "A1", "detail": "d", "citing": UNVERIFIED},
    ],
    alternatives=[{"field": field, "value": value, "source": GRAPH} for field, value, _ in ALPHA_ALTERNATIVES],
    audit=[  # history: only the implementation selector of the entry's path follows the re-key
        {
            "run": "run1",
            "field": f"implementations[{OLD}-i1].how",
            "action": "corrected",
            "previous": {"text": OLD, "locator": FROM_PDF},
            "readings": [
                {"field": f"implementations[{OLD}-i1].legacy_id", "value": f"{OLD}-i1", "source": FROM_PDF["source"]},
                {"field": "relations[r9].target", "value": OLD, "source": FROM_PDF["source"]},  # r9 is gone, its role unknown
            ],
            "reason": "r",
            "decided_by": "arbiter",
        },
        *(  # historical selectors outside the leading implementations list that equal an old implementation id stay
            {"run": "run1", "field": field, "action": "removed", "reason": "r", "decided_by": "arbiter"}
            for field in (f"relations[{OLD}-i1].target", f"matrix.cells.implementations[{OLD}-i1]")
        ),
    ],
)
BETA_WORK = _work(
    BETA,
    "Jones (2021)",
    2021,
    "Beta method",
    implementations=[_implementation("I2")],
    relations=[
        {
            "id": "r1",
            "role": "cites",
            "target": OLD,
            "detail": "d",
            "citing": UNVERIFIED,
            "legacy": {"kind": "edge", "from_implementation": "I2", "to_implementation": f"{OLD}-i1"},
        }
    ],
)
RESOURCE = {
    "key": "demo-data",
    "kind": "dataset",
    "name": "Demo data",
    "description": "d",
    "origin_url": OLD_PDF,  # a URL field, no PDF reference
    "described_by": {"work": OLD, "reason": "r", "locator": FROM_PDF},
    "work_links": [{"id": "l1", "work": OLD, "role": "uses", "reason": "r", "locator": UNVERIFIED}],
    "alternatives": [
        {"field": "name", "value": OLD, "source": GRAPH},
        {"field": "described_by.work", "value": OLD, "source": GRAPH},
        {"field": "work_links", "value": {"work": OLD, "source": "https://example.org/data"}, "source": GRAPH},
        {"field": "description", "value": {"artifact": "pdf", "ref": [OLD_PDF]}, "source": FROM_PDF["source"]},  # JSON, not a SourceRef
        {"field": "description", "value": {"locator": {"source": {"artifact": "pdf", "ref": OLD_PDF}}}, "source": GRAPH},  # nested too
    ],
}


def _write_folder(
    folder: Path,
    works: list[dict[str, Any]],
    resources: list[dict[str, Any]],
    pdfs: Mapping[str, bytes],
    *,
    referencing: bool,
) -> Path:
    """Write the project folder; `referencing` adds the exclusion and the hierarchy evidence that name the work OLD."""
    for name in ("taxonomy", "works", "resources", "pdfs", "reports"):
        (folder / name).mkdir(parents=True)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"exclusions": [OLD] if referencing else []}))
    for name, (model, entries) in TAXONOMY.items():
        selected = entries if referencing or name != "building_blocks" else []
        store.write_record(folder / "taxonomy" / f"{name}.yaml", [model.model_validate(entry) for entry in selected])
    for data in works:
        store.write_record(folder / "works" / f"{data['key']}.yaml", schema.Work.model_validate(data))
    for data in resources:
        store.write_record(folder / "resources" / f"{data['key']}.yaml", schema.Resource.model_validate(data))
    for name, content in pdfs.items():
        (folder / "pdfs" / name).write_bytes(content)
    return folder


def _files(folder: Path) -> dict[str, bytes]:
    """Return the bytes of every file below the folder by path, but of the permanent lock file the re-key holds."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.name != common.locks.PROJECT_LOCK
    }


def _mount_table(factory: pytest.TempPathFactory) -> Path:
    """Write a mount table naming the root as ext4 outside the test's folder, so the source's lock is taken wherever tests run."""
    mounts = factory.mktemp("mounts") / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    return mounts


@pytest.fixture(autouse=True)
def local_mounts(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at `_mount_table`."""
    monkeypatch.setattr(common.locks, "MOUNTS", _mount_table(tmp_path_factory))


@pytest.fixture(scope="session")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the page-text cache of the session, outside every project folder."""
    return tmp_path_factory.mktemp("cache")


@pytest.fixture(scope="session")
def binding(cache: Path, tmp_path_factory: pytest.TempPathFactory) -> schema.EvidenceBinding:
    """Return the current binding of PDF_BYTES, the binding of every filed PDF."""
    probe = tmp_path_factory.mktemp("probe") / "probe.pdf"
    probe.write_bytes(PDF_BYTES)
    return checks.binding(text.load_page_texts(probe, cache))


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory, binding: schema.EvidenceBinding) -> Path:
    """Return the project folder with every reference kind; tests only read it."""
    folder = tmp_path_factory.mktemp("rekey") / "project"
    _write_folder(folder, [_stamped(ALPHA, binding), BETA_WORK], [RESOURCE], {OLD_PDF: PDF_BYTES}, referencing=True)
    for name, report in REPORTS.items():
        (folder / "reports" / name).write_text(report, encoding="utf-8")
    return folder


@pytest.fixture(scope="session")
def rekeyed(template: Path, cache: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[rekey.RekeyResult, Path]:
    """Return the result and the folder of the re-keyed template."""
    target = tmp_path_factory.mktemp("rekeyed") / "out"
    with pytest.MonkeyPatch.context() as patch:  # a session fixture sets up before the autouse one
        patch.setattr(common.locks, "MOUNTS", _mount_table(tmp_path_factory))
        return rekey.rekey_project(template, target, cache), target


def test_a_changed_year_renames_the_checked_work_with_every_reference(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    result, target = rekeyed
    project = store.load_project(target)
    assert (dict(result.keys), result.changed_keys, result.changed_pdf_names) == ({OLD: NEW, BETA: BETA}, 1, 1)
    assert dict(result.retained) == {BETA: (rekey.UNCHECKED, "no PDF declared")}
    assert sorted(path.name for path in (target / "works").iterdir()) == [f"{NEW}.yaml", f"{BETA}.yaml"]
    alpha, beta = project.works[NEW], project.works[BETA]
    assert (alpha.key, alpha.legacy_id) == (NEW, f"L-{OLD}")
    assert alpha.metadata.pdf is not None
    assert alpha.metadata.pdf.name == NEW_PDF
    assert alpha.claims.result is not None
    assert alpha.claims.result.locator.source.ref == NEW_PDF
    assert alpha.implementations[0].legacy_id == f"{NEW}-i1"
    assert [relation.target for relation in alpha.relations] == [BETA, "A1"]
    legacy = alpha.relations[0].legacy
    assert legacy is not None
    assert (legacy.from_implementation, legacy.to_implementation) == (f"{NEW}-i1", "I2")
    assert beta.relations[0].target == NEW
    assert beta.relations[0].legacy == schema.RelationLegacy(kind="edge", from_implementation="I2", to_implementation=f"{NEW}-i1")
    assert project.settings.exclusions == [NEW]
    assert project.taxonomy.building_blocks[0].hierarchy[0].evidence == [f"{NEW}-i1", "I2"]
    resource = project.resources["demo-data"]
    assert resource.described_by is not None
    assert (resource.described_by.work, resource.described_by.locator.source.ref) == (NEW, NEW_PDF)
    assert [link.work for link in resource.work_links] == [NEW]


def test_the_four_checks_are_copied_verbatim_and_hold_against_the_renamed_pdf(
    rekeyed: tuple[rekey.RekeyResult, Path], template: Path, cache: Path, binding: schema.EvidenceBinding
) -> None:
    _, target = rekeyed
    alpha = store.load_project(target).works[NEW]
    assert alpha.checks == store.load_project(template).works[OLD].checks
    bibliography = alpha.metadata.bibliography
    assert bibliography is not None
    assert {locator.source.ref for locator in (bibliography.title, bibliography.byline, bibliography.year) if locator is not None} == {NEW_PDF}
    assert checks.binding(text.load_page_texts(target / "pdfs" / NEW_PDF, cache)) == binding
    assert all(checks.is_checked(alpha, path, binding) for path in schema.BIBLIOGRAPHIC_PATHS)


def test_alternative_values_change_only_at_reference_positions(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    project = store.load_project(target)
    expected = [(field.replace(f"[{OLD}-i1]", f"[{NEW}-i1]"), value) for field, _, value in ALPHA_ALTERNATIVES]
    assert [(alternative.field, alternative.value) for alternative in project.works[NEW].alternatives] == expected
    assert [(alternative.value, alternative.source.ref) for alternative in project.resources["demo-data"].alternatives] == [
        (OLD, "x"),
        (NEW, "x"),
        ({"work": NEW, "source": "https://example.org/data"}, "x"),
        ({"artifact": "pdf", "ref": [OLD_PDF]}, NEW_PDF),  # SourceRef-shaped JSON in a text field is no reference
        ({"locator": {"source": {"artifact": "pdf", "ref": OLD_PDF}}}, "x"),  # nor is a nested one: the schema decides, not the names
    ]


def test_audit_entries_stay_history_but_for_the_implementation_selector_of_their_path(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    project = store.load_project(target)
    renamed = ALPHA["audit"][0] | {"field": f"implementations[{NEW}-i1].how"}  # readings (old key, old PDF name) and previous stay
    assert project.works[NEW].audit == [schema.AuditEntry.model_validate(entry) for entry in (renamed, *ALPHA["audit"][1:])]
    assert project.resources["demo-data"].origin_url == OLD_PDF


def test_an_unchanged_key_keeps_its_record_but_for_the_renamed_references(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    relation = BETA_WORK["relations"][0]
    renamed = relation | {"target": NEW, "legacy": relation["legacy"] | {"to_implementation": f"{NEW}-i1"}}
    assert store.load_project(target).works[BETA] == schema.Work.model_validate(BETA_WORK | {"relations": [renamed]})


def test_the_pdf_is_copied_under_its_new_name_and_the_reports_are_written_and_carried(
    rekeyed: tuple[rekey.RekeyResult, Path], template: Path
) -> None:
    _, target = rekeyed
    assert _files(target / "pdfs") == {NEW_PDF: PDF_BYTES}
    assert (target / "reports" / "rekey.tsv").read_text(encoding="utf-8").splitlines() == [
        "old_key\tnew_key\told_pdf_name\tnew_pdf_name",
        f"{OLD}\t{NEW}\t{OLD_PDF}\t{NEW_PDF}",
        f"{BETA}\t{BETA}\t\t",
    ]
    assert f"| {BETA} | {rekey.UNCHECKED} | no PDF declared |" in (target / "reports" / "rekey.md").read_text(encoding="utf-8").splitlines()
    sidecar = Path("reports") / "legacy_unmapped.json"
    assert (target / sidecar).read_bytes() == (template / sidecar).read_bytes()  # its date keys use the preserved legacy ids
    assert (target / store.PDF_SOURCES).read_text(encoding="utf-8").splitlines()[1:] == [
        f"{NEW}\t{NEW_PDF}\tlegacy/alpha.pdf\t{SHA}",
        f"{BETA}\t\tlegacy/beta.pdf\t",
    ]
    assert sorted(_files(target / "reports")) == ["legacy_unmapped.json", "pdf_sources.tsv", "rekey.md", "rekey.tsv"]
    assert sorted(path.name for path in target.iterdir()) == ["pdfs", "project.yaml", "reports", "resources", "taxonomy", "works"]


def test_a_pdf_source_path_with_a_line_separator_is_carried_intact(template: Path, tmp_path: Path, cache: Path) -> None:
    source = shutil.copytree(template, tmp_path / "project")
    path = "legacy/al\N{LINE SEPARATOR}pha.pdf"  # a valid value of the list (`pdf_sources_row`), no line break of its rows
    rows = [store.PDF_SOURCES_HEADER, (OLD, OLD_PDF, path, SHA)]
    (source / store.PDF_SOURCES).write_text("".join(map(store.pdf_sources_row, rows)), encoding="utf-8")
    rekey.rekey_project(source, tmp_path / "out", cache)
    carried = (tmp_path / "out" / store.PDF_SOURCES).read_text(encoding="utf-8")
    assert carried == "".join(map(store.pdf_sources_row, [store.PDF_SOURCES_HEADER, (NEW, NEW_PDF, path, SHA)]))


def test_only_a_work_with_four_current_checks_gets_a_new_name(tmp_path: Path, cache: Path, binding: schema.EvidenceBinding) -> None:
    checked, stale, missing, unstamped = (f"{year}_Lee_Gamma_model" for year in (2019, 2018, 2017, 2016))
    stale_binding = binding.model_copy(update={"extractor": "older"})
    works = [_stamped(_lee(checked), binding), _stamped(_lee(stale), stale_binding), _stamped(_lee(missing), binding), _lee(unstamped)]
    pdfs = {f"{key}.pdf": PDF_BYTES for key in (checked, stale, unstamped)}  # the declared PDF of `missing` is not filed
    source = _write_folder(tmp_path / "project", works, [], pdfs, referencing=False)
    result = rekey.rekey_project(source, tmp_path / "out", cache)
    assert dict(result.keys) == {unstamped: unstamped, missing: missing, stale: stale, checked: "2020_Lee_Gamma_model"}
    assert dict(result.retained) == {
        unstamped: (rekey.UNCHECKED, f"missing or stale checks of {ALL_PATHS}"),
        missing: (rekey.UNCHECKED, f"PDF {missing}.pdf is missing"),
        stale: (rekey.UNCHECKED, f"missing or stale checks of {ALL_PATHS}"),
    }
    copied, original = store.load_project(tmp_path / "out"), store.load_project(source)
    assert all(copied.works[key] == original.works[key] for key in (stale, missing, unstamped))  # stale stamps stay as history
    assert _files(tmp_path / "out" / "pdfs") == {"2020_Lee_Gamma_model.pdf": PDF_BYTES, f"{stale}.pdf": PDF_BYTES, f"{unstamped}.pdf": PDF_BYTES}
    report = (tmp_path / "out" / "reports" / "rekey.md").read_text(encoding="utf-8")
    assert all(f"| {key} | {rekey.UNCHECKED} |" in report for key in (stale, missing, unstamped))


def _on_images(data: dict[str, Any], pdf: bytes) -> dict[str, Any]:
    """Return the work data with the four bibliographic checks on page images of the PDF, as the image readers write them."""
    work = schema.Work.model_validate(data)
    evidence = schema.ImageBinding(pdf_sha256=hashlib.sha256(pdf).hexdigest(), pages=[1], images_sha256="b" * 64, render="png/1")
    stamp = {"outcome": "corrected", "evidence": evidence.model_dump(mode="json"), "worker": "w", "checker": "c", "run": "images"}
    made = [stamp | {"field": path, "digest": checks.item_digest(work, path, evidence)} for path in sorted(schema.BIBLIOGRAPHIC_PATHS)]
    return data | {"checks": made}


def test_a_bibliography_verified_on_page_images_gets_a_new_name_also_without_usable_text(tmp_path: Path, cache: Path) -> None:
    blank = _pdf(("",))  # a page without text layer
    work = _lee(LEE)
    work["metadata"]["pdf"]["sha256"] = hashlib.sha256(blank).hexdigest()
    source = _write_folder(tmp_path / "project", [_on_images(work, blank)], [], {f"{LEE}.pdf": blank}, referencing=False)
    result = rekey.rekey_project(source, tmp_path / "out", cache)
    assert (dict(result.keys), dict(result.retained)) == ({LEE: "2020_Lee_Gamma_model"}, {})


def test_four_current_checks_on_mixed_evidence_keep_the_names(binding: schema.EvidenceBinding) -> None:
    data = _stamped(_lee(LEE), binding)
    data["checks"][0] = _on_images(_lee(LEE), PDF_BYTES)["checks"][0]  # one on the page images, three on the page texts
    assert rekey.classify(schema.Work.model_validate(data), binding) == (rekey.UNCHECKED, checks.MIXED_EVIDENCE)


def _retained(folder: Path, work: dict[str, Any], pdf: bytes, cache: Path) -> tuple[str, str]:
    """Re-key a project of the one work with its PDF filed, check its identity row, and return its status and reason."""
    key = work["key"]
    source = _write_folder(folder / "project", [work], [], {f"{key}.pdf": pdf}, referencing=False)
    result = rekey.rekey_project(source, folder / "out", cache)
    assert f"{key}\t{key}\t{key}.pdf\t{key}.pdf" in (folder / "out" / "reports" / "rekey.tsv").read_text(encoding="utf-8").splitlines()
    return result.retained[key]


def test_a_pdf_that_pdfium_cannot_read_keeps_its_names_with_the_reason(tmp_path: Path, cache: Path, binding: schema.EvidenceBinding) -> None:
    work = _stamped(_lee(LEE), binding)
    work["metadata"]["pdf"]["sha256"] = hashlib.sha256(b"no PDF").hexdigest()  # the record names these bytes
    status, reason = _retained(tmp_path, work, b"no PDF", cache)
    assert status == rekey.UNCHECKED
    assert reason.startswith(f"PDF {LEE}.pdf cannot be read: ")
    assert _files(tmp_path / "out" / "pdfs") == {f"{LEE}.pdf": b"no PDF"}  # copied, its bytes hashed against the record


def test_a_pdf_record_without_sha256_keeps_the_names_and_its_pdf_is_copied_without_comparison(tmp_path: Path, cache: Path) -> None:
    work = _lee(LEE)
    work["metadata"]["pdf"] = {"name": f"{LEE}.pdf"}  # no sha256: nothing to compare the filed bytes with
    assert _retained(tmp_path, work, b"%PDF unrecorded", cache) == (rekey.UNCHECKED, f"the record of PDF {LEE}.pdf has no sha256")
    assert _files(tmp_path / "out" / "pdfs") == {f"{LEE}.pdf": b"%PDF unrecorded"}


def test_a_refused_page_text_cache_entry_keeps_the_names_with_the_reason(tmp_path: Path, binding: schema.EvidenceBinding) -> None:
    refusing = tmp_path / "cache"
    refusing.mkdir()
    (refusing / f"{SHA}.json").write_text("{}", encoding="utf-8")  # the entry of the PDF, without the keys of a cache file
    status, reason = _retained(tmp_path, _stamped(_lee(LEE), binding), PDF_BYTES, refusing)
    assert status == rekey.UNCHECKED
    assert reason.startswith(f"page texts of {LEE}.pdf refused: ")


def test_three_current_stamps_beside_a_stale_one_keep_the_names_with_the_stale_path(
    tmp_path: Path, cache: Path, binding: schema.EvidenceBinding
) -> None:
    work, stale = _stamped(_lee(LEE), binding), _stamped(_lee(LEE), binding.model_copy(update={"extractor": "older"}))
    work["checks"] = [*work["checks"][:3], stale["checks"][3]]  # the checks in path order: metadata.year is stale
    assert _retained(tmp_path, work, PDF_BYTES, cache) == (rekey.UNCHECKED, "missing or stale checks of metadata.year")


@pytest.mark.parametrize(
    ("held", "pdf"),
    [("2020_lee_Gamma_model", None), ("2020_Lee_Gamma", "2020_Lee_Gamma_model.pdf")],
    ids=["key-without-regard-to-case", "pdf-name"],
)
def test_a_retained_key_or_pdf_name_stays_reserved(tmp_path: Path, cache: Path, binding: schema.EvidenceBinding, held: str, pdf: str | None) -> None:
    retained = _work(held, "Kim (2021)", 2021, "Other", {"pdf": {"name": pdf}} if pdf else None)
    admitted = _stamped(_lee("2019_Lee_Gamma_model"), binding)  # its unsuffixed candidate 2020_Lee_Gamma_model is held
    source = _write_folder(tmp_path / "project", [retained, admitted], [], {"2019_Lee_Gamma_model.pdf": PDF_BYTES}, referencing=False)
    result = rekey.rekey_project(source, tmp_path / "out", cache)
    assert dict(result.keys) == {held: held, "2019_Lee_Gamma_model": "2020a_Lee_Gamma_model"}
    assert result.retained[held][0] == rekey.UNCHECKED
    assert sorted(store.load_project(tmp_path / "out").works) == sorted([held, "2020a_Lee_Gamma_model"])


def test_a_key_that_fits_its_data_is_kept_and_collisions_get_suffixes_in_key_order(
    tmp_path: Path, cache: Path, binding: schema.EvidenceBinding
) -> None:
    old_keys = ["2018_Lee_Gamma_model", "2019_Lee_Gamma_model", "2020_Lee_Gamma_model"]  # the checked data of each says 2020
    pdfs = {f"{key}.pdf": PDF_BYTES for key in old_keys}
    source = _write_folder(tmp_path / "project", [_stamped(_lee(key), binding) for key in old_keys], [], pdfs, referencing=False)
    expected = [(old_keys[0], "2020a_Lee_Gamma_model"), (old_keys[1], "2020b_Lee_Gamma_model"), (old_keys[2], old_keys[2])]
    assert list(rekey.rekey_project(source, tmp_path / "first", cache).keys.items()) == expected
    assert list(rekey.rekey_project(source, tmp_path / "second", cache).keys.items()) == expected
    assert sorted(store.load_project(tmp_path / "first").works) == sorted(new for _, new in expected)


def test_a_checked_surname_without_transliteration_keeps_its_names_with_the_reason(
    tmp_path: Path, cache: Path, binding: schema.EvidenceBinding
) -> None:
    key = "2019_Li_Gamma_model"
    source = _write_folder(tmp_path / "project", [_stamped(_lee(key, family="李"), binding)], [], {f"{key}.pdf": PDF_BYTES}, referencing=False)
    result = rekey.rekey_project(source, tmp_path / "out", cache)
    assert dict(result.keys) == {key: key}
    status, reason = result.retained[key]
    assert status == rekey.UNRESOLVED
    assert "李" in reason
    assert _files(tmp_path / "out" / "pdfs") == {f"{key}.pdf": PDF_BYTES}


def _add_check(folder: Path, kind: str, key: str, path: str) -> None:
    """Add a check of the item at the path to a work (`kind` works) or resource (`resources`) of the folder."""
    file = folder / kind / f"{key}.yaml"
    data = store.read_yaml(file)
    assert isinstance(data, dict)
    binding = {"pdf_sha256": "a" * 64, "pages_sha256": "b" * 64, "extractor": "e"}
    data["checks"].append({"field": path, "outcome": "confirmed", "digest": "c" * 64, "evidence": binding, "worker": "w", "checker": "c", "run": "r"})
    store.write_record(file, (schema.Work if kind == "works" else schema.Resource).model_validate(data))


def _append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda folder: _add_check(folder, "works", OLD, "claims.result"), f"work {OLD} hold checks beyond the four bibliographic ones"),
        (lambda folder: _add_check(folder, "resources", "demo-data", "described_by"), "resource demo-data hold checks beyond"),
        (lambda folder: (folder / "reports" / "rekey.md").write_text("# Re-key\n", encoding="utf-8"), "shows a re-keyed folder"),
        (lambda folder: (folder / "works" / "stray.txt").write_text("x", encoding="utf-8"), "Invalid project folder"),
        (lambda folder: (folder / "pdfs" / OLD_PDF).write_bytes(_pdf(("Changed",))), "differs from the record"),
        (lambda folder: (folder / "pdfs" / OLD_PDF).write_bytes(b"no PDF"), "differs from the record"),  # PDFium cannot read it: hashed in the copy
        (lambda folder: (folder / "pdfs" / "stray.pdf").write_bytes(PDF_BYTES), "no PDF file a work declares"),
        (lambda folder: ((folder / "pdfs" / OLD_PDF).unlink(), (folder / "pdfs" / OLD_PDF).mkdir()), "no PDF file a work declares"),
        (lambda folder: _append(folder / store.PDF_SOURCES, "gone\tgone.pdf\tlegacy/gone.pdf\t\n"), "names no work"),
        (lambda folder: _append(folder / store.PDF_SOURCES, f"{BETA}\t{OLD_PDF}\tlegacy/beta.pdf\t\n"), "names no work"),  # Alpha's PDF
    ],
    ids=[
        "statement-check",
        "resource-check",
        "re-keyed-source",
        "invalid-source",
        "sha256-mismatch",
        "unreadable-sha256-mismatch",
        "undeclared-pdf",
        "folder-under-a-declared-name",
        "pdf-source-of-no-work",
        "pdf-source-with-another-works-pdf",
    ],
)
def test_a_refusal_leaves_no_target_and_an_unchanged_source(
    template: Path, tmp_path: Path, cache: Path, edit: Callable[[Path], object], message: str
) -> None:
    source = shutil.copytree(template, tmp_path / "project")
    edit(source)
    before = _files(source)
    (tmp_path / "out").mkdir()
    with pytest.raises(ValueError, match=message):
        rekey.rekey_project(source, tmp_path / "out" / "project", cache)
    assert _files(source) == before
    assert list((tmp_path / "out").iterdir()) == []  # no target and no partial folder


@pytest.mark.parametrize(
    ("named", "message"),
    [
        ([("2020_Lee_Gamma", "2020_Lee_Gamma_model.pdf"), ("2020_Lee_Gamma_model", "2020_Lee_Gamma_model.pdf")], REPEATED),  # fits both keys
        ([("2020_Lee_Gamma", "2020_Lee_Gamma_model.pdf"), ("2020_Lee_Gamma_Model", "2020_Lee_Gamma_Model.pdf")], REPEATED),  # differ in case only
        ([("2020_Lee_Gamma", None), ("2020_lee_Gamma", None)], REPEATED),  # keys that differ in case only
        ([("2020_Lee_Gamma", "2020_Lee_Gamma_model.pdf"), ("2020_Lee_Gamma_model", None)], BARE),  # both retained: the other's bare name
        ([("2020_Lee_Gamma", "2020_Lee_Gamma_MODEL.pdf"), ("2020_Lee_Gamma_model", None)], BARE),  # the same in another case
    ],
    ids=["same-pdf-name", "pdf-names-by-case", "keys-by-case", "pdf-name-is-a-bare-reservation", "bare-reservation-by-case"],
)
def test_names_two_works_hold_without_regard_to_case_are_refused_before_anything_is_written(
    tmp_path: Path, cache: Path, named: list[tuple[str, str | None]], message: str
) -> None:
    works = [_work(key, "Lee (2020)", 2020, "Gamma", {"pdf": {"name": pdf}} if pdf else None) for key, pdf in named]
    source = _write_folder(tmp_path / "project", works, [], {}, referencing=False)
    with pytest.raises(ValueError, match=message):
        rekey.rekey_project(source, tmp_path / "out", cache)
    assert [path.name for path in tmp_path.iterdir()] == ["project"]


@pytest.mark.parametrize("inside", [True, False], ids=["inside-the-source", "missing"])
def test_a_cache_inside_the_source_or_missing_is_refused(template: Path, tmp_path: Path, *, inside: bool) -> None:
    source = shutil.copytree(template, tmp_path / "project")
    cache = source / "cache" if inside else tmp_path / "absent"
    if inside:
        cache.mkdir()
    before = _files(source)
    refusal, message = (common.locks.LockError, "inside the project folder") if inside else (ValueError, "must be an existing folder")
    with pytest.raises(refusal, match=message):
        rekey.rekey_project(source, tmp_path / "out", cache)
    assert _files(source) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["project"]


def test_a_copy_whose_pdf_gives_another_binding_is_refused(template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    load = text.load_page_texts

    def drifting(pdf: Path, folder: Path) -> text.PageTexts:
        texts = load(pdf, folder)
        return dataclasses.replace(texts, extractor="drifted") if ".partial-" in pdf.parent.parent.name else texts

    monkeypatch.setattr(text, "load_page_texts", drifting)
    with pytest.raises(ValueError, match=f"work {OLD}: its copy {NEW} lost a bibliographic check"):
        rekey.rekey_project(template, tmp_path / "out", cache)
    assert list(tmp_path.iterdir()) == []


def _disk_full(*_: object) -> None:
    msg = "disk full"
    raise OSError(msg)


@pytest.mark.parametrize(
    "case",
    [  # (owner, attribute, replacement of the original, message)
        (rekey, "_rekeyed_work", lambda write: lambda *args: write(*args).model_copy(update={"checks": []}), "lost a bibliographic check"),
        (rekey, "_rekeyed_resource", lambda write: lambda *args: write(*args).model_copy(update={"key": "other"}), "Invalid project folder"),
        (shutil, "copyfileobj", lambda _: _disk_full, "disk full"),  # the first copy: a PDF (`project_store.copy_pdf`)
        (common.files, "write_new_text", lambda _: _disk_full, "disk full"),  # the first new file: reports/rekey.tsv
    ],
    ids=["stamps-lost-in-the-copy", "copy-does-not-load", "pdf-copy-fails", "report-write-fails"],
)
def test_a_copy_that_fails_leaves_no_target_and_an_unchanged_source(
    template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch, case: tuple[object, str, Callable[[Any], Any], str]
) -> None:
    owner, name, replacement, message = case
    before = _files(template)
    monkeypatch.setattr(owner, name, replacement(getattr(owner, name)))
    with pytest.raises((OSError, ValueError), match=message):
        rekey.rekey_project(template, tmp_path / "out", cache)
    assert _files(template) == before
    assert list(tmp_path.iterdir()) == []  # no target and no partial folder


def test_an_existing_target_is_refused(template: Path, tmp_path: Path, cache: Path) -> None:
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(FileExistsError, match="exists"):
        rekey.rekey_project(template, target, cache)
    assert list(target.iterdir()) == []
    assert [path.name for path in tmp_path.iterdir()] == ["out"]


def test_a_target_is_resolved_before_anything_is_written(template: Path, tmp_path: Path, cache: Path) -> None:
    source = shutil.copytree(template, tmp_path / "project", ignore=shutil.ignore_patterns(common.locks.PROJECT_LOCK))
    before = sorted(source.rglob("*"))
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        rekey.rekey_project(source, source / "scratch" / ".." / "out", cache)
    rekey.rekey_project(source, source / "scratch" / ".." / ".." / "out", cache)  # resolves to a sibling of the source
    assert sorted(path for path in source.rglob("*") if path.name != common.locks.PROJECT_LOCK) == before  # but its lock file
    assert sorted(path.name for path in tmp_path.iterdir()) == ["out", "project"]


def test_a_target_inside_another_project_is_refused_before_the_partial_tree_is_created(template: Path, tmp_path: Path, cache: Path) -> None:
    other = shutil.copytree(template, tmp_path / "other")  # another live project, whose lock the re-key does not hold
    before = sorted(other.rglob("*"))
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        rekey.rekey_project(template, other / "reports" / "rekeyed", cache)
    assert sorted(other.rglob("*")) == before


def test_a_failed_publication_leaves_no_target(template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        msg = "rename failed"
        raise OSError(msg)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="rename failed"):
        rekey.rekey_project(template, tmp_path / "out", cache)
    assert list(tmp_path.iterdir()) == []


def test_the_published_copy_is_durable_with_every_file_and_folder_and_each_new_folder_above_it(
    template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, synced, fsync = tmp_path / "new" / "out", [], os.fsync  # `new` is created too

    def noted(descriptor: int) -> None:
        found = os.fstat(descriptor)
        synced.append(((found.st_dev, found.st_ino), target.is_dir() and any(target.iterdir())))
        fsync(descriptor)

    monkeypatch.setattr(os, "fsync", noted)
    rekey.rekey_project(template, target, cache)
    before, after = ({inode for inode, published in synced if published is state} for state in (False, True))
    tree = [target, *target.rglob("*")]  # the PDF copy and the carried sidecar included; a rename keeps every inode
    assert all((path.stat().st_dev, path.stat().st_ino) in before for path in tree)
    assert all((path.stat().st_dev, path.stat().st_ino) in after for path in (target.parent, tmp_path))  # the new entries `out` and `new`


def test_a_target_that_appears_during_the_build_is_refused_and_kept(
    template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, load = tmp_path / "out", store.load_project

    def load_and_claim(folder: Path) -> store.Project:
        if folder != template:  # the check of the built copy, the last load before the publication
            target.mkdir()
        return load(folder)

    monkeypatch.setattr(store, "load_project", load_and_claim)
    with pytest.raises(FileExistsError, match="appeared"):
        rekey.rekey_project(template, target, cache)
    assert [path.name for path in tmp_path.iterdir()] == ["out"]
    assert list(target.iterdir()) == []


def test_the_source_is_locked_from_its_load_through_the_publication(
    template: Path, tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer of the source refuses while the copy is verified and published; the next re-key of an empty claim refuses too."""
    source, publish, refused = shutil.copytree(template, tmp_path / "project"), rekey._publish, []

    def publishing(partial: Path, target: Path) -> None:
        with pytest.raises(common.locks.LockError, match="is held"), common.locks.hold_project(source, "a writer of the source"):
            pass
        refused.append(target)
        publish(partial, target)

    monkeypatch.setattr(rekey, "_publish", publishing)
    rekey.rekey_project(source, tmp_path / "out", cache)
    assert refused == [(tmp_path / "out").resolve()]
    (tmp_path / "claimed").mkdir()  # what a crash between the claim and the rename leaves
    with pytest.raises(FileExistsError, match="an empty one is the claim of a re-key that died"):
        rekey.rekey_project(source, tmp_path / "claimed", cache)
