"""Tests of the review gate and the materialization of candidates.

Responsibilities:
  - Check one accepted candidate per item kind (statement kept and added, empty statement kept with a search, cell,
    implementation with its transfer premise or with a free-text question and family, relation with its kept cited
    quote located again on the target's PDF, evidence, described_by, resource-work link, setup, work and resource
    proposals, completeness keep and addition, identity proposal), the value it gates and the binding of the cited PDF
  - Check the refusals: unknown item, page texts of another PDF or none for the cited work, an action the kind does not
    take, unknown vocabulary id, a target that is no project work, a wrong or empty endpoint, the removal of an
    implementation a relation names, a quote that is not accepted, a surplus quote, a missing primary quote, a `cited`
    quote without target PDF, an identity quote off page 1 or a title that is no quote there, and a selected reading
    that differs from the effective value as JSON
  - Check the metadata pass: a published bundle gated with its four fields and typed bibliography, a title page on
    physical page 2, the identified casing kept for a name or title equal but for case, each named refusal (a quote
    found only across pages or only fuzzily, wrong author order, a missing author, a year standing only elsewhere on the
    page, a title not in its quote, missing or surplus evidence, a reject with surplus evidence, capitals, markers in
    families, a title or a name part blank once cleaned, quotes on two pages, on page 3 or below page 1, an unreadable
    label, a reject, a work without metadata item or with page texts of another PDF, a name the schema refuses once
    cleaned), another version keeping title and year (also a null year) with the printed people, and keeping
    identified names that differ from the byline only in spelling or in initials, also compound ones (both directions)
  - Check the attestation on the page's text at a quote: authors apart only at a separator (a plain space splits none,
    a given part merges none, whitespace after a marker and a line break separate them), a compound family and a title
    wrapped at a line-end hyphen, a title that ends inside a printed number, and a year only as a whole unsigned number,
    also at a quote's edge, where the page's characters around the quote bound a year or title
  - Check that `materialize` moves the covered alternatives into one `alternative_resolved` entry beside `corrected`,
    audits the evidence a keep replaces and a corrected cell's locator and supporting quotes, writes nothing for an
    unchanged keep, writes a reviewed empty cell as null, drops the checks of a removed path with a `removed` entry and
    clears a `cited` locator on a retarget or without a page (`corrected`)

Design principles:
  - The in-memory project and page texts of test_review_manifest; quotes are copied from those page texts; a variant of
    ALPHA's record is built from its JSON data where a case needs another record

This module does NOT:
  - Test the quote matching stages (test_evidence_quotes) or the manifest's item list (test_review_manifest)
"""

import dataclasses
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

import pytest
from test_review_manifest import ALPHA, BETA, BINDING, EPSILON, GAMMA, GRAPH, KAPPA, MU, PAGES, PROJECT, SHA, UNVERIFIED, texts

from src.evidence import evidence_text as text
from src.project import project_checks as checks
from src.project import project_schema as schema
from src.project import project_store as store
from src.review import review_gate as gate
from src.review import review_manifest as manifest
from src.review import review_model as model

MASS = {"page": 1, "place": "Abstract", "quote": "The model conserves the total mass of all particles exactly."}
UPDATE = {"page": 2, "place": "Section 2", "quote": "Momentum is conserved by the pairwise update in each step."}
PREMISE = {"page": 2, "place": "Section 2", "quote": "We build on the contact model of Beta for every collision."}
LEARNS = {"page": 3, "place": "Section 4", "quote": "The graph network learns the particle interactions from simulation data."}
DRUM = {"page": 3, "place": "Section 5", "quote": "Tests on a rotating drum confirm the rollout."}
CONTACT = {"page": 1, "place": "Abstract", "quote": "The contact model resolves every collision between two particles."}
TITLE = {"page": 1, "place": "Title", "quote": "Some unidentified paper title with several words."}
IDENTITY = {"doi": "10.1/x", "title": "Some unidentified paper title with several words"}
IMPLEMENTATION = {"name": "Mass update", "question": "How to keep mass?", "task": "Keep mass", "how": "Updates pairwise", "physics": ["G"]}
FREE_TEXT = {"question": "Which update keeps the mass?", "family": "Numerische Verfahren"}  # no guiding question, a group name

