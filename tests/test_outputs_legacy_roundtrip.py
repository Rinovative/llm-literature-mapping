"""Tests of the round-trip comparison of template payloads with projected payloads.

Responsibilities:
  - Check that each named rule recognises one constructed difference and counts it under its payload key, the D2 rule
    for every shown statement kind
  - Check a paper title: the marker of an unchecked bibliography is explained alone and together with a graph
    alternative's title, a checked bibliography's title is explained without it, and a marker on a checked bibliography
    or a missing marker on an unchecked one stays unexplained, also where both sides hold the record's title alike
    bare or with another language's marker; an equal title that is not the record's stays clean, also one that merely
    starts with it; a title verified by agent on page images is explained with the agent's marker, and stays
    unexplained where both sides hold it bare; the label of an unchecked classification follows the marker, and a
    title both sides hold alike without it, or with it while bibliography and classification are checked, stays
    unexplained
  - Check that a difference no rule explains fails the round trip: a projected value that is not the record's at the
    exact field, an empty shape outside the two normalised pairs, an inexact PDF target, a marker on the text of an item
    checked against the current binding (an implementation, a work link), a table type change, a changed row order of
    each ordered table, a boolean in place of an integer and an evidence note joined from several evidences
  - Check the migration rule on the audit entries `migration_rules.resolve` writes: a graph reading explains its field,
    and so does the value before a rule that changed it (a statement extension, appended link targets, a publication
    URL and a tier filled in); a reading of another source or field, a review's entry, a review's `previous`, an entry
    above the field and a field without record value explain nothing
  - Check that the round trip applies only to a project without checks and without audit entries of another run than
    the migration
  - Check that the Markdown rendering lists the counts and the unexplained differences

Design principles:
  - Hand-built payloads and a one-work project whose records hold every shown statement kind; each case changes one
    value of the projection, or the values a migration rule changed

This module does NOT:
  - Project records or write pages (the projection and writer tests own that)
"""

import copy
import dataclasses
from collections.abc import Callable
from types import MappingProxyType
from typing import Any

import pytest

from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration import migration_rules
from llm_literature_mapping.outputs import outputs_legacy_dataset as dataset
from llm_literature_mapping.outputs import outputs_legacy_roundtrip as roundtrip
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

_KEY = "2020_Alpha_First"
_LINK_A, _LINK_B = {"label": "A", "url": "https://a.example"}, {"label": "B", "url": "https://b.example"}
_BINDING = schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="x")
_INPUTS: dict[str, Any] = {"graph_columns": {"Zahl": "count", "Masse": "mass"}, "pdf_base": "../pdfs/", "bindings": {_KEY: _BINDING}}
_SOURCE = schema.SourceRef(artifact="graph", ref="test")
_WORKBOOK = schema.SourceRef(artifact="workbook", ref="Sheet/row 7")
_OPEN = schema.Locator(page=3, status="unverified", source=_SOURCE)
_CHECKED = schema.Locator(page=2, place="Sec. 1", quote="a quote", status="verified", source=_SOURCE)
_ORDERED = ("papers", "ideas", "resources", "guides", "methodGroups", "componentHierarchy")
_TITLE = "Canonical [ungeprüft]"  # the record's title as projected: the work's bibliography is not checked


def _relation(kind: schema.LegacyEdgeKind, role: schema.RelationRole, detail: str, number: int) -> schema.Relation:
    return schema.Relation(id=f"r{number}", role=role, target=_KEY, detail=detail, citing=_OPEN, legacy=schema.RelationLegacy(kind=kind, index=0))


def _checked[R: (schema.Work, schema.Resource)](owner: R, path: str, evidence: schema.EvidenceBinding | schema.ImageBinding = _BINDING) -> R:
    """Return the owner with a check of the path against the binding of the one work, or against page images of its PDF."""
    digest = checks.item_digest(owner, path, evidence)
    check = schema.Check(field=path, outcome="confirmed", digest=digest, evidence=evidence, worker="w", checker="c", run="run1")
    return owner.model_copy(update={"checks": [check]})


