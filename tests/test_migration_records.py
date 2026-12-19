"""Tests of the mapping of a legacy graph page into project records.

Responsibilities:
  - Check on a small synthetic two-work page that the built project, written as a folder, passes `load_project` unchanged,
    with keys, PDF names and hashes, the A-style block registry, each relation kind with its direction and legacy index,
    the alternatives, the values kept in `unmapped`, each issue kind and the refusals of data that cannot be mapped,
    and the settings' claim slots extended by every slot a legacy work fills
  - Check the resource key slug with its word-boundary cut and collision suffix

Design principles:
  - The dataset is built in the test and PDFs live in `tmp_path`; no real page content

This module does NOT:
  - Read a real page or real PDFs (the real-run acceptance of the migration owns that)
"""

import copy
import hashlib
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest

from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration.migration_page import LegacyPage
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

_COLUMNS = {"Masse": "mass", "Energie": "energy"}


def _idea(legacy: str, paper: str, page: int, spot: str, target: dict[str, str]) -> dict[str, Any]:
    return {
        "id": legacy,
        "paperId": paper,
        "name": f"Idea {legacy}",
        "kind": "Netz",
        "family": "GNN",
        "subfamily": "",
        "modelFamily": "GNN",
        "variant": "",
        "additionalFamilies": [],
        "question": "Q?",
        "specificQuestion": "",
        "how": "How text",
        "transfer": "",
        "task": "Task",
        "physics": ["K"],
        "transferPhysics": [],
        "paperPage": page,
        "paperSpot": spot,
        "target": target,
    }


def _paper(legacy: str, cite: str, year: int, title: str, pdf: str) -> dict[str, Any]:
    return {
        "id": legacy,
        "cite": cite,
        "title": title,
        "year": year,
        "method": None,
        "area": "Area",
        "pdf": pdf,
        "web": f"https://doi.org/10.1000/{legacy}",
        "tableSlide": 4,
        "core": True,
        "code": "",
        "weights": "None",
        "conservation": {"Masse": "V", "Energie": ""},
        "shortMethod": "",
        "tags": ["t"],
        "publicationDate": "",
        "dateRank": 1,
    }


def _labels(title: str, result: str) -> dict[str, Any]:
    return {"title": title, "keywords": ["k"], "specificTerms": [], "displayKeywords": ["k"], "description": "D", "result": result}


def _dataset() -> dict[str, Any]:
    web = {"url": "https://example.org/code", "kind": "web", "label": "Code page"}
    pdf = {"url": "p1.pdf", "kind": "pdf", "label": "Original-PDF"}
    anchor = {"pg": 3, "label": "Sec 2"}
    return {
        "papers": [
            _paper("P1", "Alpha, Beta (2020)", 2020, "Graph networks for granular flow", "sub/p 1.pdf"),
            _paper("P2", "Gamma et al. (2021)", 2021, "Learned contact models", "missing.pdf"),
        ],
        "paperLabels": {"P1": _labels("Short one", "R1"), "P2": _labels("Short two", "")},
        "paperTiers": {"P1": "K1", "P2": "V"},
        "ideas": [_idea("B1", "P1", 4, "PDF-S. 5 · Abschn. 2", pdf), _idea("B2", "P2", 2, "Abschn. 1", web)],
        "comparisons": {
            "B1": [{"task": "T", "approach": "Übergang"}, {"task": "T", "approach": "Abfluss"}],
            "B2": [{"task": "T", "approach": "Zeta"}, {"task": "T", "approach": "Anhang"}],
        },
        "appendedApproaches": ["Anhang"],
        "edges": [
            {
                "f": "P1",
                "to": "P2",
                "t": "cites",
                "pg": 3,
                "d": "two cites",
                "idx": 0,
                "citingAnchor": anchor,
                "sourceAnchor": {"pg": 2, "label": "S"},
            },
            {"f": "P2", "to": "P1", "t": "extends", "pg": 4, "d": "one extends two", "idx": 7, "citingAnchor": {"pg": 5, "label": ""}},
            {"f": "P9", "to": "P1", "t": "cites", "pg": 1, "d": "unknown", "idx": 2, "citingAnchor": {"pg": 1, "label": ""}},
        ],
        "additionalPaperRoles": [{"f": "P1", "to": "P2", "t": "compares", "pg": 3, "d": "also compares", "citingAnchor": anchor}],
        "inheritance": [
            {"fromIdea": "B1", "toIdea": "B2", "page": 6, "detail": "adopts", "sourcePage": 2, "sourceLabel": "Src", "citingLabel": "Cit"},
        ],
        "componentUses": [{"paper": "P1", "group": "Zeta", "pg": 7, "label": "Eq 3", "how": "uses zeta"}],
        "componentHierarchy": [{"a": "A002", "b": "A001", "d": "specific form", "evidence": ["B1"]}],
        "drumEvidence": {"P1": {"pages": [2, 3], "role": "Test", "description": "Drum"}},
        "conservationScope": {"P1": "Scope text"},
        "availability": {"P1": {"code": [{"label": "Repo", "url": "https://example.org/repo"}], "weights": [], "note": ""}},
        "publicationAccess": {"P1": [{"label": "Data", "url": "https://example.org/data"}]},
        "guides": [{"id": "T1", "name": "Guide?", "task": "Guide task", "groups": ["A001"]}],
        "methodGroups": [{"id": "M1", "name": "Group", "description": "inline", "guides": ["T1"], "members": ["A001"], "children": []}],
        "methodDescriptions": {"T1": "guide text", "M1": "other text", "A001": "a1", "A002": "a2", "A003": "a3"},
        "methodPaths": {"T1": [["M1", "A001"]]},
        "methodBranches": {"T1": [{"label": "Branch", "members": ["A001"]}]},
        "methodNames": {"GNN": "Graph network"},
        "physics": {"K": "Kontakt"},
        "keywordGroups": {"Group": ["k"]},
        "resources": [
            {
                "id": "R1",
                "resource": "Prüfstand Alpha",
                "kind": "industry",
                "description": "Rig",
                "provider": "",
                "links": [],
                "source": "https://example.org/rig",
                "work": "P1",
                "workReason": "describes it",
                "pg": 2,
                "connections": [{"work": "P2", "type": "methodReference", "pg": 3, "reason": "refers", "source": ""}],
            },
        ],
    }