TITLE_PAGE = {"page": 1, "place": "Title page"}
BYLINE = "Karl Kappa1, Lena Lambda2 and Mia Mu*"  # as KAPPA's title page prints it
QUOTES = ("title_quote", "byline_quote", "year_quote")
PUBLISHED: dict[str, Any] = {  # KAPPA's published title page, every field corrected
    "version": "published",
    "names": [{"family": "Kappa", "given": "Karl"}, {"family": "Lambda", "given": "Lena"}, {"family": "Mu", "given": "Mia"}],
    "title": "Lattice Models of Granular Flow: A Review",
    "year": 2004,
    "title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW: A REVIEW"},
    "byline_quote": TITLE_PAGE | {"quote": BYLINE},
    "year_quote": TITLE_PAGE | {"quote": "Published online 12 March 2004"},
}
OTHER: dict[str, Any] = {  # KAPPA's title page read as another version: identified title and year, the printed people
    "version": "other",
    "names": PUBLISHED["names"],
    "title": "Lattice models of granular flow",
    "year": 2003,
    "byline_quote": PUBLISHED["byline_quote"],
}
PREPRINT: dict[str, Any] = {  # MU's preprint naming the identified people, one spelled with an umlaut
    "version": "other",
    "names": [{"family": "Muller", "given": "Miriam"}, {"family": "Moser", "given": "Maximilian"}],
    "title": "Surrogates for granular mixing",
    "year": 2022,
    "byline_quote": TITLE_PAGE | {"quote": "Miriam Müller1, Maximilian Moser2"},
}

type _Texts = Mapping[str, text.PageTexts]
TEXTS: _Texts = MappingProxyType({key: texts(key) for key in PAGES})


def correct(value: dict[str, Any], **changes: object) -> dict[str, Any]:
    """Return the metadata candidate that submits the bundle with the changes."""
    return {"item": "metadata.bibliography", "action": "correct", "value": value | changes}


def _variant(change: Callable[[dict[str, Any]], object]) -> store.Project:
    """Return the project with ALPHA's record changed in its JSON data."""
    data = PROJECT.works[ALPHA].model_dump(mode="json")
    change(data)
    return dataclasses.replace(PROJECT, works={**PROJECT.works, ALPHA: schema.Work.model_validate(data)})