def _project() -> store.Project:
    matrix = schema.MatrixSpec(
        key="m",
        label="M",
        columns=[schema.MatrixColumn(key="count", label="Count"), schema.MatrixColumn(key="mass", label="Mass")],
        codes=[schema.MatrixCode(code="B", meaning="Balance: closed")],
    )
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=1, refers=1)
    settings = schema.ProjectSettings(
        schema_version=2, name="t", title="T", language="de", search_allowed=False, edge_type_weights=weights, matrix=matrix
    )
    implementation = schema.Implementation(
        legacy_id="B1",
        name="Idea",
        question="Q",
        task="Task",
        how=schema.Statement(text="How", locator=_OPEN),
        transfer=schema.Statement(text="Transfer", locator=_CHECKED),
    )
    reviewed = schema.Implementation(  # checked below
        legacy_id="B2",
        name="Reviewed",
        question="Q",
        task="Task",
        how=schema.Statement(text="How 2", locator=_CHECKED),
        transfer=schema.Statement(text="Transfer 2", locator=_CHECKED),
    )
    work = schema.Work(
        key=_KEY,
        legacy_id="P1",
        metadata=schema.Metadata(title="Canonical", citation_label="Alpha (2020)", pdf=schema.PdfFile(name=f"{_KEY}.pdf")),
        classification=schema.Classification(core=True),
        display=schema.Display(title="First"),
        claims=schema.Claims(result=schema.Statement(text="Result", locator=_OPEN)),
        matrix=schema.WorkMatrix(scope=schema.Statement(text="Scope", locator=_OPEN), cells={"count": "B", "mass": "B"}),
        implementations=[implementation, reviewed],
        relations=[
            _relation("edge", "cites", "Cites", 1),
            _relation("additional_role", "compares", "Compares", 2),
            _relation("inheritance", "extends", "Extends", 3),
            _relation("component_use", "uses_block", "Uses", 4),
        ],
        application_evidence=[schema.ApplicationEvidence(id="e1", role="Simulation", description="Drum", locators=[_OPEN])],
        alternatives=[
            schema.Alternative(field="matrix.cells.count", value="V", source=schema.SourceRef(artifact="graph", ref="papers/P1/conservation")),
            schema.Alternative(field="metadata.title", value="First", source=schema.SourceRef(artifact="graph", ref="papers/P1")),
        ],
    )
    link = schema.ResourceWorkLink(id="l1", work=_KEY, role="uses", reason="Uses it", locator=schema.Locator(status="unverified", source=_SOURCE))
    checked = schema.ResourceWorkLink(id="l1", work=_KEY, role="uses", reason="Checks it", locator=_CHECKED)
    resources = [
        schema.Resource(key="r1", legacy_id="R1", kind="dataset", name="Data", description="Data", work_links=[link]),
        schema.Resource(
            key="r2",
            legacy_id="R2",
            kind="software",
            name="Code",
            description="Code",
            described_by=schema.DescribedBy(work=_KEY, reason="Describes it", locator=_OPEN),
            work_links=[checked],
        ),
    ]
    resources[1] = _checked(resources[1], "work_links[l1]")
    taxonomy = store.Taxonomy((), (), (), (), (), (), ())
    work = work.model_copy(update={"checks": [_checked(work, path).checks[0] for path in ("implementations[B2]", "classification")]})
    return store.Project(settings, taxonomy, {_KEY: work}, {item.key: item for item in resources})