def _atlas() -> dict[str, Any]:
    return {
        "groups": {"c1": {"key": "c1", "label": "One", "short": "1"}, "c2": {"key": "c2", "label": "Two", "short": "2"}},
        "of": {"P1": "c1", "P2": "c2", "T1": "c1"},
        "also": {"P1": ["c2"], "P2": [], "T1": []},
        "basis": {"P1": "entry", "P2": "paper", "T1": "guide"},
    }


_ACCESS = {"P1": [{"label": "Daten", "url": "https://example.org/data"}, {"label": "Other", "url": "https://example.org/other"}]}


def _settings() -> schema.ProjectSettings:
    weights = schema.EdgeTypeWeights(cites=1, compares=2, uses=2, extends=3, hierarchy=3, block=2, describes=2, refers=1)
    columns = [schema.MatrixColumn(key=key, label=key) for key in _COLUMNS.values()]
    matrix = schema.MatrixSpec(key="matrix", label="Matrix", columns=columns, codes=[schema.MatrixCode(code="V", meaning="kept")])
    tiers = [schema.Tier(key=key, label=key, description=key, core=key == "K1") for key in ("K1", "V")]
    names = {"name": "p", "title": "P", "language": "de"}
    return schema.ProjectSettings(schema_version=2, search_allowed=False, edge_type_weights=weights, tiers=tiers, matrix=matrix, **names)


def _build(
    tmp_path: Path, dataset: dict[str, Any] | None = None, atlas: dict[str, Any] | None = None, access: dict[str, Any] | None = None
) -> records.MigratedProject:
    (tmp_path / "sub").mkdir(exist_ok=True)
    (tmp_path / "sub" / "p 1.pdf").write_bytes(b"%PDF one")
    (tmp_path / "stray.pdf").write_bytes(b"%PDF stray")
    page = LegacyPage(dataset or _dataset(), atlas or _atlas(), access or _ACCESS)
    return records.build_project(page, _settings(), graph_columns=_COLUMNS, pdf_root=tmp_path)


def _works(project: records.MigratedProject) -> tuple[schema.Work, schema.Work]:
    first, second = project.works.values()
    return first, second


def _issues(project: records.MigratedProject) -> set[tuple[str, str]]:
    return {(issue.kind, issue.subject) for issue in project.issues}