def _judge(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated | model.Refused:
    found = manifest.build_manifest(project, key, texts(key))
    return gate.gate(project, found, model.Candidate.model_validate(candidate), given, run="run-1", group="g1")


def _gated(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated:
    result = _judge(candidate, key, project, given)
    assert isinstance(result, model.Gated), result
    return result


def _refused(candidate: dict[str, Any], key: str = ALPHA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> str:
    result = _judge(candidate, key, project, given)
    assert isinstance(result, model.Refused), result
    return "; ".join(result.reasons)


def test_statements_are_kept_with_their_quotes_added_or_confirmed_absent() -> None:
    kept = _gated({"item": "claims.result", "action": "keep", "quotes": [MASS, LEARNS]}).value
    assert isinstance(kept, dict)
    assert (kept["text"], kept["locator"]["status"], kept["locator"]["page"], len(kept["supporting"])) == ("Mass is conserved", "verified", 1, 1)
    added = _gated({"item": "claims.limit", "action": "add", "value": {"text": "Drifts slowly"}, "quotes": [UPDATE]}).value
    assert isinstance(added, dict)
    assert added["text"] == "Drifts slowly"
    assert _gated({"item": "claims.limit", "action": "keep", "search": "Sections 1 to 5 name no limit"}).value is None


@pytest.mark.parametrize(
    ("candidate", "value"),
    [
        ({"item": "matrix.cells.mass", "action": "correct", "value": {"code": "?", "label": "Masse"}, "search": "s", "readings": [1, 2]}, "?"),
        ({"item": "matrix.cells.mass", "action": "keep", "quotes": [MASS]}, "R"),
        ({"item": "matrix.cells.energy", "action": "add", "value": {"code": chr(0x2013)}, "search": "no energy model"}, chr(0x2013)),
    ],
)
def test_a_cell_is_kept_with_a_quote_or_set_to_an_absence_with_a_search(candidate: dict[str, Any], value: str) -> None:
    result = _gated(candidate).value
    assert isinstance(result, dict)
    assert result["code"] == value


@pytest.mark.parametrize(
    "candidate",
    [
        {"item": "implementations[B1]", "action": "keep", "quotes": [UPDATE], "premise": PREMISE},
        {"item": "implementations[B1]", "action": "correct", "value": IMPLEMENTATION | FREE_TEXT, "quotes": [UPDATE]},
        {"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]},
        {"item": "application_evidence[e1]", "action": "correct", "value": {"role": "Test", "description": "Drum"}, "quotes": [LEARNS, DRUM]},
        {"item": "@rig:described_by", "action": "keep", "quotes": [DRUM]},
        {"item": "@rig:work_links[l1]", "action": "correct", "value": {"role": "describes", "reason": "drum rig"}, "quotes": [DRUM]},
        {"item": "@rig:product.setup", "action": "keep", "quotes": [DRUM]},
        {"item": "@rig:work_links+a0", "action": "reject", "reason": "the rig is named once already"},
        {"item": "relations", "action": "keep"},
    ],
)
def test_one_candidate_per_kind_is_gated(candidate: dict[str, Any]) -> None:
    result = _gated(candidate)
    assert (result.item, result.binding, len(result.ref)) == (candidate["item"], checks.binding(texts(ALPHA)), 64)


@pytest.mark.parametrize(
    ("value", "quote", "reason"),
    [
        ({"doi": "10.1/x", "title": "A different paper on granular flow"}, TITLE, "proposed title"),  # a genuine quote, another title
        (IDENTITY, {"page": 2, "place": "Section 1", "quote": "The second page describes the method in detail."}, "start on page 1"),
    ],
)
def test_an_identity_proposal_needs_its_quote_and_its_title_on_page_one(value: dict[str, str], quote: dict[str, Any], reason: str) -> None:
    assert reason in _refused({"item": "identity", "action": "propose_identity", "value": value, "quotes": [quote]}, EPSILON)


def test_the_binding_is_that_of_the_cited_pdf_whose_page_texts_must_be_given() -> None:
    proposal = {"item": "identity", "action": "propose_identity", "value": IDENTITY, "quotes": [TITLE]}
    assert _gated(proposal, EPSILON).binding == checks.binding(texts(EPSILON))
    assert "its record names" in _refused(proposal, EPSILON, given={EPSILON: texts(EPSILON, SHA[ALPHA])})  # under ALPHA's PDF
    assert "no page texts" in _refused({"item": "relations", "action": "keep"}, given={BETA: texts(BETA)})


def test_a_kept_relation_keeps_its_endpoints_and_its_cited_quote_only_located_again_on_the_target_pdf() -> None:
    value = _gated({"item": "relations[r2]", "action": "keep", "quotes": [PREMISE]}).value
    assert isinstance(value, dict)
    assert value["legacy"]["from_implementation"] == "B2"
    kept = _gated({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]}).value
    assert isinstance(kept, dict)
    assert (kept["cited"]["quote"], kept["cited"]["source"]) == (CONTACT["quote"], {"artifact": "pdf", "ref": f"{BETA}.pdf"})
    wrong = {"status": "unverified", "source": {"artifact": "pdf", "ref": "wrong.pdf"}, "quote": CONTACT["quote"], "place": "Abstract"}
    project = _variant(lambda data: data["relations"][0].update(cited=wrong))  # no page
    record, audit = _materialize({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]}, "relations[r1]", project)
    assert record.relations[0].cited is None
    assert ("relations[r1].cited", "corrected", wrong | {"page": None}) in [(entry.field, entry.action, entry.previous) for entry in audit]


def test_additions_keep_their_proposal_and_get_provisional_ids() -> None:
    relation = _gated(
        {"item": "relations+a3", "action": "add", "value": {"role": "uses", "target": BETA, "detail": "d"}, "quotes": [PREMISE], "cited": CONTACT}
    )
    assert isinstance(relation.value, dict)
    assert (relation.value["id"], relation.value["cited"]["page"]) == ("r3", 1)
    link = _gated({"item": "@rig:work_links+a0", "action": "add", "value": {"role": "uses", "reason": "same rig"}, "quotes": [DRUM]}).value
    assert isinstance(link, dict)
    assert (link["id"], link["work"]) == ("l2", ALPHA)
    added = _gated({"item": "implementations", "action": "add", "proposal": "n1", "value": IMPLEMENTATION, "quotes": [UPDATE]})
    assert isinstance(added.value, dict)
    assert (added.candidate.proposal, added.value["legacy_id"]) == ("n1", f"{ALPHA}-n1")
    identity = _gated({"item": "identity", "action": "propose_identity", "value": IDENTITY, "quotes": [TITLE]}, EPSILON)
    assert identity.value == IDENTITY


@pytest.mark.parametrize(
    ("candidate", "reason"),
    [
        ({"item": "claims.missing", "action": "keep"}, "is no item of the manifest"),
        ({"item": "implementations[B1]", "action": "correct", "value": IMPLEMENTATION | {"physics": ["X"]}, "quotes": [UPDATE]}, "unknown physics"),
        (
            {
                "item": "relations[r1]",
                "action": "correct",
                "value": {"role": "cites", "target": "2030_None_Work", "detail": "d"},
                "quotes": [PREMISE],
            },
            "no other work",
        ),
        (
            {"item": "relations+a3", "action": "add", "value": {"role": "uses", "target": BETA, "detail": "d"}, "quotes": [PREMISE], "cited": MASS},
            "cited",
        ),
        (
            {
                "item": "relations[r1]",
                "action": "correct",
                "value": {"role": "cites", "target": GAMMA, "detail": "d"},
                "quotes": [PREMISE],
                "cited": CONTACT,
            },
            "no page texts",
        ),
        ({"item": "implementations[B1]", "action": "remove"}, "endpoint of relation r2"),
        (
            {"item": "claims.result", "action": "keep", "quotes": [MASS | {"quote": "The model conserves the momentum of every particle."}]},
            "not accepted",
        ),
        ({"item": "@rig:work_links[l1]", "action": "keep", "quotes": [DRUM, LEARNS]}, "surplus"),
        ({"item": "implementations[B1]", "action": "keep", "quotes": [UPDATE]}, "premise"),
        ({"item": "claims.result", "action": "keep"}, "no primary quote"),
        ({"item": "matrix.cells.mass", "action": "keep", "quotes": [MASS], "readings": [1]}, "reading 1 (code) differs"),
        ({"item": "claims.result", "action": "remove", "value": {"text": "x"}}, "carries no value"),
        ({"item": "relations", "action": "correct", "value": {"role": "uses", "target": BETA, "detail": "d"}}, "does not fit"),
        ({"item": "relations+a3", "action": "correct", "value": {"role": "uses", "target": BETA, "detail": "d"}}, "does not fit"),
    ],
)
def test_candidates_are_refused_with_their_reason(candidate: dict[str, Any], reason: str) -> None:
    assert reason in _refused(candidate)


def test_a_selected_reading_must_equal_the_effective_value_as_json() -> None:
    project = _variant(lambda data: data["alternatives"].append({"field": "relations[r1].citing.page", "value": True, "source": GRAPH}))
    candidate = {"item": "relations[r1]", "action": "keep", "quotes": [MASS], "readings": [5]}  # MASS stands on page 1, and True == 1
    assert "reading 5 (value) differs" in _refused(candidate, project=project)


@pytest.mark.parametrize("endpoint", ["B1", ""])  # the owner's own implementation instead of the target's; an empty one
def test_an_endpoint_that_is_no_implementation_of_its_side_is_refused(endpoint: str) -> None:
    project = _variant(lambda data: data["relations"][1]["legacy"].update(from_implementation=endpoint))
    result = _judge({"item": "relations[r2]", "action": "keep", "quotes": [PREMISE]}, project=project)
    assert isinstance(result, model.Refused)
    assert result.reasons == [f"relation r2: from_implementation {endpoint!r} is no implementation of the target"]


def test_the_removal_of_an_implementation_a_relation_of_another_work_names_is_refused() -> None:
    assert "endpoint of relation r2" in _refused({"item": "implementations[B2]", "action": "remove"}, BETA)


# ---------------------------------------------------------------- the metadata pass
def _bundle(candidate: dict[str, Any], key: str = KAPPA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> model.Gated | model.Refused:
    found = manifest.build_manifest(project, key, given.get(key), "metadata")
    return gate.gate(project, found, model.Candidate.model_validate(candidate), given, run="run-1", group="g1")


def _bundle_reasons(candidate: dict[str, Any], key: str = KAPPA, project: store.Project = PROJECT, given: _Texts = TEXTS) -> str:
    result = _bundle(candidate, key, project, given)
    assert isinstance(result, model.Refused), result
    return "; ".join(result.reasons)


def _printed(key: str, old: str, new: str) -> _Texts:
    """Return the page texts with a passage of the work's first page printed otherwise."""
    first = PAGES[key][0]
    assert old in first
    return {**TEXTS, key: text.PageTexts(SHA[key], (first.replace(old, new), *PAGES[key][1:]), BINDING.extractor, "f" * 64)}


def _decided(result: model.Gated | model.Refused, reason: str | None) -> None:
    """Assert the result gated when no reason is expected, else refused with that reason."""
    if reason is None:
        assert isinstance(result, model.Gated), result
    else:
        assert isinstance(result, model.Refused), result
        assert reason in "; ".join(result.reasons)


def _with(key: str, **fields: object) -> store.Project:
    """Return the project with metadata fields of a work replaced."""
    data = PROJECT.works[key].model_dump(mode="json")
    data["metadata"] |= fields
    return dataclasses.replace(PROJECT, works={**PROJECT.works, key: schema.Work.model_validate(data)})


def _page_two(quote: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if quote is None else quote | {"page": 2}


def test_a_published_bundle_is_gated_with_its_four_fields_and_its_bibliography() -> None:
    result = _bundle(correct(PUBLISHED))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    bibliography = result.value.pop("bibliography")
    assert result.value == {"title": PUBLISHED["title"], "authors": ["Karl Kappa", "Lena Lambda", "Mia Mu"], "year": 2004} | {
        "citation_label": "Kappa, Lambda et al. (2004)"
    }
    assert (bibliography["version"], bibliography["names"], result.binding) == ("published", PUBLISHED["names"], checks.binding(texts(KAPPA)))
    pdf = {"artifact": "pdf", "ref": f"{KAPPA}.pdf"}
    assert [(bibliography[name]["page"], bibliography[name]["status"], bibliography[name]["source"]) for name in ("title", "byline", "year")] == [
        (1, "verified", pdf)
    ] * 3


def test_a_title_page_on_physical_page_two_keeps_its_page_in_the_locators() -> None:
    cover = text.PageTexts(SHA[KAPPA], ("Cover of the issue.", *PAGES[KAPPA][:2]), BINDING.extractor, "f" * 64)
    quotes = {name: _page_two(PUBLISHED[name]) for name in ("title_quote", "byline_quote", "year_quote")}
    result = _bundle(correct(PUBLISHED | quotes), given={**TEXTS, KAPPA: cover})
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert [locator["page"] for name, locator in result.value["bibliography"].items() if name in {"title", "byline", "year"}] == [2, 2, 2]


def test_a_name_or_title_equal_to_the_identified_one_but_for_case_takes_its_casing() -> None:
    names = [{"family": "KAPPA", "given": "KARL"}, *PUBLISHED["names"][1:]]
    result = _bundle(correct(PUBLISHED, names=names, title="LATTICE MODELS OF GRANULAR FLOW"))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["title"], result.value["authors"][0]) == ("Lattice models of granular flow", "Karl Kappa")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        pytest.param(
            {"year_quote": TITLE_PAGE | {"quote": "resolve granular flow on a grid. Lattice models are reviewed"}},
            "quote_not_verified",
            id="cross-page",
        ),
        pytest.param({"title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOWS: A REVIEW"}}, "quote_not_verified", id="fuzzy"),
        pytest.param({"names": [PUBLISHED["names"][1], PUBLISHED["names"][0], PUBLISHED["names"][2]]}, "byline_not_attested", id="order"),
        pytest.param({"names": PUBLISHED["names"][:2]}, "byline_not_attested", id="missing-author"),
        pytest.param({"year": 2003}, "year_not_attested", id="year-elsewhere-on-the-page"),
        pytest.param({"title": "Lattice Models of Granular Flows"}, "title_not_attested", id="title"),
        pytest.param({"year_quote": None}, "invalid_bundle", id="published-without-year-quote"),
        pytest.param({"names": [{"family": "Kappa", "given": "Karl"}, {"family": "LAMBDA", "given": "Lena"}]}, "invalid_bundle", id="capitals"),
        pytest.param({"names": []}, "invalid_bundle", id="no-name"),
        pytest.param(
            {"names": [{"family": "Kappa1", "given": "Karl"}, {"family": "Lambda2", "given": "Lena"}, PUBLISHED["names"][2]]},
            "invalid_bundle",
            id="markers-in-families",
        ),
        pytest.param({"title": "<i></i>"}, "invalid_bundle", id="title-blank-once-cleaned"),
        pytest.param({"names": [{"family": "Kappa", "given": "&nbsp;"}, *PUBLISHED["names"][1:]]}, "invalid_bundle", id="name-blank-once-cleaned"),
        pytest.param({"year_quote": _page_two(PUBLISHED["year_quote"])}, "invalid_evidence_page", id="two-pages"),
        pytest.param({name: PUBLISHED[name] | {"page": 3} for name in QUOTES}, "invalid_evidence_page", id="page-3"),
        pytest.param({name: PUBLISHED[name] | {"page": 0} for name in QUOTES}, "invalid_evidence_page", id="page-0"),
        pytest.param({"byline_quote": PUBLISHED["byline_quote"] | {"page": -1}}, "invalid_evidence_page", id="negative-page"),
        pytest.param({"names": [{"family": "Kappa et al.", "given": "Karl"}]}, "invalid_citation_label", id="label"),
        pytest.param({"version": "other"}, "invalid_bundle", id="other-with-title-quote"),
    ],
)
def test_a_bundle_is_refused_with_its_named_reason(changes: dict[str, Any], reason: str) -> None:
    assert reason in _bundle_reasons(correct(PUBLISHED, **changes))


