"""The one gate of every review candidate and the materialization every stage and the apply share.

Responsibilities:
  - Apply a candidate to its owner record (`materialize`): the value, the locators built from its accepted quotes and
    the cleanup together, returning the new record and the audit entries it implies
  - Judge a candidate (`gate`): its form against the item, the vocabulary, the references and the endpoint ownership of
    relations, its quotes by destination and cardinality, the materialized owner against the schema and its selected
    readings against the effective value; return `Gated` or `Refused` with every reason
  - Give an item's value after a candidate (`result`): the value a gated candidate carries and the apply compares its
    applied value with

Design principles:
  - Pure: the project and the page texts by work key come in, nothing is read or written; a gated candidate carries the
    binding of the cited work's page texts (`project_checks.binding`), never one passed in
  - A quote counts only as `verified` or `verified_normalized` (`extraction_inputs.quote_locator`) on the page texts of
    the PDF the record of the work it cites names (same sha256); a quote-required item without an accepted primary
    quote, a refused quote or a surplus quote refuses the candidate, and so do missing page texts of the cited work
  - Every kept, corrected or added item gets its locators from the candidate's quotes, never from the record; a kept
    `cited` locator is located again by its own quote, page and place on the target's PDF
  - Only the closed vocabularies the store validates are judged, on the candidate's value: matrix codes combined with
    `+`, physics, transfer physics and assignment blocks; a kept value is store-validated, an implementation's question
    and families are free text
  - Ids are not final here: an addition takes the given id, else a provisional one (`project_ids` for a list, the owner
    key and the proposal id for an implementation); the apply allocates the final ids

This module does NOT:
  - Build manifests, write checks, allocate final ids, compose several items or write records
  - Check a proposed DOI: the identification's own gate and PDF check judge it on its next run

Notes:
  Quote destinations: a statement or setup takes its primary quote and any supporting ones; a cell with a positive code
  likewise into `matrix.locators` and `matrix.supporting`, a `?` or en-dash cell and an empty statement or cell kept
  take none but a `search`; an implementation's quotes go to `how`, its transfer takes exactly one `premise`; a relation
  takes exactly one `citing` quote and an optional `cited` quote on the target's pages; evidence takes one or more;
  described_by and a resource-work link exactly one. An identity proposal takes exactly one quote starting on page 1,
  and its proposed title must itself be accepted as a quote on page 1 (at the place of that quote).
  A relation's kept `cited` locator is cleared (audit `corrected`) when the target changes, when it lacks a quote, page
  or place, or when that quote is not accepted there; otherwise the fresh locator, citing the target's PDF, replaces it.
  Audit entries of `materialize`: `corrected` with the previous value (a cell's previous value is its code, label,
  locator and supporting quotes; any other item's the whole previous object), also on a `keep` whose materialized value
  differs (evidence replaced); `removed` with the removed value; `corrected` of a cleared `cited`; and one
  `alternative_resolved` with every alternative the item covers. A removal drops the checks of its path and below, and
  a reviewed cell is always written into `matrix.cells`, null when empty, so its path resolves.

"""

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python

from src import evidence
from src.extraction import extraction_inputs as inputs
from src.project import project_checks as checks
from src.project import project_ids
from src.project import project_schema as schema
from src.project import project_store as store

from . import review_manifest
from . import review_model as model

_VERIFIED = frozenset({"verified", "verified_normalized"})
_FILLED = frozenset({"keep", "correct", "add", "remove"})
_EXISTING = frozenset({"keep", "correct", "remove"})
_ACTIONS: Mapping[str, frozenset[str]] = {
    "statement": _FILLED,
    "setup": _EXISTING - {"remove"},
    "cell": frozenset({"keep", "correct", "add"}),
    "implementation": _EXISTING,
    "relation": _EXISTING,
    "evidence": _EXISTING,
    "resource_link": _EXISTING,
    "described_by": _EXISTING,
    "proposal": frozenset({"add", "reject"}),
    "completeness": frozenset({"keep", "add"}),
    "identity": frozenset({"propose_identity", "reject"}),
}

type _Data = dict[str, Any]
type _Owner = schema.Work | schema.Resource


