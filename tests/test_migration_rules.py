"""Tests of the migration rules that resolve the readings no PDF review decides.

Responsibilities:
  - Check each rule on a hand-built project (an empty object and the extensions of a description and a transfer
    included): the resolved readings leave the alternatives, the field takes the value the rule names, and one audit
    entry per field and rule records run, action, previous value, the readings whole (field, value, source and note) in
    their order, reason and rule; an extension replaces only the statement's text, its locator stays
  - Check the readings left for the review (a rewording that is no extension, an implementation name, matrix cells and
    labels) and that the input project stays unchanged
  - Check the invariant on the project after the workbook and deck merges: every alternative left on a work is, by its
    index, a reading of an item of the work's review manifest (`review_manifest.build_manifest`, every work in scope)

Design principles:
  - One synthetic project of three works and a resource, built and resolved once for the module; generic labels only
  - Every work is in scope for the review: identified, its PDF filed with its sha256, and page texts of that PDF whose
    first page holds the title and an author, so the PDF identity check matches

This module does NOT:
  - Run a migration from files (`test_migration_run.py` checks that `migrate` applies the rules)
"""

from dataclasses import fields
from types import MappingProxyType
from typing import Literal

import pytest
from pydantic import JsonValue
from pydantic_core import to_jsonable_python

from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.migration import migration_merge as merge
from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration import migration_rules as rules
from llm_literature_mapping.migration.migration_deck import DeckEntry
from llm_literature_mapping.migration.migration_workbook import SheetCell, SheetRow
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_manifest as manifest

A, B, C = "2020_Alpha_Network", "2021_Beta_Model", "2020a_Alpha_Other"
SHA = {A: "a" * 64, B: "b" * 64, C: "c" * 64}  # the sha256 of each work's filed PDF
RESOURCE = "data-set"
KEPT = object()  # the value before the rule stays
COLUMNS = merge.WorkbookColumns(*(role.name.title() for role in fields(merge.WorkbookColumns)))
DECK_COLUMNS = {"alpha": ["Alpha"], "beta": ["Beta", "Beta specific"]}


def _source(artifact: schema.Artifact, ref: str) -> schema.SourceRef:
    return schema.SourceRef(artifact=artifact, ref=ref)


def _locator(ref: str, page: int | None = None, place: str | None = None) -> schema.Locator:
    return schema.Locator(page=page, place=place, status="unverified", source=_source("graph", ref))


def _impl(legacy_id: str, how: str, transfer: str | None = None) -> schema.Implementation:
    return schema.Implementation(
        legacy_id=legacy_id,
        name=f"Idea {legacy_id}",
        question="q",
        task="task",
        how=schema.Statement(text=how, locator=_locator(f"ideas/{legacy_id}")),
        transfer=None if transfer is None else schema.Statement(text=transfer, locator=_locator(f"ideas/{legacy_id}", 4, "Sec. 3")),
        physics=["F"],
    )


def _alt(
    field: str, value: JsonValue, artifact: schema.Artifact = "workbook", ref: str = "Sheet/row 7", note: str | None = None
) -> schema.Alternative:
    return schema.Alternative(field=field, value=value, source=_source(artifact, ref), note=note)


def _link(label: str, url: str, kind: str | None = None) -> dict[str, JsonValue]:
    return {"label": label, "url": url, "kind": kind}