def test_a_reject_and_surplus_quotes_are_refused() -> None:
    reject = {"item": "metadata.bibliography", "action": "reject", "reason": "no publication year"}
    assert "insufficient_evidence: no publication year" in _bundle_reasons(reject)
    assert "invalid_bundle: surplus evidence" in _bundle_reasons(correct(PUBLISHED) | {"quotes": [PUBLISHED["byline_quote"]]})
    assert _bundle_reasons(reject | {"quotes": [PUBLISHED["byline_quote"]]}).startswith("invalid_bundle: surplus evidence")  # before the reject
    assert "invalid_bundle: action keep" in _bundle_reasons({"item": "metadata.bibliography", "action": "keep"})


def test_a_metadata_candidate_out_of_scope_and_a_bundle_the_schema_refuses_are_named() -> None:
    assert "item_out_of_scope" in _bundle_reasons(correct(PUBLISHED), GAMMA)  # excluded: no metadata item in its manifest
    found = manifest.build_manifest(PROJECT, KAPPA, texts(KAPPA), "metadata")
    other = gate.gate(PROJECT, found, model.Candidate.model_validate(correct(PUBLISHED)), {KAPPA: texts(KAPPA, SHA[ALPHA])}, run="r", group="g")
    assert isinstance(other, model.Refused)
    assert "item_out_of_scope" in "; ".join(other.reasons)  # page texts of another PDF
    names = [*PUBLISHED["names"][:2], {"family": "Mu&lpar;Ma&rpar;", "given": "Mia"}]  # cleaned to a family with parentheses
    printed = _printed(KAPPA, BYLINE, "Karl Kappa1, Lena Lambda2 and Mia Mu(Ma)*")
    byline = TITLE_PAGE | {"quote": "Karl Kappa1, Lena Lambda2 and Mia Mu(Ma)*"}
    assert "invalid_record: schema" in _bundle_reasons(correct(PUBLISHED, names=names, byline_quote=byline), given=printed)