class _RefusalError(ValueError):
    """A candidate that cannot be applied, with every reason."""

    def __init__(self, reasons: Sequence[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = list(reasons)


def _filed(project: store.Project, texts: Mapping[str, evidence.text.PageTexts], work: str) -> tuple[evidence.text.PageTexts, str] | str:
    """Return the page texts of the work's filed PDF with the PDF's name, or why there are none: not given, or another PDF's."""
    record, found = project.works.get(work), texts.get(work)
    pdf = record.metadata.pdf if record is not None else None
    if found is None or pdf is None:
        return f"no page texts of a filed PDF of {work!r}"
    if found.sha256 != pdf.sha256:
        return f"the page texts given for {work!r} are of PDF {found.sha256}, its record names {pdf.sha256}"
    return found, pdf.name


class _Quotes:
    """The candidate's quotes turned into locator data on the pages of the works they cite, collecting every refusal."""

    def __init__(self, project: store.Project, texts: Mapping[str, evidence.text.PageTexts], candidate: model.Candidate, cites: str) -> None:
        self.project, self.texts, self.candidate, self.cites = project, texts, candidate, cites
        self.reasons: list[str] = []
        self.used: set[str] = set()

    def located(self, quote: model.Quote, work: str) -> tuple[_Data | None, str]:
        """Return the locator data of the quote on the pages of the work's filed PDF, or None and why it is not accepted."""
        filed = _filed(self.project, self.texts, work)
        if isinstance(filed, str):
            return None, filed
        try:
            check, locator = inputs.quote_locator(quote.quote, quote.page, quote.place, filed[0].pages, filed[1])
        except ValueError as error:  # the stated page lies outside the PDF
            return None, str(error)
        if locator is None or locator.status not in _VERIFIED:
            return None, f"quote not accepted, {check.status}: {check.reason}"
        return locator.model_dump(mode="json"), ""

    def locate(self, quote: model.Quote, work: str, what: str) -> _Data | None:
        located, reason = self.located(quote, work)
        if located is None:
            self.reasons.append(f"{what}: {reason}")
        return located

    def statement(self, what: str) -> tuple[_Data | None, list[_Data | None]]:
        """Return the primary locator and the supporting ones; a missing primary quote is refused."""
        quotes = self.candidate.quotes
        if not quotes:
            self.reasons.append(f"{what}: no primary quote")
            return None, []
        return self.locate(quotes[0], self.cites, what), [self.locate(quote, self.cites, what) for quote in quotes[1:]]

    def one(self, what: str) -> _Data | None:
        quotes = self.candidate.quotes
        if len(quotes) != 1:
            self.reasons.append(f"{what}: exactly one quote, {len(quotes)} given" + (" (surplus)" if quotes else ""))
            return None
        return self.locate(quotes[0], self.cites, what)

    def many(self, what: str) -> list[_Data | None]:
        if not self.candidate.quotes:
            self.reasons.append(f"{what}: no quote")
        return [self.locate(quote, self.cites, what) for quote in self.candidate.quotes]

    def none(self, what: str, *, search: bool = False) -> None:
        """Refuse any quote; with `search`, require the note of what was searched."""
        if self.candidate.quotes:
            self.reasons.append(f"{what}: surplus quotes, none belongs here")
        if search and self.candidate.search is None:
            self.reasons.append(f"{what}: an absence needs search, what was searched")

    def cited(self, target: str, what: str) -> _Data | None:
        """Return the locator of the `cited` quote on the target's pages, None without one; a target without PDF refuses it."""
        self.used.add("cited")
        return None if self.candidate.cited is None else self.locate(self.candidate.cited, target, what)

    def premise(self, what: str) -> _Data | None:
        self.used.add("premise")
        if self.candidate.premise is None:
            self.reasons.append(f"{what}: a transfer needs exactly one premise quote")
            return None
        return self.locate(self.candidate.premise, self.cites, what)

    def finish(self) -> None:
        """Refuse a `cited` or `premise` quote no destination took."""
        given = {"cited": self.candidate.cited, "premise": self.candidate.premise}
        self.reasons += [f"surplus {name} quote" for name, quote in given.items() if quote is not None and name not in self.used]


def _kind(item: model.Item, candidate: model.Candidate) -> str:
    """Return the value-model key of the candidate: the list name of an addition, else the item kind."""
    return item.path if item.kind in {"proposal", "completeness"} and candidate.action == "add" else item.kind


def _value(item: model.Item, candidate: model.Candidate) -> BaseModel | None:
    """Return the candidate's value validated by its kind's model, None for an action without value."""
    if candidate.action not in {"correct", "add", "propose_identity"}:
        if candidate.value is not None:
            raise _RefusalError([f"action {candidate.action} carries no value"])
        return None
    try:
        return model.VALUE_MODELS[_kind(item, candidate)].model_validate(candidate.value)
    except ValidationError as error:
        raise _RefusalError([f"value {_location(entry)}{entry['msg']}" for entry in error.errors(include_url=False)]) from error


def _location(entry: Mapping[str, Any]) -> str:
    loc = ".".join(str(part) for part in entry["loc"])
    return f"{loc}: " if loc else ""


def _select(data: _Data, path: str) -> tuple[list[_Data], int]:
    """Return the list and the index of the item a `<list>[<id>]` path selects."""
    name, _, selector = path.removesuffix("]").partition("[")
    entries: list[_Data] = data[name]
    key = "legacy_id" if name == "implementations" else "id"
    return entries, next(index for index, entry in enumerate(entries) if entry[key] == selector)


def _parent(data: _Data, path: str) -> tuple[_Data, str]:
    """Return the mapping that holds the last segment of a dotted path without selectors, and that segment."""
    *parents, name = path.split(".")
    node = data
    for segment in parents:
        node = node[segment]
    return node, name


def _cell_value(matrix: _Data, column: str) -> _Data:
    """Return the cell of a column with its evidence: code, label, primary locator and supporting quotes."""
    return {
        "code": matrix["cells"].get(column),
        "label": matrix["labels"].get(column),
        "locator": matrix["locators"].get(column),
        "supporting": matrix["supporting"].get(column, []),
    }


def _at(data: _Data, item: model.Item) -> object:
    """Return the item's value in the record data: a cell with its evidence, a list entry or the value at a dotted path."""
    if item.kind == "cell":
        return _cell_value(data["matrix"], item.path.removeprefix(review_manifest.CELL_PREFIX))
    if item.path.endswith("]"):
        entries, index = _select(data, item.path)
        return entries[index]
    parent, name = _parent(data, item.path)
    return parent[name]


def _state(item: model.Item, action: str, filled: object) -> None:
    if action in {"correct", "remove"} and not filled:
        raise _RefusalError([f"{item.id} is empty: {action} needs a value to change, add fills it"])
    if action == "add" and filled:
        raise _RefusalError([f"{item.id} holds a value: add fills only an empty item, correct changes it"])


def _statement(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    parent, name = _parent(data, item.path)
    previous = parent[name]
    _state(item, candidate.action, previous)
    if candidate.action == "remove" or (candidate.action == "keep" and previous is None):
        parent[name] = None
        quotes.none(item.id, search=candidate.action == "keep")
        return previous
    locator, supporting = quotes.statement(item.id)
    parent[name] = {"text": previous["text"] if candidate.action == "keep" else value["text"], "locator": locator, "supporting": supporting}
    return previous


def _cell(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    column, matrix = item.path.removeprefix(review_manifest.CELL_PREFIX), data["matrix"]
    previous = _cell_value(matrix, column)
    _state(item, candidate.action, previous["code"])
    code, label = (previous["code"], previous["label"]) if candidate.action == "keep" else (value["code"], value.get("label"))
    for name in ("labels", "locators", "supporting"):
        matrix[name].pop(column, None)
    matrix["cells"][column] = code  # null when empty: a reviewed cell's path always resolves for its check
    if label:
        matrix["labels"][column] = label
    if code and not set(code.split("+")) <= checks.NO_EVIDENCE_CODES:
        matrix["locators"][column], supporting = quotes.statement(item.id)
        if supporting:
            matrix["supporting"][column] = supporting
    else:
        quotes.none(item.id, search=True)
    return previous


def _implementation_entry(legacy_id: str, fields: _Data, quotes: _Quotes, what: str) -> _Data:
    how, transfer = fields.pop("how"), fields.pop("transfer")
    locator, supporting = quotes.statement(f"{what}.how")
    premise = quotes.premise(f"{what}.transfer") if transfer is not None else None
    stated = None if transfer is None else {"text": transfer, "locator": premise, "supporting": []}
    return {**fields, "legacy_id": legacy_id, "how": {"text": how, "locator": locator, "supporting": supporting}, "transfer": stated}


def _relocated(quotes: _Quotes, previous: _Data, target: str) -> tuple[_Data | None, str]:
    """Return a kept `cited` locator located again by its quote, page and place on the unchanged target's PDF, or None and why it is cleared."""
    if target != previous["target"]:
        return None, "cited quote cleared: the target changed"
    try:
        quote = model.Quote.model_validate({name: previous["cited"][name] for name in ("page", "place", "quote")})
    except ValidationError:
        return None, "cited quote cleared: it lacks a quote, page or place"
    located, reason = quotes.located(quote, target)
    return located, "" if located is not None else f"cited quote cleared: {reason}"


def _listed(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> tuple[object, list[tuple[str, object, str]]]:
    """Apply a candidate to an implementation, relation, evidence or resource-work link; return the previous value and cleared fields."""
    entries, index = _select(data, item.path)
    previous = entries[index]
    if candidate.action == "remove":
        del entries[index]
        quotes.none(item.id)
        return previous, []
    entry = dict(previous)
    cleared: list[tuple[str, object, str]] = []
    if item.kind == "implementation":
        fields = {**{name: previous[name] for name in model.ImplementationValue.model_fields}, "how": previous["how"]["text"]}
        fields["transfer"] = previous["transfer"]["text"] if previous["transfer"] else None
        entry = _implementation_entry(previous["legacy_id"], value or fields, quotes, item.id)
    else:
        entry |= value or {}
        destination = {"relation": "citing", "evidence": "locators", "resource_link": "locator"}[item.kind]
        entry[destination] = quotes.many(item.id) if item.kind == "evidence" else quotes.one(item.id)
    if item.kind == "relation":
        if entry["target"] != previous["target"] and entry["legacy"]:
            entry["legacy"] = {**entry["legacy"], "from_implementation": None}  # a retarget clears its own cited endpoint
        if quotes.candidate.cited is not None:
            entry["cited"] = quotes.cited(entry["target"], f"{item.id}.cited")
        elif previous["cited"] is not None:
            entry["cited"], reason = _relocated(quotes, previous, entry["target"])
            if entry["cited"] is None:
                cleared.append((f"{item.path}.cited", previous["cited"], reason))
    entries[index] = entry
    return previous, cleared


def _described_by(data: _Data, item: model.Item, candidate: model.Candidate, value: _Data, quotes: _Quotes) -> object:
    previous = data["described_by"]
    if candidate.action == "remove":
        data["described_by"] = None
        quotes.none(item.id)
    else:
        data["described_by"] = {**previous, **(value or {}), "locator": quotes.one(item.id)}
    return previous


def _identity(value: _Data, quotes: _Quotes, what: str) -> None:
    """Judge an identity proposal: exactly one quote, starting on page 1, and the proposed title itself a quote on page 1."""
    quotes.one(what)
    if len(given := quotes.candidate.quotes) == 1:
        if given[0].page != 1:
            quotes.reasons.append(f"{what}: the quote must start on page 1, in the title block")
        quotes.locate(model.Quote(page=1, place=given[0].place, quote=value["title"]), quotes.cites, f"{what}: the proposed title")


def _add(data: _Data, item: model.Item, value: _Data, quotes: _Quotes, new_id: str | None) -> None:
    """Append the addition of a completeness slot or proposal to its list."""
    name, proposal = item.path, quotes.candidate.proposal
    if name == "implementations":
        data[name].append(_implementation_entry(new_id or f"{item.owner}-{proposal}", dict(value), quotes, f"{name}+{proposal}"))
        return
    entry = {"id": new_id or project_ids.next_id(name, project_ids.taken_ids(data, name)), **value}
    if name == "relations":
        entry |= {"citing": quotes.one(item.id), "legacy": None, "cited": quotes.cited(entry["target"], f"{item.id}.cited")}
    elif name == "application_evidence":
        entry["locators"] = quotes.many(item.id)
    else:
        entry |= {"work": item.cites, "locator": quotes.one(item.id), "origin_url": None}
    data[name].append(entry)


def materialize(  # noqa: PLR0913 - the one application of a candidate: its sources, item, owner, decision and id
    project: store.Project,
    item: model.Item,
    record: _Owner,
    candidate: model.Candidate,
    texts: Mapping[str, evidence.text.PageTexts],
    *,
    run: str,
    decided_by: str,
    new_id: str | None = None,
) -> tuple[_Owner, list[schema.AuditEntry]]:
    """Return the owner record with the candidate applied and the audit entries the change implies.

    Parameters
    ----------
    project : store.Project
        The loaded project (PDF names and sha256, relation targets).
    item : model.Item
        The manifest item the candidate answers.
    record : schema.Work | schema.Resource
        The owner record to apply it to; apply passes the record with the earlier accepted items applied.
    candidate : model.Candidate
        The candidate; its form is judged by `gate`.
    texts : Mapping[str, evidence.text.PageTexts]
        Page texts by work key: the cited work's and those of relation targets; a quote is checked only on the page
        texts of the PDF its work's record names (same sha256).
    run, decided_by : str
        The run and the role or model the audit entries name.
    new_id : str | None
        The id of an addition; None gives a provisional one.

    Returns
    -------
    tuple[schema.Work | schema.Resource, list[schema.AuditEntry]]
        The validated new record and its audit entries (module notes); the record's own audit list is unchanged.

    Raises
    ------
    ValueError
        If the candidate cannot be applied (one reason per problem: a value, a state, a quote), or the new record breaks
        the schema (pydantic's ValidationError).

    """
    data, audit = record.model_dump(mode="json"), []
    quotes = _Quotes(project, texts, candidate, item.cites)
    validated = _value(item, candidate)
    value = validated.model_dump(mode="json") if validated is not None else {}
    previous: object = None
    cleared: list[tuple[str, object, str]] = []
    action = candidate.action
    if action == "add" and item.kind in {"proposal", "completeness"}:
        _add(data, item, value, quotes, new_id)
    elif action == "propose_identity":
        _identity(value, quotes, item.id)
    elif action == "reject" or item.kind == "completeness":
        quotes.none(item.id)
    elif item.kind in {"statement", "setup"}:
        previous = _statement(data, item, candidate, value, quotes)
    elif item.kind == "cell":
        previous = _cell(data, item, candidate, value, quotes)
    elif item.kind == "described_by":
        previous = _described_by(data, item, candidate, value, quotes)
    else:
        previous, cleared = _listed(data, item, candidate, value, quotes)
    quotes.finish()
    for reading in item.readings:
        wanted = model.canonical_json(reading.alternative.model_dump(mode="json"))  # type-exact: true is not 1
        found = next((index for index, entry in enumerate(data["alternatives"]) if model.canonical_json(entry) == wanted), None)
        if found is None:
            quotes.reasons.append(f"reading {reading.index} is no longer an alternative of {item.owner}")
        else:
            del data["alternatives"][found]
    if quotes.reasons:
        raise _RefusalError(quotes.reasons)

    def entry(field: str, kind: str, reason: str, before: object = None, readings: Sequence[schema.Alternative] = ()) -> None:
        audit.append(
            schema.AuditEntry.model_validate(
                {"run": run, "field": field, "action": kind, "previous": to_jsonable_python(before), "readings": list(readings)}
                | {"reason": reason, "decided_by": decided_by},
            ),
        )

    if item.readings:
        selected = f", readings {candidate.readings} selected" if candidate.readings else ""
        entry(item.path, "alternative_resolved", f"{action} of {item.id}{selected}", readings=[reading.alternative for reading in item.readings])
    if action == "correct":
        entry(item.path, "corrected", f"corrected by the review of {item.id}", previous)
    elif action == "keep" and item.kind != "completeness" and model.canonical_json(previous) != model.canonical_json(_at(data, item)):
        entry(item.path, "corrected", f"evidence replaced by the review of {item.id}", previous)
    if action == "remove":
        entry(item.path, "removed", f"removed by the review of {item.id}", previous)
        data["checks"] = [check for check in data["checks"] if not review_manifest.covers(item.path, check["field"])]
    for field, value_before, reason in cleared:
        entry(field, "corrected", reason, value_before)
    return type(record).model_validate(data), audit


# ---------------------------------------------------------------- gate
def _vocabulary(project: store.Project, kind: str, value: _Data) -> list[str]:
    """Return a reason per value of a closed vocabulary the store validates (matrix codes, physics, blocks) the project lacks."""
    taxonomy, matrix = project.taxonomy, project.settings.matrix
    judged: list[tuple[str, Sequence[str], set[str]]]
    if kind == "cell":
        judged = [("matrix codes", value["code"].split("+"), {code.code for code in matrix.codes} if matrix else set())]
    elif kind in {"implementation", "implementations"}:
        physics = {entry.code for entry in taxonomy.physics}
        judged = [(f"physics codes in {name}", value[name], physics) for name in ("physics", "transfer_physics")]
        judged.append(("blocks", [entry["block"] for entry in value["assignments"]], {block.id for block in taxonomy.building_blocks}))
    else:
        return []
    return [f"unknown {what} {unknown}" for what, given, known in judged if (unknown := [entry for entry in given if entry not in known])]


def _form(project: store.Project, item: model.Item, candidate: model.Candidate) -> list[str]:
    """Return the reasons the candidate's form does not fit the item; an action the kind does not take is the only one."""
    if candidate.action not in _ACTIONS[item.kind]:
        return [f"action {candidate.action} does not fit an item of kind {item.kind}"]
    reasons: list[str] = []
    addition = candidate.action == "add" and item.kind == "completeness"
    if addition != (candidate.proposal is not None):
        reasons.append("an addition to a completeness slot needs a proposal id, nothing else takes one")
    if (candidate.action == "reject") != (candidate.reason is not None):
        reasons.append("reject needs a reason, nothing else takes one")
    offered = {reading.index for reading in item.readings}
    unknown = [index for index in candidate.readings if index not in offered]
    if unknown or len(set(candidate.readings)) != len(candidate.readings) or (candidate.readings and item.kind == "proposal"):
        reasons.append(f"readings {candidate.readings} must be distinct readings of the item {sorted(offered)}; a proposal selects none")
    try:
        value = _value(item, candidate)
    except _RefusalError as refusal:
        return reasons + refusal.reasons
    return reasons + (_vocabulary(project, _kind(item, candidate), value.model_dump(mode="json")) if value is not None else [])


def endpoints(project: store.Project, owner: _Owner, relation: schema.Relation) -> list[str]:
    """Return the reference problems of a relation: its target and the ownership of its legacy endpoints [P7]."""
    blocks = {block.id for block in project.taxonomy.building_blocks}
    if relation.role == "uses_block":
        reasons = [] if relation.target in blocks else [f"relation {relation.id}: target {relation.target!r} is no building block"]
    else:
        valid = relation.target in project.works and relation.target != owner.key
        reasons = [] if valid else [f"relation {relation.id}: target {relation.target!r} is no other work of the project"]
    legacy, target = relation.legacy, project.works.get(relation.target)
    own = {entry.legacy_id for entry in owner.implementations} if isinstance(owner, schema.Work) else set()
    cited = {entry.legacy_id for entry in target.implementations} if target is not None else set()
    if legacy and legacy.from_implementation is not None and legacy.from_implementation not in cited:
        reasons.append(f"relation {relation.id}: from_implementation {legacy.from_implementation!r} is no implementation of the target")
    if legacy and legacy.to_implementation is not None and legacy.to_implementation not in own:
        reasons.append(f"relation {relation.id}: to_implementation {legacy.to_implementation!r} is no implementation of the owner")
    return reasons


def _references(project: store.Project, item: model.Item, old: _Owner, new: _Owner) -> list[str]:
    """Return the reference problems of the new owner record: changed relations and a removed implementation still named."""
    if not isinstance(old, schema.Work) or not isinstance(new, schema.Work):
        return []
    judged = [relation for relation in new.relations if relation not in old.relations or f"relations[{relation.id}]" == item.path]
    reasons = [reason for relation in judged for reason in endpoints(project, new, relation)]
    gone = {entry.legacy_id for entry in old.implementations} - {entry.legacy_id for entry in new.implementations}
    relations = [relation for key, work in project.works.items() if key != new.key for relation in work.relations] + list(new.relations)
    for relation in relations:
        named = gone & {relation.legacy.from_implementation, relation.legacy.to_implementation} if relation.legacy else set()
        reasons += [f"implementation {name} is an endpoint of relation {relation.id} and cannot be removed" for name in sorted(named)]
    evidenced = {name for block in project.taxonomy.building_blocks for step in block.hierarchy for name in step.evidence}
    reasons += [f"implementation {name} evidences a block hierarchy and cannot be removed" for name in sorted(gone & evidenced)]
    return reasons


def _selected(item: model.Item, reading: model.Reading, new: _Owner) -> bool:
    """Whether the reading's value is the new record's component of the item, compared as canonical JSON."""
    if reading.component == "value":
        try:
            found = schema.resolve_field(new, reading.alternative.field)
        except LookupError:
            return False
    else:
        matrix, column = getattr(new, "matrix", schema.WorkMatrix()), item.path.removeprefix(review_manifest.CELL_PREFIX)
        found = matrix.cells.get(column) if reading.component == "code" else {column: matrix.labels.get(column)}
    return model.canonical_json(found) == model.canonical_json(reading.alternative.value)


def _readings(item: model.Item, candidate: model.Candidate, new: _Owner) -> list[str]:
    """Return a reason per selected reading whose component differs from the effective value of the new record."""
    by_index = {reading.index: reading for reading in item.readings}
    return [
        f"reading {index} ({by_index[index].component}) differs from the effective value"
        for index in candidate.readings
        if not _selected(item, by_index[index], new)
    ]


def result(item: model.Item, candidate: model.Candidate, new: _Owner) -> object:
    """Return the item's value after the candidate: the addition, the cell, the identity proposal or the value at the path."""
    if candidate.action == "propose_identity":
        return candidate.value
    if candidate.action == "add" and item.kind in {"proposal", "completeness"}:
        return getattr(new, item.path)[-1]
    if candidate.action in {"reject", "remove"} or item.kind == "completeness":
        return item.value if candidate.action == "keep" else None
    if item.kind == "cell" and isinstance(new, schema.Work):
        column = item.path.removeprefix(review_manifest.CELL_PREFIX)
        return {"code": new.matrix.cells.get(column), "label": new.matrix.labels.get(column)}
    return schema.resolve_field(new, item.path)


def gate(  # noqa: PLR0913 - the one gate of every stage: project, manifest, candidate, page texts and its reference
    project: store.Project,
    manifest: model.WorkManifest,
    candidate: model.Candidate,
    texts: Mapping[str, evidence.text.PageTexts],
    *,
    run: str,
    group: str,
) -> model.Gated | model.Refused:
    """Judge one candidate of a work's manifest and return it gated with its resulting value, or refused with every reason.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    manifest : model.WorkManifest
        The manifest of the work the candidate answers (`review_manifest.build_manifest`).
    candidate : model.Candidate
        The candidate of a worker, checker or arbiter.
    texts : Mapping[str, evidence.text.PageTexts]
        Page texts by work key: the cited work's, always needed, and the relation targets a `cited` quote or a kept
        `cited` locator needs; each must be of the PDF its work's record names (same sha256).
    run, group : str
        The run and group the reference names (`model.candidate_ref`).

    Returns
    -------
    model.Gated | model.Refused
        Gated with the item's new value and the binding of the cited work's page texts (`project_checks.binding`), or
        refused: an unknown item, missing page texts of the cited work, a form, vocabulary, quote, schema, reference or
        reading problem (module notes).

    """
    item = next((entry for entry in manifest.items if entry.id == candidate.item), None)
    ref = model.candidate_ref(run, group, item.owner if item else manifest.key, candidate.item, candidate)
    if item is None:
        return model.Refused(item=candidate.item, ref=ref, reasons=[f"{candidate.item!r} is no item of the manifest of {manifest.key}"])
    reasons = _form(project, item, candidate)
    cited = _filed(project, texts, item.cites)
    if isinstance(cited, str):
        reasons.append(f"{item.id}: {cited}")
    if not reasons:
        record: _Owner = project.works[item.owner] if item.owner_kind == "work" else project.resources[item.owner]
        try:
            new, _ = materialize(project, item, record, candidate, texts, run=run, decided_by="gate")
        except _RefusalError as refusal:
            reasons = refusal.reasons
        except ValidationError as error:
            reasons = [f"schema: {_location(entry)}{entry['msg']}" for entry in error.errors(include_url=False)]
        else:
            reasons = _references(project, item, record, new) + _readings(item, candidate, new)
    if reasons or isinstance(cited, str):
        return model.Refused(item=item.id, ref=ref, reasons=list(dict.fromkeys(reasons)))
    value = to_jsonable_python(result(item, candidate, new))
    return model.Gated(item=item.id, ref=ref, candidate=candidate, value=value, binding=checks.binding(cited[0]))