def _reference() -> dataset.PagePayloads:
    data = {
        "papers": [{"id": "P1", "title": "First", "pdf": "PDFs/old/first.pdf", "shortMethod": "", "conservation": {"Zahl": "V", "Masse": "V"}}],
        "ideas": [
            {
                "id": "B1",
                "paperId": "P1",
                "how": "How",
                "transfer": "Transfer",
                "target": {"url": "PDFs/old/first.pdf", "kind": "pdf", "label": "Original-PDF"},
            },
            {"id": "B2", "paperId": "P1", "how": "How 2", "transfer": "Transfer 2"},
        ],
        "edges": [{"f": "P1", "to": "P1", "d": "Cites", "sourceAnchor": {"pg": None, "label": ""}}],
        "additionalPaperRoles": [{"f": "P1", "to": "P1", "d": "Compares"}],
        "inheritance": [{"citing": "P1", "cited": "P1", "detail": "Extends"}],
        "componentUses": [{"paper": "P1", "group": "Block", "how": "Uses"}],
        "paperLabels": {"P1": {"title": "First", "result": "Result"}},
        "conservationScope": {"P1": "Scope"},
        "drumEvidence": {"P1": {"pages": [3], "role": "Simulation", "description": "Drum"}},
        "guides": [{"id": "T1"}, {"id": "T2"}],
        "resources": [
            {"id": "R1", "work": None, "connections": [{"work": "P1", "type": "uses", "reason": "Uses it", "pg": None}]},
            {
                "id": "R2",
                "work": "P1",
                "workReason": "Describes it",
                "pg": 3,
                "connections": [{"work": "P1", "type": "uses", "reason": "Checks it", "pg": 2}],
            },
        ],
        "publicationAccess": {"P1": [_LINK_A], "P2": []},
    }
    return dataset.PagePayloads(data, {"of": {"P1": "c1"}}, {"P1": [_LINK_A, _LINK_B]}, {"B": "Old", "keine Angabe": "Ohne"})


def _change(table: str, edit: Callable[[Any], None]) -> dataset.PagePayloads:
    """Return the reference with one value of the dataset or of the legend changed."""
    payloads = copy.deepcopy(_reference())
    edit(payloads.legend if table == "evidenceNames" else payloads.dataset[table])
    return payloads


@pytest.mark.parametrize(
    ("table", "edit", "rule"),
    [
        ("papers", lambda rows: rows[0].update(shortMethod=None), "normalisation"),
        ("papers", lambda rows: rows[0].update(tags=[]), "normalisation"),
        ("edges", lambda rows: rows[0].pop("sourceAnchor"), "empty_anchor"),
        ("resources", lambda rows: rows[0].pop("work"), "null_work"),
        ("resources", lambda rows: rows[0]["connections"][0].pop("pg"), "null_page"),
        ("papers", lambda rows: rows[0]["conservation"].update(Zahl="B"), "canonical_merge"),
        ("papers", lambda rows: rows[0].update(title=_TITLE), "canonical_merge"),
        ("ideas", lambda rows: rows[0].update(how="How [ungeprüft]"), "d2_marker"),
        ("paperLabels", lambda table: table["P1"].update(result="Result [ungeprüft]"), "d2_marker"),
        ("conservationScope", lambda table: table.update(P1="Scope [ungeprüft]"), "d2_marker"),
        ("drumEvidence", lambda table: table["P1"].update(description="Drum [ungeprüft]"), "d2_marker"),
        ("edges", lambda rows: rows[0].update(d="Cites [ungeprüft]"), "d2_marker"),
        ("additionalPaperRoles", lambda rows: rows[0].update(d="Compares [ungeprüft]"), "d2_marker"),
        ("inheritance", lambda rows: rows[0].update(detail="Extends [ungeprüft]"), "d2_marker"),
        ("componentUses", lambda rows: rows[0].update(how="Uses [ungeprüft]"), "d2_marker"),
        ("resources", lambda rows: rows[1].update(workReason="Describes it [ungeprüft]"), "d2_marker"),
        ("resources", lambda rows: rows[0]["connections"][0].update(reason="Uses it [ungeprüft]"), "d2_marker"),
        ("papers", lambda rows: rows[0].update(pdf=f"../pdfs/{_KEY}.pdf"), "pdf_target"),
        ("ideas", lambda rows: rows[0]["target"].update(url=f"../pdfs/{_KEY}.pdf"), "pdf_target"),
        ("publicationAccess", lambda table: table.update(P1=[_LINK_A, _LINK_B]), "access_union"),
        ("evidenceNames", lambda legend: legend.update(B="Balance"), "legend_rebuild"),
    ],
)
def test_compare_explains_each_rule(table: str, edit: Callable[[Any], None], rule: str) -> None:
    report = roundtrip.compare(_reference(), _change(table, edit), _project(), **_INPUTS)
    assert report.ok
    assert report.counts == {(rule, table): 1}


