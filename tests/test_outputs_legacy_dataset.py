"""Tests of the projection of records onto the legacy page payloads and of the page writer.

Responsibilities:
  - Check one projected value per mapping class: direct work fields, rule-derived edges, PDF targets and matrix cells
    through the inverted columns, and sidecar values (date keys, method paths)
  - Check that inheritance labels come from the relation's legacy position and sources from the sidecar, else `origin_url`
  - Check the target of an implementation without own target or filed PDF: the work's web page, or a refusal
  - Check the legend order: single codes in code-list order, then the combined codes of the cells, sorted
  - Check what a review changes: relations without legacy position after the legacy rows of their table in id order,
    their kind from `legacy` or the role; a relation whose legacy kind no longer fits its role in the table of its role
    without position; several application evidences in one note; and the refusal of a work without sidecar date key
  - Check the D2 marker of statements and shown relation and resource texts for both project languages: on every text
    whose item is not checked, none on an item checked against the binding of the work it cites; the marker on a paper
    title unless all four bibliographic checks are current (current, missing and stale stamps, a work without PDF and
    statements), its id, label, year and date key unchanged; and that the sidecar is consumed completely
  - Check that the writer replaces exactly the three payload spans and the legend literal, keeps every other byte of a
    CRLF template, re-reads equal payloads (also a legend label with braces), keeps the template's layout and row order,
    and refuses an existing output or a template whose anchors are missing or repeated
  - Check the three states of a paper title: evidenced by code, verified by agent, unverified (missing or stale)

Design principles:
  - One small synthetic project and template page built in the test; no real project content

This module does NOT:
  - Compare payloads with a template (the round-trip tests own that) or check a page in a browser
"""

import dataclasses
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from llm_literature_mapping.evidence import evidence_quotes as quotes
from llm_literature_mapping.migration import migration_page
from llm_literature_mapping.outputs import outputs_legacy_dataset as dataset
from llm_literature_mapping.outputs import outputs_legacy_page as page
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

_KEYS = ("2020_Alpha_First", "2021_Beta_Second")
_BINDINGS = {
    _KEYS[0]: schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="x"),
    _KEYS[1]: schema.EvidenceBinding(pdf_sha256="c" * 64, pages_sha256="d" * 64, extractor="x"),
}
_COLUMNS = {"Zahl": "count", "Masse": "mass"}  # page conservation key -> matrix column
_SIDECAR = {
    "papers[P1].dateKey": 20200100,
    "papers[P2].dateKey": 0,
    "guides[T1].groups": ["A001"],
    "methodPaths": {"T1": [["M1", "A001"]]},
    "methodBranches": {"T1": []},
    "clusterAtlas.of.T1": "c1",
    "clusterAtlas.also.T1": [],
}


def _locator(status: quotes.QuoteStatus = "unverified") -> schema.Locator:
    source = schema.SourceRef(artifact="graph", ref="test")
    if status in ("verified", "verified_normalized"):
        return schema.Locator(page=2, place="Sec. 1", quote="a quote", status=status, source=source)
    return schema.Locator(page=3, place="Sec. 2", status=status, source=source)


def _relation(kind: schema.LegacyEdgeKind, role: schema.RelationRole, target: str, status: quotes.QuoteStatus, number: int) -> schema.Relation:
    """Return relation `r<number>` of the legacy kind at index 0 whose detail is `<role> it`; an inheritance row names a source label."""
    legacy = schema.RelationLegacy(kind=kind, index=0, from_label="Encoder" if kind == "inheritance" else None)
    return schema.Relation(id=f"r{number}", role=role, target=target, detail=f"{role} it", citing=_locator(status), legacy=legacy)


