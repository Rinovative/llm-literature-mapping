"""Manifest of one work for the review: its scope, its items in review order with their readings, and what stays unreviewed.

Responsibilities:
  - Decide whether a work is in scope: its PDF filed with its sha256 and page texts, the work identified and the PDF
    identity check (`sources_identify.pdf_identity`) `match`, or its accepted identity evidence (`metadata.identity`)
    bound to these page texts (`sources_identify.evidenced`, the rule of the identification and the intake too), so a
    verified version link with another title is not checked by title again; otherwise name the reason
  - List the items of an in-scope work (module notes), the classification item only while it is unchecked or on
    `reclassify`, each with its current value, its readings and the quote-required
    rule of `project_checks.quote_required`, the resource-owned items that name or cite the work included; in the
    metadata pass its one bibliographic item instead
  - Offer a filed PDF with text whose work is not identified one `identity` item, and list as `not_reviewed` the
    alternatives of the work and of the resources naming it that no item covers, for an out-of-scope work also those its
    items would carry
  - Build a candidate's screening manifest (`build_screening_manifest`) with its digest (`manifest_sha256`), and name the
    one rule of a candidate awaiting its abstract (`awaiting`)

Design principles:
  - Pure: the project and the page texts come in, nothing is read or written
  - An item carries the owner's alternatives whose field is its path or starts with it plus `.` or `[` (`covers`); a
    matrix cell reads a scalar alternative at its path as its `code` and a one-key `matrix.labels` alternative of its
    column as its `label`
  - An alternative whose field is a list with proposals and whose value is one dict naming a `work` or `target` is a
    proposal item `<list>+a<i>`, i its index among the owner's alternatives
  - One constructor builds every item from its owner, path and kind (a proposal also from its alternative's index)
  - One rule names the item paths of a resource for a work (`_paths`): it gives the resource items of the work's
    manifest, what that manifest lists when the work is out of scope, and which alternatives no work's items cover
    (`not_reviewed`, which the apply's report uses as well)

This module does NOT:
  - Load page texts, check quotes, judge candidates or change records

Notes:
  Scope reasons in order: `no PDF`, `PDF not filed` (no sha256 or no page texts), `not identified`, `no_text` (also a
  garbled text layer: the identity check reads only `evidence.text.usable_pages`), `mismatch`. Page texts of another PDF
  than the record's sha256 are refused.
  Item order: `claims.<name>` for each slot of `ProjectSettings.claims`; `classification` (the whole bundle, not
  quote-required) while it is not checked against the binding of the page texts (`project_checks.is_checked`), with
  `reclassify` always, so a vocabulary change alone offers no checked work again; `matrix.scope` and `matrix.cells.<column>` for
  every configured column when the project has a matrix; `implementations[<id>]`, `relations[<id>]`,
  `application_evidence[<id>]`; per resource in key order `@<key>:described_by` and `@<key>:work_links[<id>]` naming the
  work and `@<key>:product.setup` whose locator cites the work's PDF; the work's proposals, then the resources'
  `work_links` proposals naming the work; the completeness slots `implementations`, `relations`, `application_evidence`.
  A work-owned proposal (a relation or application-evidence reading) belongs to its owner, whose pages its quote cites.
  Not reviewed: `alternatives[<i>]: <field>` for each alternative of the work no item covers; then, per resource that
  names the work (`described_by` or a work link), `@<key>:alternatives[<i>]: <field>` for each alternative that is no
  proposal and lies under none of the resource's item paths for any project work (`described_by`, every work link, a
  setup citing a PDF of a project work), since those belong to the manifest of the work they name or cite.
  Out of scope, `not_reviewed` lists all the in-scope manifest would account for: every alternative of the work, then
  the readings its resource items and resource proposals would carry, in item order, then the resource lines as above;
  so an alternative of a work or of a resource naming it is listed by the same manifests whatever their scope.
  Metadata pass (`items="metadata"`): the same scope rule; an in-scope work has the one item `metadata.bibliography`
  (kind `metadata`, quote-required for its byline) whose value is the record's title, display authors, year and citation
  label (`bibliography_item`, which the image route's outcome also names); an out-of-scope work has only the identity
  item as above; no manifest lists alternatives as not reviewed. Of the scope reasons, `IMAGE_SCOPES` (`no_text`,
  `mismatch`, both of an identified work) leave the title page to the image readers.
  Identity item: offered only for text on usable pages (`evidence.text.usable_pages`, any page, all of which its task
  shows), never for a blank or garbled text layer. Its value is the frozen input of the proposal: the record's DOI,
  title, authors and year, and from the pinned inputs (`metadata.identification`) the reason the code could not identify
  it, every offered row with its `selector` (`sources_identify.offered`) and the lookups so far without their rows.
  Screening pass: a candidate's manifest holds its id, title, abstract (unchanged) with the sha256 of its UTF-8 bytes,
  the ordered inclusion criteria with their digest and the one item `screening.decision` (owner kind `candidate`, no
  readings, no PDF); its discoveries and decisions are not part of it, so a later discovery leaves it unchanged.

"""

