"""Tests of the project records: each validator branch with one accepted and one refused representative.

Responsibilities:
  - Check locator completeness (blank place and quote included), closed vocabularies, required fields, key,
    implementation-id and OpenAlex-id patterns, field paths and their resolution on the owning record (`resolve_field`
    included, a malformed path refused before resolving), PDF names, matrix code lists, the column labels, cell locators
    and supporting quotes of a work, edge-type weights, the schema version, the source of a PDF (never a path) and the
    claim slots of the settings (Claims field names, the default, repetitions refused), and the theme settings (no
    light output and no slide template by default, a repeated light output, an unknown theme and a template path
    outside the project refused), and the presentation choices (the defaults, a repeated column, empty slide columns
    a tier colouring without tiers and a `group_by` key refused, naming the field), and the name of the aspect list
    (`aspects_label`: unset, a valid sheet title, the rest refused naming the field; an implementation that still holds
    a `physics` field refused as unknown), and the existing literature (`literature`: none by default, a blank path refused),
    and the menu choice of a keyword group (off by default, only a boolean)
  - Check the list-item ids (pattern with at most nine digits, uniqueness, selection by id), the checks (resolution, one
    per path, outcome vocabulary, digest and binding patterns, a binding to page images of one or two ascending pages,
    only for a bibliographic field of a work with a bibliography, a binding of both kinds' fields refused, and a work
    checked on page texts, without the fields at their default, written back through the store byte for byte) and that
    audit entries need not resolve
  - Check the optional publication data: a work with it round trips,
    providers other than Crossref first refused and numbering only as a string
  - Check a classification's `method_short` locator: refused without its name, required beside a checked name, not
    beside a legacy unchecked one
  - Check that no model coerces types, accepts unknown fields or holds a non-finite number
  - Check the title-page bibliography: author names (display, the label grammar's characters and blanks refused), a
    consistent published version and another version without title and year locators, and the refusal of authors in
    another display or order, a published version without title or year locator, no names, a citation label other
    than the formatter's, no declared PDF and a locator that cites another PDF or another artifact; a work without
    bibliography keeps an inconsistent legacy label

Design principles:
  - Small dictionaries that differ from a minimal valid record in exactly the property under test

This module does NOT:
  - Read project folders or check references between records (test_project_store owns that)
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

WEIGHTS = {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1}
KEY = "2020_Alpha_Network"
PDF_NAME = f"{KEY}.pdf"


def locator_data(status: str = "unverified", **fields: object) -> dict[str, Any]:
    return {"status": status, "source": {"artifact": "graph", "ref": "ideas/B023"}, **fields}


def settings_data() -> dict[str, Any]:
    return {"schema_version": 3, "name": "demo", "title": "Demo", "language": "en", "search_allowed": False, "edge_type_weights": dict(WEIGHTS)}


def work_data() -> dict[str, Any]:
    relation = {"id": "r1", "role": "extends", "target": "2021_Beta_Method", "detail": "d", "citing": locator_data()}
    implementation = {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T", "how": {"text": "h", "locator": locator_data()}}
    return {
        "key": KEY,
        "legacy_id": "W1",
        "metadata": {"title": "T", "citation_label": "Alpha (2020)"},
        "classification": {"core": True},
        "display": {"title": "T"},
        "matrix": {"cells": {"mass": None}},
        "implementations": [implementation],
        "relations": [relation],
    }


def resource_data() -> dict[str, Any]:
    return {"key": "demo-dataset", "kind": "dataset", "name": "Demo", "description": "D"}


def product_data(amount: float) -> dict[str, Any]:
    return {"category": "c", "configuration": "c", "model": "m", "price": {"text": "t", "amount": amount}}


def alternative_data(field: str, value: object = None) -> dict[str, Any]:
    return {"field": field, "value": {"any": [1, None]} if value is None else value, "source": {"artifact": "workbook", "ref": "row 17"}}


def with_value(make: Callable[[], dict[str, Any]], path: tuple[str | int, ...], value: object) -> dict[str, Any]:
    data = make()
    node: Any = data
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value
    return data


def without(make: Callable[[], dict[str, Any]], path: tuple[str | int, ...]) -> dict[str, Any]:
    data = make()
    node: Any = data
    for step in path[:-1]:
        node = node[step]
    del node[path[-1]]
    return data


def test_minimal_records_are_valid() -> None:
    assert schema.ProjectSettings.model_validate(settings_data()).matrices == []
    assert schema.Work.model_validate(work_data()).claims.result is None
    assert schema.Resource.model_validate(resource_data()).work_links == []


@pytest.mark.parametrize(
    ("status", "fields"),
    [
        ("verified", {"page": 3, "place": "Section 2", "quote": "q"}),
        ("verified_normalized", {"page": 3, "place": "Section 2", "quote": "q"}),
        ("needs_review", {"quote": "q"}),
        ("unverified", {}),
        ("no_text", {}),
    ],
)
def test_locator_accepts_what_its_status_needs(status: str, fields: dict[str, Any]) -> None:
    assert schema.Locator.model_validate(locator_data(status, **fields)).status == status


@pytest.mark.parametrize(
    ("status", "fields"),
    [
        ("verified", {"page": 3, "place": "Section 2"}),
        ("verified", {"page": 3, "quote": "q"}),
        ("verified_normalized", {"place": "Section 2", "quote": "q"}),
        ("needs_review", {"page": 3, "place": "Section 2"}),
        ("verified", {"page": 1, "place": " ", "quote": "q"}),
        ("verified_normalized", {"page": 1, "place": "Section 2", "quote": "\n"}),
        ("needs_review", {"quote": " \t"}),
        ("unverified", {"page": 0}),
        ("unverified", {"page": -2}),
    ],
)
def test_locator_refuses_a_claim_its_fields_do_not_hold(status: str, fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        schema.Locator.model_validate(locator_data(status, **fields))


def test_locator_keeps_its_strings_as_given() -> None:
    locator = schema.Locator.model_validate(locator_data("verified", page=3, place=" Section 2 ", quote="\tq\n"))
    assert (locator.place, locator.quote) == (" Section 2 ", "\tq\n")


@pytest.mark.parametrize(
    ("model", "make", "path", "bad"),
    [
        (schema.Locator, locator_data, ("status",), "maybe"),
        (schema.Locator, locator_data, ("source", "artifact"), "scan"),
        (schema.ProjectSettings, settings_data, ("language",), "fr"),
        (schema.ProjectSettings, settings_data, ("outputs",), ["docx"]),
        (schema.Work, work_data, ("relations", 0, "role"), "cited"),
        (schema.Resource, resource_data, ("kind",), "model"),
        (schema.Resource, resource_data, ("work_links",), [{"id": "l1", "work": "w", "role": "cites", "reason": "", "locator": locator_data()}]),
    ],
)
def test_closed_vocabularies_refuse_other_values(
    model: type[BaseModel], make: Callable[[], dict[str, Any]], path: tuple[str | int, ...], bad: object
) -> None:
    model.model_validate(make())
    with pytest.raises(ValidationError):
        model.model_validate(with_value(make, path, bad))


@pytest.mark.parametrize(
    ("model", "make", "path"),
    [
        (schema.Resource, resource_data, ("description",)),
        (schema.Work, work_data, ("implementations", 0, "task")),
        (schema.Work, work_data, ("implementations", 0, "question")),
    ],
)
def test_required_fields_must_be_present(model: type[BaseModel], make: Callable[[], dict[str, Any]], path: tuple[str | int, ...]) -> None:
    with pytest.raises(ValidationError, match="Field required"):
        model.model_validate(without(make, path))


@pytest.mark.parametrize(
    ("model", "make", "path", "bad"),
    [
        (schema.Work, work_data, ("metadata", "year"), "2020"),
        (schema.Work, work_data, ("classification", "core"), "true"),
        (schema.Work, work_data, ("classification", "core"), 1),
        (schema.Work, work_data, ("display", "deck_slide"), 2.5),
        (schema.ProjectSettings, settings_data, ("search_allowed",), "no"),
        (schema.ProjectSettings, settings_data, ("edge_type_weights", "cites"), "1"),
        (schema.ProjectSettings, settings_data, ("schema_version",), True),
        (schema.ProjectSettings, settings_data, ("schema_version",), 3.0),
        (schema.ProjectSettings, settings_data, ("schema_version",), 2),
        (schema.ProjectSettings, settings_data, ("schema_version",), 4),
        (schema.Resource, resource_data, ("year",), True),
        (schema.Work, work_data, ("surprise",), 1),
        (schema.Locator, locator_data, ("source", "surprise"), 1),
    ],
)
def test_no_coercion_and_no_unknown_fields(
    model: type[BaseModel], make: Callable[[], dict[str, Any]], path: tuple[str | int, ...], bad: object
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(with_value(make, path, bad))


@pytest.mark.parametrize(
    ("model", "make", "path", "finite", "non_finite"),
    [
        (schema.ProjectSettings, settings_data, ("edge_type_weights", "cites"), 1.5, float("nan")),
        (schema.Resource, resource_data, ("product",), product_data(99.5), product_data(float("inf"))),
        (
            schema.Work,
            work_data,
            ("alternatives",),
            [alternative_data("metadata", {"a": [1, 2.5]})],
            [alternative_data("metadata", {"a": [1, float("nan")]})],
        ),
    ],
)
def test_non_finite_numbers_are_refused(
    model: type[BaseModel], make: Callable[[], dict[str, Any]], path: tuple[str | int, ...], finite: object, non_finite: object
) -> None:
    model.model_validate(with_value(make, path, finite))
    with pytest.raises(ValidationError, match="finite number"):
        model.model_validate(with_value(make, path, non_finite))


def test_every_model_is_frozen_and_forbids_extras() -> None:
    models = [value for value in vars(schema).values() if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel]
    assert len(models) > 20
    assert all(model.model_config["extra"] == "forbid" and model.model_config["frozen"] and model.model_config["strict"] for model in models)


@pytest.mark.parametrize("key", ["2020_Smith_Foo", "nd_Smith_Jones_etal_Foo_Bar", "2020ab_Mueller_Network", "2020_" + "A" * 71])
def test_work_key_accepts_d6_keys(key: str) -> None:
    assert TypeAdapter(schema.WorkKey).validate_python(key) == key


@pytest.mark.parametrize(
    "key", ["2020A_Smith_Foo", "20_Smith_Foo", "2020_Smith__Foo", "2020_Smith-Foo", "2020_Müller_Foo", "2020Smith", "2020_" + "A" * 72]
)
def test_work_key_refuses_other_keys(key: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(schema.WorkKey).validate_python(key)


@pytest.mark.parametrize("key", ["demo", "demo-dataset-2", "a" * 60])
def test_resource_key_accepts_slugs(key: str) -> None:
    assert TypeAdapter(schema.ResourceKey).validate_python(key) == key


@pytest.mark.parametrize("key", ["Demo", "demo--set", "-demo", "demo-", "demo_set", "a" * 61])
def test_resource_key_refuses_other_slugs(key: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(schema.ResourceKey).validate_python(key)


@pytest.mark.parametrize("name", [f"{KEY}.pdf", f"{KEY}_Deep_Operator_2.pdf", f"{KEY}_{'x' * 97}.pdf"])
def test_pdf_name_accepts_the_work_key_with_further_words(name: str) -> None:
    pdf = schema.Work.model_validate(with_value(work_data, ("metadata", "pdf"), {"name": name})).metadata.pdf
    assert pdf is not None
    assert pdf.name == name


@pytest.mark.parametrize(
    "name",
    ["../other.pdf", "2021_Beta_Method.pdf", f"{KEY}X.pdf", f"{KEY}.PDF", f"{KEY}__x.pdf", f"{KEY}_ä.pdf", f"sub/{KEY}.pdf", f"{KEY}_{'x' * 98}.pdf"],
)
def test_pdf_name_refuses_other_names(name: str) -> None:
    with pytest.raises(ValidationError, match=r"metadata\.pdf\.name"):
        schema.Work.model_validate(with_value(work_data, ("metadata", "pdf"), {"name": name}))


def alternative(field: str) -> schema.Alternative:
    return schema.Alternative.model_validate(alternative_data(field))


@pytest.mark.parametrize("field", ["how", "metadata.title", "implementations[B023].how", "implementations[B-23_a].how.text", "claims.deck_use"])
def test_alternative_accepts_dotted_snake_case_paths(field: str) -> None:
    assert alternative(field).field == field


@pytest.mark.parametrize("field", ["", "How", "a..b", "a.", "1a", "a[ ]", "a[B 1]", "a[B1]b", "a[B1", "a-b"])
def test_alternative_refuses_other_paths(field: str) -> None:
    with pytest.raises(ValidationError):
        alternative(field)


def test_openalex_id_is_a_w_with_digits() -> None:
    assert schema.Work.model_validate(with_value(work_data, ("metadata", "openalex_id"), "W2741809807")).metadata.openalex_id == "W2741809807"
    with pytest.raises(ValidationError, match=r"metadata\.openalex_id"):
        schema.Work.model_validate(with_value(work_data, ("metadata", "openalex_id"), "https://openalex.org/W2741809807"))


def test_an_author_name_shows_given_names_and_family_and_refuses_what_the_label_cannot_hold() -> None:
    assert schema.AuthorName(family="Samara", given="Katerina").display == "Katerina Samara"
    assert schema.AuthorName(family="van der Waals").display == "van der Waals"
    for fields in ({"family": "Samara, K."}, {"family": "Samara (K.)"}, {"family": " "}, {"family": "Samara", "given": " "}):
        with pytest.raises(ValidationError, match=r"family|given"):
            schema.AuthorName.model_validate(fields)


def cited_locator(artifact: str = "pdf", ref: str = PDF_NAME) -> dict[str, Any]:
    """Return a locator whose source is the artifact and ref, by default the PDF that `checked_work_data` declares."""
    return locator_data(source={"artifact": artifact, "ref": ref})


def bibliography_data(**changes: object) -> dict[str, Any]:
    names = [{"family": "Σαμαρά", "given": "Κατερίνα"}, {"family": "van der Waals"}, {"family": "Kim", "given": "J."}]
    return {"version": "published", "names": names, "title": cited_locator(), "byline": cited_locator(), "year": cited_locator(), **changes}


def checked_work_data(**metadata: object) -> dict[str, Any]:
    authors = ["Κατερίνα Σαμαρά", "van der Waals", "J. Kim"]
    label = "Σαμαρά, van der Waals et al. (2020)"
    checked = {"title": "T", "citation_label": label, "authors": authors, "year": 2020, "pdf": {"name": PDF_NAME}}
    return work_data() | {"metadata": checked | {"bibliography": bibliography_data()} | metadata}


def test_a_work_with_a_consistent_bibliography_loads() -> None:
    bibliography = schema.Work.model_validate(checked_work_data()).metadata.bibliography
    assert bibliography is not None
    assert [name.family for name in bibliography.names] == ["Σαμαρά", "van der Waals", "Kim"]
    other_bibliography = bibliography_data(version="other", title=None, year=None)  # title and year stay as identified
    other = checked_work_data(bibliography=other_bibliography, year=None, citation_label="Σαμαρά, van der Waals et al. (n.d.)")
    assert schema.Work.model_validate(other).metadata.year is None


@pytest.mark.parametrize(
    ("metadata", "location"),
    [
        ({"authors": ["Katerina Samara", "van der Waals", "J. Kim"]}, r"metadata\.authors"),  # another display
        ({"authors": ["van der Waals", "Κατερίνα Σαμαρά", "J. Kim"]}, r"metadata\.authors"),  # another order
        ({"bibliography": bibliography_data(year=None)}, r"metadata\.bibliography\n.*year locator"),  # published without year locator
        ({"bibliography": bibliography_data(title=None)}, r"metadata\.bibliography\n.*title locator"),
        ({"bibliography": bibliography_data(names=[])}, r"metadata\.bibliography\.names"),
        ({"citation_label": "Σαμαρά, van der Waals et al. (2021)"}, r"metadata\.citation_label"),  # another year
        ({"citation_label": "Σαμαρά, van der Waals, Kim (2020)"}, r"metadata\.citation_label"),  # a third surname
        ({"citation_label": "Samara, van der Waals et al. (2020)"}, r"metadata\.citation_label"),  # the key's spelling
        ({"pdf": None}, r"metadata\.pdf\n.*needs its PDF"),  # no declared PDF for the locators to cite
        ({"bibliography": bibliography_data(byline=cited_locator(ref=f"{KEY}_v1.pdf"))}, r"metadata\.bibliography\.byline\.source\n.*byline locator"),
        ({"bibliography": bibliography_data(title=cited_locator(artifact="openalex"))}, r"metadata\.bibliography\.title\.source\n.*title locator"),
    ],
)
def test_a_work_whose_metadata_differs_from_its_bibliography_is_refused(metadata: dict[str, Any], location: str) -> None:
    with pytest.raises(ValidationError, match=location):
        schema.Work.model_validate(checked_work_data(**metadata))


def test_a_work_without_bibliography_keeps_an_inconsistent_legacy_label() -> None:
    data = with_value(work_data, ("metadata", "authors"), ["Ann Other"])
    assert schema.Work.model_validate(data).metadata.citation_label == "Alpha (2020)"


def test_implementation_id_refuses_what_a_field_path_cannot_select() -> None:
    with pytest.raises(ValidationError, match=r"implementations\.0\.legacy_id"):
        schema.Work.model_validate(with_value(work_data, ("implementations", 0, "legacy_id"), "B.1"))


def test_alternative_paths_must_resolve_on_their_work() -> None:
    resolving = ["metadata.title", "implementations[I1].how.locator.page", "matrix.cells.mass", "relations[r1].detail", "claims.result"]
    unresolved = ["metadata.titel", "metadata.title[x]", "implementations[I9].how", "relations[x]", "matrix.cells.volume", "claims.result.text"]
    data = work_data() | {"alternatives": [alternative_data(field) for field in resolving]}
    assert len(schema.Work.model_validate(data).alternatives) == len(resolving)
    with pytest.raises(ValidationError) as caught:
        schema.Work.model_validate(data | {"alternatives": [alternative_data(field) for field in resolving + unresolved]})
    found = caught.value.errors()
    assert [error["loc"] for error in found] == [("alternatives", index, "field") for index in range(len(resolving), len(resolving + unresolved))]
    assert all(error["msg"].startswith(f"{field!r} does not resolve: ") for error, field in zip(found, unresolved, strict=True))


def test_resolve_field_returns_the_value_or_says_why_the_path_names_nothing() -> None:
    work = schema.Work.model_validate(work_data())
    assert schema.resolve_field(work, "implementations[I1].how.text") == "h"
    assert schema.resolve_field(work, "matrix.cells.mass") is None
    assert schema.resolve_field(work, "relations[r1].detail") == "d"
    with pytest.raises(LookupError, match=r"^'implementations' holds no item with legacy_id or id 'I9'$"):
        schema.resolve_field(work, "implementations[I9].how")


@pytest.mark.parametrize("path", ["relations[]", "metadata.title]"])
def test_resolve_field_refuses_a_malformed_path_before_resolving(path: str) -> None:
    with pytest.raises(LookupError, match="is no field path"):
        schema.resolve_field(schema.Work.model_validate(work_data()), path)


def test_a_pdf_source_is_a_download_address_or_a_bare_file_name_never_a_path() -> None:
    for source in ("https://example.org/a/b.pdf", "Smith 2020 (final).pdf"):
        assert schema.PdfFile(name="x.pdf", source=source).source == source
    for source in ("/home/someone/a.pdf", "inbox/a.pdf", "C:\\Users\\someone\\a.pdf", "http://example.org/a.pdf", ""):
        with pytest.raises(ValidationError, match="source"):
            schema.PdfFile(name="x.pdf", source=source)


def test_claim_slots_are_distinct_claims_field_names() -> None:
    assert set(get_args(schema.ClaimName)) == set(schema.Claims.model_fields)
    assert schema.ProjectSettings.model_validate(settings_data()).claims == ["result", "limit"]  # the review's claim items by default
    assert schema.ProjectSettings.model_validate(settings_data() | {"claims": ["takeaway"]}).claims == ["takeaway"]
    for claims, message in ((["result", "result"], "claims repeat names"), (["summary"], "Input should be")):
        with pytest.raises(ValidationError, match=message):
            schema.ProjectSettings.model_validate(settings_data() | {"claims": claims})


def test_outputs_are_dark_unless_listed_light_and_a_slide_template_stays_in_the_project() -> None:
    default = schema.ProjectSettings.model_validate(settings_data())
    assert (default.light_outputs, default.slide_templates) == ([], {})
    themed = {"light_outputs": ["xlsx"], "slide_templates": {"dark": "templates/OST dark.pptx", "light": "..light.pptx"}}
    settings = schema.ProjectSettings.model_validate(settings_data() | themed)
    assert (settings.light_outputs, settings.slide_templates["dark"]) == (["xlsx"], "templates/OST dark.pptx")
    refused = [
        ({"light_outputs": ["xlsx", "xlsx"]}, "light_outputs repeat names"),
        ({"slide_templates": {"sepia": "deck.pptx"}}, "Input should be"),
        *(({"slide_templates": {"dark": path}}, "should match pattern") for path in ("../deck.pptx", "/home/deck.pptx", "a/./b.pptx", "c:deck.pptx")),
    ]
    for changes, message in refused:
        with pytest.raises(ValidationError, match=message):
            schema.ProjectSettings.model_validate(settings_data() | changes)


def test_presentation_defaults_keep_the_earlier_look_and_refuse_repeats_empty_slide_columns_and_tier_choices_without_tiers() -> None:
    presentation = schema.ProjectSettings.model_validate(settings_data()).presentation
    assert presentation.graph_colours == "year"
    assert presentation.slide_columns == ["citation", "method", "mechanism", "tier"]
    assert presentation.xlsx_columns == ["citation", "year", "tier", "cluster", "method", "area", "contribution"]
    tiers = {"tiers": [{"key": "K1", "label": "Core", "description": "d", "core": True}]}
    tiered = schema.ProjectSettings.model_validate(settings_data() | tiers | {"presentation": {"graph_colours": "tier"}})
    assert tiered.presentation.graph_colours == "tier"
    refused = [
        ({"presentation": {"group_by": "cluster"}}, r"presentation\.group_by\n  Extra inputs are not permitted"),  # the deck groups by section
        ({"presentation": {"xlsx_columns": ["year", "area", "year"]}}, r"xlsx_columns repeat columns: \['year'\]"),
        ({"presentation": {"slide_columns": []}}, r"presentation\.slide_columns\n  List should have at least 1 item"),
        ({"presentation": {"slide_columns": ["tier"]}}, r"presentation\.slide_columns needs a column besides tier"),  # dropped without tiers
        ({"presentation": {"graph_colours": "tier"}}, r"presentation\.graph_colours\n  presentation\.graph_colours tier needs the project's tiers"),
    ]
    for changes, message in refused:
        with pytest.raises(ValidationError, match=message):
            schema.ProjectSettings.model_validate(settings_data() | changes)


def test_the_existing_literature_is_an_optional_list_of_paths() -> None:
    assert schema.ProjectSettings.model_validate(settings_data()).literature == []
    paths = ["../lists/refs.bib", "/data/papers"]
    assert schema.ProjectSettings.model_validate(settings_data() | {"literature": paths}).literature == paths
    with pytest.raises(ValidationError, match=r"literature\.0"):
        schema.ProjectSettings.model_validate(settings_data() | {"literature": [" "]})


def test_the_name_of_the_aspect_list_is_unset_or_a_valid_sheet_title_and_anything_else_is_refused_naming_the_field() -> None:
    assert schema.ProjectSettings.model_validate(settings_data()).aspects_label is None
    for label in ("Kriterien", "Aspekte im Bild", "x" * 31):  # an interior space and the longest title are valid
        assert schema.ProjectSettings.model_validate(settings_data() | {"aspects_label": label}).aspects_label == label
    for bad in ("", "x" * 32, "A/B", "A:B", "[A]", "A*", "A?", "A\\B", " A", "A "):
        with pytest.raises(ValidationError, match=r"aspects_label\n  Value error, aspects_label must be 1 to 31 characters"):
            schema.ProjectSettings.model_validate(settings_data() | {"aspects_label": bad})


def test_a_cluster_short_or_a_tier_key_or_label_without_a_folder_name_is_refused_at_load() -> None:
    assert schema.TopicCluster.model_validate({"key": "c1", "label": "Größe", "short": "Größe"}).short == "Größe"
    with pytest.raises(ValidationError, match=r"short\n  Value error, '数据' has no ASCII letter or digit for a folder name"):
        schema.TopicCluster.model_validate({"key": "c1", "label": "数据", "short": "数据"})
    for field in ("key", "label"):
        tier = {"key": "K1", "label": "Core", "description": "d", "core": True} | {field: "数据"}
        with pytest.raises(ValidationError, match=rf"tiers\.0\.{field}\n  Value error, '数据' has no ASCII letter or digit"):
            schema.ProjectSettings.model_validate(settings_data() | {"tiers": [tier]})


def test_a_keyword_group_stands_among_the_keywords_unless_it_asks_for_a_menu() -> None:
    assert not schema.KeywordGroup.model_validate({"group": "Region", "terms": ["north"]}).menu
    assert schema.KeywordGroup.model_validate({"group": "Region", "terms": ["north"], "menu": True}).menu
    with pytest.raises(ValidationError, match="menu"):
        schema.KeywordGroup.model_validate({"group": "Region", "menu": "yes"})


def test_an_implementation_that_still_holds_a_physics_field_is_refused_as_an_unknown_field() -> None:
    assert schema.Work.model_validate(with_value(work_data, ("implementations", 0, "aspects"), ["A1"])).implementations[0].aspects == ["A1"]
    for name in ("physics", "transfer_physics"):
        with pytest.raises(ValidationError, match=rf"implementations\.0\.{name}\n  Extra inputs are not permitted"):
            schema.Work.model_validate(with_value(work_data, ("implementations", 0, name), ["P1"]))


@pytest.mark.parametrize(
    ("list_name", "prefix", "item", "other_prefix"),
    [
        ("relations", "r", {"role": "cites", "target": "t", "detail": "d", "citing": locator_data()}, "e1"),
        ("application_evidence", "e", {"role": "r", "description": "d"}, "r1"),
    ],
)
def test_work_list_ids_follow_their_pattern_and_are_unique(list_name: str, prefix: str, item: dict[str, Any], other_prefix: str) -> None:
    first = item | {"id": f"{prefix}1"}
    assert schema.Work.model_validate(work_data() | {list_name: [first, item | {"id": f"{prefix}{'9' * 9}"}]})
    for bad in (f"{prefix}0", other_prefix, f"{prefix}1{'0' * 9}"):  # the number has at most nine digits
        with pytest.raises(ValidationError, match=rf"{list_name}\.0\.id"):
            schema.Work.model_validate(work_data() | {list_name: [item | {"id": bad}]})
    with pytest.raises(ValidationError) as caught:
        schema.Work.model_validate(work_data() | {list_name: [first, first, first]})
    assert [error["loc"] for error in caught.value.errors()] == [(list_name, 1, "id"), (list_name, 2, "id")]


def test_resource_work_link_ids_follow_their_pattern_and_are_unique() -> None:
    link = {"id": "l1", "work": "w", "role": "uses", "reason": "", "locator": locator_data()}
    assert schema.Resource.model_validate(resource_data() | {"work_links": [link, link | {"id": f"l{'9' * 9}"}]})
    for bad in ("l0", "r1", f"l1{'0' * 9}"):
        with pytest.raises(ValidationError, match=r"work_links\.0\.id"):
            schema.Resource.model_validate(resource_data() | {"work_links": [link | {"id": bad}]})
    with pytest.raises(ValidationError) as caught:
        schema.Resource.model_validate(resource_data() | {"work_links": [link, link]})
    assert [error["loc"] for error in caught.value.errors()] == [("work_links", 1, "id")]


def test_supporting_quotes_of_a_matrix_cell_need_a_held_cell() -> None:
    supporting = {"mass": [locator_data()]}
    assert schema.Work.model_validate(with_value(work_data, ("matrix", "supporting"), supporting)).matrix.supporting["mass"]
    with pytest.raises(ValidationError) as caught:
        schema.Work.model_validate(with_value(work_data, ("matrix", "supporting"), supporting | {"volume": [], "energy": []}))
    assert [error["loc"] for error in caught.value.errors()] == [("matrix", "supporting", "volume"), ("matrix", "supporting", "energy")]


def check_data(field: str) -> dict[str, Any]:
    binding = {"pdf_sha256": "a" * 64, "pages_sha256": "b" * 64, "extractor": "text-range/1"}
    return {"field": field, "outcome": "confirmed", "digest": "c" * 64, "evidence": binding, "worker": "w", "checker": "c", "run": "run1"}


def test_checks_must_resolve_and_name_each_path_once() -> None:
    checks = [check_data("relations[r1]"), check_data("implementations")]
    assert len(schema.Work.model_validate(work_data() | {"checks": checks}).checks) == 2
    with pytest.raises(ValidationError) as caught:
        schema.Work.model_validate(work_data() | {"checks": [*checks, check_data("relations[r2]"), check_data("implementations")]})
    assert [error["loc"] for error in caught.value.errors()] == [("checks", 2, "field"), ("checks", 3, "field")]
    with pytest.raises(ValidationError, match="does not resolve"):
        schema.Resource.model_validate(resource_data() | {"checks": [check_data("work_links[l1]")]})
    with pytest.raises(ValidationError, match="listed before"):
        schema.Resource.model_validate(resource_data() | {"checks": [check_data("description"), check_data("description")]})


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        (("field",), "relations[]"),
        (("outcome",), "rejected"),
        (("digest",), "C" * 64),
        (("evidence", "pdf_sha256"), "a" * 63),
        (("evidence", "pages_sha256"), "b" * 65),
        (("evidence", "extractor"), ""),
    ],
)
def test_a_check_needs_a_known_outcome_lowercase_sha256_digests_and_an_extractor(path: tuple[str, ...], bad: str) -> None:
    with pytest.raises(ValidationError):
        schema.Check.model_validate(with_value(lambda: check_data("relations"), path, bad))


IMAGES = {"pdf_sha256": "a" * 64, "pages": [1, 2], "images_sha256": "d" * 64, "render": "png/1 test"}


@pytest.mark.parametrize(
    ("pages", "valid"),
    [([1], True), ([1, 2], True), ([], False), ([0], False), ([2, 1], False), ([1, 1], False), ([1, 2, 3], False)],
)
def test_a_check_on_page_images_binds_one_or_two_ascending_distinct_pages(pages: list[int], *, valid: bool) -> None:
    data = check_data("relations") | {"evidence": IMAGES | {"pages": pages}}
    if valid:
        assert isinstance(schema.Check.model_validate(data).evidence, schema.ImageBinding)
        return
    with pytest.raises(ValidationError):
        schema.Check.model_validate(data)


def test_a_method_short_locator_stands_beside_its_name_and_beside_every_checked_one() -> None:
    located = {"core": True, "method_short": "GNS", "method_short_locator": locator_data("verified", page=1, place="Abstract", quote="the GNS model")}
    checked = {"checks": [check_data("classification")]}
    assert schema.Work.model_validate(work_data() | checked | {"classification": located}).classification.method_short_locator is not None
    assert schema.Work.model_validate(work_data() | {"classification": {"core": True, "method_short": "GNS"}})  # legacy, unchecked
    with pytest.raises(ValidationError, match="needs its method_short"):
        schema.Classification.model_validate(located | {"method_short": None})
    with pytest.raises(ValidationError, match=r"classification\.method_short_locator\n.*needs its locator"):
        schema.Work.model_validate(work_data() | checked | {"classification": {"core": True, "method_short": "GNS"}})


@pytest.mark.parametrize(
    ("kind", "make", "field", "valid"),
    [
        (schema.Work, checked_work_data, "metadata.title", True),  # a bibliographic field of a work with its bibliography
        (schema.Work, checked_work_data, "relations[r1]", False),  # another path of that work
        (schema.Work, work_data, "metadata.title", False),  # a work without bibliography
        (schema.Resource, resource_data, "description", False),  # any path of a resource
    ],
)
def test_page_images_are_evidence_only_for_the_bibliographic_fields_of_a_work_with_its_bibliography(
    kind: type[schema.Work | schema.Resource], make: Callable[[], dict[str, Any]], field: str, *, valid: bool
) -> None:
    data = make() | {"checks": [check_data(field) | {"evidence": IMAGES}]}
    if valid:
        assert isinstance(kind.model_validate(data).checks[0].evidence, schema.ImageBinding)
        return
    with pytest.raises(ValidationError, match=r"checks\.0\.evidence") as caught:
        kind.model_validate(data)
    assert repr(field) in str(caught.value)  # the path named


CHECKED_BY_CODE = """\
key: 2020_Alpha_Network
legacy_id: W1
metadata:
  title: T
  citation_label: Alpha (2020)
  authors:
    - Ada Alpha
  year: 2020
  pdf:
    name: 2020_Alpha_Network.pdf
  bibliography:
    version: published
    names:
      - family: Alpha
        given: Ada
    title:
      page: 1
      place: Title page
      quote: T
      status: verified
      source:
        artifact: pdf
        ref: 2020_Alpha_Network.pdf
    byline:
      page: 1
      place: Title page
      quote: Ada Alpha
      status: verified
      source:
        artifact: pdf
        ref: 2020_Alpha_Network.pdf
    year:
      page: 1
      place: Title page
      quote: '2020'
      status: verified
      source:
        artifact: pdf
        ref: 2020_Alpha_Network.pdf