def _project(language: schema.Language = "de") -> store.Project:
    matrix = schema.MatrixSpec(
        key="m",
        label="Matrix",
        columns=[schema.MatrixColumn(key="count", label="Count"), schema.MatrixColumn(key="mass", label="Mass")],
        codes=[schema.MatrixCode(code="B", meaning="Balance: closed"), schema.MatrixCode(code="V", meaning="Checked")],
    )
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=1, refers=1)
    settings = schema.ProjectSettings(
        schema_version=2, name="t", title="T", language=language, search_allowed=False, edge_type_weights=weights, matrix=matrix
    )
    taxonomy = store.Taxonomy(
        guiding_questions=(schema.GuidingQuestion(id="T1", name="Guide", task="Task", description="Guide text"),),
        topic_clusters=(schema.TopicCluster(key="c1", label="Cluster", short="C"),),
        method_groups=(),
        building_blocks=(schema.BuildingBlock(id="A001", name="Block", description="Block text", appended=False),),
        method_families=(),
        physics=(schema.CodeLabel(code="K", label="Contact"),),
        keywords=(),
    )
    implementation = schema.Implementation(
        legacy_id="B1",
        name="Idea",
        question="Q",
        task="Task",
        how=schema.Statement(text="How text", locator=_locator("verified_normalized")),
        transfer=schema.Statement(text="Transfer text", locator=_locator("verified")),
        assignments=[schema.Assignment(block="A001", task="Task")],
    )
    relations = [  # one per shown relation text: unverified, verified, verified_normalized, unverified
        _relation("edge", "cites", _KEYS[1], "unverified", 1),
        _relation("additional_role", "compares", _KEYS[1], "verified", 2),
        _relation("inheritance", "extends", _KEYS[1], "verified_normalized", 3),
        _relation("component_use", "uses_block", "A001", "unverified", 4),
    ]
    first = schema.Work(
        key=_KEYS[0],
        legacy_id="P1",
        metadata=schema.Metadata(title="First", citation_label="Alpha (2020)", year=2020, pdf=schema.PdfFile(name=f"{_KEYS[0]}.pdf")),
        classification=schema.Classification(core=True, cluster="c1"),
        display=schema.Display(title="First label"),
        matrix=schema.WorkMatrix(cells={"count": "B+V", "mass": None}),
        implementations=[implementation],
        relations=relations,
    )
    second = schema.Work(
        key=_KEYS[1],
        legacy_id="P2",
        metadata=schema.Metadata(title="Second", citation_label="Beta (2021)", year=2021),
        classification=schema.Classification(core=False, cluster="c1"),
        display=schema.Display(title="Second label"),
    )
    links = [  # unverified, verified
        schema.ResourceWorkLink(id="l1", work=_KEYS[0], role="uses", reason="uses it", locator=_locator()),
        schema.ResourceWorkLink(
            id="l2", work=_KEYS[1], role="uses", reason="checked", locator=_locator("verified"), origin_url="https://example.org/c"
        ),
    ]
    described = schema.DescribedBy(work=_KEYS[0], reason="describes it", locator=_locator())
    resource = schema.Resource(
        key="r1",
        legacy_id="R1",
        kind="dataset",
        name="Data",
        description="Data",
        origin_url="https://example.org/r",
        described_by=described,
        work_links=links,
    )
    return store.Project(settings, taxonomy, {work.key: work for work in (first, second)}, {resource.key: resource})


def _project_payloads(
    project: store.Project | None = None, sidecar: dict[str, Any] | None = None, bindings: Mapping[str, schema.EvidenceBinding] | None = None
) -> dataset.PagePayloads:
    sidecar = _SIDECAR if sidecar is None else sidecar
    return dataset.project_payloads(project or _project(), sidecar, graph_columns=_COLUMNS, pdf_base="../pdfs/", bindings=bindings or {})


def _check(owner: schema.Work | schema.Resource, path: str, binding: schema.EvidenceBinding | schema.ImageBinding) -> schema.Check:
    digest = checks.item_digest(owner, path, binding)
    return schema.Check(field=path, outcome="confirmed", digest=digest, evidence=binding, worker="w", checker="c", run="run1")


def _with_checks(project: store.Project) -> store.Project:
    """Return the project with checks of the implementation, the relations r2 and r3 and the work link l2 (Beta's binding)."""
    first, resource = project.works[_KEYS[0]], project.resources["r1"]
    found = [_check(first, path, _BINDINGS[_KEYS[0]]) for path in ("implementations[B1]", "relations[r2]", "relations[r3]")]
    first = first.model_copy(update={"checks": found})
    resource = resource.model_copy(update={"checks": [_check(resource, "work_links[l2]", _BINDINGS[_KEYS[1]])]})
    return store.Project(project.settings, project.taxonomy, {**project.works, _KEYS[0]: first}, {"r1": resource})