import hashlib
from collections.abc import Collection, Sequence

from pydantic_core import to_jsonable_python

from llm_literature_mapping import evidence
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_identify as identify

from . import review_model as model

PROPOSAL_LISTS = ("relations", "application_evidence", "work_links")
SLOTS = ("implementations", "relations", "application_evidence")
IDENTITY = "identity"  # id and path of the identity item
BIBLIOGRAPHY = "metadata.bibliography"  # id and path of the metadata item of the metadata pass
IMAGE_SCOPES = frozenset({"no_text", "mismatch"})  # the scope reasons of an identified work the image readers take (`review_stages`)
SCREENING = "screening.decision"  # id and path of a candidate's one item in the screening pass
CLASSIFICATION = "classification"  # id and path of a work's classification item in the statements pass
CELL_PREFIX = "matrix.cells."

type _Owner = schema.Work | schema.Resource


def covers(path: str, field: str) -> bool:
    """Whether a field lies at or under an item path: the alternatives an item carries and the checks its removal drops."""
    return field == path or field.startswith((f"{path}.", f"{path}["))


def proposal_target(alternative: schema.Alternative) -> str | None:
    """Return the work or target a proposal alternative names, None when the alternative is no proposal."""
    value = alternative.value
    if alternative.field not in PROPOSAL_LISTS or not isinstance(value, dict):
        return None
    named = value.get("work", value.get("target"))
    return named if isinstance(named, str) else None


def _readings(owner: _Owner, path: str) -> list[model.Reading]:
    """Return the readings of the item at the path: a cell's code and label readings, else every covered alternative."""
    column = path.removeprefix(CELL_PREFIX) if path.startswith(CELL_PREFIX) else None
    readings: list[model.Reading] = []
    for index, alternative in enumerate(owner.alternatives):
        value = alternative.value
        if column is not None and alternative.field == "matrix.labels" and isinstance(value, dict) and list(value) == [column]:
            readings.append(model.Reading(index=index, component="label", alternative=alternative))
        elif covers(path, alternative.field) and proposal_target(alternative) is None:
            readings.append(model.Reading(index=index, component="code" if column is not None else "value", alternative=alternative))
    return readings


def _current(owner: _Owner, path: str, kind: model.ItemKind) -> object:
    """Return an item's current value: a cell's code and label, a slot's ids, the identity's DOI and title, else the value at the path."""
    if kind == "cell" and isinstance(owner, schema.Work):
        column = path.removeprefix(CELL_PREFIX)
        return {"code": owner.matrix.cells.get(column), "label": owner.matrix.labels.get(column)}
    if kind == "completeness":
        return [entry.legacy_id if isinstance(entry, schema.Implementation) else entry.id for entry in getattr(owner, path)]
    if kind == "identity" and isinstance(owner, schema.Work):
        pinned = owner.metadata.identification
        rows = [{"selector": name, **row.model_dump(mode="json")} for name, row in identify.offered(owner).items()]
        lookups = [lookup.model_dump(mode="json", exclude={"candidates"}) for lookup in pinned.lookups] if pinned else []
        metadata = owner.metadata
        return {"doi": metadata.doi, "title": metadata.title, "authors": metadata.authors, "year": metadata.year} | {
            "reason": pinned.reason if pinned else None,
            "candidates": rows,
            "lookups": lookups,
        }
    return schema.resolve_field(owner, path)


def _item(owner: _Owner, path: str, kind: model.ItemKind, cites: str, proposal: int | None = None) -> model.Item:
    """Return the item at a field path of a work or resource with its value and readings; a proposal names its alternative's index."""
    is_work = isinstance(owner, schema.Work)
    name = path if proposal is None else f"{path}+a{proposal}"
    if proposal is None:
        value, readings = _current(owner, path, kind), [] if kind in {"completeness", "identity"} else _readings(owner, path)
    else:
        alternative = owner.alternatives[proposal]
        value, readings = alternative.value, [model.Reading(index=proposal, component="value", alternative=alternative)]
    return model.Item(
        id=name if is_work else f"@{owner.key}:{name}",
        owner_kind="work" if is_work else "resource",
        owner=owner.key,
        path=path,
        kind=kind,
        value=to_jsonable_python(value),
        readings=readings,
        quote_required=kind == "proposal" or (kind != "identity" and checks.quote_required(owner, path)),
        cites=cites,
    )