@pytest.mark.parametrize(
    ("table", "edit", "paths"),
    [
        ("papers", lambda rows: rows[0].update(title="Other"), [("papers", "P1", "title")]),  # an alternative holds the reference, not the record
        ("papers", lambda rows: rows[0]["conservation"].update(Zahl="X"), [("papers", "P1", "conservation", "Zahl")]),  # not the record cell
        ("papers", lambda rows: rows[0]["conservation"].update(Masse="B"), [("papers", "P1", "conservation", "Masse")]),  # no alternative on Masse
        ("publicationAccess", lambda table: table.update(P2={}), [("publicationAccess", "P2")]),  # a list became an object
        ("papers", lambda rows: rows[0].update(extra=""), [("papers", "P1", "extra")]),  # absent is not ''
        ("edges", lambda rows: rows[0].update(sourceAnchor={}), [("edges", "0", "sourceAnchor", "pg"), ("edges", "0", "sourceAnchor", "label")]),
        ("resources", lambda rows: rows[0]["connections"][0].update(pg=4), [("resources", "R1", "connections", "0", "pg")]),  # a page, not null
        ("resources", lambda rows: rows[0].update(connections=dict(enumerate(rows[0]["connections"]))), [("resources", "R1", "connections")]),
        (
            "resources",
            lambda rows: rows[1]["connections"][0].update(reason="Checks it [ungeprüft]"),
            [("resources", "R2", "connections", "0", "reason")],
        ),
        ("papers", lambda rows: rows[0].update(pdf=f"../other/{_KEY}.pdf"), [("papers", "P1", "pdf")]),  # not under the PDF base
        (
            "ideas",
            lambda rows: rows[0]["target"].update(url=f"../pdfs/{_KEY}.pdf", label="Other"),
            [("ideas", "B1", "target", "url"), ("ideas", "B1", "target", "label")],
        ),
        ("ideas", lambda rows: rows[1].update(transfer="Transfer 2 [ungeprüft]"), [("ideas", "B2", "transfer")]),  # checked implementation
        ("guides", lambda rows: rows.reverse(), [("guides", "(row order)")]),
        ("evidenceNames", lambda legend: legend.update(B="Other"), [("evidenceNames", "B")]),
    ],
)
def test_compare_fails_on_unexplained_difference(table: str, edit: Callable[[Any], None], paths: list[tuple[str, ...]]) -> None:
    report = roundtrip.compare(_reference(), _change(table, edit), _project(), **_INPUTS)
    assert not report.ok
    assert [difference.path for difference in report.unexplained] == paths
    assert all("/".join(path) in roundtrip.render_markdown(report) for path in paths)


def test_compare_fails_on_a_table_type_change() -> None:
    reference = _reference()
    keyed = {row["id"]: row for row in reference.dataset["papers"]}
    projected = dataset.PagePayloads({**reference.dataset, "papers": keyed}, reference.cluster_atlas, reference.web_access, reference.legend)
    report = roundtrip.compare(reference, projected, _project(), **_INPUTS)
    assert [difference.path for difference in report.unexplained] == [("papers",)]