def test_projection_maps_direct_rule_and_sidecar_values() -> None:
    payloads = _project_payloads()
    papers = {row["id"]: row for row in payloads.dataset["papers"]}
    assert papers["P1"]["cite"] == "Alpha (2020)"  # direct
    assert papers["P1"]["conservation"] == {"Zahl": "B+V", "Masse": dataset.EMPTY_CELL}  # inverted columns
    assert papers["P1"]["pdf"] == f"../pdfs/{_KEYS[0]}.pdf"
    assert payloads.dataset["ideas"][0]["target"] == {"url": f"../pdfs/{_KEYS[0]}.pdf", "kind": "pdf", "label": dataset.PDF_LABEL}
    assert payloads.dataset["edges"] == [
        {"f": "P2", "to": "P1", "t": "cites", "pg": 3, "d": "cites it [ungeprüft]", "citingAnchor": {"pg": 3, "label": "Sec. 2"}, "idx": 0},
    ]
    assert papers["P1"]["dateKey"] == 20200100  # sidecar
    assert payloads.dataset["methodPaths"] == {"T1": [["M1", "A001"]]}
    assert payloads.cluster_atlas["groups"]["c1"]["size"] == 3


def test_projection_reads_labels_and_sources_from_their_fields_with_the_sidecar_first() -> None:
    data = _project_payloads(sidecar=_SIDECAR | {"resources[R1].connections[0].source": "https://example.org/sidecar"}).dataset
    assert (data["inheritance"][0]["fromLabel"], data["inheritance"][0]["toLabel"]) == ("Encoder", None)
    resource = data["resources"][0]
    assert [resource["source"], *(connection.get("source") for connection in resource["connections"])] == [
        "https://example.org/r",
        "https://example.org/sidecar",
        "https://example.org/c",
    ]


def test_legend_lists_single_codes_then_sorted_combined_codes() -> None:
    project = _project()
    second = project.works[_KEYS[1]].model_copy(update={"matrix": schema.WorkMatrix(cells={"count": "V+B", "mass": "B"})})
    project = store.Project(project.settings, project.taxonomy, {_KEYS[0]: project.works[_KEYS[0]], _KEYS[1]: second}, {})
    expected = [("B", "Balance"), ("V", "Checked"), ("B+V", "Balance + Checked"), ("V+B", "Checked + Balance")]
    assert list(_project_payloads(project).legend.items()) == expected


def _replaced(project: store.Project, *works: schema.Work) -> store.Project:
    """Return the project with the works added or replaced by key."""
    return store.Project(project.settings, project.taxonomy, {**project.works, **{work.key: work for work in works}}, project.resources)


def test_projection_refuses_a_work_without_sidecar_date_key() -> None:
    metadata = schema.Metadata(title="Third", citation_label="Gamma (2022)", year=2022, publication_date="2022-01-15")  # a date is no help
    classification, display = schema.Classification(core=False), schema.Display(title="Third")
    new = schema.Work(key="2022_Gamma_Third", legacy_id="P3", metadata=metadata, classification=classification, display=display)
    with pytest.raises(ValueError, match=r"work 2022_Gamma_Third: .*new works reach the graph with P3"):
        _project_payloads(_replaced(_project(), new))


def test_projection_appends_relations_without_legacy_position_in_id_order() -> None:
    def added(number: int, role: schema.RelationRole, target: str, legacy: schema.RelationLegacy | None = None) -> schema.Relation:
        return schema.Relation(id=f"r{number}", role=role, target=target, detail=f"new {number}", citing=_locator(), legacy=legacy)

    project = _project()
    first = project.works[_KEYS[0]]
    relations = [added(7, "extends", _KEYS[1]), added(5, "uses_block", "A001"), added(6, "cites", _KEYS[1])]
    relations.append(added(8, "compares", _KEYS[1], schema.RelationLegacy(kind="additional_role")))  # legacy without index
    data = _project_payloads(_replaced(project, first.model_copy(update={"relations": [*first.relations, *relations]}))).dataset
    expected = [("cites it [ungeprüft]", True), ("new 6 [ungeprüft]", False), ("new 7 [ungeprüft]", False)]  # text, has idx
    assert [(row["d"], "idx" in row) for row in data["edges"]] == expected
    assert [row["how"] for row in data["componentUses"]] == ["uses_block it [ungeprüft]", "new 5 [ungeprüft]"]
    assert [row["d"] for row in data["additionalPaperRoles"]] == ["compares it [ungeprüft]", "new 8 [ungeprüft]"]