NOTE = "page had none; value from Sheet/row 9"  # an audit entry keeps each reading whole, its note included
BLANK = {"text": " ", "locator": _locator("ideas/B2").model_dump(mode="json"), "supporting": []}
ALPHA_READINGS = [
    _alt("implementations[B1].how.text", "Original  how, and more."),  # an extension
    _alt("implementations[B1].how.text", "Another wording", ref="Sheet/row 8"),  # no extension of either text: stays
    _alt("implementations[B1].transfer.text", "Old transfer, now longer."),  # an extension of the transfer
    _alt("implementations[B1].physics", [], "graph", "ideas/B1", NOTE),
    _alt("implementations[B1].name", "Paper method"),  # stays
    _alt("implementations[B2].how", None, "graph", "ideas/B2", NOTE),
    _alt("implementations[B2].transfer", BLANK, "graph", "ideas/B2"),
    _alt("links.code", _link("zenodo", "https://zenodo.org/x")),
    _alt("links.access", _link("Web", "https://example.org/a", "web"), "graph", "paperWebAccess/P1", "column 'Data'"),  # a listed target
    _alt("links.weights", [], "graph", "availability/P1", NOTE),
    _alt("metadata.url", "https://example.org/other"),
    _alt("metadata.title", "alpha  NETWORK", "deck", "slide 5 (ordinal 10)"),
    _alt("classification.tier", "T2"),
    _alt("display.deck_slide", [5, 78], "graph", "paperLabels/P1/slides"),
    _alt("matrix.cells.alpha", "Y", "deck", "slide 5 (ordinal 11)"),  # stays
    _alt("matrix.cells.beta", None, "graph", "papers/P1/conservation"),
    _alt("matrix.labels", {}, "deck", "slide 5 (ordinal 12)"),  # an empty object
    _alt("matrix.labels", {"beta": "Beta specific"}, "deck", "slide 5 (ordinal 11)"),  # stays
]
BETA_READINGS = [
    _alt("metadata.url", "https://example.org/b1"),
    _alt("metadata.url", "https://example.org/b2", ref="Sheet/row 8"),
    _alt("classification.tier", "T2"),
    _alt("links.code", _link("c", "https://example.org/c2")),
    _alt("links.code", _link("c again", "https://example.org/c2#top"), ref="Sheet/row 8"),  # the target the first one added
]


def _work(key: str, identity: tuple[str, str, str], url: str | None, tier: str | None, slide: int | None, **parts: object) -> schema.Work:
    """Return a work in scope for the review: identified, its PDF filed with its sha256 (`_texts` gives its page texts)."""
    legacy, cite, title = identity
    metadata = schema.Metadata(
        title=title,
        citation_label=cite,
        authors=[f"Ann {cite.split()[0]}"],
        year=int(cite[-5:-1]),
        url=url,
        pdf=schema.PdfFile(name=f"{key}.pdf", sha256=SHA[key]),
        identified_from=_source("openalex", "W1"),
    )
    return schema.Work.model_validate(
        {
            "key": key,
            "legacy_id": legacy,
            "metadata": metadata,
            "classification": schema.Classification(tier=tier, core=False),
            "display": schema.Display(title=title, deck_slide=slide),
            **parts,
        }
    )


def _project() -> records.MigratedProject:
    weights = {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1}
    settings = schema.ProjectSettings(
        schema_version=2,
        name="demo",
        title="Demo",
        language="en",
        search_allowed=False,
        edge_type_weights=schema.EdgeTypeWeights.model_validate(weights),
        tiers=[schema.Tier(key=key, label=key, description="", core=False) for key in ("T1", "T2")],
        claims=["result"],
        matrix=schema.MatrixSpec(
            key="m",
            label="M",
            columns=[schema.MatrixColumn(key="alpha", label="Alpha"), schema.MatrixColumn(key="beta", label="Beta")],
            codes=[schema.MatrixCode(code=code, meaning=code) for code in ("X", "Y", "?")],
        ),
    )
    taxonomy = store.Taxonomy(
        guiding_questions=(),
        topic_clusters=(),
        method_groups=(),
        building_blocks=(schema.BuildingBlock(id="A001", name="Block 1", description="", appended=False),),
        method_families=(),
        physics=(schema.CodeLabel(code="F", label="Fluid"), schema.CodeLabel(code="G", label="Grain")),
        keywords=(),
    )
    links = schema.WorkLinks(
        code=[schema.Link(label="code", url="https://example.org/code")],
        weights=[schema.Link(label="w", url="https://example.org/w")],
        access=[schema.Link(label="page", url="https://example.org/a")],
    )
    alpha = _work(
        A,
        ("P1", "Alpha (2020)", "Alpha network"),
        "https://example.org/pub",
        "T1",
        5,
        links=links,
        matrix=schema.WorkMatrix(cells={"alpha": "X", "beta": "Y"}),
        implementations=[_impl("B1", "Original how", "Old transfer"), _impl("B2", "Filled how")],
        alternatives=ALPHA_READINGS,
    )
    beta = _work(
        B,
        ("P2", "Beta (2021)", "Beta model"),
        None,
        None,
        6,
        links=schema.WorkLinks(code=[schema.Link(label="code", url="https://example.org/code")]),
        implementations=[_impl("B3", "Beta how")],
        alternatives=BETA_READINGS,
    )
    other = _work(C, ("P3", "Alpha (2020)", "Alpha other"), None, None, None, implementations=[_impl("B4", "how"), _impl("B5", "how")])
    resource = schema.Resource(
        key=RESOURCE, kind="dataset", name="Data", description="D", alternatives=[_alt("description", "", "graph", "resources/R1")]
    )
    return records.MigratedProject(
        settings=settings,
        taxonomy=taxonomy,
        works=MappingProxyType({A: alpha, B: beta, C: other}),
        resources=MappingProxyType({RESOURCE: resource}),
        pdf_sources=MappingProxyType({}),
        issues=(),
    )


