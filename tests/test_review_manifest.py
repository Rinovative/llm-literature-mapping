"""Tests of the review manifest: the scope of a work and its items, readings, proposals and unreviewed alternatives.

Responsibilities:
  - Check every scope reason (in scope, `no PDF`, `PDF not filed`, `not identified` with and without the identity item,
    `no_text` for a blank and a garbled text layer, which offers no identity item either, `mismatch` for a title only in
    the bibliography beyond the identification's page window) and the refusal
    of page texts of another PDF and of an unknown key
  - Check the items of an in-scope work in review order with one representative per kind: an empty claim slot, an empty
    matrix cell, cell readings split into code and label, resource-owned items (described_by, a work link, a setup that
    cites the work's PDF but none for a catalogue setup), proposals of a work and of a resource, the completeness slots
    and an uncovered alternative listed as not reviewed
  - Check that a resource naming the work lists its alternatives no item of any work covers as not reviewed, but not
    one under another work's link nor a proposal naming another work
  - Check that the metadata pass gives a work in scope its one `metadata.bibliography` item with the four current
    values, keeps every scope reason and the identity item, and lists nothing as not reviewed; that both passes offer
    the identity item, with its frozen inputs (reason, rows by selector, lookups), also for text only on a later page;
    and that an identified work whose identity evidence binds its page texts is in scope despite another title
  - Check that an out-of-scope work lists as not reviewed what its in-scope manifest would account for: its own
    alternative, one under a resource's `described_by` naming it, a resource proposal naming it and an alternative under
    no item path, while the in-scope manifest of the other work the resource names keeps only its own share
  - Check that a screening manifest holds the candidate's title and abstract exactly, the abstract's sha256, the
    criteria with their digest and its one candidate-owned item, is unchanged by another discovery, and refuses a
    candidate awaiting its abstract and a project without criteria

Design principles:
  - One small project built in memory (`build_project`), its page texts written by hand, so no PDF is read; the gate
    tests (test_review_gate) share it

This module does NOT:
  - Judge candidates (test_review_gate) or test the PDF identity check itself (test_sources_identify)
"""

import dataclasses
import hashlib
from types import MappingProxyType
from typing import Any

import pytest

from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_manifest as manifest

ALPHA, BETA, GAMMA = "2020_Alpha_Network", "2021_Beta_Contact", "2019_Gamma_Flow"
DELTA, EPSILON, ZETA, ETA = "2018_Delta_Rig", "2017_Epsilon_Text", "2016_Zeta_Scan", "2015_Eta_Survey"
KAPPA, MU = "2003_Kappa_Lattice", "2022_Mu_Surrogates"  # the works of the metadata pass
GARBLED = "garbled"  # page texts of a garbled text layer, no work (only in GIVEN, so the gate tests never see it)
PAGES: dict[str, tuple[str, ...]] = {
    ALPHA: (
        "Graph network for granular flow. Ada Alpha. The model conserves the total mass of all particles exactly.",
        "Momentum is conserved by the pairwise update in each step. We build on the contact model of Beta for every collision.",
        "The graph network learns the particle interactions from simulation data. Tests on a rotating drum confirm the rollout.",
    ),
    BETA: ("Learned contact models. Bea Beta. The contact model resolves every collision between two particles.", "Second page."),
    EPSILON: ("Some unidentified paper title with several words. Eve Epsilon.", "The second page describes the method in detail."),
    ZETA: (" ", "\n"),
    ETA: ("A survey without its own title here. Eta Author.", "Methods in detail.", "References: Eta, Survey of granular surrogates."),
    KAPPA: (  # a published version's title page in capitals, with the publication and the submission year
        "Journal of Lattice Studies 12 (2004) 1-9\nLATTICE MODELS OF GRANULAR FLOW: A REVIEW\nKarl Kappa1, Lena Lambda2 and Mia Mu*\n"
        "1 Lattice Institute, 2 Flow Laboratory\nPublished online 12 March 2004, received 3 May 2003.\nAbstract. Lattice models "
        "resolve granular flow on a grid.",
        "Lattice models are reviewed in the second section of this paper.",
        "References: Older lattice work from 1999.",
    ),
    MU: (  # a preprint whose byline spells an identified author with an umlaut
        "Preprint, not peer reviewed.\nSurrogates for Granular Mixing\nMiriam Müller1, Maximilian Moser2\n1 Mixing Lab\n"
        "Abstract. We learn surrogates of granular mixing.",
        "Second page of the preprint.",
    ),
}
# the pages a scope case gives; a garbled text layer (spaces extracted as "g") holds one long token of three
GIVEN = PAGES | {GARBLED: ("DeltagriggbygDangDeltagJournalgheader", "Second page.")}
SHA = {key: f"{index:x}" * 64 for index, key in enumerate((ALPHA, BETA, DELTA, EPSILON, ZETA, ETA, KAPPA, MU), start=1)}
BINDING = schema.EvidenceBinding(pdf_sha256=SHA[ALPHA], pages_sha256="f" * 64, extractor="text-range/1 pypdfium2/1")
GRAPH = {"artifact": "graph", "ref": "legacy"}
UNVERIFIED = {"status": "unverified", "source": GRAPH}
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "matrix": {
        "key": "cq",
        "label": "Conserved",
        "columns": [{"key": "mass", "label": "Mass"}, {"key": "energy", "label": "Energy"}],
        "codes": [{"code": "R", "meaning": "fixed"}, {"code": "?", "meaning": "open"}, {"code": chr(0x2013), "meaning": "not applicable"}],
    },
}
CITED = {"page": 1, "place": "Abstract", "quote": "The contact model resolves every collision between two particles.", "status": "verified"}


