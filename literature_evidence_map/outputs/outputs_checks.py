"""The rules by which the outputs mark what the code could not confirm as `unverified` and leave out excluded records.

Responsibilities:
  - Decide which works and resources an output shows (`shown_project`): all but those the project's exclusions name, with
    every relation, resource link and hierarchy evidence that names an excluded work removed; the graph projection,
    the workbook, the deck and `status` each start from it
  - Give the status of an item of a work or resource (`item_status`): `verified` when it needs no quote or when it has a
    primary locator with a quote and every primary locator is `verified` or `verified_normalized`, `missing` when it
    needs a quote and no primary locator holds one, `unverified` otherwise
  - Decide whether a work's bibliography was found in OpenAlex or Crossref (`bibliography_found`), the one rule by which
    an output shows a title unmarked
  - Name the statements a work's slide stores (`slide_statements`, each by its item path `slide.<name>`), which the deck
    marks by `item_status` and the check report counts and draws like every other statement
  - Name the words every output shows for these states (`STATUS_LABELS`, `BIBLIOGRAPHY_LABELS`)

Design principles:
  - Only the stored locator statuses decide (the `store` command sets them when a quote stands in the
    PDF text); stored checks, alternatives, audit entries and evidence bindings are not read, nor is any PDF
  - The bibliography follows its identification alone (`metadata.identified_from`), so its four fields have no item
    status; the classification has none either, as the agent's classification is trusted

This module does NOT:
  - Verify quotes, set a locator status, write records, change a loaded project or render an output

"""

import dataclasses
from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal

from literature_evidence_map.project import project_checks as checks
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

Status = Literal["verified", "unverified", "missing"]
STATUS_LABELS: Mapping[str, Mapping[Status, str]] = MappingProxyType(
    {
        "de": MappingProxyType({"verified": "geprüft", "unverified": "ungeprüft", "missing": "fehlt"}),
        "en": MappingProxyType({"verified": "verified", "unverified": "unverified", "missing": "missing"}),
    },
)
# the one label of a work whose bibliography was not found in OpenAlex or Crossref
BIBLIOGRAPHY_LABELS: Mapping[str, str] = MappingProxyType(
    {"de": "nicht in OpenAlex oder Crossref gefunden", "en": "not found in OpenAlex or Crossref"},
)
_VERIFIED = frozenset({"verified", "verified_normalized"})  # the locator statuses of a quote the code found in the PDF text
_FOUND_IN = frozenset({"openalex", "crossref"})


def item_status(owner: schema.Work | schema.Resource, path: str) -> Status:
    """Return the status of the item at the path by its primary locators (module responsibilities).

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record.
    ValueError
        If the path is a bibliographic field of a work (`bibliography_found` decides those).

    """
    if not checks.quote_required(owner, path):
        return "verified"
    locators = checks.primary_locators(owner, path)
    if not any(locator.quote and locator.quote.strip() for locator in locators):
        return "missing"
    return "verified" if all(locator.status in _VERIFIED for locator in locators) else "unverified"


def bibliography_found(work: schema.Work) -> bool:
    """Return whether the work's identification names OpenAlex or Crossref, so its bibliography is shown unmarked."""
    source = work.metadata.identified_from
    return source is not None and source.artifact in _FOUND_IN


def slide_statements(work: schema.Work) -> tuple[tuple[str, schema.Statement], ...]:
    """Return the item path `slide.<name>` and the statement of every statement the work's slide stores, in field order.

    The set follows the schema: every field of `project_schema.Slide` that holds a statement, so the footnote (a plain
    text) and the figures are none, and no second list of names can fall out of step with it.
    """
    slide = work.slide
    if slide is None:
        return ()
    stored = ((name, getattr(slide, name)) for name in type(slide).model_fields)
    return tuple((f"slide.{name}", value) for name, value in stored if isinstance(value, schema.Statement))


def shown_project(project: store.Project) -> store.Project:
    """Return the project an output shows: without the excluded works and resources (`project.exclusions`) and every reference to them.

    A shown work loses its relations to an excluded work, a resource its `described_by` and work links naming one, and
    a building block's hierarchy step the implementations of one among its evidence; only a resource itself holds links
    to it, so they go with it. The project itself stays unchanged.
    """
    excluded = {exclusion.id for exclusion in project.exclusions}
    if excluded.isdisjoint({*project.works, *project.resources}):
        return project
    gone = {item.legacy_id for key, work in project.works.items() if key in excluded for item in work.implementations}
    works = {
        key: work.model_copy(update={"relations": [item for item in work.relations if item.role == "uses_block" or item.target not in excluded]})
        for key, work in project.works.items()
        if key not in excluded
    }
    resources = {
        key: resource.model_copy(
            update={
                "described_by": None if resource.described_by and resource.described_by.work in excluded else resource.described_by,
                "work_links": [link for link in resource.work_links if link.work not in excluded],
            }
        )
        for key, resource in project.resources.items()
        if key not in excluded
    }

    def kept(step: schema.HierarchyChild) -> schema.HierarchyChild:
        return step.model_copy(update={"evidence": [name for name in step.evidence if name not in gone]})

    blocks = tuple(block.model_copy(update={"hierarchy": [kept(step) for step in block.hierarchy]}) for block in project.taxonomy.building_blocks)
    taxonomy = dataclasses.replace(project.taxonomy, building_blocks=blocks)
    return dataclasses.replace(project, taxonomy=taxonomy, works=MappingProxyType(works), resources=MappingProxyType(resources))