def test_another_version_keeps_the_identified_title_and_year_and_takes_the_printed_people() -> None:
    result = _bundle(correct(OTHER))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["title"], result.value["year"], result.value["citation_label"]) == (
        "Lattice models of granular flow",
        2003,
        "Kappa, Lambda et al. (2003)",
    )
    assert (result.value["bibliography"]["title"], result.value["bibliography"]["year"]) == (None, None)
    undated = _with(KAPPA, year=None, citation_label="Kappa (n.d.)")
    result = _bundle(correct(OTHER, year=None), project=undated)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["year"], result.value["citation_label"]) == (None, "Kappa, Lambda et al. (n.d.)")
    assert "other_changes_publication" in _bundle_reasons(correct(OTHER, title=PUBLISHED["title"]))
    assert "other_changes_publication" in _bundle_reasons(correct(OTHER, year=2004))


def test_another_version_keeps_identified_names_that_differ_from_the_byline_only_in_spelling() -> None:
    result = _bundle(correct(PREPRINT), MU)
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert (result.value["authors"], result.value["citation_label"]) == (["Miriam Muller", "Maximilian Moser"], "Muller, Moser (2022)")
    printed = [{"family": "Müller", "given": "Miriam"}, PREPRINT["names"][1]]
    assert "other_changes_publication: the byline shows the identified people" in _bundle_reasons(correct(PREPRINT, names=printed), MU)