def _proposals(owner: _Owner, key: str, *, own: bool) -> list[model.Item]:
    """Return the proposal items of an owner: every proposal of a work (own), of a resource only those naming the work."""
    return [
        _item(owner, alternative.field, "proposal", key, index)
        for index, alternative in enumerate(owner.alternatives)
        if (named := proposal_target(alternative)) is not None and (own or named == key)
    ]


def _paths(resource: schema.Resource, work: schema.Work) -> list[tuple[str, model.ItemKind]]:
    """Return the item paths of a resource that name the work or cite its PDF, each with its item kind."""
    paths: list[tuple[str, model.ItemKind]] = []
    if resource.described_by is not None and resource.described_by.work == work.key:
        paths.append(("described_by", "described_by"))
    paths.extend((f"work_links[{link.id}]", "resource_link") for link in resource.work_links if link.work == work.key)
    setup = resource.product.setup if resource.product is not None else None
    if setup is not None and checks.cites_pdf(setup.locator, work):
        paths.append(("product.setup", "setup"))
    return paths


def _names(resource: schema.Resource, work: schema.Work) -> bool:
    """Whether the resource names the work, as its describing work or in a work link, not only by a setup citing its PDF."""
    return any(kind != "setup" for _, kind in _paths(resource, work))


def _line(index: int, alternative: schema.Alternative, resource: str | None = None) -> str:
    """Return the `not_reviewed` line of an alternative of the work, or of the resource with that key."""
    return f"{'' if resource is None else f'@{resource}:'}alternatives[{index}]: {alternative.field}"


def not_reviewed(resource: schema.Resource, works: Collection[schema.Work]) -> list[str]:
    """Return the alternatives of a resource that no item of any work covers (module notes), qualified by the resource key."""
    paths = [path for work in works for path, _ in _paths(resource, work)]
    return [
        _line(index, entry, resource.key)
        for index, entry in enumerate(resource.alternatives)
        if proposal_target(entry) is None and not any(covers(path, entry.field) for path in paths)
    ]


def _scope(work: schema.Work, texts: evidence.text.PageTexts | None) -> str | None:
    """Return why the work is out of scope, None when it is in scope (module notes)."""
    pdf = work.metadata.pdf
    if pdf is None:
        return "no PDF"
    if pdf.sha256 is None or texts is None:
        return "PDF not filed"
    if texts.sha256 != pdf.sha256:
        msg = f"work {work.key}: page texts of PDF {texts.sha256}, the record names {pdf.sha256}"
        raise ValueError(msg)
    if work.metadata.identified_from is None:
        return "not identified"
    status = identify.pdf_identity(work, evidence.text.usable_pages(texts)).status
    # an accepted proposal's PDF evidence on these page texts stands for the title check
    return None if status == "match" or identify.evidenced(work, work.metadata.identified_from, checks.binding(texts)) else status


def _has_text(pages: Sequence[str]) -> bool:
    """Return whether any of the pages (usable ones, `evidence.text.usable_pages`) holds more than whitespace."""
    return any(page.strip() for page in pages)


def bibliography_item(work: schema.Work) -> model.Item:
    """Return the metadata item of a work: its four bibliographic fields, decided as one bundle with a byline quote."""
    value = to_jsonable_python({name: getattr(work.metadata, name) for name in ("title", "authors", "year", "citation_label")})
    return model.Item(
        id=BIBLIOGRAPHY, owner_kind="work", owner=work.key, path=BIBLIOGRAPHY, kind="metadata", value=value, quote_required=True, cites=work.key
    )


