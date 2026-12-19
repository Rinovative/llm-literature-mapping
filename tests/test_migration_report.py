"""Tests of the contradiction report of a migrated project.

Responsibilities:
  - Check the summary counts, the grouping of alternatives by field kind (list selectors folded) and of issues by kind,
    the deterministic order by record key and then field, the canonical value beside each alternative, the alternatives
    of resources and long values rendered in full
  - Check the count of readings resolved by migration rules per rule and field kind, and its empty form
  - Check that every entry stays on one line when a source reference or an issue subject holds a line break

Design principles:
  - A hand-built project of two works and a resource with five alternatives and three issues of two kinds; no real content

This module does NOT:
  - Build records from a page or write a folder (`test_migration_run.py` owns that)
"""

from dataclasses import replace
from types import MappingProxyType

from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration import migration_report as report
from llm_literature_mapping.migration import migration_rules as rules
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store


def _alternative(field: str, value: object) -> schema.Alternative:
    return schema.Alternative.model_validate({"field": field, "value": value, "source": {"artifact": "workbook", "ref": "Sheet/row\n3"}, "note": "n"})


def _implementation(legacy_id: str) -> schema.Implementation:
    locator = schema.Locator(status="unverified", source=schema.SourceRef(artifact="graph", ref=f"ideas/{legacy_id}"))
    return schema.Implementation(legacy_id=legacy_id, name="N", question="Q", task="T", how=schema.Statement(text="page   text", locator=locator))


def _work(key: str, implementations: list[str], alternatives: list[schema.Alternative]) -> schema.Work:
    return schema.Work(
        key=key,
        legacy_id=key.upper(),
        metadata=schema.Metadata(title="Title", citation_label="Alpha (2020)", url="https://example.org/page"),
        classification=schema.Classification(core=True),
        display=schema.Display(title="Title"),
        implementations=[_implementation(legacy_id) for legacy_id in implementations],
        alternatives=alternatives,
    )


def _project() -> records.MigratedProject:
    weights = schema.EdgeTypeWeights(cites=1, compares=2, uses=2, extends=3, hierarchy=3, block=2, describes=2, refers=1)
    settings = schema.ProjectSettings(schema_version=2, name="synthetic", title="S", language="en", search_allowed=False, edge_type_weights=weights)
    beta = _work("2021_beta", ["B2"], [_alternative("metadata.url", "https://example.org/other"), _alternative("implementations[B2].how.text", "x")])
    b1, a9 = _alternative("implementations[B1].how.text", "word " * 40), _alternative("implementations[A9].how.text", "y")
    alpha = _work("2020_alpha", ["B1", "A9"], [b1, a9])  # two fields of one kind, out of field order
    resource = schema.Resource(key="data-set", kind="dataset", name="Data", description="D", alternatives=[_alternative("description", "E")])
    issues = (
        records.MigrationIssue("pdf-missing", "2021_beta", "b.pdf does not exist"),
        records.MigrationIssue("pdf-without-work", "stray\nfile.pdf", "no work names this PDF"),
        records.MigrationIssue("pdf-missing", "2020_alpha", "a.pdf does not exist"),
    )
    return records.MigratedProject(
        settings=settings,
        taxonomy=store.Taxonomy((), (), (), (), (), (), ()),
        works=MappingProxyType({beta.key: beta, alpha.key: alpha}),
        resources=MappingProxyType({resource.key: resource}),
        pdf_sources=MappingProxyType({}),
        issues=issues,
    )


def test_report_groups_and_orders() -> None:
    text = report.render_report(_project())
    lines = text.splitlines()
    assert lines[0] == "# Migration report: synthetic"
    assert {"- resources: 1", "- alternatives: 5", "- issues: 3"} <= set(lines)
    kinds = [line.removeprefix("### ") for line in lines if line.startswith("### ")]
    assert kinds == ["description (1)", "implementations[].how.text (3)", "metadata.url (1)", "pdf-missing (2)", "pdf-without-work (1)"]
    how = [line for line in lines if ".how.text ·" in line]
    assert [line.split(" · ")[:2] for line in how] == [
        ["- 2020_alpha", "implementations[A9].how.text"],
        ["- 2020_alpha", "implementations[B1].how.text"],
        ["- 2021_beta", "implementations[B2].how.text"],
    ]
    assert "canonical: page text · alternative: " in how[1]
    assert how[1].split("alternative: ")[1].split(" · source")[0] == ("word " * 40).strip()  # 199 characters, not shortened
    assert how[2].endswith("source: workbook Sheet/row 3 · note: n")
    assert "- data-set · description · canonical: D · alternative: E · source: workbook Sheet/row 3 · note: n" in lines
    assert "- stray file.pdf: no work names this PDF" in lines
    missing = [line for line in lines if line.startswith("- 20") and "does not exist" in line]
    assert missing == ["- 2020_alpha: a.pdf does not exist", "- 2021_beta: b.pdf does not exist"]
    assert text == report.render_report(_project())


def test_report_counts_the_readings_resolved_by_rules() -> None:
    section = "## Readings resolved by migration rules"
    unresolved = report.render_report(_project()).splitlines()
    assert unresolved[unresolved.index(section) + 2] == "None."
    project = _project()
    beta, alpha = project.works.values()
    empty = [_alternative(f"implementations[{legacy_id}].physics", []) for legacy_id in ("B1", "A9")]  # two fields of one kind
    alpha = alpha.model_copy(update={"alternatives": [*alpha.alternatives, *empty]})
    lines = report.render_report(rules.resolve(replace(project, works=MappingProxyType({beta.key: beta, alpha.key: alpha})))).splitlines()
    at = lines.index(section)
    assert lines[at + 2 : at + 5] == ["- empty_reading · implementations[].physics: 2", "- publication_url · metadata.url: 1", ""]
    assert "- alternatives: 4" in lines  # the resolved readings left the alternatives


def test_report_renders_long_values_in_full() -> None:
    common = "word " * 30  # 150 characters before the first difference
    alpha = _work("2020_alpha", ["B1"], [_alternative("implementations[B1].how.text", common + "alternative")])
    impl = alpha.implementations[0].model_copy(update={"how": alpha.implementations[0].how.model_copy(update={"text": common + "canonical"})})
    alpha = alpha.model_copy(update={"implementations": [impl]})
    project = replace(_project(), works=MappingProxyType({alpha.key: alpha}))
    (line,) = [line for line in report.render_report(project).splitlines() if "how.text ·" in line]
    assert f"canonical: {common}canonical · alternative: {common}alternative · source" in line
    assert "…" not in line