classification:
  core: true
display:
  title: T
matrix:
  cells:
    mass: null
checks:
  - field: metadata.title
    outcome: confirmed
    digest: cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc
    evidence:
      pdf_sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
      pages_sha256: bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
      extractor: text-range/1
    worker: w
    checker: c
    arbiter: a
    run: run1
"""  # a work whose bibliography a check on page texts binds, as the store writes it: without the fields at their default


def test_a_work_checked_on_page_texts_is_written_back_byte_for_byte(tmp_path: Path) -> None:
    work = schema.Work.model_validate(store.parse_yaml(CHECKED_BY_CODE))
    assert isinstance(work.checks[0].evidence, schema.EvidenceBinding)
    store.write_record(tmp_path / "work.yaml", work)
    assert (tmp_path / "work.yaml").read_bytes() == CHECKED_BY_CODE.encode()
    with pytest.raises(ValidationError):  # a binding of both kinds' fields is neither
        schema.Check.model_validate(check_data("relations") | {"evidence": check_data("relations")["evidence"] | {"pages": [1]}})


def test_publication_data_is_optional_and_names_its_providers_crossref_first(tmp_path: Path) -> None:
    publication = {"providers": ["crossref", "openalex"], "type": "journal-article", "container": "J. Flow", "pages": "7"}
    work = schema.Work.model_validate(with_value(work_data, ("metadata", "publication"), publication))
    store.write_record(tmp_path / "work.yaml", work)
    assert schema.Work.model_validate(store.read_yaml(tmp_path / "work.yaml")) == work
    for providers in (["openalex", "crossref"], [], ["crossref", "crossref"]):
        with pytest.raises(ValidationError, match="providers"):
            schema.Publication.model_validate(publication | {"providers": providers})
    with pytest.raises(ValidationError):  # numbering is a string, as the providers give it
        schema.Publication.model_validate(publication | {"volume": 12})


def test_audit_entries_are_history_that_need_not_resolve() -> None:
    entry = {
        "run": "run1",
        "field": "relations[r7].detail",
        "action": "removed",
        "previous": {"detail": "gone"},
        "readings": [alternative_data("relations[r7].detail", "x")],
        "reason": "not in the paper",
        "decided_by": "arbiter",
    }
    assert schema.Work.model_validate(work_data() | {"audit": [entry]}).audit[0].readings[0].field == "relations[r7].detail"
    for bad in ({"action": "kept"}, {"field": "relations[r7].detail]"}):
        with pytest.raises(ValidationError):
            schema.Work.model_validate(work_data() | {"audit": [entry | bad]})


def test_alternative_paths_must_resolve_on_their_resource() -> None:
    assert schema.Resource.model_validate(resource_data() | {"alternatives": [alternative_data("description")]}).alternatives
    for field in ("product.price", "links[x]"):
        with pytest.raises(ValidationError, match="does not resolve"):
            schema.Resource.model_validate(resource_data() | {"alternatives": [alternative_data(field)]})


def test_work_matrix_labels_hold_a_text_per_column_key() -> None:
    labels = {"mass": "Masse des Fluids"}
    assert schema.Work.model_validate(with_value(work_data, ("matrix", "labels"), labels)).matrix.labels == labels
    with pytest.raises(ValidationError):
        schema.Work.model_validate(with_value(work_data, ("matrix", "labels"), {"mass": None}))


def test_work_matrix_locators_hold_a_complete_locator_per_column_key() -> None:
    located = locator_data("verified", page=2, place="Table 1", quote="q")
    work = schema.Work.model_validate(with_value(work_data, ("matrix", "locators"), {"mass": located}))
    assert work.matrix.locators["mass"].page == 2
    with pytest.raises(ValidationError, match="needs page"):
        schema.Work.model_validate(with_value(work_data, ("matrix", "locators"), {"mass": locator_data("verified")}))


def matrix_data(**changes: object) -> dict[str, Any]:
    return {
        "key": "criteria",
        "label": "Criteria",
        "columns": [{"key": "mass", "label": "Mass"}],
        "codes": [{"code": "R", "meaning": "r"}, {"code": "?", "meaning": "n"}],
    } | changes


def test_matrix_accepts_a_code_list_and_refuses_unusable_codes_and_column_keys() -> None:
    assert len(schema.MatrixSpec.model_validate(matrix_data()).codes) == 2
    unusable = [{"code": "B+M", "meaning": "x"}], [{"code": "", "meaning": "x"}]
    for bad in (*(matrix_data(codes=codes) for codes in unusable), matrix_data(columns=[{"key": "RGB", "label": "RGB"}])):
        with pytest.raises(ValidationError):
            schema.MatrixSpec.model_validate(bad)


def test_a_colour_holds_a_light_and_a_dark_hex_value_and_a_matrix_code_may_carry_one() -> None:
    colour = {"light": "#176356", "dark": "#77D6bd"}
    assert schema.Colour.model_validate(colour).dark == "#77D6bd"  # either case
    coded = [{"code": "R", "meaning": "r", "colour": colour}, {"code": "?", "meaning": "n"}]
    codes = schema.MatrixSpec.model_validate(matrix_data(codes=coded)).codes
    assert (codes[0].colour, codes[1].colour) == (schema.Colour(**colour), None)
    for bad in ({"light": "#176356"}, {**colour, "dark": "77d6bd"}):  # a missing key, a value off the pattern
        with pytest.raises(ValidationError):
            schema.Colour.model_validate(bad)
        with pytest.raises(ValidationError, match=r"codes\.0\.colour"):
            schema.MatrixSpec.model_validate(matrix_data(codes=[{"code": "R", "meaning": "r", "colour": bad}]))


def test_edge_type_weights_need_exactly_the_eight_keys_in_range() -> None:
    assert schema.EdgeTypeWeights.model_validate({**WEIGHTS, "cites": 0.001, "refers": 1000}).refers == 1000.0
    for bad in (
        {key: value for key, value in WEIGHTS.items() if key != "block"},
        {**WEIGHTS, "adopts": 2},
        {**WEIGHTS, "cites": 0.0005},
        {**WEIGHTS, "cites": 1000.5},
        {**WEIGHTS, "cites": True},
    ):
        with pytest.raises(ValidationError):
            schema.EdgeTypeWeights.model_validate(bad)


def test_roles_map_to_weight_keys() -> None:
    weight_keys = set(schema.EdgeTypeWeights.model_fields)
    assert set(schema.RELATION_WEIGHT_KEY) == set(get_args(schema.RelationRole))
    assert set(schema.RESOURCE_LINK_WEIGHT_KEY) == set(get_args(schema.ResourceLinkRole))
    assert set(schema.RELATION_WEIGHT_KEY.values()) | set(schema.RESOURCE_LINK_WEIGHT_KEY.values()) <= weight_keys
    assert (schema.RELATION_WEIGHT_KEY["adopts"], schema.RELATION_WEIGHT_KEY["uses_block"]) == ("extends", "block")
    assert {role: key for role, key in schema.RESOURCE_LINK_WEIGHT_KEY.items() if key == "describes"} == {"describes": "describes"}
    assert set(schema.RESOURCE_LINK_WEIGHT_KEY.values()) == {"describes", "refers"}