@pytest.mark.parametrize(
    ("identified", "printed"),
    [
        ("M. Muller", "Miriam Müller"),
        ("Miriam Muller", "M. Müller"),
        ("J.-P. Muller", "Jean-Pierre Müller"),
        ("J.P. Muller", "Jean-Pierre Müller"),
    ],
)
def test_another_version_keeps_identified_names_that_differ_from_the_byline_only_in_initials(identified: str, printed: str) -> None:
    project, given = _with(MU, authors=[identified, "Maximilian Moser"]), _printed(MU, "Miriam Müller", printed)
    byline = TITLE_PAGE | {"quote": f"{printed}1, Maximilian Moser2"}

    def bundle(display: str) -> dict[str, Any]:
        first, family = display.split()
        return correct(PREPRINT, names=[{"family": family, "given": first}, PREPRINT["names"][1]], byline_quote=byline)

    assert isinstance(_bundle(bundle(identified), MU, project, given), model.Gated)
    assert "other_changes_publication" in _bundle_reasons(bundle(printed), MU, project, given)


@pytest.mark.parametrize(
    ("printed", "names", "reason"),
    [
        pytest.param(
            BYLINE,
            [{"family": "Karl", "given": None}, {"family": "Kappa", "given": None}, *PUBLISHED["names"][1:]],
            "byline_not_attested",
            id="split",
        ),
        pytest.param(BYLINE, [{"family": "Lambda", "given": "Karl Kappa1, Lena"}, PUBLISHED["names"][2]], "invalid_bundle", id="merged"),
        pytest.param("Karl Kappa1 Lena Lambda2 Mia Mu3", PUBLISHED["names"], None, id="space-after-markers"),
        pytest.param(
            "Karl Kappa1, Ana Sánchez-\nGonzález\nMia Mu*",
            [PUBLISHED["names"][0], {"family": "Sánchez-González", "given": "Ana"}, PUBLISHED["names"][2]],
            None,
            id="wrapped-family-and-line-break",
        ),
        pytest.param(
            "Karl Kappa1, Ana Sánchez-\nGonzález\nMia Mu*",
            [PUBLISHED["names"][0], {"family": "Sánchez-", "given": "Ana"}, {"family": "González", "given": None}, PUBLISHED["names"][2]],
            "byline_not_attested",
            id="wrap-no-separator",
        ),
    ],
)
def test_a_byline_separates_its_authors_only_at_separators(printed: str, names: list[dict[str, Any]], reason: str | None) -> None:
    byline = TITLE_PAGE | {"quote": " ".join(printed.split())}  # quoted on one line: the page's line breaks count
    _decided(_bundle(correct(PUBLISHED, names=names, byline_quote=byline), given=_printed(KAPPA, BYLINE, printed)), reason)