@pytest.fixture(scope="module")
def resolved() -> records.MigratedProject:
    return rules.resolve(_project())


def _owner(project: records.MigratedProject, key: str) -> schema.Work | schema.Resource:
    return project.works[key] if key in project.works else project.resources[key]


def _json(owner: schema.Work | schema.Resource, field: str) -> object:
    return to_jsonable_python(schema.resolve_field(owner, field))


CASES = [  # owner, field, rule, the values of the readings it resolves in their order, the value after it
    (A, "implementations[B1].how.text", "statement_extension", ["Original  how, and more."], "Original  how, and more."),
    (A, "implementations[B1].transfer.text", "statement_extension", ["Old transfer, now longer."], "Old transfer, now longer."),
    (A, "implementations[B1].physics", "empty_reading", [[]], KEPT),
    (A, "implementations[B2].how", "empty_reading", [None], KEPT),
    (A, "implementations[B2].transfer", "empty_reading", [BLANK], KEPT),
    (
        A,
        "links.code",
        "link_target",
        [_link("zenodo", "https://zenodo.org/x")],
        [_link("code", "https://example.org/code"), _link("zenodo", "https://zenodo.org/x")],
    ),
    (A, "links.access", "link_target", [_link("Web", "https://example.org/a", "web")], KEPT),
    (A, "links.weights", "empty_reading", [[]], KEPT),
    (A, "metadata.url", "publication_url", ["https://example.org/other"], KEPT),
    (A, "metadata.title", "bibliographic_title", ["alpha  NETWORK"], KEPT),
    (A, "classification.tier", "tier", ["T2"], KEPT),
    (A, "display.deck_slide", "deck_slide", [[5, 78]], KEPT),
    (A, "matrix.cells.beta", "empty_reading", [None], KEPT),
    (A, "matrix.labels", "empty_reading", [{}], KEPT),
    (B, "metadata.url", "publication_url", ["https://example.org/b1", "https://example.org/b2"], "https://example.org/b1"),
    (B, "classification.tier", "tier", ["T2"], "T2"),
    (
        B,
        "links.code",
        "link_target",
        [BETA_READINGS[3].value, BETA_READINGS[4].value],
        [_link("code", "https://example.org/code"), _link("c", "https://example.org/c2")],
    ),
    (RESOURCE, "description", "empty_reading", [""], KEPT),
]


@pytest.mark.parametrize("case", CASES, ids=[f"{case[2]}:{case[1]}" for case in CASES])
def test_a_rule_resolves_its_readings_into_one_audit_entry(
    resolved: records.MigratedProject, case: tuple[str, str, str, list[JsonValue], object]
) -> None:
    key, field, rule, values, value = case
    before, after = _owner(_project(), key), _owner(resolved, key)
    (entry,) = [entry for entry in after.audit if entry.field == field and entry.decided_by == f"migration rule {rule}"]
    assert (entry.run, entry.action, entry.previous) == ("migration", "alternative_resolved", _json(before, field))
    assert [reading.value for reading in entry.readings] == values
    # each reading whole and in the owner's order: field, value, source and note as the alternative held them
    assert entry.readings == [alternative for alternative in before.alternatives if alternative.field == field and alternative.value in values]
    assert entry.reason
    assert not any(alternative in entry.readings for alternative in after.alternatives)
    assert _json(after, field) == (_json(before, field) if value is KEPT else value)


def test_an_extension_replaces_only_the_statements_text(resolved: records.MigratedProject) -> None:
    before, after = (project.works[A].implementations[0].transfer for project in (_project(), resolved))
    assert before is not None
    assert after == before.model_copy(update={"text": "Old transfer, now longer."})  # the locator (page 4, Sec. 3, graph source) stays