@pytest.mark.parametrize(
    ("number", "role", "target", "table", "rows"),
    [
        (4, "cites", _KEYS[1], "edges", [("cites it [ungeprüft]", True), ("uses_block it [ungeprüft]", False)]),  # a component use cites a work
        (1, "uses_block", "A001", "componentUses", [("uses_block it [ungeprüft]", False), ("cites it [ungeprüft]", False)]),  # an edge uses a block
    ],
)
def test_projection_moves_a_relation_whose_legacy_kind_no_longer_fits_its_role(
    number: int, role: schema.RelationRole, target: str, table: str, rows: list[tuple[str, bool]]
) -> None:
    first = _project().works[_KEYS[0]]
    relations = [item.model_copy(update={"role": role, "target": target}) if item.id == f"r{number}" else item for item in first.relations]
    data = _project_payloads(_replaced(_project(), first.model_copy(update={"relations": relations}))).dataset
    assert [(row.get("d", row.get("how")), "idx" in row) for row in data[table]] == rows  # after the legacy rows, without position
    assert data["componentUses" if table == "edges" else "edges"] == []  # its legacy row is gone


def test_projection_joins_several_application_evidences_into_one_note() -> None:
    first = _project().works[_KEYS[0]]
    first = first.model_copy(
        update={
            "application_evidence": [
                schema.ApplicationEvidence(id="e1", role="Simulation", description="Drum", locators=[_locator()]),
                schema.ApplicationEvidence(id="e2", role="Experiment", description="Bench", locators=[_locator("verified")]),
                schema.ApplicationEvidence(id="e3", role="Simulation", description="Mill", locators=[_locator("verified")]),
            ],
        },
    )
    first = first.model_copy(update={"checks": [_check(first, "application_evidence[e2]", _BINDINGS[_KEYS[0]])]})
    note = _project_payloads(_replaced(_project(), first), bindings=_BINDINGS).dataset["drumEvidence"]["P1"]
    assert note == {"pages": [3, 2], "role": "Simulation / Experiment", "description": "Drum [ungeprüft] | Bench | Mill [ungeprüft]"}


def _shown(data: Mapping[str, Any]) -> list[str]:
    """Return every shown text of the projection: the idea's how and transfer, the four relation texts, the resource texts."""
    idea, resource = data["ideas"][0], data["resources"][0]
    relations = (("edges", "d"), ("additionalPaperRoles", "d"), ("inheritance", "detail"), ("componentUses", "how"))
    texts = [idea["how"], idea["transfer"], *(data[table][0][field] for table, field in relations), resource["workReason"]]
    return texts + [connection["reason"] for connection in resource["connections"]]


@pytest.mark.parametrize(("language", "marker"), [("de", " [ungeprüft]"), ("en", " [unverified]")])
def test_projection_marks_every_text_whose_item_is_not_checked(language: schema.Language, marker: str) -> None:
    texts = ["How text", "Transfer text", "cites it", "compares it", "extends it", "uses_block it", "describes it", "uses it", "checked"]
    assert _shown(_project_payloads(_with_checks(_project(language))).dataset) == [text + marker for text in texts]  # no bindings
    checked = _shown(_project_payloads(_with_checks(_project(language)), bindings=_BINDINGS).dataset)
    unmarked = {"How text", "Transfer text", "compares it", "extends it", "checked"}  # the implementation, r2, r3 and l2 (Beta's PDF)
    assert checked == [text if text in unmarked else text + marker for text in texts]


def _with_bibliography(work: schema.Work, binding: schema.EvidenceBinding | schema.ImageBinding | None) -> schema.Work:
    """Return the work with a title-page bibliography its label and authors agree with, its four checks against the binding where given."""
    byline = _locator("verified").model_copy(update={"source": schema.SourceRef(artifact="pdf", ref=f"{work.key}.pdf")})
    data = work.model_dump(mode="json")
    data["metadata"] |= {"authors": ["Alpha"], "bibliography": {"version": "other", "names": [{"family": "Alpha"}], "byline": byline.model_dump()}}
    work = schema.Work.model_validate(data)
    stamps = [] if binding is None else [_check(work, path, binding) for path in sorted(schema.BIBLIOGRAPHIC_PATHS)]
    return work.model_copy(update={"checks": stamps})


IMAGES = schema.ImageBinding(pdf_sha256=_BINDINGS[_KEYS[0]].pdf_sha256, pages=[1, 2], images_sha256="b" * 64, render="png/1")