def test_built_project_written_as_a_folder_loads_unchanged(tmp_path: Path) -> None:
    project = _build(tmp_path)
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources"):
        (folder / name).mkdir(parents=True)
    store.write_record(folder / "project.yaml", project.settings)
    for field in fields(store.Taxonomy):
        store.write_record(folder / "taxonomy" / f"{field.name}.yaml", getattr(project.taxonomy, field.name))
    for name, rows in (("works", project.works), ("resources", project.resources)):
        for key, record in rows.items():
            store.write_record(folder / name / f"{key}.yaml", record)
    loaded = store.load_project(folder)
    assert (loaded.settings, loaded.taxonomy) == (project.settings, project.taxonomy)
    assert (dict(loaded.works), dict(loaded.resources)) == (dict(project.works), dict(project.resources))


def test_the_settings_gain_every_claim_slot_a_legacy_work_fills(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["paperLabels"]["P2"] |= {"deckUse": "On slide 3", "takeaway": "Take this"}
    assert _build(tmp_path, dataset).settings.claims == ["result", "limit", "takeaway", "deck_use"]  # the default slots first


def test_keys_pdf_names_hashes_and_work_fields(tmp_path: Path) -> None:
    project = _build(tmp_path)
    entries = [(2020, keys.parse_citation_label("Alpha, Beta (2020)"), "Graph networks for granular flow")]
    entries.append((2021, keys.parse_citation_label("Gamma et al. (2021)"), "Learned contact models"))
    expected = keys.assign_names(entries, {})
    first, second = _works(project)
    assert [first.key, second.key] == [names.key for names in expected]
    assert first.metadata.pdf == schema.PdfFile(name=expected[0].pdf_name, sha256=hashlib.sha256(b"%PDF one").hexdigest())
    assert second.metadata.pdf == schema.PdfFile(name=expected[1].pdf_name, sha256=None)
    assert dict(project.pdf_sources) == {first.key: tmp_path / "sub" / "p 1.pdf"}
    assert first.metadata.doi == "10.1000/P1"
    assert (first.classification.tier, first.classification.cluster, first.classification.also_clusters) == ("K1", "c1", ["c2"])
    assert first.matrix.cells == {"mass": "V", "energy": None}
    assert first.matrix.scope is not None
    assert first.matrix.scope.locator.source.ref == "conservationScope/P1"
    assert first.claims.result is not None
    assert second.claims.result is None
    assert [locator.page for locator in first.application_evidence[0].locators] == [2, 3]
    assert (first.links.code_status, first.links.weights_status) == (None, "None")
    implementation = first.implementations[0]
    source = schema.SourceRef(artifact="graph", ref="ideas/B1")
    assert implementation.how.locator == schema.Locator(page=4, place="PDF-S. 5 · Abschn. 2", status="unverified", source=source)
    assert implementation.target is None
    assert second.implementations[0].target == schema.Link(label="Code page", url="https://example.org/code", kind="web")


def test_empty_tier_and_cluster_strings_become_none(tmp_path: Path) -> None:
    dataset, atlas = _dataset(), _atlas()
    dataset["paperTiers"]["P1"] = ""
    atlas["of"]["P1"] = ""
    first, _ = _works(_build(tmp_path, dataset, atlas))
    assert (first.classification.tier, first.classification.cluster) == (None, None)


def test_block_registry_follows_the_german_sort_then_the_appended_names(tmp_path: Path) -> None:
    blocks = _build(tmp_path).taxonomy.building_blocks
    assert [(block.id, block.name, block.appended) for block in blocks] == [
        ("A001", "Abfluss", False),
        ("A002", "Übergang", False),
        ("A003", "Zeta", False),
        ("A004", "Anhang", True),
    ]
    assert blocks[0].hierarchy == [schema.HierarchyChild(child="A002", detail="specific form", evidence=["B1"])]
    first, _ = _works(_build(tmp_path))
    assert [assignment.block for assignment in first.implementations[0].assignments] == ["A002", "A001"]


def test_relations_live_on_the_citing_work_with_their_legacy_position(tmp_path: Path) -> None:
    first, second = _works(_build(tmp_path))
    by_kind = {relation.legacy.kind: relation for relation in second.relations if relation.legacy}
    assert (by_kind["edge"].role, by_kind["edge"].target, by_kind["edge"].legacy.index) == ("cites", first.key, 0)  # type: ignore[union-attr]
    assert by_kind["edge"].cited == schema.Locator(page=2, place="S", status="unverified", source=schema.SourceRef(artifact="graph", ref="edges/0"))
    assert (by_kind["additional_role"].role, by_kind["additional_role"].target) == ("compares", first.key)
    adopts = by_kind["inheritance"]
    assert (adopts.role, adopts.target, adopts.citing.page, adopts.cited.page if adopts.cited else None) == ("adopts", first.key, 6, 2)
    assert (adopts.legacy.from_implementation, adopts.legacy.to_implementation) == ("B1", "B2")  # type: ignore[union-attr]
    own = {relation.legacy.kind: relation for relation in first.relations if relation.legacy}
    assert (own["edge"].role, own["edge"].target, own["edge"].legacy.index, own["edge"].cited) == ("extends", second.key, 7, None)  # type: ignore[union-attr]
    assert (own["component_use"].role, own["component_use"].target, own["component_use"].citing.page) == ("uses_block", "A003", 7)
    ids = [[relation.id for relation in work.relations] for work in (first, second)]
    assert (ids, [item.id for item in first.application_evidence]) == ([["r1", "r2"], ["r1", "r2", "r3"]], ["e1"])  # per work, legacy order


def test_inheritance_component_labels_go_into_the_legacy_position(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["inheritance"][0] |= {"fromLabel": "Encoder", "toLabel": ""}
    _, second = _works(_build(tmp_path, dataset))
    legacy = next(relation.legacy for relation in second.relations if relation.role == "adopts")
    assert legacy is not None
    assert (legacy.from_label, legacy.to_label) == ("Encoder", "")
    assert not any(alternative.field == "relations" for alternative in second.alternatives)
    _, unlabelled = _works(_build(tmp_path))
    assert [(relation.legacy.from_label, relation.legacy.to_label) for relation in unlabelled.relations if relation.legacy] == [(None, None)] * 3


@pytest.mark.parametrize(("end", "work"), [("citing", "P1"), ("cited", "P2")])
def test_inheritance_whose_explicit_work_is_not_the_implementation_owner_is_not_recorded(tmp_path: Path, end: str, work: str) -> None:
    dataset = _dataset()
    dataset["inheritance"][0][end] = work  # toIdea B2 belongs to P2, fromIdea B1 to P1
    project = _build(tmp_path, dataset)
    conflicts = [issue for issue in project.issues if issue.kind == "relation-endpoint-conflict"]
    assert [issue.subject for issue in conflicts] == ["inheritance/0"]
    assert "P1" in conflicts[0].detail
    assert "P2" in conflicts[0].detail
    assert [relation for work_record in project.works.values() for relation in work_record.relations if relation.role == "adopts"] == []
    assert project.unmapped["inheritance[0]"] == dataset["inheritance"][0]


def test_an_unresolved_edge_keeps_its_page_conflict_and_its_row(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["edges"][2]["pg"] = 9  # its citingAnchor names page 1
    project = _build(tmp_path, dataset)
    assert {("page-differs", "edges/2"), ("unknown-reference", "edges/2")} <= _issues(project)
    assert project.unmapped["edges[2]"] == dataset["edges"][2]


def test_orphan_implementations_and_comparisons_are_reported_kept_and_left_out_of_the_registry(tmp_path: Path) -> None:
    dataset = _dataset()
    orphan = _idea("B3", "P9", 1, "", {})
    dataset["ideas"].append(orphan)
    dataset["comparisons"] |= {"B3": [{"task": "T", "approach": "Aaa"}], "B8": [{"task": "T", "approach": "Bbb"}]}
    project = _build(tmp_path, dataset)
    assert {("unknown-reference", "ideas/B3"), ("unknown-reference", "comparisons/B3"), ("unknown-reference", "comparisons/B8")} <= _issues(project)
    assert (project.unmapped["ideas[B3]"], project.unmapped["comparisons.B8"]) == (orphan, dataset["comparisons"]["B8"])
    assert [block.name for block in project.taxonomy.building_blocks] == ["Abfluss", "Übergang", "Zeta", "Anhang"]
    assert [implementation.legacy_id for work in project.works.values() for implementation in work.implementations] == ["B1", "B2"]


def test_entries_of_work_keyed_tables_under_an_unknown_work_are_reported_and_kept(tmp_path: Path) -> None:
    dataset, access = _dataset(), dict(_ACCESS)
    labels, links = _labels("Orphan", "R9"), [{"label": "Orphan", "url": "https://example.org/orphan"}]
    dataset["paperLabels"]["P9"], access["P9"] = labels, links  # a dataset table and the paperWebAccess page constant
    project = _build(tmp_path, dataset, access=access)
    assert {("unknown-reference", "paperLabels/P9"), ("unknown-reference", "paperWebAccess/P9")} <= _issues(project)
    assert (project.unmapped["paperLabels.P9"], project.unmapped["paperWebAccess.P9"]) == (labels, links)


def test_a_description_of_an_unknown_taxonomy_id_is_reported_and_kept(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["methodDescriptions"]["X9"] = "orphan text"
    project = _build(tmp_path, dataset)
    assert ("unknown-reference", "methodDescriptions/X9") in _issues(project)
    assert project.unmapped["methodDescriptions.X9"] == "orphan text"
    assert not any(issue.subject.startswith("methodDescriptions/") and issue.subject != "methodDescriptions/X9" for issue in project.issues)


def test_unheld_readings_become_alternatives(tmp_path: Path) -> None:
    project = _build(tmp_path)
    first, _ = _works(project)
    alternatives = {alternative.field: alternative for alternative in first.alternatives}
    assert alternatives["implementations[B1].how.locator.page"].value == 5
    access = alternatives["links.access"]
    assert (access.value, access.source.ref) == ({"label": "Daten", "url": "https://example.org/data", "kind": None}, "paperWebAccess/P1")
    assert [link.label for link in first.links.access] == ["Data", "Other"]
    resource = project.resources["prufstand-alpha"]
    assert (resource.kind, resource.described_by.work if resource.described_by else None) == ("industrial", first.key)
    assert [(link.id, link.role, link.locator.page, link.origin_url) for link in resource.work_links] == [("l1", "method_reference", 3, None)]
    assert (resource.origin_url, resource.alternatives) == ("https://example.org/rig", [])  # not among the links


def test_a_connection_origin_outside_the_works_url_goes_into_its_origin_url(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["resources"][0]["connections"][0]["source"] = "https://example.org/origin"
    resource = _build(tmp_path, dataset).resources["prufstand-alpha"]
    assert ([link.origin_url for link in resource.work_links], resource.alternatives) == (["https://example.org/origin"], [])


def test_a_repeated_dataset_access_url_keeps_its_first_reading_and_the_others_as_alternatives(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["publicationAccess"]["P1"].append({"label": "Data set", "url": "https://example.org/data", "kind": "dataset"})
    first, _ = _works(_build(tmp_path, dataset))
    assert [link.label for link in first.links.access] == ["Data", "Other"]
    assert [(alternative.value, alternative.source.ref) for alternative in first.alternatives if alternative.field == "links.access"] == [
        ({"label": "Data set", "url": "https://example.org/data", "kind": "dataset"}, "publicationAccess/P1"),
        ({"label": "Daten", "url": "https://example.org/data", "kind": None}, "paperWebAccess/P1"),
    ]


def test_values_without_a_model_field_are_kept_verbatim_in_unmapped(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["papers"][0]["dateKey"] = 20200300  # month precision beyond the year
    project = _build(tmp_path, dataset)
    assert list(project.unmapped) == [
        "papers[P1].dateKey",
        "methodPaths",
        "methodBranches",
        "guides[T1].groups",
        "clusterAtlas.of.T1",
        "clusterAtlas.also.T1",
        "methodDescriptions.M1",
        "edges[2]",
    ]
    unmapped = project.unmapped
    assert unmapped["papers[P1].dateKey"] == 20200300
    assert (unmapped["methodPaths"], unmapped["methodBranches"]) == (dataset["methodPaths"], dataset["methodBranches"])
    assert (unmapped["guides[T1].groups"], unmapped["clusterAtlas.of.T1"], unmapped["clusterAtlas.also.T1"]) == (["A001"], "c1", [])
    with pytest.raises(TypeError):
        unmapped["methodPaths"] = None  # type: ignore[index]


def test_the_competing_method_group_text_is_kept_in_unmapped_and_named_by_its_issue(tmp_path: Path) -> None:
    project = _build(tmp_path)
    differs = next(issue for issue in project.issues if issue.kind == "description-differs")
    assert (differs.subject, "methodDescriptions.M1" in differs.detail) == ("M1", True)
    assert (project.taxonomy.method_groups[0].description, project.unmapped["methodDescriptions.M1"]) == ("inline", "other text")
    dataset = _dataset()
    dataset["methodGroups"][0]["description"] = ""
    project = _build(tmp_path, dataset)
    missing = next(issue for issue in project.issues if issue.kind == "description-missing" and issue.subject == "M1")
    assert "methodDescriptions.M1" in missing.detail
    assert (project.taxonomy.method_groups[0].description, project.unmapped["methodDescriptions.M1"]) == ("", "other text")


def test_origin_urls_already_held_elsewhere_are_kept_in_unmapped(tmp_path: Path) -> None:
    dataset = _dataset()
    resource, second_web = dataset["resources"][0], dataset["papers"][1]["web"]
    resource["links"] = [{"label": "Rig", "url": resource["source"]}]
    resource["connections"][0]["source"] = second_web
    project = _build(tmp_path, dataset)
    assert project.unmapped["resources[R1].source"] == resource["source"]
    assert project.unmapped["resources[R1].connections[0].source"] == second_web
    resource = project.resources["prufstand-alpha"]
    assert (resource.origin_url, resource.work_links[0].origin_url, resource.alternatives) == (None, None, [])


def test_a_pdf_named_by_two_works_is_reported_and_kept_for_both(tmp_path: Path) -> None:
    dataset = _dataset()
    dataset["papers"][1]["pdf"] = "sub/p 1.pdf"
    project = _build(tmp_path, dataset)
    first, second = _works(project)
    shared = [issue for issue in project.issues if issue.kind == "pdf-shared"]
    assert [(issue.subject, first.key in issue.detail) for issue in shared] == [(second.key, True)]
    assert dict(project.pdf_sources) == {first.key: tmp_path / "sub" / "p 1.pdf", second.key: tmp_path / "sub" / "p 1.pdf"}
    assert first.metadata.pdf is not None
    assert second.metadata.pdf is not None
    assert first.metadata.pdf.sha256 == second.metadata.pdf.sha256 == hashlib.sha256(b"%PDF one").hexdigest()


def test_every_issue_kind_is_listed(tmp_path: Path) -> None:
    dataset = _dataset()
    project = _build(tmp_path, dataset)
    _, second = _works(project)
    assert _issues(project) == {
        ("pdf-missing", second.key),
        ("pdf-without-work", "stray.pdf"),
        ("unknown-reference", "edges/2"),
        ("page-differs", "edges/1"),
        ("description-missing", "A004"),
        ("description-differs", "M1"),
    }
    dataset["papers"][1]["pdf"] = ""
    assert ("work-without-pdf", second.key) in _issues(_build(tmp_path, dataset))


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda data: data["resources"][0]["connections"][0].update(type="mentions"), "unknown connection type"),
        (lambda data: data["papers"][0]["conservation"].update(Wasser="?"), "has no matrix column"),
        (lambda data: data["papers"][0].update(cite="Alpha 2020"), "does not have the form"),
        (lambda data: data["papers"][0].update(pdf="../outside.pdf"), "leaves the PDF root"),
        (lambda data: data["papers"][1].update(id="P1"), "legacy id 'P1' repeats: papers/0 and papers/1"),
        (lambda data: data["ideas"][1].update(id="B1"), "legacy id 'B1' repeats: ideas/0 and ideas/1"),
        (lambda data: data["resources"].append({**data["resources"][0], "resource": "Other"}), "legacy id 'R1' repeats: resources/0 and resources/1"),
        (lambda data: data["appendedApproaches"].append(" Anhang"), "building block name 'Anhang' repeats: A004 and A005"),
    ],
)
def test_data_that_cannot_be_mapped_is_refused(tmp_path: Path, change: Any, reason: str) -> None:  # noqa: ANN401 - a dataset edit
    dataset = copy.deepcopy(_dataset())
    change(dataset)
    with pytest.raises(ValueError, match=reason):
        _build(tmp_path, dataset)


@pytest.mark.parametrize(
    ("name", "taken", "expected"),
    [
        ("Prüfstand Alpha", set(), "prufstand-alpha"),
        ("Prüfstand Alpha", {"prufstand-alpha", "prufstand-alpha-2"}, "prufstand-alpha-3"),
        ("word " * 20, set(), "-".join(["word"] * 12)),
    ],
)
def test_resource_key_is_a_bounded_unique_slug(name: str, taken: set[str], expected: str) -> None:
    assert records.resource_key(name, taken) == expected