def texts(key: str, sha256: str | None = None) -> text.PageTexts:
    """Return the page texts of a work's PDF; another sha256 stands for texts of another PDF."""
    return text.PageTexts(sha256=sha256 or SHA[key], pages=PAGES[key], extractor=BINDING.extractor, pages_sha256="f" * 64)


def _statement(content: str) -> dict[str, Any]:
    return {"text": content, "locator": UNVERIFIED}


def _work(key: str, title: str, author: str, *, identified: bool = True, pdf: bool = True, **fields: object) -> dict[str, Any]:
    metadata: dict[str, Any] = {"title": title, "citation_label": key, "authors": [author]}
    if pdf:
        metadata["pdf"] = {"name": f"{key}.pdf", "sha256": SHA.get(key)}
    if identified:
        metadata["identified_from"] = {"artifact": "openalex", "ref": "W1"}
    return {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": False}, "display": {"title": key}, **fields}


def _metadata(work: dict[str, Any], **fields: object) -> dict[str, Any]:
    """Return the work data with metadata fields replaced."""
    work["metadata"] |= fields
    return work


def _implementation(legacy_id: str, *, transfer: bool) -> dict[str, Any]:
    stated = {"name": "Pair update", "question": "Legacy question?", "task": "Keep mass", "how": _statement("Pairwise update")}
    return (
        stated
        | {"legacy_id": legacy_id, "physics": ["G"], "assignments": [{"block": "A1", "task": "t"}]}
        | ({"transfer": _statement("Carries over to drums")} if transfer else {})
    )


def _alpha() -> dict[str, Any]:
    relations = [
        {"id": "r1", "role": "cites", "target": BETA, "detail": "cites", "citing": UNVERIFIED, "cited": CITED | {"source": GRAPH}},
        {"id": "r2", "role": "extends", "target": BETA, "detail": "adopts", "citing": UNVERIFIED}
        | {"legacy": {"kind": "inheritance", "from_implementation": "B2", "to_implementation": "B1"}},
    ]
    alternatives = [
        {"field": "claims.result.text", "value": "Older result", "source": GRAPH},
        {"field": "matrix.cells.mass", "value": "?", "source": GRAPH},
        {"field": "matrix.labels", "value": {"mass": "Masse"}, "source": GRAPH},
        {"field": "relations", "value": {"target": BETA, "role": "uses", "detail": "uses it"}, "source": GRAPH},
        {"field": "display.title", "value": "Other title", "source": GRAPH},
    ]
    check = {"field": "application_evidence[e1]", "outcome": "confirmed", "digest": "c" * 64, "evidence": BINDING.model_dump()}
    return _work(
        ALPHA,
        "Graph network for granular flow",
        "Ada Alpha",
        claims={"result": _statement("Mass is conserved") | {"supporting": [UNVERIFIED]}},
        matrix={"cells": {"mass": "R"}, "locators": {"mass": UNVERIFIED}, "supporting": {"mass": [UNVERIFIED]}},
        implementations=[_implementation("B1", transfer=True)],
        relations=relations,
        application_evidence=[{"id": "e1", "role": "Test", "description": "Drum", "locators": [UNVERIFIED]}],
        alternatives=alternatives,
        checks=[check | {"worker": "w", "checker": "c", "run": "old"}],
    )


def _resources() -> dict[str, schema.Resource]:
    product = {"category": "rig", "configuration": "c", "model": "m", "price": {"text": "1 EUR"}}
    pdf_setup = {"text": "Rotating drum setup", "locator": {"status": "unverified", "source": {"artifact": "pdf", "ref": f"{ALPHA}.pdf"}}}
    catalogue_setup = {"text": "Catalogue setup", "locator": {"status": "unverified", "source": {"artifact": "catalogue", "ref": "row 2"}}}
    base = {"kind": "industrial", "description": "d", "name": "Rig"}
    rig = base | {
        "key": "rig",
        "described_by": {"work": ALPHA, "reason": "describes it", "locator": UNVERIFIED},
        "work_links": [{"id": "l1", "work": ALPHA, "role": "uses", "reason": "uses it", "locator": UNVERIFIED}],
        "product": product | {"setup": pdf_setup},
        "alternatives": [{"field": "work_links", "value": {"work": ALPHA, "role": "uses", "reason": "same rig"}, "source": GRAPH}],
    }
    shop = base | {"key": "shop-rig", "product": product | {"setup": catalogue_setup}}
    return {record["key"]: schema.Resource.model_validate(record) for record in (rig, shop)}


def build_project() -> store.Project:
    """Return the in-memory project of the review tests."""
    works = [
        _alpha(),
        _work(BETA, "Learned contact models", "Bea Beta", implementations=[_implementation("B2", transfer=False)]),
        _work(GAMMA, "Gamma flow", "Gil Gamma", pdf=False),
        _work(DELTA, "Delta rig", "Dan Delta"),
        _work(EPSILON, "Epsilon text", "Eve Epsilon", identified=False),
        _work(ZETA, "Zeta scan", "Zoe Zeta"),
        _work(ETA, "Survey of granular surrogates", "Eta Author"),
        _metadata(_work(KAPPA, "Lattice models of granular flow", "Karl Kappa"), year=2003, citation_label="Kappa (2003)"),
        _metadata(
            _work(MU, "Surrogates for granular mixing", "Miriam Muller"),
            authors=["Miriam Muller", "Maximilian Moser"],
            year=2022,
            citation_label="Muller, Moser (2022)",
        ),
    ]
    taxonomy = store.Taxonomy(
        guiding_questions=(schema.GuidingQuestion(id="Q1", name="How to keep mass?", task="Keep mass", description="d"),),
        topic_clusters=(),
        method_groups=(),
        building_blocks=(schema.BuildingBlock(id="A1", name="Pair update", description="d", appended=False),),
        method_families=(schema.CodeLabel(code="GNN", label="Graph network"),),
        physics=(schema.CodeLabel(code="G", label="Granular"),),
        keywords=(),
    )
    records = {data["key"]: schema.Work.model_validate(data) for data in works}
    settings = schema.ProjectSettings.model_validate(SETTINGS)
    return store.Project(settings, taxonomy, MappingProxyType(dict(sorted(records.items()))), MappingProxyType(_resources()))


PROJECT = build_project()


SCOPES = [
    (GAMMA, None, "no PDF", []),
    (DELTA, None, "PDF not filed", []),
    (EPSILON, EPSILON, "not identified", ["identity"]),
    (EPSILON, ZETA, "not identified", []),  # a filed PDF without text gets no identity item
    (ZETA, ZETA, "no_text", []),
    (DELTA, GARBLED, "no_text", []),  # a garbled text layer counts as none
    (EPSILON, GARBLED, "not identified", []),  # and gets no identity item
    (ETA, ETA, "mismatch", []),  # the title stands only on page 3, beyond the identification's page window
]


@pytest.mark.parametrize(("key", "given", "reason", "items"), SCOPES)
def test_a_work_out_of_scope_names_its_reason(key: str, given: str | None, reason: str, items: list[str]) -> None:
    pages = None if given is None else text.PageTexts(SHA[key], GIVEN[given], BINDING.extractor, "f" * 64)
    found = manifest.build_manifest(PROJECT, key, pages)
    assert (found.in_scope, found.reason, [item.id for item in found.items], found.not_reviewed) == (False, reason, items, [])


@pytest.mark.parametrize(("key", "given", "reason", "items"), [*SCOPES, (KAPPA, KAPPA, None, ["metadata.bibliography"])])
def test_the_metadata_pass_admits_one_bibliographic_item_per_work_in_scope(key: str, given: str | None, reason: str | None, items: list[str]) -> None:
    pages = None if given is None else text.PageTexts(SHA[key], GIVEN[given], BINDING.extractor, "f" * 64)
    found = manifest.build_manifest(PROJECT, key, pages, "metadata")
    assert (found.in_scope, found.reason, [item.id for item in found.items], found.not_reviewed) == (reason is None, reason, items, [])
    if reason is None:
        (item,) = found.items
        assert (item.kind, item.owner, item.path, item.quote_required, item.readings) == ("metadata", KAPPA, "metadata.bibliography", True, [])
        assert item.value == {"title": "Lattice models of granular flow", "authors": ["Karl Kappa"], "year": 2003, "citation_label": "Kappa (2003)"}


def test_both_passes_offer_the_identity_item_with_its_frozen_inputs_also_for_text_only_on_a_later_page() -> None:
    row = {"source": "openalex", "id": "W5", "title": "Epsilon text", "authors": ["Eve Epsilon"], "doi_refused": None}
    data = PROJECT.works[EPSILON].model_dump(mode="json")
    data["metadata"]["identification"] = {"reason": "title search: no candidate passes", "candidates": [row, row | {"title": "Twin"}]}
    project = dataclasses.replace(PROJECT, works={**PROJECT.works, EPSILON: schema.Work.model_validate(data)})
    pages = text.PageTexts(SHA[EPSILON], (" ", "\n", PAGES[EPSILON][0]), BINDING.extractor, "f" * 64)  # text only on page 3
    found = [manifest.build_manifest(project, EPSILON, pages, items) for items in ("statements", "metadata")]
    assert [(entry.reason, [item.id for item in entry.items]) for entry in found] == [("not identified", ["identity"])] * 2
    value = found[1].items[0].value
    assert isinstance(value, dict)
    assert (value["reason"], [entry["selector"] for entry in value["candidates"]], value["lookups"]) == (
        "title search: no candidate passes",
        ["W5"],  # a selector is offered once, its later row winning
        [],
    )


def test_an_identified_work_whose_identity_evidence_binds_its_page_texts_is_in_scope_despite_another_title() -> None:
    pages = text.PageTexts(SHA[ETA], GIVEN[ETA], BINDING.extractor, "f" * 64)  # the identified title stands only on page 3: mismatch
    byline = UNVERIFIED | {"page": 1, "place": "Title block", "quote": "Eta Author", "status": "verified"}
    evidence = {"branch": "select", "run": "r1", "ref": "e" * 64, "byline": byline, "binding": checks.binding(pages).model_dump(mode="json")}
    data = PROJECT.works[ETA].model_dump(mode="json")
    data["metadata"]["identity"] = evidence
    project = dataclasses.replace(PROJECT, works={**PROJECT.works, ETA: schema.Work.model_validate(data)})
    recognised = text.PageTexts(SHA[ETA], GIVEN[ETA], "ocr/test", "f" * 64)  # other page texts of the PDF: the evidence does not hold
    found = [manifest.build_manifest(given, ETA, current, "metadata").reason for given, current in ((project, pages), (project, recognised))]
    assert found == [None, "mismatch"]


def test_page_texts_of_another_pdf_and_an_unknown_key_are_refused() -> None:
    with pytest.raises(ValueError, match="page texts of PDF"):
        manifest.build_manifest(PROJECT, ALPHA, texts(ALPHA, "0" * 64))
    with pytest.raises(ValueError, match="no work of the project"):
        manifest.build_manifest(PROJECT, "2030_None_Work", None)


def test_an_in_scope_work_lists_every_item_in_review_order() -> None:
    found = manifest.build_manifest(PROJECT, ALPHA, texts(ALPHA))
    assert (found.in_scope, found.reason) == (True, None)
    kinds = [(item.id, item.kind, item.quote_required, item.cites) for item in found.items]
    assert kinds == [
        ("claims.result", "statement", True, ALPHA),
        ("claims.limit", "statement", False, ALPHA),  # an empty claim slot is an item without a quote rule
        ("classification", "classification", False, ALPHA),  # unchecked: the whole bundle, without a quote rule
        ("matrix.scope", "statement", False, ALPHA),
        ("matrix.cells.mass", "cell", True, ALPHA),
        ("matrix.cells.energy", "cell", False, ALPHA),  # an empty cell
        ("implementations[B1]", "implementation", True, ALPHA),
        ("relations[r1]", "relation", True, ALPHA),
        ("relations[r2]", "relation", True, ALPHA),
        ("application_evidence[e1]", "evidence", True, ALPHA),
        ("@rig:described_by", "described_by", True, ALPHA),
        ("@rig:work_links[l1]", "resource_link", True, ALPHA),
        ("@rig:product.setup", "setup", True, ALPHA),  # the catalogue setup of shop-rig is no item
        ("relations+a3", "proposal", True, ALPHA),
        ("@rig:work_links+a0", "proposal", True, ALPHA),
        ("implementations", "completeness", False, ALPHA),
        ("relations", "completeness", False, ALPHA),
        ("application_evidence", "completeness", False, ALPHA),
    ]
    items = {item.id: item for item in found.items}
    assert [(reading.index, reading.component) for reading in items["matrix.cells.mass"].readings] == [(1, "code"), (2, "label")]
    assert items["matrix.cells.mass"].value == {"code": "R", "label": None}
    assert [(reading.index, reading.component) for reading in items["claims.result"].readings] == [(0, "value")]
    assert (items["claims.limit"].value, items["relations"].value, items["implementations"].value) == (None, ["r1", "r2"], ["B1"])
    resource = items["@rig:work_links[l1]"]
    assert (resource.owner_kind, resource.owner, resource.path) == ("resource", "rig", "work_links[l1]")
    proposal = items["@rig:work_links+a0"]
    assert (proposal.path, proposal.value, [reading.index for reading in proposal.readings]) == (
        "work_links",
        {"work": ALPHA, "role": "uses", "reason": "same rig"},
        [0],
    )
    assert (items["relations+a3"].path, items["relations+a3"].owner_kind) == ("relations", "work")
    assert found.not_reviewed == ["alternatives[4]: display.title"]


def test_the_alternatives_of_a_resource_naming_the_work_that_no_item_of_any_work_covers_are_not_reviewed() -> None:
    data = PROJECT.resources["rig"].model_dump(mode="json")
    data["work_links"].append({"id": "l2", "work": BETA, "role": "uses", "reason": "same rig", "locator": UNVERIFIED})
    data["alternatives"] += [
        {"field": "description", "value": "Older description", "source": GRAPH},
        {"field": "work_links[l2].reason", "value": "older reason", "source": GRAPH},  # an item of BETA's manifest
        {"field": "work_links", "value": {"work": BETA, "role": "uses", "reason": "again"}, "source": GRAPH},  # a proposal of BETA
    ]
    project = dataclasses.replace(PROJECT, resources={**PROJECT.resources, "rig": schema.Resource.model_validate(data)})
    found = manifest.build_manifest(project, ALPHA, texts(ALPHA))
    assert found.not_reviewed == ["alternatives[4]: display.title", "@rig:alternatives[1]: description"]


def test_an_out_of_scope_work_lists_every_alternative_its_manifest_accounts_for_as_not_reviewed() -> None:
    gamma = _work(GAMMA, "Gamma flow", "Gil Gamma", pdf=False, alternatives=[{"field": "display.title", "value": "Old", "source": GRAPH}])
    data = PROJECT.resources["shop-rig"].model_dump(mode="json")
    data["described_by"] = {"work": GAMMA, "reason": "describes it", "locator": UNVERIFIED}
    data["work_links"] = [{"id": "l1", "work": ALPHA, "role": "uses", "reason": "uses it", "locator": UNVERIFIED}]
    data["alternatives"] = [
        {"field": "described_by.reason", "value": "older reason", "source": GRAPH},  # an item of GAMMA's manifest
        {"field": "work_links", "value": {"work": GAMMA, "role": "uses", "reason": "again"}, "source": GRAPH},  # a proposal of GAMMA
        {"field": "description", "value": "Older description", "source": GRAPH},  # under no item path: both manifests
        {"field": "work_links[l1].reason", "value": "older reason", "source": GRAPH},  # an item of ALPHA's manifest
    ]
    resources = {**PROJECT.resources, "shop-rig": schema.Resource.model_validate(data)}
    project = dataclasses.replace(PROJECT, works={**PROJECT.works, GAMMA: schema.Work.model_validate(gamma)}, resources=resources)
    found = manifest.build_manifest(project, GAMMA, None)
    assert (found.in_scope, found.reason, found.items) == (False, "no PDF", [])
    assert found.not_reviewed == [
        "alternatives[0]: display.title",
        "@shop-rig:alternatives[0]: described_by.reason",
        "@shop-rig:alternatives[1]: work_links",
        "@shop-rig:alternatives[2]: description",
    ]
    alpha = manifest.build_manifest(project, ALPHA, texts(ALPHA))
    shared = {item.id: [reading.index for reading in item.readings] for item in alpha.items if item.owner == "shop-rig"}
    assert shared == {"@shop-rig:work_links[l1]": [3]}
    assert alpha.not_reviewed == ["alternatives[4]: display.title", "@shop-rig:alternatives[2]: description"]


def _candidate(abstract: str | None) -> schema.Candidate:
    discovery = {"run": "s1", "route": "seed", "level": 0}
    return schema.Candidate.model_validate({"id": "W7", "title": "A title", "abstract": abstract, "discoveries": [discovery]})


def test_a_screening_manifest_freezes_title_abstract_and_criteria_and_refuses_an_awaiting_candidate() -> None:
    abstract = "  We learn\N{NO-BREAK SPACE}operators.\n"  # kept exactly, its surrounding whitespace included
    settings = PROJECT.settings.model_copy(update={"inclusion_criteria": ["Operators", "Mass"]})
    found = manifest.build_screening_manifest(_candidate(abstract), settings)
    assert (found.key, found.title, found.abstract, found.criteria) == ("W7", "A title", abstract, ["Operators", "Mass"])
    assert found.abstract_sha256 == hashlib.sha256(abstract.encode("utf-8")).hexdigest()
    assert found.criteria_sha256 == candidates.criteria_sha256(settings)
    assert [(item.id, item.owner_kind, item.owner, item.kind, item.readings) for item in found.items] == [
        (manifest.SCREENING, "candidate", "W7", "screening", [])
    ]
    seen_again = _candidate(abstract).model_copy(update={"discoveries": [*_candidate(abstract).discoveries] * 2})
    assert manifest.manifest_sha256(manifest.build_screening_manifest(seen_again, settings)) == manifest.manifest_sha256(found)
    for awaiting in (None, "", " \n"):
        with pytest.raises(ValueError, match="needs its abstract"):
            manifest.build_screening_manifest(_candidate(awaiting), settings)
    with pytest.raises(ValueError, match="inclusion criterion"):
        manifest.build_screening_manifest(_candidate(abstract), PROJECT.settings)