@pytest.mark.parametrize(
    ("stamps", "suffix"),
    [(_BINDINGS[_KEYS[0]], ""), (IMAGES, " [vom Agenten geprüft]"), (None, " [ungeprüft]"), (_BINDINGS[_KEYS[1]], " [ungeprüft]")],
    ids=["evidenced-by-code", "verified-by-agent", "missing", "stale"],
)
def test_projection_shows_the_three_states_of_a_paper_title(stamps: schema.EvidenceBinding | schema.ImageBinding | None, suffix: str) -> None:
    first = _with_bibliography(_project().works[_KEYS[0]], stamps)  # a stale stamp holds the binding of another PDF
    unclassified = {row["id"]: row for row in _project_payloads(_replaced(_project(), first), bindings=_BINDINGS).dataset["papers"]}
    first = first.model_copy(update={"checks": [*first.checks, _check(first, "classification", _BINDINGS[_KEYS[0]])]})
    papers = {row["id"]: row for row in _project_payloads(_replaced(_project(), first), bindings=_BINDINGS).dataset["papers"]}
    assert (unclassified["P1"]["title"], papers["P1"]["title"]) == ("First" + suffix + " [Einordnung ungeprüft]", "First" + suffix)
    assert papers["P2"]["title"] == "Second [ungeprüft] [Einordnung ungeprüft]"  # no PDF and no statement, still a title that shows its status
    assert (unclassified["P1"]["method"], unclassified["P1"]["area"]) == (papers["P1"]["method"], papers["P1"]["area"])  # the label is no value
    assert (papers["P1"]["id"], papers["P1"]["cite"], papers["P1"]["year"], papers["P1"]["dateKey"]) == ("P1", "Alpha (2020)", 2020, 20200100)


def _without_pdf(**metadata: str) -> store.Project:
    """Return the project with an implementation without own target added to the second work, which has no filed PDF."""
    project = _project()
    first, second = (project.works[key] for key in _KEYS)
    idea = first.implementations[0].model_copy(update={"legacy_id": "B2"})
    second = second.model_copy(update={"metadata": second.metadata.model_copy(update=metadata), "implementations": [idea]})
    return store.Project(project.settings, project.taxonomy, {_KEYS[0]: first, _KEYS[1]: second}, {})


@pytest.mark.parametrize(
    ("metadata", "url"),
    [({"url": "https://example.org/second", "doi": "10.1/x"}, "https://example.org/second"), ({"doi": "10.1/x"}, "https://doi.org/10.1/x")],
)
def test_projection_targets_the_web_page_of_a_work_without_filed_pdf(metadata: dict[str, str], url: str) -> None:
    ideas = {row["id"]: row for row in _project_payloads(_without_pdf(**metadata)).dataset["ideas"]}
    assert ideas["B2"]["target"] == {"url": url, "kind": "web", "label": dataset.WEB_LABEL}


def test_projection_refuses_an_implementation_without_any_target() -> None:
    with pytest.raises(ValueError, match=rf"{_KEYS[1]}: implementation B2 has no target"):
        _project_payloads(_without_pdf())