@pytest.mark.parametrize("table", _ORDERED)
def test_compare_fails_on_a_changed_row_order(table: str) -> None:
    rows = [{"id": "X1", "a": "C1", "b": "G1"}, {"id": "X2", "a": "C2", "b": "G1"}]
    reference = dataset.PagePayloads({table: rows}, {}, {}, {})
    report = roundtrip.compare(reference, dataset.PagePayloads({table: rows[::-1]}, {}, {}, {}), _project(), **_INPUTS)
    assert [difference.path for difference in report.unexplained] == [(table, "(row order)")]


def test_compare_tells_a_boolean_from_an_integer() -> None:
    work = _project().works[_KEY]
    page = schema.Alternative(field="implementations[B1].how.locator.page", value=1, source=_SOURCE)  # the graph read 1, the template holds true
    reference = _change("papers", lambda rows: rows[0].update(dateRank=1))
    reference.dataset["ideas"][0]["paperPage"] = True
    reference = dataclasses.replace(reference, cluster_atlas={"groups": {"c1": {"size": 1}}})
    projected = copy.deepcopy(reference)
    projected.dataset["papers"][0]["dateRank"] = True
    projected.dataset["ideas"][0]["paperPage"] = 3  # the record's page: `canonical_merge` needs a graph reading of true
    projected.cluster_atlas["groups"]["c1"]["size"] = True
    report = roundtrip.compare(reference, projected, _with(work.model_copy(update={"alternatives": [*work.alternatives, page]})), **_INPUTS)
    paths = [("papers", "P1", "dateRank"), ("ideas", "B1", "paperPage"), ("clusterAtlas", "groups", "c1", "size")]
    assert [difference.path for difference in report.unexplained] == paths


@pytest.mark.parametrize("description", ["Drum [ungeprüft]", "Drum [ungeprüft] | Bench [ungeprüft]"])  # its first part, the whole note
def test_compare_does_not_explain_a_note_joined_from_several_evidences(description: str) -> None:
    work = _project().works[_KEY]
    second = schema.ApplicationEvidence(id="e2", role="Simulation", description="Bench", locators=[_OPEN])  # the same role and page
    work = work.model_copy(update={"application_evidence": [*work.application_evidence, second]})
    projected = _change("drumEvidence", lambda table: table["P1"].update(description=description))
    report = roundtrip.compare(_reference(), projected, _with(work), **_INPUTS)
    assert [difference.path for difference in report.unexplained] == [("drumEvidence", "P1", "description")]


def _bibliography_checked(work: schema.Work, evidence: schema.EvidenceBinding | schema.ImageBinding = _BINDING) -> schema.Work:
    """Return the work with a title-page bibliography its label and authors agree with and its four checks on the evidence."""
    byline = _CHECKED.model_copy(update={"source": schema.SourceRef(artifact="pdf", ref=f"{_KEY}.pdf")})
    bibliography = {"version": "other", "names": [{"family": "Alpha"}], "byline": byline.model_dump(mode="json")}
    data = work.metadata.model_dump(mode="json") | {"year": 2020, "authors": ["Alpha"], "bibliography": bibliography}
    work = work.model_copy(update={"metadata": schema.Metadata.model_validate(data)})
    stamps = [_checked(work, path, evidence).checks[0] for path in sorted(schema.BIBLIOGRAPHIC_PATHS)]
    return work.model_copy(update={"checks": [*work.checks, *stamps]})