@pytest.mark.parametrize("wrapped", ["GRANU- lar", "GRANUlar"])  # the wrap quoted as a hyphen and a space, or joined
def test_a_title_wrapped_at_a_line_end_hyphen_is_attested_joined(wrapped: str) -> None:
    title = TITLE_PAGE | {"quote": f"LATTICE MODELS OF {wrapped} FLOW: A REVIEW"}
    _decided(_bundle(correct(PUBLISHED, title_quote=title), given=_printed(KAPPA, "GRANULAR FLOW", "GRANU-\nlar FLOW")), None)


@pytest.mark.parametrize(
    ("title", "reason"), [("Lattice Models of Granular Flow 2", "title_not_attested"), ("Lattice Models of Granular Flow 2.5: A Review", None)]
)
def test_a_title_cannot_end_inside_a_printed_number(title: str, reason: str | None) -> None:
    quote = TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW 2.5: A REVIEW"}
    _decided(_bundle(correct(PUBLISHED, title=title, title_quote=quote), given=_printed(KAPPA, "GRANULAR FLOW:", "GRANULAR FLOW 2.5:")), reason)


@pytest.mark.parametrize(
    ("phrase", "reason"),
    [
        ("Published online in issue .2004 of the journal", "year_not_attested"),
        ("Published online in issue -2004 of the journal", "year_not_attested"),
        ("Journal of Lattice Studies, volume 12 (2004)", None),
        ("Published online on 12 March 2004.", None),
        ("Copyright © 2004 Lattice Society, all rights reserved", None),
    ],
    ids=["decimal", "signed", "parenthesized", "sentence-end", "copyright"],
)
def test_a_year_is_attested_only_as_a_whole_unsigned_four_digit_number(phrase: str, reason: str | None) -> None:
    given = _printed(KAPPA, "Published online 12 March 2004, received 3 May 2003.", phrase)
    _decided(_bundle(correct(PUBLISHED, year_quote=TITLE_PAGE | {"quote": phrase}), given=given), reason)


@pytest.mark.parametrize(
    ("old", "new", "changes", "reason"),
    [
        pytest.param(
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue .2004 of the journal of lattice studies",
            {"year_quote": TITLE_PAGE | {"quote": "2004 of the journal of lattice studies"}},
            "year_not_attested",
            id="year-after-a-point",
        ),
        pytest.param(  # the quote stands whole in one line and as the start of the issue number 2004.5
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue 2004\nPublished in issue 2004.5 of the journal",
            {"year_quote": TITLE_PAGE | {"quote": "Published in issue 2004"}},
            "year_not_attested",
            id="year-before-a-point-and-digit",
        ),
        pytest.param(  # the quote stands whole in a running head and as the start of the title's FLOW 2.5
            "LATTICE MODELS OF GRANULAR FLOW:",
            "LATTICE MODELS OF GRANULAR FLOW 2\nLATTICE MODELS OF GRANULAR FLOW 2.5:",
            {"title": "Lattice Models of Granular Flow 2", "title_quote": TITLE_PAGE | {"quote": "LATTICE MODELS OF GRANULAR FLOW 2"}},
            "title_not_attested",
            id="title-before-a-point-and-digit",
        ),
        pytest.param("1-9\nLATTICE", "1-9.LATTICE", {}, "title_not_attested", id="title-after-a-digit-and-point"),
        pytest.param(  # the year starts its quote after a space, the title fills its quote between line breaks
            "Published online 12 March 2004, received 3 May 2003.",
            "Published in issue 2004 of the journal of lattice studies",
            {"year_quote": TITLE_PAGE | {"quote": "2004 of the journal of lattice studies"}},
            None,
            id="ordinary-edges",
        ),
    ],
)
def test_a_year_or_title_at_a_quote_edge_is_bounded_by_the_page_around_it(old: str, new: str, changes: dict[str, Any], reason: str | None) -> None:
    _decided(_bundle(correct(PUBLISHED, **changes), given=_printed(KAPPA, old, new)), reason)