def test_only_the_rules_readings_leave_and_the_input_stays(resolved: records.MigratedProject) -> None:
    entries = [(key, entry.field, entry.decided_by) for key in (A, B, C, RESOURCE) for entry in _owner(resolved, key).audit]
    assert sorted(entries) == sorted((key, field, f"migration rule {rule}") for key, field, rule, _, _ in CASES)  # one per field and rule
    left = [(a.field, a.value) for a in resolved.works[A].alternatives]
    assert left == [
        ("implementations[B1].how.text", "Another wording"),  # a rewording of the extended text is no extension
        ("implementations[B1].name", "Paper method"),
        ("matrix.cells.alpha", "Y"),
        ("matrix.labels", {"beta": "Beta specific"}),
    ]
    assert (resolved.works[B].alternatives, resolved.works[C], resolved.resources[RESOURCE].alternatives) == ([], _project().works[C], [])
    project = _project()
    assert rules.resolve(project) == resolved
    assert project == _project()  # the input is not changed


def _row(number: int, **cells: str | tuple[str, str]) -> SheetRow:
    found = {role.title(): SheetCell(*value) if isinstance(value, tuple) else SheetCell(value, None) for role, value in cells.items()}
    return SheetRow(number, MappingProxyType(found))


def _deck(kind: Literal["table", "detail"], citation: str, cells: dict[str, str], slide: tuple[int, int], title: str | None = None) -> DeckEntry:
    """Return a deck entry on the slide (printed number, ordinal)."""
    printed, ordinal = slide
    return DeckEntry(ordinal, printed, kind, citation, title, MappingProxyType(cells))


def _texts(work: schema.Work) -> text.PageTexts:
    """Return the page texts of the work's filed PDF; the first page holds its title and author, so the identity check matches."""
    return text.PageTexts(SHA[work.key], (f"{work.metadata.title}. {work.metadata.authors[0]}.",), "text-range/1 pypdfium2/1", "f" * 64)


def test_every_alternative_left_after_the_merges_is_a_reading_of_a_review_item() -> None:
    project = _project()
    alpha = {"citation": "Alpha (2020)", "work": "Alpha network", "name": "Idea B1"}
    rows = [
        _row(7, **alpha, how="Original how and further words", transfer="New transfer", physics="Grain", place=("Fig. 2", "f.pdf#page=9")),
        _row(8, **alpha, how="Original how", tier="Second", publication=("open", "https://example.org/p2"), code=("c", "https://example.org/c3")),
        _row(9, **alpha, how="Original how", data=("d", "https://example.org/d")),
        _row(10, citation="Beta (2021)", work="Beta model", name="Paper method", how="Beta how, extended", weights=("w", "https://example.org/w")),
    ]
    project = merge.merge_workbook(project, rows, COLUMNS, sheet="Sheet", tiers={"Second": "T2"})
    entries = [
        _deck("table", "Alpha (2020)", {"Alpha": "Y", "Beta": "Y"}, (5, 10), "alpha  NETWORK"),
        _deck("table", "Beta (2021)", {"Alpha": "Q"}, (6, 11), "Beta model"),
        _deck("detail", "Alpha (2020)", {"Alpha": "?", "Beta specific": "X"}, (5, 12)),  # names A and C
    ]
    merged = merge.merge_deck(project, entries, DECK_COLUMNS)
    result = rules.resolve(merged)
    loaded = store.Project(result.settings, result.taxonomy, result.works, result.resources)
    for key, work in result.works.items():
        found = manifest.build_manifest(loaded, key, _texts(work))
        read = {reading.index for item in found.items if item.owner_kind == "work" for reading in item.readings}
        assert (found.in_scope, found.not_reviewed, read) == (True, [], set(range(len(work.alternatives)))), key
    assert all(result.works[key].alternatives for key in (A, B, C))  # the review still has readings to decide on each work
    assert all(resource.alternatives == [] for resource in result.resources.values())
    unresolved = {alternative.field for work in merged.works.values() for alternative in work.alternatives}
    assert {"links.code", "metadata.url", "metadata.title", "classification.tier", "display.deck_slide"} <= unresolved  # the rules had work