@pytest.mark.parametrize(
    ("checked", "template", "projected", "counts", "unexplained"),
    [
        (False, "Canonical", _TITLE, {("d2_marker", "papers"): 1}, []),  # the template holds the record's title
        (False, "First", _TITLE, {("canonical_merge", "papers"): 1}, []),  # a graph alternative holds the template's title
        (True, "First", "Canonical", {("canonical_merge", "papers"): 1}, []),
        (True, "Canonical", _TITLE, {}, [("papers", "P1", "title")]),  # a marker on a checked bibliography
        (False, "First", "Canonical", {}, [("papers", "P1", "title")]),  # the marker of an unchecked bibliography is missing
        (False, "Canonical", "Canonical", {}, [("papers", "P1", "title")]),  # missing on both sides alike
        (False, "Canonical [unverified]", "Canonical [unverified]", {}, [("papers", "P1", "title")]),  # not the project language's
        (False, _TITLE, _TITLE, {}, []),  # both sides hold exactly the marker
        (False, "First", "First", {}, []),  # an equal title that is not the record's
        (False, "Canonical analysis", "Canonical analysis", {}, []),  # an equal title that only starts with the record's
        (True, "Canonical", "Canonical", {}, []),
        (True, "Canonical [Einordnung ungeprüft]", "Canonical [Einordnung ungeprüft]", {}, [("papers", "P1", "title")]),  # an obsolete label
    ],
    ids=[
        "marker",
        "merged-and-marked",
        "merged-checked",
        "marker-on-checked",
        "marker-missing",
        "marker-missing-alike",
        "other-marker-alike",
        "marker-alike",
        "unrelated-title-alike",
        "prefix-title-alike",
        "checked-alike",
        "obsolete-label-alike",
    ],
)
def test_compare_explains_a_paper_title_only_with_the_marker_of_its_bibliography_status(
    template: str, projected: str, counts: dict[tuple[str, str], int], unexplained: list[tuple[str, ...]], *, checked: bool
) -> None:
    project = _with(_bibliography_checked(_project().works[_KEY])) if checked else _project()
    reference = _change("papers", lambda rows: rows[0].update(title=template))
    report = roundtrip.compare(reference, _change("papers", lambda rows: rows[0].update(title=projected)), project, **_INPUTS)
    assert (dict(report.counts), [difference.path for difference in report.unexplained]) == (counts, unexplained)


@pytest.mark.parametrize(
    ("projected", "counts", "unexplained"),
    [
        ("Canonical [vom Agenten geprüft]", {("d2_marker", "papers"): 1}, []),  # the template holds the record's title
        ("Canonical", {}, [("papers", "P1", "title")]),  # the agent's marker missing on both sides alike
    ],
    ids=["agent-marker", "agent-marker-missing-alike"],
)
def test_compare_explains_a_title_verified_by_agent_with_the_agent_s_marker(
    projected: str, counts: dict[tuple[str, str], int], unexplained: list[tuple[str, ...]]
) -> None:
    images = schema.ImageBinding(pdf_sha256=_BINDING.pdf_sha256, pages=[1], images_sha256="c" * 64, render="png/1")
    project = _with(_bibliography_checked(_project().works[_KEY], images))
    reference = _change("papers", lambda rows: rows[0].update(title="Canonical"))
    report = roundtrip.compare(reference, _change("papers", lambda rows: rows[0].update(title=projected)), project, **_INPUTS)
    assert (dict(report.counts), [difference.path for difference in report.unexplained]) == (counts, unexplained)


@pytest.mark.parametrize(
    ("template", "projected", "counts", "unexplained"),
    [
        ("Canonical", f"{_TITLE} [Einordnung ungeprüft]", {("d2_marker", "papers"): 1}, []),  # the template holds the record's title
        (_TITLE, _TITLE, {}, [("papers", "P1", "title")]),  # the label missing on both sides alike
        (f"{_TITLE} [Einordnung ungeprüft]", f"{_TITLE} [Einordnung ungeprüft]", {}, []),  # both sides hold the marker and the label
    ],
    ids=["label", "label-missing-alike", "label-alike"],
)
def test_compare_explains_a_paper_title_with_the_label_of_its_unchecked_classification(
    template: str, projected: str, counts: dict[tuple[str, str], int], unexplained: list[tuple[str, ...]]
) -> None:
    work = _project().works[_KEY]
    project = _with(work.model_copy(update={"checks": [check for check in work.checks if check.field != "classification"]}))
    reference = _change("papers", lambda rows: rows[0].update(title=template))
    report = roundtrip.compare(reference, _change("papers", lambda rows: rows[0].update(title=projected)), project, **_INPUTS)
    assert (dict(report.counts), [difference.path for difference in report.unexplained]) == (counts, unexplained)