@pytest.mark.parametrize(
    ("sidecar", "reason"),
    [
        ({key: value for key, value in _SIDECAR.items() if key != "methodPaths"}, "lacks methodPaths"),
        (_SIDECAR | {"componentUses[4]": {}}, "cannot place"),
    ],
)
def test_projection_refuses_incomplete_or_unplaced_sidecar(sidecar: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        _project_payloads(sidecar=sidecar)


_ATLAS = {
    "groups": {"c1": {"key": "c1", "label": "Old", "short": "O", "size": 0, "color": "red", "x": 1, "y": 2, "rx": 3, "ry": 4}},
    "of": {"P1": "c1", "P2": "c1", "T1": "c1"},
    "also": {"P1": [], "P2": [], "T1": []},
    "basis": {"P1": "work"},
    "positions": {"P1": [0, 0], "P2": [1, 1], "T1": [2, 2]},
}
_LEGEND = "const evidenceNames={B:'Old',H:'Gone','keine Angabe':'Ohne Bewertung'};"


def _template(
    tmp_path: Path, *, legend: str = _LEGEND, access: str = "const paperWebAccess={};", atlas_times: int = 1, rows: Sequence[Mapping[str, str]] = ()
) -> Path:
    atlas = f"const clusterAtlas={json.dumps(_ATLAS)};\n" * atlas_times
    data = f'<script id="dataset" type="application/json">{json.dumps({"papers": list(rows)})}</script>'
    text = f"<html><body><p>head</p>{data}\n<script>{atlas}{access}\n{legend}\nconst keep=1;</script></body></html>"
    path = tmp_path / "template.html"
    path.write_text(text, encoding="utf-8")
    return path


def _frame(text: str, path: Path) -> list[str]:
    """Return the page text around the three payload spans and the legend literal."""
    spans = migration_page.locate_payloads(text, path)
    assert spans.web_access is not None
    _, start, end = page._legend(text, path)
    cuts = sorted(
        [
            (spans.dataset.start, spans.dataset.end),
            (spans.cluster_atlas.start, spans.cluster_atlas.end),
            (spans.web_access.start, spans.web_access.end),
            (start, end),
        ]
    )
    edges = [0, *(offset for cut in cuts for offset in cut), len(text)]
    return [text[edges[index] : edges[index + 1]] for index in range(0, len(edges), 2)]


def test_write_page_replaces_exactly_the_payload_spans(tmp_path: Path) -> None:
    template, out = _template(tmp_path), tmp_path / "out.html"
    written = page.write_page(template, _project_payloads(), out)
    assert _frame(out.read_text(encoding="utf-8"), out) == _frame(template.read_text(encoding="utf-8"), template)
    assert page.read_payloads(out) == written
    assert written.cluster_atlas["groups"]["c1"] == {
        "key": "c1",
        "label": "Cluster",
        "short": "C",
        "size": 3,
        "color": "red",
        "x": 1,
        "y": 2,
        "rx": 3,
        "ry": 4,
    }
    assert written.cluster_atlas["positions"] == _ATLAS["positions"]
    assert written.cluster_atlas["basis"] == _ATLAS["basis"]
    assert written.legend == {"B": "Balance", "V": "Checked", "B+V": "Balance + Checked", "keine Angabe": "Ohne Bewertung"}
    assert re.search(r"const evidenceNames=\{[^}]*\};", out.read_text(encoding="utf-8")) is not None


def test_write_page_keeps_crlf_line_endings_outside_the_spans(tmp_path: Path) -> None:
    template, out = tmp_path / "crlf.html", tmp_path / "out.html"
    template.write_bytes(_template(tmp_path).read_bytes().replace(b"\n", b"\r\n"))
    page.write_page(template, _project_payloads(), out)
    frames = [[part.encode("utf-8") for part in _frame(path.read_bytes().decode("utf-8"), path)] for path in (out, template)]
    assert frames[0] == frames[1]
    assert b"\r\n" in b"".join(frames[0])


def test_write_page_rereads_a_legend_label_with_braces(tmp_path: Path) -> None:
    payloads = dataclasses.replace(_project_payloads(), legend={"B": "Balance {closed}", "V": "Checked"})
    out = tmp_path / "out.html"
    page.write_page(_template(tmp_path), payloads, out)
    assert page.read_payloads(out).legend == {"B": "Balance {closed}", "V": "Checked", "keine Angabe": "Ohne Bewertung"}


def test_write_page_gives_an_ordered_table_the_template_row_order(tmp_path: Path) -> None:
    template = _template(tmp_path, rows=[{"id": "P2"}, {"id": "P9"}])
    written = page.write_page(template, _project_payloads(), tmp_path / "out.html")
    assert [row["id"] for row in written.dataset["papers"]] == ["P2", "P1"]  # the template's rows first, then the rest by id


def test_write_page_refuses_an_existing_output(tmp_path: Path) -> None:
    out = tmp_path / "out.html"
    out.write_text("kept", encoding="utf-8")
    with pytest.raises(FileExistsError):
        page.write_page(_template(tmp_path), _project_payloads(), out)
    assert out.read_text(encoding="utf-8") == "kept"


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        ({"legend": ""}, "legend literal"),
        ({"legend": _LEGEND + "\n" + _LEGEND}, "legend literal"),
        ({"access": ""}, "paperWebAccess is missing"),
        ({"access": "const paperWebAccess={};\nconst paperWebAccess={};"}, "paperWebAccess is declared 2 times"),
        ({"atlas_times": 2}, "clusterAtlas is declared 2 times"),
    ],
)
def test_write_page_refuses_missing_or_repeated_anchors(tmp_path: Path, arguments: dict[str, Any], reason: str) -> None:
    out = tmp_path / "out.html"
    with pytest.raises(ValueError, match=reason):
        page.write_page(_template(tmp_path, **arguments), _project_payloads(), out)
    assert not out.exists()