def build_manifest(
    project: store.Project, key: str, texts: evidence.text.PageTexts | None, items: model.ItemMode = "statements", *, reclassify: bool = False
) -> model.WorkManifest:
    """Return the manifest of one work.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    key : str
        Key of the work.
    texts : evidence.text.PageTexts | None
        Page texts of the work's filed PDF; None when the PDF is not filed.
    items : model.ItemMode
        What the run reviews: the statement items (module notes), or in the metadata pass one `metadata.bibliography`
        item per work in scope, the scope and the identity item alike, and no alternative listed as not reviewed.
    reclassify : bool
        Offer the `classification` item of an in-scope work in the statements pass also while its classification is
        checked against the binding of its page texts (`--reclassify`); without it only while it is not.

    Returns
    -------
    model.WorkManifest
        The items in review order with the alternatives of the work and of the resources naming it that no item covers,
        or the reason the work is out of scope with what its items would carry as not reviewed (and the `identity` item
        when it is not identified and its PDF has text).

    Raises
    ------
    ValueError
        If the key names no work, or the page texts belong to another PDF than the record's sha256.

    """
    if key not in project.works:
        msg = f"{key!r} is no work of the project"
        raise ValueError(msg)
    work = project.works[key]
    reason = _scope(work, texts)
    usable = () if texts is None else evidence.text.usable_pages(texts)  # a blank or garbled text layer shows no text
    identity = [_item(work, IDENTITY, "identity", key)] if reason == "not identified" and _has_text(usable) else []
    if items == "metadata":
        return model.WorkManifest(key=key, in_scope=reason is None, reason=reason, items=[bibliography_item(work)] if reason is None else identity)
    resources = project.resources.values()
    linked = [_item(resource, path, kind, key) for resource in resources for path, kind in _paths(resource, work)]
    proposed = [item for resource in resources for item in _proposals(resource, key, own=False)]
    unlinked = [line for resource in resources if _names(resource, work) for line in not_reviewed(resource, project.works.values())]
    if reason is not None:
        lines = [_line(index, entry) for index, entry in enumerate(work.alternatives)]
        lines += [_line(reading.index, reading.alternative, item.owner) for item in linked + proposed for reading in item.readings]
        return model.WorkManifest(key=key, in_scope=False, reason=reason, items=identity, not_reviewed=lines + unlinked)
    settings = project.settings
    found = [_item(work, f"claims.{name}", "statement", key) for name in settings.claims]
    if texts is not None and (reclassify or not checks.is_checked(work, CLASSIFICATION, checks.binding(texts))):
        found.append(_item(work, CLASSIFICATION, "classification", key))
    if settings.matrix is not None:
        found.append(_item(work, "matrix.scope", "statement", key))
        found += [_item(work, f"{CELL_PREFIX}{column.key}", "cell", key) for column in settings.matrix.columns]
    found += [_item(work, f"implementations[{entry.legacy_id}]", "implementation", key) for entry in work.implementations]
    found += [_item(work, f"relations[{entry.id}]", "relation", key) for entry in work.relations]
    found += [_item(work, f"application_evidence[{entry.id}]", "evidence", key) for entry in work.application_evidence]
    found += [*linked, *_proposals(work, key, own=True), *proposed]
    found += [_item(work, slot, "completeness", key) for slot in SLOTS]
    covered = {reading.index for item in found if item.owner_kind == "work" for reading in item.readings}
    uncovered = [_line(index, entry) for index, entry in enumerate(work.alternatives) if index not in covered]
    return model.WorkManifest(key=key, in_scope=True, items=found, not_reviewed=uncovered + unlinked)


def awaiting(candidate: schema.Candidate) -> bool:
    """Whether a candidate awaits its abstract (null, empty or whitespace only), so the screening pass gives it no unit."""
    return not (candidate.abstract or "").strip()


def build_screening_manifest(candidate: schema.Candidate, settings: schema.ProjectSettings) -> model.ScreeningManifest:
    """Return the frozen input of a candidate in the screening pass: title and abstract exactly as recorded, the criteria and its one item.

    Raises
    ------
    ValueError
        If the candidate awaits its abstract (`awaiting`) or the project has no inclusion criterion.

    """
    if awaiting(candidate) or candidate.abstract is None or not settings.inclusion_criteria:
        msg = f"candidate {candidate.id}: screening needs its abstract and at least one inclusion criterion"
        raise ValueError(msg)
    key = candidate.id
    item = model.Item(id=SCREENING, owner_kind="candidate", owner=key, path=SCREENING, kind="screening", value=None, quote_required=True, cites=key)
    return model.ScreeningManifest(
        key=key,
        title=candidate.title,
        abstract=candidate.abstract,
        abstract_sha256=hashlib.sha256(candidate.abstract.encode("utf-8")).hexdigest(),
        criteria=list(settings.inclusion_criteria),
        criteria_sha256=candidates.criteria_sha256(settings),
        items=[item],
    )


def manifest_sha256(manifest: model.ScreeningManifest) -> str:
    """Return the sha256 of a screening manifest's canonical JSON, the digest a screening plan pins per unit."""
    return hashlib.sha256(model.canonical_json(manifest).encode("utf-8")).hexdigest()
