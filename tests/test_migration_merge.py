"""Tests of the merge of workbook, deck and catalogue readings into a migrated project.

Responsibilities:
  - Check each workbook branch (equal and differing text, values over empty page fields with their sources, physics
    labels with an unknown one, further labels mapped to codes or dropped with their own issue and the refusal of a
    taxonomy label, an unknown code or two labels equal after whitespace collapse among them, block added or kept as
    alternative, place, page and an uncaptioned page link, tier,
    links (a resolver url compared by its DOI whatever its host form, percent escapes, query and fragment, with ASCII
    letters case-folded; a resolver url without a DOI and a target spelled like a DOI compared as written; another url
    case-sensitively, a link over an empty page list as value with the empty reading as alternative, repeated urls added once,
    another url over a filled list as alternative (a data link with its column note), also beside other readings than
    the list's own empty page reading), a differing PDF and one of a work without PDF, a links-only row without name joined by citation
    and title and left unmatched without a title, the join to a work's only implementation under another name, a row
    without implementation content joined by its work with its name and block listed as unmapped, unmatched and
    heading rows with every cell in their issue, one issue per row)
  - Check that the migration rules leave a filled blank page statement whose locator names a page and place for the
    review, while they resolve the empty page physics reading the same row leaves
  - Check each deck branch (canonical cells from the table entry, specific label stored, differing and unrated page
    cells, unknown code, differing detail slide, specific labels that differ from the work's as alternatives, table
    entries assigned one to one by title, a table title that differs by case as alternative, entries without work,
    work without entry, one issue per unresolved detail slide with its cells, the readings of an ambiguous detail slide
    on every candidate as noted alternatives with the canonical cells unchanged)
  - Check that equal readings of distinct rows or slides stay separate alternatives
  - Check each catalogue branch (slug collision, price amount versus status, currency from the number format, reference
    matched by label or short form, a short form linked to one work only by the slide cited after `,` or `(` at the
    reference's end (a list of deck and detail slide included), where a method name (`method`, `method_short` or an
    implementation name; also multiword, never one the short form itself spells) can only veto the one candidate; left
    ambiguous when the slides leave several candidates (a shared slide included) or none, when a method name fits no
    candidate or only the other one, when it names only keywords or specific terms or when a slide mention is no
    citation (a word or a line start before it, more after it or a line break inside it),
    unmatched, duplicate of a graph resource, a row without model with its cells and their number formats in the issue,
    model and reference hyperlinks as links after the datasheet link with a repeated target added once, a DOI by its DOI
    and another target as written)
  - Check the completeness sweep: per sheet, the declared parts and the `cell-unmapped` parts of a row with text,
    target and number format on every role and on an extra header partition all its parts; each conditional part
    without its condition is listed; a fully consumed row, a text format `@` included, gives no issue

Design principles:
  - One small hand-built project with three works, generic labels and synthetic headers; every merged record is a
    validated schema model

This module does NOT:
  - Read real workbooks, decks or pages (the migration's real-file acceptance owns that)
"""

from dataclasses import fields, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

import pytest

from llm_literature_mapping.migration import migration_merge as merge
from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration import migration_rules as rules
from llm_literature_mapping.migration.migration_deck import DeckEntry
from llm_literature_mapping.migration.migration_workbook import SheetCell, SheetRow
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

if TYPE_CHECKING:
    from pydantic import JsonValue

W1, W2, W3 = "2020_Alpha_Network", "2021_Beta_Model", "2020a_Alpha_Other"
WEIGHTS = {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1}
COLUMNS = merge.WorkbookColumns(*(role.name.title() for role in fields(merge.WorkbookColumns)))  # synthetic header: "Citation", …
CATALOGUE = merge.CatalogueColumns(*(role.name.title() for role in fields(merge.CatalogueColumns)))
TIERS = {"Second tier": "T2"}
DECK_COLUMNS = {"alpha": ["Alpha"], "beta": ["Beta", "Beta specific", "Beta other"]}


def _graph(ref: str) -> schema.SourceRef:
    return schema.SourceRef(artifact="graph", ref=ref)


def _impl(legacy_id: str, how: str, *, transfer: str | None, physics: list[str], blocks: list[str]) -> schema.Implementation:
    locator = schema.Locator(page=3, place="Sec. 2", status="unverified", source=_graph(f"ideas/{legacy_id}"))
    return schema.Implementation(
        legacy_id=legacy_id,
        name=f"Idea {legacy_id}",
        question="q",
        task="task",
        how=schema.Statement(text=how, locator=locator),
        transfer=None if transfer is None else schema.Statement(text=transfer, locator=locator),
        physics=physics,
        assignments=[schema.Assignment(block=block, task="task") for block in blocks],
    )


def _work(
    key: str, identity: tuple[str, str, str], slide: int | None, cells: dict[str, str | None], impls: list[schema.Implementation]
) -> schema.Work:
    legacy_id, cite, title = identity
    return schema.Work(
        key=key,
        legacy_id=legacy_id,
        metadata=schema.Metadata(title=title, citation_label=cite, year=int(cite[-5:-1]), url="https://example.org/pub"),
        classification=schema.Classification(tier="T1", core=False),
        display=schema.Display(title=title, deck_slide=slide),
        links=schema.WorkLinks(code=[schema.Link(label="code", url="https://example.org/code")]),
        matrix=schema.WorkMatrix(cells=cells),
        implementations=impls,
    )


@pytest.fixture
def project() -> records.MigratedProject:
    settings = schema.ProjectSettings(
        schema_version=2,
        name="demo",
        title="Demo",
        language="en",
        search_allowed=False,
        edge_type_weights=schema.EdgeTypeWeights.model_validate(WEIGHTS),
        tiers=[schema.Tier(key=key, label=key, description="", core=False) for key in ("T1", "T2")],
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
        building_blocks=tuple(schema.BuildingBlock(id=f"A00{n}", name=f"Block {n}", description="", appended=False) for n in (1, 2)),
        method_families=(),
        physics=(schema.CodeLabel(code="F", label="Fluid"), schema.CodeLabel(code="G", label="Grain")),
        keywords=(),
    )
    works = {
        W1: _work(
            W1,
            ("P1", "Alpha (2020)", "Alpha network"),
            5,
            {"alpha": "X", "beta": "Y"},
            [_impl("B1", "Original how", transfer=None, physics=["F"], blocks=["A001"])],
        ),
        W2: _work(
            W2,
            ("P2", "Beta (2021)", "Beta model"),
            6,
            {"alpha": "X", "beta": "X"},
            [_impl("B2", " ", transfer="Same transfer", physics=[], blocks=[])],
        ),
        W3: _work(
            W3, ("P3", "Alpha (2020)", "Alpha other"), None, {}, [_impl(impl, "how", transfer=None, physics=[], blocks=[]) for impl in ("B3", "B4")]
        ),
    }
    resources = {"graph-cam": schema.Resource(key="graph-cam", kind="industrial", name="Graph Cam", description="d")}
    pdfs = {W1: Path("/root/Folder/Alpha file.pdf")}
    return records.MigratedProject(
        settings=settings,
        taxonomy=taxonomy,
        works=MappingProxyType(works),
        resources=MappingProxyType(resources),
        pdf_sources=MappingProxyType(pdfs),
        issues=(),
    )