def _with(*records: schema.Work | schema.Resource) -> store.Project:
    """Return the project with the works and resources added or replaced by key."""
    project = _project()
    works = {record.key: record for record in records if isinstance(record, schema.Work)}
    resources = {record.key: record for record in records if isinstance(record, schema.Resource)}
    return store.Project(project.settings, project.taxonomy, {**project.works, **works}, {**project.resources, **resources})


def _audited[R: (schema.Work, schema.Resource)](owner: R, path: str, *readings: schema.Alternative, **entry: object) -> R:
    """Return the owner with an audit entry at the path appended: a migration rule resolving the readings, unless `entry` says otherwise."""
    fields = {"run": "migration", "field": path, "action": "alternative_resolved", "readings": list(readings), "reason": "r", "decided_by": "d"}
    audit = schema.AuditEntry.model_validate(fields | entry)
    return owner.model_copy(update={"audit": [*owner.audit, audit]})


def _migrated(work: schema.Work, readings: dict[str, Any]) -> store.Project:
    """Return the project with the work whose workbook readings (field path -> value) `migration_rules.resolve` resolved."""
    project = _project()
    alternatives = [*work.alternatives, *(schema.Alternative(field=field, value=value, source=_WORKBOOK) for field, value in readings.items())]
    works = MappingProxyType({_KEY: work.model_copy(update={"alternatives": alternatives})})
    migrated = records.MigratedProject(project.settings, project.taxonomy, works, MappingProxyType({}), MappingProxyType({}), ())
    return _with(migration_rules.resolve(migrated).works[_KEY])


def _added(web_access: dict[str, object] | None = None, **tables: object) -> dataset.PagePayloads:
    """Return the reference with dataset tables added or replaced, and its web access where given."""
    reference = _reference()
    web = reference.web_access if web_access is None else web_access
    return dataclasses.replace(reference, dataset={**reference.dataset, **tables}, web_access=web)


def _title_resolved(**entry: object) -> store.Project:
    """Return the project whose graph reading of the title (the template's) `migration_rules.resolve` resolved, its entry changed by `entry`."""
    work = _migrated(_project().works[_KEY], {}).works[_KEY]
    audit = [item.model_copy(update=entry) if item.field == "metadata.title" else item for item in work.audit]
    return _with(work.model_copy(update={"audit": audit}))


def test_compare_explains_a_graph_reading_a_migration_rule_resolved() -> None:
    report = roundtrip.compare(_reference(), _change("papers", lambda rows: rows[0].update(title=_TITLE)), _title_resolved(), **_INPUTS)
    assert report.unexplained == ()
    assert report.counts == {("migration_rule", "papers"): 1}


def test_compare_explains_statements_a_migration_rule_extended() -> None:
    readings = {"implementations[B1].how.text": "How, and more", "implementations[B1].transfer.text": "Transfer, and more"}
    projected = _change("ideas", lambda rows: rows[0].update(how="How, and more [ungeprüft]", transfer="Transfer, and more [ungeprüft]"))
    report = roundtrip.compare(_reference(), projected, _migrated(_project().works[_KEY], readings), **_INPUTS)
    assert report.unexplained == ()
    assert report.counts == {("migration_rule", "ideas"): 2}