def _materialize(candidate: dict[str, Any], item_id: str, project: store.Project = PROJECT) -> tuple[Any, list[Any]]:
    found = manifest.build_manifest(project, ALPHA, texts(ALPHA))
    item = next(entry for entry in found.items if entry.id == item_id)
    return gate.materialize(project, item, project.works[ALPHA], model.Candidate.model_validate(candidate), TEXTS, run="run-1", decided_by="arbiter")


def test_materialize_resolves_the_covered_alternatives_and_keeps_the_previous_value() -> None:
    record, audit = _materialize(
        {"item": "claims.result", "action": "correct", "value": {"text": "Mass is exact"}, "quotes": [MASS]}, "claims.result"
    )
    assert [entry.action for entry in audit] == ["alternative_resolved", "corrected"]
    assert [reading.field for reading in audit[0].readings] == ["claims.result.text"]
    assert isinstance(audit[1].previous, dict)
    assert (audit[1].previous["text"], audit[1].decided_by, audit[1].run) == ("Mass is conserved", "arbiter", "run-1")
    assert record.claims.result.text == "Mass is exact"
    assert "claims.result.text" not in [alternative.field for alternative in record.alternatives]


def test_materialize_removes_the_covered_alternative_compared_as_json() -> None:
    page = {"field": "relations[r1].citing.page", "source": GRAPH}
    project = _variant(lambda data: data["alternatives"].extend([page | {"value": True}, page | {"value": 1}]))  # equal in Python: True == 1
    item = next(entry for entry in manifest.build_manifest(project, ALPHA, texts(ALPHA)).items if entry.id == "relations[r1]")
    covering = item.model_copy(update={"readings": [reading for reading in item.readings if reading.index == 6]})  # only the one with 1
    keep = model.Candidate.model_validate({"item": "relations[r1]", "action": "keep", "quotes": [PREMISE]})
    record, audit = gate.materialize(project, covering, project.works[ALPHA], keep, TEXTS, run="run-1", decided_by="arbiter")
    assert model.canonical_json([alternative.value for alternative in record.alternatives[5:]]) == "[true]"
    assert (audit[0].action, model.canonical_json([alternative.value for alternative in audit[0].readings])) == ("alternative_resolved", "[1]")


def test_a_keep_audits_the_evidence_it_replaces_and_an_unchanged_keep_writes_nothing() -> None:
    keep = {"item": "claims.result", "action": "keep", "quotes": [MASS]}
    record, audit = _materialize(keep, "claims.result")
    replaced = [(entry.previous, entry.reason) for entry in audit if entry.action == "corrected"]
    previous = PROJECT.works[ALPHA].claims.result.model_dump(mode="json")  # with its locator and supporting quote
    assert replaced == [(previous, "evidence replaced by the review of claims.result")]
    assert _materialize(keep, "claims.result", dataclasses.replace(PROJECT, works={**PROJECT.works, ALPHA: record}))[1] == []


def test_a_cell_correction_keeps_the_previous_code_label_locator_and_supporting_quotes() -> None:
    _, audit = _materialize({"item": "matrix.cells.mass", "action": "correct", "value": {"code": "?"}, "search": "s"}, "matrix.cells.mass")
    locator = schema.Locator.model_validate(UNVERIFIED).model_dump(mode="json")
    assert (audit[-1].action, audit[-1].previous) == ("corrected", {"code": "R", "label": None, "locator": locator, "supporting": [locator]})


def test_a_reviewed_empty_cell_is_written_as_null_so_its_check_digest_resolves() -> None:
    record, _ = _materialize({"item": "matrix.cells.energy", "action": "keep", "search": "no energy model"}, "matrix.cells.energy")
    assert record.matrix.cells["energy"] is None
    assert len(checks.item_digest(record, "matrix.cells.energy", checks.binding(texts(ALPHA)))) == 64


def test_materialize_drops_the_checks_of_a_removed_path_and_a_retarget_clears_cited() -> None:
    record, audit = _materialize({"item": "application_evidence[e1]", "action": "remove"}, "application_evidence[e1]")
    assert (record.application_evidence, record.checks, [entry.action for entry in audit]) == ([], [], ["removed"])
    retarget = {"item": "relations[r1]", "action": "correct", "value": {"role": "cites", "target": GAMMA, "detail": "d"}, "quotes": [PREMISE]}
    record, audit = _materialize(retarget, "relations[r1]")
    assert record.relations[0].cited is None
    assert [(entry.field, entry.action) for entry in audit] == [("relations[r1]", "corrected"), ("relations[r1].cited", "corrected")]
    assert "target changed" in audit[1].reason