type _Cell = str | tuple[str, str | None] | tuple[str, str | None, str]


def _row(number: int, **cells: _Cell) -> SheetRow:
    """Return a sheet row; keyword names are column roles, a tuple is text, hyperlink target and number format."""
    found = {role.title(): SheetCell(*value) if isinstance(value, tuple) else SheetCell(value, None) for role, value in cells.items()}
    return SheetRow(number, MappingProxyType(found))


def _w1(number: int, **cells: _Cell) -> SheetRow:
    return _row(number, citation="Alpha  (2020)", work="Alpha network", name="Idea  B1", **cells)


def _w2(number: int, **cells: _Cell) -> SheetRow:
    return _row(number, citation="Beta (2021)", work="Beta model", name="Idea B2", **cells)


def _alternatives(result: records.MigratedProject, key: str) -> dict[str, list[schema.Alternative]]:
    found: dict[str, list[schema.Alternative]] = {}
    for alternative in result.works[key].alternatives:
        found.setdefault(alternative.field, []).append(alternative)
    return found


def _kinds(result: records.MigratedProject) -> list[str]:
    return [issue.kind for issue in result.issues]


def _issues(result: records.MigratedProject) -> list[tuple[str, str]]:
    return [(issue.kind, issue.subject) for issue in result.issues]


def _unmapped(result: records.MigratedProject) -> list[tuple[str, str]]:
    return [(issue.subject, issue.detail) for issue in result.issues if issue.kind == "cell-unmapped"]


def _replaced(project: records.MigratedProject, key: str, **update: object) -> records.MigratedProject:
    """Return the project with fields of one work replaced."""
    return replace(project, works=MappingProxyType({**project.works, key: project.works[key].model_copy(update=update)}))


def _workbook(project: records.MigratedProject, *rows: SheetRow) -> records.MigratedProject:
    return merge.merge_workbook(project, rows, COLUMNS, sheet="Sheet", tiers=TIERS)


# ---------------------------------------------------------------- workbook
def test_workbook_same_text_adds_nothing(project: records.MigratedProject) -> None:  # a fully consumed row: no `cell-unmapped` either
    links = {
        "code": ("code", "https://example.org/code"),
        "publication": ("open", "https://example.org/pub"),
        "pdf": ("PDF", "Folder/Alpha%20file.pdf"),
    }
    row = _w1(7, how=("Original \n how", None, "@"), place=("Sec.  2", "Folder/Alpha%20file.pdf#page=3"), **links)  # `@`: text format
    result = _workbook(project, row)
    assert result.works[W1] == project.works[W1]
    assert result.issues == ()


def test_workbook_different_texts_become_alternatives(project: records.MigratedProject) -> None:
    result = _workbook(project, _w1(7, how="New how"), _w2(8, transfer="Other transfer"))
    assert result.works[W1].implementations[0].how.text == "Original how"
    (how,) = _alternatives(result, W1)["implementations[B1].how.text"]
    assert (how.value, how.source) == ("New how", schema.SourceRef(artifact="workbook", ref="Sheet/row 7"))
    assert _alternatives(result, W2)["implementations[B2].transfer.text"][0].value == "Other transfer"


def test_workbook_fills_empty_page_texts(project: records.MigratedProject) -> None:
    result = _workbook(project, _w1(7, transfer="New transfer"), _w2(8, how="Filled how", physics="Grain"))
    transfer = result.works[W1].implementations[0].transfer
    assert transfer is not None
    assert (transfer.text, transfer.locator.status, transfer.locator.source.ref) == ("New transfer", "unverified", "Sheet/row 7")
    (kept,) = _alternatives(result, W1)["implementations[B1].transfer"]
    assert (kept.value, kept.source, kept.note) == (None, _graph("ideas/B1"), "page had none; value from Sheet/row 7")
    how = result.works[W2].implementations[0].how
    assert (how.text, how.locator.page, how.locator.place, how.locator.source.ref) == ("Filled how", None, None, "Sheet/row 8")
    alternatives = _alternatives(result, W2)
    (page,) = alternatives["implementations[B2].how"]  # the blank page statement with its own locator
    assert page.value == project.works[W2].implementations[0].how.model_dump()
    assert (page.source, page.note) == (_graph("ideas/B2"), "page had none; value from Sheet/row 8")
    assert alternatives["implementations[B2].physics"][0].source == _graph("ideas/B2")  # later empty-page readings still cite the graph


def test_rules_leave_a_filled_blank_page_statement_with_page_and_place_for_the_review(project: records.MigratedProject) -> None:
    result = rules.resolve(_workbook(project, _w2(8, how="Filled how", physics="Grain")))
    blank = project.works[W2].implementations[0].how  # blank text, its locator on page 3, Sec. 2: evidence the filled statement lacks
    assert [(a.field, a.value) for a in result.works[W2].alternatives] == [("implementations[B2].how", blank.model_dump())]
    assert [entry.field for entry in result.works[W2].audit] == ["implementations[B2].physics"]  # the empty page physics is resolved


def test_workbook_physics_labels(project: records.MigratedProject) -> None:
    result = _workbook(project, _w1(7, physics="Grain"), _w2(8, physics="Fluid · Unknown"))
    assert result.works[W1].implementations[0].physics == ["F"]
    assert _alternatives(result, W1)["implementations[B1].physics"][0].value == ["G"]
    assert result.works[W2].implementations[0].physics == ["F"]
    assert _alternatives(result, W2)["implementations[B2].physics"][0].value == []
    assert _kinds(result) == ["unknown-label"]
    assert "Unknown" in result.issues[0].detail