def test_compare_explains_link_targets_a_migration_rule_appended() -> None:
    code, zenodo = {"label": "Code", "url": "https://code.example"}, {"label": "Z", "url": "https://z.example"}
    third = {"label": "C", "url": "https://c.example"}
    links = schema.WorkLinks(code=[schema.Link(**code)], access=[schema.Link(**_LINK_A), schema.Link(**_LINK_B)])  # the union of both tables
    project = _migrated(_project().works[_KEY].model_copy(update={"links": links}), {"links.code": zenodo, "links.access": third})
    reference = _added(availability={"P1": {"code": [code]}})
    access = [_LINK_A, _LINK_B, third]
    projected = _added({"P1": access}, availability={"P1": {"code": [code, zenodo]}}, publicationAccess={"P1": access, "P2": []})
    report = roundtrip.compare(reference, projected, project, **_INPUTS)
    assert report.unexplained == ()
    assert report.counts == {("migration_rule", table): 1 for table in ("availability", "paperWebAccess", "publicationAccess")}


def test_compare_explains_a_publication_url_a_migration_rule_filled_in() -> None:
    reference = _change("papers", lambda rows: rows[0].update(web=""))  # the page held none, which the migration reads as null
    projected = _change("papers", lambda rows: rows[0].update(web="https://paper.example"))
    report = roundtrip.compare(reference, projected, _migrated(_project().works[_KEY], {"metadata.url": "https://paper.example"}), **_INPUTS)
    assert report.unexplained == ()
    assert report.counts == {("migration_rule", "papers"): 1}


def test_compare_explains_a_tier_a_migration_rule_filled_in() -> None:
    project = _migrated(_project().works[_KEY], {"classification.tier": "T2"})
    report = roundtrip.compare(_added(paperTiers={"P1": ""}), _added(paperTiers={"P1": "T2"}), project, **_INPUTS)
    assert report.unexplained == ()
    assert report.counts == {("migration_rule", "paperTiers"): 1}


@pytest.mark.parametrize(
    "entry",
    [
        {"readings": [schema.Alternative(field="metadata.title", value="First", source=schema.SourceRef(artifact="deck", ref="slide 5"))]},
        {"readings": [schema.Alternative(field="metadata.url", value="First", source=_SOURCE)]},  # a graph reading of another field
        {"run": "run2"},  # a review resolved the graph reading
        {"run": "run2", "action": "corrected", "previous": "First", "readings": []},  # a review corrected the template's value
        {"field": "metadata"},  # the entry lies above the field
    ],
)
def test_compare_explains_nothing_else_by_the_audit(entry: dict[str, object]) -> None:
    report = roundtrip.compare(_reference(), _change("papers", lambda rows: rows[0].update(title=_TITLE)), _title_resolved(**entry), **_INPUTS)
    assert [difference.path for difference in report.unexplained] == [("papers", "P1", "title")]


def test_compare_explains_no_migration_reading_of_a_field_without_record_value() -> None:
    reading = schema.Alternative(field="described_by.reason", value="Gone", source=_SOURCE)
    resource = _audited(_project().resources["r1"], "described_by.reason", reading)  # R1 has no describing work
    reference = _change("resources", lambda rows: rows[0].update(workReason="Gone"))
    report = roundtrip.compare(reference, _reference(), _with(resource), **_INPUTS)
    assert [difference.path for difference in report.unexplained] == [("resources", "R1", "workReason")]


def test_applies_only_without_checks_and_audit_entries_of_another_run() -> None:
    project = _project()  # the review checked an implementation of the work and a work link of r2
    work, resource = project.works[_KEY].model_copy(update={"checks": []}), project.resources["r2"].model_copy(update={"checks": []})
    assert roundtrip.applies(_with(_audited(work, "metadata.title"), resource))  # a migration rule's entry
    assert not roundtrip.applies(_with(resource))  # a check on a work
    assert not roundtrip.applies(_with(work))  # a check on a resource
    assert not roundtrip.applies(_with(_audited(work, "metadata.title", run="run2"), resource))  # a review's entry on a work
    assert not roundtrip.applies(_with(work, _audited(resource, "description", run="run2", action="corrected", previous="Code")))  # on a resource