def test_workbook_further_physics_labels_map_or_drop(project: records.MigratedProject) -> None:
    labels = {"Fluids  and grains": ["G", "F"], "Context": []}
    rows = [_w2(8, physics="Fluids and grains · Context · Unknown")]
    result = merge.merge_workbook(project, rows, COLUMNS, sheet="Sheet", tiers=TIERS, physics_labels=labels)
    assert result.works[W2].implementations[0].physics == ["G", "F"]
    assert [(issue.kind, "'Context'" in issue.detail, "'Unknown'" in issue.detail) for issue in result.issues] == [
        ("dropped-label", True, False),
        ("unknown-label", False, True),
    ]


@pytest.mark.parametrize(
    ("labels", "reason"),
    [
        ({"Fluid ": ["G"]}, "'Fluid ' is a taxonomy physics label"),
        ({"Water": ["F", "W"]}, r"outside the taxonomy: \['W'\]"),
        ({"New label": ["F"], "New  label": ["G"]}, "'New  label' and 'New label' are one label after whitespace collapse"),
    ],
)
def test_further_physics_labels_are_refused(project: records.MigratedProject, labels: dict[str, list[str]], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        merge.merge_workbook(project, [], COLUMNS, sheet="Sheet", tiers=TIERS, physics_labels=labels)


def test_workbook_blocks(project: records.MigratedProject) -> None:
    same = {"transfer": "Same transfer"}  # implementation content equal to the page, so only the blocks differ
    result = _workbook(project, _w1(7, block="Block 2", how="Original how"), _w2(8, block="Block 2", **same), _w2(9, block="Block 9", **same))
    assert [a.block for a in result.works[W1].implementations[0].assignments] == ["A001"]
    assert _alternatives(result, W1)["implementations[B1].assignments"][0].value == {"block": "A002"}
    assert result.works[W2].implementations[0].assignments == [schema.Assignment(block="A002", task="task")]
    assert _alternatives(result, W2)["implementations[B2].assignments"][0].value == []
    assert _kinds(result) == ["unknown-label"]


def test_workbook_place_and_page(project: records.MigratedProject) -> None:
    rows = [_w1(7, place=("pdf-s. 4 · Fig. 1", "Folder/Alpha%20file.pdf#page=5")), _w1(8, place=("", "Folder/Alpha%20file.pdf#page=7"))]
    alternatives = _alternatives(_workbook(project, *rows), W1)
    assert [a.value for a in alternatives["implementations[B1].how.locator.place"]] == ["pdf-s. 4 · Fig. 1"]  # no caption is no place
    pages = [(a.value, a.source.ref) for a in alternatives["implementations[B1].how.locator.page"]]
    assert pages == [(4, "Sheet/row 7"), (5, "Sheet/row 7"), (7, "Sheet/row 8")]


def test_workbook_tier(project: records.MigratedProject) -> None:
    same = {"transfer": "Same transfer"}  # implementation content equal to the page, so the name joins and only the tier differs
    result = _workbook(project, _w1(7, tier="Second  tier", how="Original how"), _w2(8, tier="Unmapped", **same), _w2(9, tier="Unmapped", **same))
    assert result.works[W1].classification.tier == "T1"
    assert _alternatives(result, W1)["classification.tier"][0].value == "T2"
    assert "classification.tier" not in _alternatives(result, W2)
    assert _issues(result) == [("unknown-label", W2), ("unknown-label", W2)]  # one per row


def test_workbook_links_and_pdf(project: records.MigratedProject) -> None:
    row = _w1(  # implementation rows, so the name joins and only the link issues remain
        7,
        how="Original how",
        publication=("open", "https://example.org/other"),
        code=("code", "https://example.org/code#readme"),
        weights=("weights", "https://example.org/w"),
        data=("data", "https://example.org/d"),
        pdf=("PDF", "Folder/Alpha%20file.pdf#page=2"),
    )
    other = _w1(8, how="Original how", code=("new", "https://example.org/code2"), pdf=("PDF", "Folder/Other%20file.pdf"))
    result = _workbook(project, row, other, _w2(9, transfer="Same transfer", pdf=("PDF", "Folder/Beta%20file.pdf")))  # W2 has no PDF on disk
    alternatives = _alternatives(result, W1)
    assert alternatives["metadata.url"][0].value == "https://example.org/other"
    assert [a.value for a in alternatives["links.code"]] == [{"label": "new", "url": "https://example.org/code2"}]
    assert [(link.label, link.url) for link in result.works[W1].links.weights] == [("weights", "https://example.org/w")]  # the page had none
    assert [(link.label, link.url) for link in result.works[W1].links.access] == [("data", "https://example.org/d")]
    assert [(a.value, a.source) for a in alternatives["links.weights"]] == [([], _graph("availability/P1"))]
    assert (alternatives["links.access"][0].value, alternatives["links.access"][0].source) == ([], _graph("publicationAccess/P1"))
    assert _issues(result) == [("pdf-differs", W1), ("pdf-workbook-only", W2)]
    assert "Folder/Beta file.pdf" in result.issues[1].detail


def test_workbook_doi_targets_compare_by_doi_in_ascii_case(project: records.MigratedProject) -> None:
    page_links = schema.WorkLinks(code=[schema.Link(label="page", url="dx.doi.org/10.18419/DARUS-2986")])  # no scheme
    metadata = project.works[W1].metadata.model_copy(update={"url": "https://doi.org/10.18419/DARUS-2986"})
    seeded = _replaced(project, W1, links=page_links, metadata=metadata)
    publication = ("open", "//www.doi.org/10.18419/darus-2986?locale=en#top")  # scheme-relative, another host, query and fragment
    row = _w1(7, how="Original how", publication=publication, code=("c", "https://doi.org/10.18419/%44ARUS-2986"))  # a percent escape
    result = _workbook(seeded, row)
    assert _alternatives(result, W1) == {}
    assert [link.url for link in result.works[W1].links.code] == ["dx.doi.org/10.18419/DARUS-2986"]  # the stored spelling stays


def test_workbook_resolver_urls_without_a_doi_compare_as_written(project: records.MigratedProject) -> None:
    page_links = schema.WorkLinks(code=[schema.Link(label="page", url="doi:10.18419/darus-2986")])  # spelled like a DOI, no resolver url
    metadata = project.works[W1].metadata.model_copy(update={"url": "https://doi.org/Help"})  # a resolver page without a DOI
    seeded = _replaced(project, W1, links=page_links, metadata=metadata)
    links = {"publication": ("open", "https://doi.org/help"), "code": ("c", "https://doi.org/10.18419/darus-2986"), "data": ("d", "[Draft]/d.pdf")}
    result = _workbook(seeded, _w1(7, how="Original how", **links))  # urllib cannot split the data target as a host and path
    alternatives = _alternatives(result, W1)
    assert [a.value for a in alternatives["metadata.url"]] == ["https://doi.org/help"]
    assert [a.value for a in alternatives["links.code"]] == [{"label": "c", "url": "https://doi.org/10.18419/darus-2986"}]
    assert [link.url for link in result.works[W1].links.access] == ["[Draft]/d.pdf"]


def test_workbook_other_urls_stay_case_sensitive(project: records.MigratedProject) -> None:
    result = _workbook(project, _w1(7, how="Original how", publication=("open", "https://example.org/PUB")))
    assert [a.value for a in _alternatives(result, W1)["metadata.url"]] == ["https://example.org/PUB"]


def test_workbook_data_link_over_a_filled_page_list(project: records.MigratedProject) -> None:
    page = schema.WorkLinks(access=[schema.Link(label="page", url="https://example.org/a")])  # the page fills the access list
    result = _workbook(_replaced(project, W1, links=page), _w1(7, how="Original how", data=("data", "https://example.org/d")))
    assert [link.url for link in result.works[W1].links.access] == ["https://example.org/a"]
    (data,) = _alternatives(result, W1)["links.access"]
    assert (data.value, data.source.ref, data.note) == ({"label": "data", "url": "https://example.org/d"}, "Sheet/row 7", "column 'Data'")


def test_workbook_links_fill_an_empty_page_list_once(project: records.MigratedProject) -> None:
    rows = [  # the page lists a code link only; the weights list is empty
        _w1(7, how="Original how", code=("c", "https://example.org/c2"), weights=("w1", "https://example.org/w1")),
        _w1(8, how="Original how", weights=("w2", "https://example.org/w2#top")),
        _w1(9, how="Original how", weights=("again", "https://example.org/w1#other")),  # the same url as row 7
    ]
    result = _workbook(project, *rows)
    assert [link.url for link in result.works[W1].links.weights] == ["https://example.org/w1", "https://example.org/w2#top"]
    assert [link.url for link in result.works[W1].links.code] == ["https://example.org/code"]  # a filled list keeps its page value
    alternatives = _alternatives(result, W1)
    empty = [(a.value, a.source.ref, a.note) for a in alternatives["links.weights"]]
    assert empty == [([], "availability/P1", "page had none; value from Sheet/row 7")]
    assert [(a.value, a.source.ref) for a in alternatives["links.code"]] == [({"label": "c", "url": "https://example.org/c2"}, "Sheet/row 7")]
    assert result.issues == ()


def test_workbook_link_over_a_filled_page_list_ignores_other_readings(project: records.MigratedProject) -> None:
    readings: list[tuple[JsonValue, schema.SourceRef]] = [  # none is the code list's own empty page reading
        ([], schema.SourceRef(artifact="workbook", ref="availability/P1")),  # its ref, but not from the graph
        ([], _graph("publicationAccess/P1")),  # from the graph, but another list's ref
        ({"label": "old", "url": "https://example.org/old"}, _graph("availability/P1")),  # its source, but not empty
    ]
    seeded = _replaced(project, W1, alternatives=[schema.Alternative(field="links.code", value=value, source=source) for value, source in readings])
    result = _workbook(seeded, _w1(7, how="Original how", code=("c", "https://example.org/c2")))
    assert [link.url for link in result.works[W1].links.code] == ["https://example.org/code"]
    found = [(a.value, a.source.artifact, a.source.ref) for a in _alternatives(result, W1)["links.code"]]
    expected = [(value, source.artifact, source.ref) for value, source in readings]
    assert found == [*expected, ({"label": "c", "url": "https://example.org/c2"}, "workbook", "Sheet/row 7")]


def test_workbook_joins_the_only_implementation_under_another_name(project: records.MigratedProject) -> None:
    result = _workbook(project, _row(7, citation="Beta (2021)", work="Beta model", name="Paper method", how="Filled how"))
    assert result.works[W2].implementations[0].name == "Idea B2"
    assert result.works[W2].implementations[0].how.text == "Filled how"
    (name,) = _alternatives(result, W2)["implementations[B2].name"]
    assert (name.value, name.source.ref, name.note) == ("Paper method", "Sheet/row 7", "name in the workbook")
    assert result.issues == ()


def test_workbook_row_without_implementation_content_joins_its_work(project: records.MigratedProject) -> None:
    code = ("repo", "https://example.org/r")
    rows = [
        _row(7, citation="Alpha (2020)", work="Alpha other", name="More resources", block="Unknown block", code=code),  # W3: two implementations
        _row(8, citation="Alpha (2020)", work="Unknown work", name="More resources", code=code),
    ]
    result = _workbook(project, *rows)
    assert result.works[W3].implementations == project.works[W3].implementations
    assert list(_alternatives(result, W3)) == ["links.code"]
    assert _issues(result) == [("cell-unmapped", W3), ("workbook-row-unmatched", "Sheet/row 8")]
    assert result.issues[0].detail == "Sheet/row 7: Name: text More resources; Block: text Unknown block"  # no implementation consumes them


def test_workbook_links_only_row_joins_its_work_without_a_name(project: records.MigratedProject) -> None:
    beta = {"citation": "Beta (2021)", "work": "Beta model", "weights": ("w", "https://example.org/w")}
    result = _workbook(project, _row(7, **beta), _row(8, how="x", **beta))  # row 8 has content but no name
    assert [(link.label, link.url) for link in result.works[W2].links.weights] == [("w", "https://example.org/w")]
    assert [(a.value, a.source.ref) for a in _alternatives(result, W2)["links.weights"]] == [([], "availability/P2")]
    assert _issues(result) == [("workbook-row-unmatched", "Sheet/row 8")]
    assert result.issues[0].detail.startswith("0 implementations match")


def test_workbook_nameless_row_needs_a_title(project: records.MigratedProject) -> None:
    untitled = _replaced(project, W2, metadata=project.works[W2].metadata.model_copy(update={"title": ""}))  # a blank graph title
    weights = {"citation": "Beta (2021)", "weights": ("w", "https://example.org/w")}  # rows without a title
    result = _workbook(untitled, _row(7, **weights), _row(8, name="Idea B2", transfer="Same transfer", **weights))
    assert _issues(result) == [("workbook-row-unmatched", "Sheet/row 7")]  # the named row still joins by citation and name
    assert result.issues[0].detail.startswith("0 works match")
    assert [a.note for a in _alternatives(result, W2)["links.weights"]] == ["page had none; value from Sheet/row 8"]


def test_workbook_unmatched_and_heading_rows(project: records.MigratedProject) -> None:
    links = {"place": ("", "f.pdf#page=7"), "code": ("repo", "https://example.org/r")}  # a link without text and one with text
    rows = [
        _row(7, block=("Heading", None, "@")),  # the text format `@` carries no reading
        _row(8, work="Alpha other", citation="Alpha (2020)", name="Unknown idea", how="x", **links),  # two implementations: no fallback
        _row(9, work="Alpha network", name="Idea B1", how="x"),  # no citation: no heading either
    ]
    result = _workbook(project, *rows)
    assert result.works == project.works
    unmatched = [("workbook-row-unmatched", "Sheet/row 8"), ("workbook-row-unmatched", "Sheet/row 9")]
    assert _issues(result) == [("workbook-heading-row", "Sheet/row 7"), *unmatched]
    assert result.issues[0].detail == "Block: Heading"  # the heading's cells stay in the report
    cells = "Work: Alpha other; Citation: Alpha (2020); Name: Unknown idea; How: x; Place: f.pdf#page=7; Code: repo https://example.org/r"
    assert result.issues[1].detail.endswith(cells)  # every cell in header order, so the row's readings stay in the report


# ---------------------------------------------------------------- deck
def _entry(kind: Literal["table", "detail"], citation: str, cells: dict[str, str], *, printed: int | None = 5, title: str | None = None) -> DeckEntry:
    return DeckEntry(10, printed, kind, citation, title, MappingProxyType(cells))


def test_deck_table_entry_becomes_canonical(project: records.MigratedProject) -> None:
    entries = [
        _entry("table", "Alpha (2020)", {"Alpha": "?", "Beta": "?"}, title="Other"),
        _entry("table", "Alpha (2020)", {"Alpha": "X", "Beta specific": "X"}, title="alpha  NETWORK"),
        _entry("table", "Beta (2021)", {"Alpha": "Q+X", "Beta": "Y"}, printed=6, title="Beta  model"),
    ]
    result = merge.merge_deck(project, entries, DECK_COLUMNS)
    w1 = result.works[W1]
    assert (w1.matrix.cells, w1.matrix.labels) == ({"alpha": "X", "beta": "X"}, {"beta": "Beta specific"})
    (page,) = _alternatives(result, W1)["matrix.cells.beta"]
    assert (page.value, page.source) == ("Y", _graph("papers/P1/conservation"))
    assert "matrix.cells.alpha" not in _alternatives(result, W1)
    (title,) = _alternatives(result, W1)["metadata.title"]  # the case differs; W2's title differs only in whitespace
    assert (title.value, title.source.ref, "metadata.title" in _alternatives(result, W2)) == ("alpha  NETWORK", "slide 5 (ordinal 10)", False)
    w2 = result.works[W2]
    assert w2.matrix.cells == {"alpha": "X", "beta": "Y"}
    (unknown,) = _alternatives(result, W2)["matrix.cells.alpha"]
    assert (unknown.value, unknown.source.ref) == ("Q+X", "slide 6 (ordinal 10)")
    assert _alternatives(result, W2)["matrix.cells.beta"][0].value == "X"
    assert _issues(result) == [("unknown-code", W2), ("deck-entry-without-work", "slide 5 (ordinal 10)")]
    assert str({"Alpha": "?", "Beta": "?"}) in result.issues[1].detail  # the unassigned entry's cells stay in the report


def test_deck_keeps_an_unrated_page_cell(project: records.MigratedProject) -> None:
    unrated = _replaced(project, W2, matrix=schema.WorkMatrix(cells={"alpha": None}))  # alpha unrated on the page, beta absent
    result = merge.merge_deck(unrated, [_entry("table", "Beta (2021)", {"Alpha": "X", "Beta": "Y"}, printed=6)], DECK_COLUMNS)
    assert result.works[W2].matrix.cells == {"alpha": "X", "beta": "Y"}
    assert [(a.field, a.value, a.source) for a in result.works[W2].alternatives] == [("matrix.cells.alpha", None, _graph("papers/P2/conservation"))]


@pytest.mark.parametrize(
    ("title", "ordinals", "expected"),
    [
        ("Alpha other", (10,), [("deck-entry-missing", W2), ("deck-entry-missing", W3)]),  # the title decides between W1 and W3
        ("Alpha other", (10, 11), [("deck-entry-ambiguous", W1), ("deck-entry-missing", W2), ("deck-entry-missing", W3)]),  # two candidates
        ("Alpha network", (10,), [("deck-entry-ambiguous", W1), ("deck-entry-missing", W2), ("deck-entry-ambiguous", W3)]),  # one entry, two works
    ],
)
def test_deck_table_entries_are_assigned_one_to_one(
    project: records.MigratedProject, title: str, ordinals: tuple[int, ...], expected: list[tuple[str, str]]
) -> None:
    w3 = project.works[W3]
    shared = _replaced(project, W3, metadata=w3.metadata.model_copy(update={"title": title}), display=w3.display.model_copy(update={"deck_slide": 5}))
    cells = {"Alpha": "Y", "Beta": "X"}
    entries = [replace(_entry("table", "Alpha (2020)", cells, title="Alpha network"), ordinal=n) for n in ordinals]
    result = merge.merge_deck(shared, entries, DECK_COLUMNS)
    assert _issues(result) == expected
    assert result.works[W1].matrix.cells == ({"alpha": "X", "beta": "Y"} if expected[0][1] == W1 else {"alpha": "Y", "beta": "X"})
    assert result.works[W3] == shared.works[W3]
    for issue in (issue for issue in result.issues if issue.kind == "deck-entry-ambiguous"):  # the page value stays, the candidates are listed
        assert all(f"ordinal {n})" in issue.detail for n in ordinals)
        assert str(cells) in issue.detail


def test_deck_detail_entries_and_missing_work_entry(project: records.MigratedProject) -> None:
    entries = [
        _entry("detail", "Beta (2021)", {"Alpha": "Y", "Beta": "X"}, printed=None),
        _entry("detail", "Alpha (2020)", {"Alpha": "Y", "Beta": "Y"}),
        replace(_entry("detail", "Alpha (2020)", {"Alpha": "?", "Beta specific": "Y"}), ordinal=11),
        _entry("detail", "Nobody (2019)", {"Alpha": "Y", "Beta": "Y"}),
    ]
    result = merge.merge_deck(project, entries, DECK_COLUMNS)
    (detail,) = _alternatives(result, W2)["matrix.cells.alpha"]
    assert (detail.value, detail.source, detail.note) == ("Y", schema.SourceRef(artifact="deck", ref="slide ordinal 10"), None)
    assert "matrix.cells.beta" not in _alternatives(result, W2)
    kinds = ["deck-detail-ambiguous", "deck-detail-ambiguous", "deck-entry-missing", "deck-entry-missing", "deck-entry-without-work"]
    assert sorted(_kinds(result)) == kinds
    ambiguous = [issue for issue in result.issues if issue.kind == "deck-detail-ambiguous"]  # one per slide, with its cells
    assert [issue.subject for issue in ambiguous] == ["slide 5 (ordinal 10)", "slide 5 (ordinal 11)"]
    assert str({"Alpha": "?", "Beta specific": "Y"}) in ambiguous[1].detail
    # the ambiguous slides' readings go to both candidates as alternatives, never as values, each naming slide and candidates
    assert (result.works[W1].matrix, result.works[W3].matrix.labels) == (project.works[W1].matrix, {})
    assert result.works[W3].matrix.cells == {"alpha": None, "beta": None}  # W3 had no cells: the unrated reading the paths need
    readings = {
        W1: [("matrix.cells.alpha", "Y", 10), ("matrix.cells.alpha", "?", 11), ("matrix.labels", {"beta": "Beta specific"}, 11)],
        W3: [
            ("matrix.cells.alpha", "Y", 10),
            ("matrix.cells.beta", "Y", 10),
            ("matrix.cells.alpha", "?", 11),
            ("matrix.cells.beta", "Y", 11),
            ("matrix.labels", {"beta": "Beta specific"}, 11),
        ],
    }
    for key, expected in readings.items():
        found = [(a.field, a.value, a.source.ref, a.note) for a in result.works[key].alternatives]
        notes = [f"slide 5 (ordinal {n}) names the works {W1}, {W3}; its owner is open" for *_, n in expected]
        assert found == [(field, value, f"slide 5 (ordinal {n})", note) for (field, value, n), note in zip(expected, notes, strict=True)]


@pytest.mark.parametrize(
    ("code", "labels", "expected"),
    [
        ("X", {"beta": "Beta specific"}, [("matrix.labels", {"beta": "Beta other"}, 12)]),  # the table's label is the work's
        (  # unknown code: the page cell and the column's own label stay, so the table's label is a reading as well
            "Q",
            {},
            [
                ("matrix.cells.beta", "Q", 10),
                ("matrix.labels", {"beta": "Beta specific"}, 10),
                ("matrix.labels", {"beta": "Beta specific"}, 11),
                ("matrix.labels", {"beta": "Beta other"}, 12),
            ],
        ),
    ],
)
def test_deck_keeps_differing_specific_labels(
    project: records.MigratedProject, code: str, labels: dict[str, str], expected: list[tuple[str, object, int]]
) -> None:
    readings = ((11, "Beta specific"), (12, "Beta other"), (13, "Beta"))  # detail slides with the page's code under each label
    details = [replace(_entry("detail", "Beta (2021)", {label: "X"}, printed=6), ordinal=n) for n, label in readings]
    result = merge.merge_deck(project, [_entry("table", "Beta (2021)", {"Beta specific": code}, printed=6), *details], DECK_COLUMNS)
    assert result.works[W2].matrix.labels == labels
    found = [(a.field, a.value, a.source.ref) for a in result.works[W2].alternatives]
    assert found == [(field, value, f"slide 6 (ordinal {n})") for field, value, n in expected]


def test_equal_readings_of_distinct_rows_and_slides_stay_separate(project: records.MigratedProject) -> None:
    result = _workbook(project, _w1(7, how="New how"), _w1(8, how="New how"))
    assert [a.source.ref for a in _alternatives(result, W1)["implementations[B1].how.text"]] == ["Sheet/row 7", "Sheet/row 8"]
    entries = [replace(_entry("detail", "Beta (2021)", {"Alpha": "Y", "Beta": "X"}), ordinal=n) for n in (11, 12)]
    result = merge.merge_deck(project, entries, DECK_COLUMNS)
    assert [a.source.ref for a in _alternatives(result, W2)["matrix.cells.alpha"]] == ["slide 5 (ordinal 11)", "slide 5 (ordinal 12)"]


# ---------------------------------------------------------------- catalogue
def test_catalogue_rows_become_resources(project: records.MigratedProject) -> None:
    rows = [
        _row(
            5,
            category="Mono",
            configuration="GigE",
            model="Cam Ä-1",
            price="579 EUR",
            setup="Roof mount",
            datasheet=("Sheet", "https://example.org/ds"),
            reference="Beta (2021)\nSec. 2, slide 4",
        ),
        _row(6, category="Mono", configuration="USB", model="Cam A 1", price="€1,299.50", reference="Nobody"),
        _row(7, category="Mono", configuration="USB", model="graph cam", price="No verified price", reference="Alpha (2020)"),
        _row(8, category="Mono", configuration="USB", model="Cam B", price="579", reference="x"),
        _row(9, category="Mono", price=("12", None, '"EUR "#,##0'), datasheet=("Sheet", "https://example.org/ds2")),  # no model
    ]
    result = merge.merge_catalogue(project, rows, CATALOGUE, sheet="Cat")
    assert list(result.resources) == ["graph-cam", "cam-a-1", "cam-a-1-2", "graph-cam-2", "cam-b"]
    first = result.resources["cam-a-1"]
    assert first.product is not None
    assert first.product.setup is not None
    assert (first.kind, first.name, first.description, first.product.setup.locator.source.ref) == ("industrial", "Cam Ä-1", "GigE", "Cat/row 5")
    assert first.links == [schema.Link(label="Sheet", url="https://example.org/ds")]
    assert [(link.work, link.role, link.locator.place) for link in first.work_links] == [(W2, "uses", "Beta (2021)\nSec. 2, slide 4")]
    prices = {key: resource.product.price for key, resource in result.resources.items() if resource.product is not None}
    assert (prices["cam-a-1"].amount, prices["cam-a-1"].currency, prices["cam-a-1"].status) == (579.0, "EUR", None)
    assert (prices["cam-a-1-2"].amount, prices["cam-a-1-2"].currency) == (1299.5, "EUR")
    assert (prices["graph-cam-2"].amount, prices["graph-cam-2"].status) == (None, "No verified price")
    assert (prices["cam-b"].amount, prices["cam-b"].status) == (None, "579")
    links = result.resources["graph-cam-2"].work_links
    assert ({link.work for link in links}, [link.id for link in links]) == ({W1, W3}, ["l1", "l2"])
    assert [(issue.kind, issue.subject) for issue in result.issues] == [
        ("catalogue-reference-unmatched", "cam-a-1-2"),
        ("catalogue-duplicates-resource", "graph-cam-2"),
        ("catalogue-reference-unmatched", "cam-b"),
        ("catalogue-row-skipped", "Cat/row 9"),
    ]
    cells = 'Category: Mono; Price: 12 [format "EUR "#,##0]; Datasheet: Sheet https://example.org/ds2'
    assert result.issues[-1].detail.endswith(cells)  # the row's readings stay, the currency of the number format included


def test_catalogue_cell_links_follow_the_datasheet_link(project: records.MigratedProject) -> None:
    sheet = "https://example.org/ds"
    row = _row(
        5,
        model=("Cam", "https://example.org/cam"),
        price=("579 EUR", sheet),  # the datasheet's target: added once
        datasheet=("Sheet", sheet),
        reference=("Beta (2021)", "https://example.org/paper.pdf#page=2"),
    )
    result = merge.merge_catalogue(project, [row], CATALOGUE, sheet="Cat")
    links = [(link.label, link.url) for link in result.resources["cam"].links]
    assert links == [("Sheet", sheet), ("Model", "https://example.org/cam"), ("Reference", "https://example.org/paper.pdf#page=2")]
    assert _unmapped(result) == []


def test_catalogue_links_compare_a_doi_by_its_doi_and_other_targets_as_written(project: records.MigratedProject) -> None:
    sheet = "https://doi.org/10.18419/DARUS-2986"
    row = _row(
        5,
        model=("Cam", "https://example.org/cam"),
        price=("579 EUR", "https://example.org/cam#price"),  # another fragment: another link
        datasheet=("Sheet", sheet),
        reference=("Beta (2021)", "https://dx.doi.org/10.18419/darus-2986#top"),  # the datasheet's DOI: added once, as first spelled
    )
    result = merge.merge_catalogue(project, [row], CATALOGUE, sheet="Cat")
    links = [(link.label, link.url) for link in result.resources["cam"].links]
    assert links == [("Sheet", sheet), ("Model", "https://example.org/cam"), ("Price", "https://example.org/cam#price")]


def test_catalogue_reference_short_forms(project: records.MigratedProject) -> None:
    rows = [
        _row(5, model="Unique", reference="Beta et al. (2021)\nSec. 1"),
        _row(6, model="Ambiguous", reference="Alpha and Gamma (2020)"),
        _row(7, model="None", reference="Beta et al. (2020)"),
    ]
    result = merge.merge_catalogue(project, rows, CATALOGUE, sheet="Cat")
    assert [link.work for link in result.resources["unique"].work_links] == [W2]
    assert result.resources["ambiguous"].work_links == []
    assert [(issue.kind, issue.subject) for issue in result.issues] == [
        ("catalogue-reference-ambiguous", "ambiguous"),
        ("catalogue-reference-unmatched", "none"),
    ]
    assert W1 in result.issues[0].detail
    assert W3 in result.issues[0].detail


@pytest.mark.parametrize(
    ("reference", "linked"),
    [
        ("Alpha et al. (2020) zeta, Sec. 2", []),  # a method name alone links nothing, however unique
        ("Alpha et al. (2020) Idea B3", []),  # nor does an implementation name
        ("Alpha et al. (2020) Zeta", []),  # nor a method name at the end of the reference
        ("Alpha et al. (2020) Sec. 2, slide 5", [W1]),  # the slide of one candidate, cited after a comma
        ("Alpha et al. (2020) (slide 7)", [W3]),  # cited in parentheses
        ("Alpha et al. (2020) zeta, Idea B3, slide 7", [W3]),  # the citation picks W3, which carries every method name named (case-insensitive)
        ("Alpha et al. (2020) Eta, slide 7", []),  # the citation picks W3, but `Eta` only W1 carries: the veto
        ("Alpha et al. (2020) Theta, slide 7", []),  # the same veto by a `method_short` only W1 carries
        ("Alpha et al. (2020) Idea B1, slide 7", []),  # and by an implementation name only W1 carries
        ("Alpha et al. (2020) see slide 5", []),  # after `see`: no citation, which follows `,`, `;`, `:` or `(`
        ("Alpha et al. (2020)\nslide 7", []),  # at a line's start: no citation either
        ("Alpha et al. (2020) Eta, slide 9", []),  # a slide of no candidate
        ("Alpha et al. (2020) Zeta and Eta, slide 5", []),  # the citation picks W1, but `Zeta` only W3 carries: the veto
        ("Alpha et al. (2020) Eta, slides 5 and 7", []),  # each slide of a list, one of the other candidate
        ("Alpha et al. (2020) LiDAR field trial", []),  # keywords and specific terms name no method
        ("Alpha et al. (2020) linear slide 5 mm travel", []),  # a measurement cites no slide
        ("Alpha et al. (2020) linear slide 7, with 5 mm travel", []),  # a word before it: no citation, though slide 7 is one candidate's
        ("Alpha et al. (2020) stage, slide 7, with 5 mm travel", []),  # it does not close the reference: no citation
        ("Alpha et al. (2020) stage, slide 7\rmm travel", []),  # nor before a line break, a lone carriage return included
        ("Alpha et al. (2020) Idea B3, slide\n7", []),  # a mention across a line break cites nothing
        ("Alpha et al. (2020) Idea B3, slide\r7", []),  # a lone carriage return inside it too
        ("Alpha et al. (2020) Idea B3, slide 7 and slide 5", []),  # every mention must be a citation: the first is none
        ("Alpha et al. (2020) linear slide 5, slide 7", []),  # the terminal citation is valid, the extra mention is none
        ("Alpha et al. (2020) Sec. 2, slides 5, and 9", []),  # `, and` joins the list too: slide 9 is no candidate's
        ("Alpha et al. (2020) the slide 5 shows", []),  # a word before and after it
        ("Alpha et al. (2020) Eta, slide 7 (detail)", []),  # a slide mention that is no citation keeps the issue
    ],
)
def test_catalogue_short_form_links_by_slide_and_methods_only_veto(project: records.MigratedProject, reference: str, linked: list[str]) -> None:
    w1, w3 = project.works[W1], project.works[W3]  # both `Alpha (2020)`: W1 on slide 5 with `Idea B1`, W3 with `Idea B3` and `Idea B4`
    display = {"deck_slide": 7, "keywords": ["LiDAR"], "display_keywords": ["LiDAR"], "specific_terms": ["Field trial"]}
    seeded = _replaced(project, W1, classification=w1.classification.model_copy(update={"method": "Eta", "method_short": "Theta"}))
    zeta = w3.classification.model_copy(update={"method": "Zeta"})
    seeded = _replaced(seeded, W3, classification=zeta, display=w3.display.model_copy(update=display))
    result = merge.merge_catalogue(seeded, [_row(5, model="Cam", reference=reference)], CATALOGUE, sheet="Cat")
    assert [link.work for link in result.resources["cam"].work_links] == linked
    assert _kinds(result) == ([] if linked else ["catalogue-reference-ambiguous"])
    if not linked:
        assert W1 in result.issues[0].detail
        assert W3 in result.issues[0].detail


def test_catalogue_short_form_on_a_shared_slide_stays_ambiguous_whatever_a_method_names(project: records.MigratedProject) -> None:
    w1, w3 = project.works[W1], project.works[W3]  # both on slide 5: the citation leaves two candidates, and `Eta` (only W1's) cannot pick one
    seeded = _replaced(project, W1, classification=w1.classification.model_copy(update={"method": "Eta"}))
    seeded = _replaced(seeded, W3, display=w3.display.model_copy(update={"deck_slide": 5}))
    result = merge.merge_catalogue(seeded, [_row(5, model="Cam", reference="Alpha et al. (2020) Eta, slide 5")], CATALOGUE, sheet="Cat")
    assert result.resources["cam"].work_links == []
    assert _kinds(result) == ["catalogue-reference-ambiguous"]
    assert W1 in result.issues[0].detail
    assert W3 in result.issues[0].detail


def test_catalogue_short_form_links_by_a_slide_list_of_deck_and_detail_slide(project: records.MigratedProject) -> None:
    w3 = project.works[W3]  # W1 sits on deck slide 5 only; W3 on deck slide 7 and detail slide 9
    seeded = _replaced(project, W3, display=w3.display.model_copy(update={"deck_slide": 7, "detail_slide": 9}))
    result = merge.merge_catalogue(seeded, [_row(5, model="Cam", reference="Alpha et al. (2020) Sec. 2, slides 7 and 9")], CATALOGUE, sheet="Cat")
    assert [link.work for link in result.resources["cam"].work_links] == [W3]
    assert _kinds(result) == []


def test_the_short_form_itself_names_no_method(project: records.MigratedProject) -> None:
    w1 = project.works[W1]  # `Alpha et al. (2020)` holds the word `al`, which a candidate's method short form `AL` would match
    seeded = _replaced(project, W1, classification=w1.classification.model_copy(update={"method_short": "AL"}))
    result = merge.merge_catalogue(seeded, [_row(5, model="Cam", reference="Alpha et al. (2020)")], CATALOGUE, sheet="Cat")
    assert result.resources["cam"].work_links == []
    assert _kinds(result) == ["catalogue-reference-ambiguous"]


@pytest.mark.parametrize(
    ("cell", "amount", "currency", "status"),
    [
        (("579", None, '"EUR "#,##0'), 579.0, "EUR", None),
        (("579", None, '[Green]"EUR "#,##0'), 579.0, "EUR", None),
        (("1,299.50", None, '#,##0.00" $"'), 1299.5, "USD", None),
        (("579", None, "#,##0.00"), None, None, "579"),
        (("Discontinued", None, '"EUR "#,##0'), None, None, "Discontinued"),
    ],
)
def test_catalogue_price_from_number_format(
    project: records.MigratedProject, cell: tuple[str, None, str], amount: float | None, currency: str | None, status: str | None
) -> None:
    result = merge.merge_catalogue(project, [_row(5, model="Cam", price=cell, reference="Beta (2021)")], CATALOGUE, sheet="Cat")
    product = result.resources["cam"].product
    assert product is not None
    assert (product.price.text, product.price.amount, product.price.currency, product.price.status) == (cell[0], amount, currency, status)


# ---------------------------------------------------------------- completeness
@pytest.mark.parametrize(
    ("columns", "texts"),
    [
        (COLUMNS, {"citation": "Alpha (2020)", "work": "Alpha network", "name": "Idea B1"}),  # an implementation row of W1
        (CATALOGUE, {"model": "Cam", "price": "579"}),  # a plain number, so the price takes the format's currency
    ],
)
def test_each_part_of_a_mapped_row_is_declared_or_listed(
    project: records.MigratedProject, columns: merge.WorkbookColumns | merge.CatalogueColumns, texts: dict[str, str]
) -> None:
    roles = [*(role.name for role in fields(columns)), "extra"]  # an extra header that names no role
    target, number_format = "Folder/Alpha%20file.pdf#page=3", '"EUR "#,##0'  # a path and a page: every condition holds
    row = _row(7, **{role: (texts.get(role, role), target, number_format) for role in roles})
    if isinstance(columns, merge.WorkbookColumns):
        result, declaration = _workbook(project, row), merge._IMPLEMENTATION_ROW
    else:
        result, declaration = merge.merge_catalogue(project, [row], columns, sheet="Sheet"), merge._CATALOGUE_ROW
    (detail,) = [detail for _, detail in _unmapped(result)]  # one issue for the row
    items = (item.split(": ", 1) for item in detail.removeprefix("Sheet/row 7: ").split("; "))
    listed = {(header, value.split(" ")[0]) for header, value in items}
    declared = {(getattr(columns, role), part) for role, parts in declaration.items() for part in parts}
    assert declared.isdisjoint(listed)
    assert declared | listed == {(role.title(), part) for role in roles for part in ("text", "target", "format")}


@pytest.mark.parametrize(
    ("row", "subject", "detail"),
    [
        (_row(5, model="Cam", datasheet="Request from supplier"), "cam", "Cat/row 5: Datasheet: text Request from supplier"),  # no link
        (_row(5, model="Cam", price=("579", None, "#,##0.00")), "cam", "Cat/row 5: Price: format #,##0.00"),  # a format without currency
        (_row(5, model="Cam", price=("Discontinued", None, '"EUR "#,##0')), "cam", 'Cat/row 5: Price: format "EUR "#,##0'),  # no number
        (_w1(7, place=("Sec. 2", "Folder/Alpha%20file.pdf")), W1, "Sheet/row 7: Place: target Folder/Alpha%20file.pdf"),  # no `page=N`
        (_w1(7, how="Original how", pdf=("", "#Sheet!A1")), W1, "Sheet/row 7: Pdf: target #Sheet!A1"),  # an internal link names no file
        (_w1(7, how="Original how", pdf="No local PDF"), W1, "Sheet/row 7: Pdf: text No local PDF"),  # a caption without a link
    ],
)
def test_a_conditional_part_without_its_condition_is_listed(project: records.MigratedProject, row: SheetRow, subject: str, detail: str) -> None:
    result = merge.merge_catalogue(project, [row], CATALOGUE, sheet="Cat") if subject == "cam" else _workbook(project, row)
    assert _unmapped(result) == [(subject, detail)]
