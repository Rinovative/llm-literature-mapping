"""File models and result types of the review: items with their readings, work manifests, candidates and gate results.

Responsibilities:
  - Declare the strict, frozen models of everything the review writes into files: quotes, readings, items, the manifest
    of a work, candidates with their per-kind values, and the gate's results `Gated` and `Refused`
  - Declare the stage files of a review group (tasks, answers, gated entries, stage records), the image readers' task
    and readings of a title page (`ImageTask`, `ImageReading`) and the terminal outcome of its units (`ItemOutcome`,
    `GroupOutcome`)
  - Declare the plan of a review run (`RunPlan` in the run folder's `run.yaml`), which the runner writes and keeps and
    apply requires complete; a plan that names a group twice is refused when it loads, so the runner and apply refuse it;
    a screening plan pins its selection (`ScreeningPlan`), the only plan that holds one, and every stage record of a
    screening run binds it by digest (`StageRecord.plan`)
  - Declare the screening pass's frozen input of a candidate (`ScreeningManifest`) and its decision (`ScreeningValue`)
  - Compute the reference of a candidate (`candidate_ref`), the one name verdicts, corrections and decisions use, from
    the canonical JSON text (`canonical_json`) the gate also compares values by
  - Hold the one vocabulary of the agent steps (`Vocabulary`, built by `vocabulary`): tiers, clusters, guiding questions,
    blocks, physics, method families, the matrix and the relation roles a step offers with their meaning

Design principles:
  - Every model forbids unknown fields and coerces nothing; page numbers are integers of at least 1 and quote, place and
    statement texts hold more than whitespace
  - A candidate's `value` is plain JSON in the file and is validated by the gate against its kind's value model
    (`VALUE_MODELS`, by kind or by list name for additions), so a malformed value refuses only that candidate
  - A reference is the sha256 of the canonical JSON (sorted keys, no spaces, UTF-8) of run, group, owner, item and the
    whole candidate, so equal results reached by different actions, and equal paths of different owners, differ

This module does NOT:
  - Build manifests, check quotes or references, apply candidates or read and write files

Notes:
  Item kinds and their candidate actions (`review_gate`): `statement` (keep, correct, add to an empty one, remove);
  `setup` (keep, correct); `cell` (keep, correct, add to an empty one); `implementation`, `relation`, `evidence`,
  `resource_link`, `described_by` (keep, correct, remove); `proposal` (add, reject); `completeness` (keep, add with a
  proposal id `n<k>`); `identity` (propose_identity, reject); `metadata` (correct with the whole `BibliographyValue`, also
  when it agrees with the record, or reject with a reason), the one item of a work in the metadata pass (`ItemMode`);
  `screening` (correct with a `ScreeningValue`), the one item `screening.decision` of a candidate in the screening pass,
  owned by the candidate and bound to no PDF; `classification` (correct with the whole `ClassificationValue`, also when
  it agrees with the record, or reject with a reason), the item `classification` of a work in the statements pass.

"""

import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, field_validator, model_validator
from pydantic_core import to_jsonable_python

from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

ItemKind = Literal[
    "statement",
    "cell",
    "implementation",
    "relation",
    "evidence",
    "resource_link",
    "described_by",
    "setup",
    "proposal",
    "completeness",
    "identity",
    "metadata",
    "screening",
    "classification",
]
# what a run reviews: the statement items of its works, their title-page bibliography, or its candidates' abstracts
ItemMode = Literal["statements", "metadata", "screening"]
Action = Literal["keep", "correct", "add", "remove", "reject", "propose_identity"]
Component = Literal["value", "code", "label"]

_Text = Annotated[str, StringConstraints(pattern=r"\S")]  # holds more than whitespace


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


# ---------------------------------------------------------------- vocabulary
class TierEntry(_Strict):
    """A tier of the project."""

    key: str
    label: str
    description: str


class ClusterEntry(_Strict):
    """A topic cluster."""

    key: str
    label: str


class BlockEntry(_Strict):
    """A building block."""

    id: str
    name: str
    description: str


class MatrixEntry(_Strict):
    """The project matrix: its label, columns and codes."""

    label: str
    columns: list[schema.MatrixColumn]
    codes: list[schema.MatrixCode]


class Vocabulary(_Strict):
    """The values an answer may use; `roles` are the offered relation roles with their meaning.

    Blocks, physics and the matrix codes are closed: the gate refuses other values. `questions` and `method_tags` (the
    method families) are offered as guidance to an implementation, whose question and families are free text; a
    classification takes tiers (with `core`), clusters, method tags, `areas`, `methods` (the current entries, retired
    ones left out) and `contributions` (identifier to label) as closed lists.
    """

    tiers: list[TierEntry]
    clusters: list[ClusterEntry]
    questions: list[schema.GuidingQuestion]
    blocks: list[BlockEntry]
    physics: list[schema.CodeLabel]
    method_tags: list[schema.CodeLabel]
    matrix: MatrixEntry | None
    roles: dict[str, str]
    core_tiers: list[str]
    areas: list[schema.VocabularyEntry]
    methods: list[schema.VocabularyEntry]
    contributions: dict[schema.Contribution, str]


def vocabulary(project: store.Project, roles: Mapping[str, str]) -> Vocabulary:
    """Return the vocabulary of the project with the relation roles a step offers, each with its meaning."""
    taxonomy, matrix, settings = project.taxonomy, project.settings.matrix, project.settings
    return Vocabulary(
        core_tiers=[tier.key for tier in settings.tiers if tier.core],
        areas=[entry for entry in taxonomy.areas if not entry.retired],
        methods=[entry for entry in taxonomy.methods if not entry.retired],
        contributions=dict(schema.CONTRIBUTION_LABELS[settings.language]),
        tiers=[TierEntry(key=tier.key, label=tier.label, description=tier.description) for tier in project.settings.tiers],
        clusters=[ClusterEntry(key=cluster.key, label=cluster.label) for cluster in taxonomy.topic_clusters],
        questions=list(taxonomy.guiding_questions),
        blocks=[BlockEntry(id=block.id, name=block.name, description=block.description) for block in taxonomy.building_blocks],
        physics=list(taxonomy.physics),
        method_tags=list(taxonomy.method_families),
        matrix=None if matrix is None else MatrixEntry(label=matrix.label, columns=list(matrix.columns), codes=list(matrix.codes)),
        roles=dict(roles),
    )


# ---------------------------------------------------------------- manifest
class Quote(_Strict):
    """A verbatim quote with the PDF page where it starts and its place (section, figure or table)."""

    page: Annotated[int, Field(ge=1)]
    place: _Text
    quote: _Text


class Reading(_Strict):
    """An alternative an item covers: its position in the owner's alternatives and the component of the item it reads."""

    index: Annotated[int, Field(ge=0)]
    component: Component
    alternative: schema.Alternative


class Item(_Strict):
    """One review item: its id, owner, field path and kind, the current value, its readings and the work whose pages it cites."""

    id: str
    owner_kind: Literal["work", "resource", "candidate"]
    owner: str
    path: str
    kind: ItemKind
    value: JsonValue
    readings: list[Reading] = []
    quote_required: bool
    cites: str


class WorkManifest(_Strict):
    """The items of one work in review order, or why the work is out of scope, and the alternatives no item covers."""

    key: str
    in_scope: bool
    reason: str | None = None
    items: list[Item] = []
    not_reviewed: list[str] = []


class ScreeningManifest(_Strict):
    """The frozen input of one candidate in the screening pass: title and abstract as the ledger holds them, the criteria and its one item.

    Title and abstract are source data; `abstract_sha256` is the sha256 of the abstract's UTF-8 bytes, `criteria` the
    project's ordered inclusion criteria (0-based) and `criteria_sha256` their digest (`project_candidates.criteria_sha256`).
    """

    key: schema.OpenAlexId
    title: str
    abstract: _Text
    abstract_sha256: schema.Sha256
    criteria: Annotated[list[str], Field(min_length=1)]
    criteria_sha256: schema.Sha256
    items: Annotated[list[Item], Field(min_length=1, max_length=1)]

    @property
    def in_scope(self) -> bool:
        """A planned candidate is always in scope: one awaiting its abstract gets no unit."""
        return True

    @property
    def reason(self) -> None:
        """No out-of-scope reason."""


type Manifest = WorkManifest | ScreeningManifest  # the manifest of a unit owner: a work, or a candidate in the screening pass


# ---------------------------------------------------------------- candidates
class StatementValue(_Strict):
    """Value of a statement or a product setup."""

    text: _Text


class CellValue(_Strict):
    """Value of a matrix cell: codes combined with `+` and the label the work writes, if it differs from the column's."""

    code: _Text
    label: _Text | None = None


class ImplementationValue(_Strict):
    """Value of an implementation: the `Implementation` fields except `legacy_id`, `how` and `transfer` as text."""

    name: _Text
    kind: str | None = None
    family: str | None = None
    subfamily: str | None = None
    model_family: str | None = None
    variant: str | None = None
    additional_families: list[str] = []
    question: _Text
    specific_question: str | None = None
    task: _Text
    how: _Text
    transfer: _Text | None = None
    physics: list[str] = []
    transfer_physics: list[str] = []
    assignments: list[schema.Assignment] = []
    target: schema.Link | None = None


class RelationValue(_Strict):
    """Value of a relation: its role, the target work key (a block id for `uses_block`) and the detail."""

    role: schema.RelationRole
    target: _Text
    detail: _Text


class EvidenceValue(_Strict):
    """Value of an application-evidence entry."""

    role: _Text
    description: _Text


class LinkValue(_Strict):
    """Value of a resource-work link; its work is the work whose manifest holds the item."""

    role: schema.ResourceLinkRole
    reason: str


class DescribedByValue(_Strict):
    """Value of the describing work of a resource."""

    reason: str


class IdentityValue(_Strict):
    """An identity proposal for a work the code could not identify, its quotes in the value (`review_gate` module notes, identity).

    `select` names an offered row by its selector (`candidate`) with the title and byline quotes, or an identifier quote
    linking the row where the PDF does not print its title; `lookup` requests a bounded lookup of a quoted DOI or arXiv id
    (`identifier`, `identifier_quote`) or title (`title`, `title_quote`); `pdf` identifies the document from its PDF alone
    with title, names in byline order and year, given explicitly (null when none is evidenced, else with its quote). The
    fields given are those set (`model_fields_set`): a field of another branch is refused even when null.
    """

    branch: Literal["select", "lookup", "pdf"]
    candidate: _Text | None = None
    lookup: Literal["doi", "arxiv", "title"] | None = None
    identifier: _Text | None = None
    title: _Text | None = None
    names: list[schema.AuthorName] = []
    year: int | None = None
    title_quote: Quote | None = None
    byline_quote: Quote | None = None
    identifier_quote: Quote | None = None
    year_quote: Quote | None = None

    @model_validator(mode="after")
    def _branch(self) -> Self:
        """Refuse a field its branch does not take, even null, and a missing one it needs: a pdf's year set, also null."""
        given = self.model_fields_set - {"branch"}
        filled = {name for name in given if getattr(self, name) not in (None, [])}
        by_id = {"lookup", "identifier", "identifier_quote"} if self.lookup != "title" else {"lookup", "title", "title_quote"}
        allowed, needed = {
            "select": ({"candidate", "title_quote", "byline_quote", "identifier", "identifier_quote"}, {"candidate", "byline_quote"}),
            "lookup": (by_id, by_id),
            "pdf": ({"title", "names", "year", "title_quote", "byline_quote", "year_quote"}, {"title", "names", "title_quote", "byline_quote"}),
        }[self.branch]
        rules = {
            f"{self.branch} takes only {sorted(allowed)}": given <= allowed,
            f"{self.branch} needs {sorted(needed)}": needed <= filled,
            "pdf needs its year, null when none is evidenced": self.branch != "pdf" or "year" in given,
            "select needs a title or an identifier quote": self.branch != "select" or bool(filled & {"title_quote", "identifier_quote"}),
            "an identifier exactly with its quote": (self.identifier is None) == (self.identifier_quote is None),
            "a year exactly with its quote": (self.year is None) == (self.year_quote is None),
        }
        if broken := [rule for rule, holds in rules.items() if not holds]:
            raise ValueError("; ".join(broken))
        return self


class BibliographyValue(_Strict):
    """The bibliographic decision on a work's PDF: its version, the authors in byline order, title and year with their quotes.

    A published version gives the printed title and the publication year with a quote of each; another version keeps the
    identified title and year and gives no title or year quote. The byline quote is always required.
    """

    version: Literal["published", "other"]
    names: Annotated[list[schema.AuthorName], Field(min_length=1)]
    title: _Text | None
    year: int | None
    title_quote: Quote | None = None
    byline_quote: Quote
    year_quote: Quote | None = None


class ScreeningValue(_Strict):
    """The screening decision on a candidate's abstract: its outcome and the reasons, each citing a criterion and quoting the abstract."""

    outcome: Literal["include", "exclude", "insufficient_evidence"]
    reasons: list[schema.Reason]


class ClassificationValue(_Strict):
    """The whole classification bundle of a work; `new` names the fields whose value is proposed as a new list entry, with its description.

    `method_short` is the name the paper gives its method, evidenced by the candidate's one quote, null when it names none.
    """

    tier: str | None
    cluster: str | None
    also_clusters: list[str]
    method_tags: list[str]
    area: str | None
    contribution: schema.Contribution
    method: str | None
    method_short: _Text | None
    core: bool
    new: dict[Literal["area", "method"], _Text] = {}


# The value model of each kind; a proposal or completeness addition takes the model of its list.
VALUE_MODELS: Mapping[str, type[BaseModel]] = MappingProxyType(
    {
        "statement": StatementValue,
        "setup": StatementValue,
        "cell": CellValue,
        "implementation": ImplementationValue,
        "relation": RelationValue,
        "evidence": EvidenceValue,
        "resource_link": LinkValue,
        "described_by": DescribedByValue,
        "identity": IdentityValue,
        "metadata": BibliographyValue,
        "screening": ScreeningValue,
        "classification": ClassificationValue,
        "implementations": ImplementationValue,
        "relations": RelationValue,
        "application_evidence": EvidenceValue,
        "work_links": LinkValue,
    },
)


class Candidate(_Strict):
    """One answer for an item.

    `value` follows the kind's value model on `correct`, `add` and `propose_identity` and is None otherwise. `quotes` go to
    the kind's destinations, the first to the primary locator; `cited` is a relation's quote in the target work, `premise`
    the paper premise of a transfer and `search` what was searched for an explicit absence. `readings` selects reading
    indices of the item, `proposal` names an addition to a completeness slot and `reason` explains a `reject`.
    """

    item: str
    action: Action
    value: JsonValue = None
    quotes: list[Quote] = []
    cited: Quote | None = None
    premise: Quote | None = None
    search: _Text | None = None
    readings: list[int] = []
    proposal: Annotated[str, StringConstraints(pattern=r"^n[1-9][0-9]*$")] | None = None
    reason: _Text | None = None


class Gated(_Strict):
    """A candidate the gate accepted: its item, reference, the item's value after it and the binding of the cited PDF (None in the screening pass)."""

    item: str
    ref: schema.Sha256
    candidate: Candidate
    value: JsonValue
    binding: schema.EvidenceBinding | None


class Refused(_Strict):
    """A candidate the gate refused, with every reason."""

    item: str
    ref: schema.Sha256
    reasons: list[str]


# ---------------------------------------------------------------- stages
class ModelConfig(_Strict):
    """The model and effort of one role."""

    model: _Text
    effort: _Text


class Models(_Strict):
    """The model configuration of a group, by role; the correction round runs the worker's."""

    worker: ModelConfig
    checker: ModelConfig
    arbiter: ModelConfig


class Target(_Strict):
    """A project work a relation may target."""

    key: str
    title: str
    year: int | None


class _Task(_Strict):
    """What every task shows: its instructions, the project, the vocabulary, the manifests, the targets and the page files."""

    instructions: list[str]
    project: str
    language: str
    vocabulary: Vocabulary | None  # None in the metadata and screening passes, which need no taxonomy
    manifests: list[Manifest]
    targets: list[Target]  # none in the metadata and screening passes, which have no relation
    pages: dict[str, str]  # page file by work key


class WorkerTask(_Task):
    """Content of `worker.task.yaml`."""


class WorkerAnswer(_Strict):
    """Content of `worker.answer.yaml`: the candidates by work key."""

    candidates: dict[str, list[Candidate]]


class Position(_Strict):
    """A candidate offered to a later stage: its side, unit, ref and either the gated value or the refusal reasons."""

    role: Literal["worker", "checker"]
    work: str
    item: str  # the unit: a manifest item id, or `<slot>+<proposal>` for an addition to a completeness slot
    ref: schema.Sha256
    state: Literal["gated", "refused"]
    candidate: Candidate
    value: JsonValue = None
    reasons: list[str] = []


class CheckerTask(_Task):
    """Content of `checker.task.yaml`: the worker position of every unit."""

    positions: list[Position]


class Verdict(_Strict):
    """The checker's verdict on one worker position, an objection with an optional proposal for the same unit."""

    work: str
    item: str
    ref: schema.Sha256
    verdict: Literal["ok", "objection"]
    reason: _Text
    proposal: Candidate | None = None


class CompletenessVerdict(_Strict):
    """The checker's additions to one completeness slot of an in-scope work, none when it is complete."""

    work: str
    slot: str
    proposals: list[Candidate] = []


class CheckerAnswer(_Strict):
    """Content of `checker.answer.yaml`."""

    verdicts: list[Verdict]
    completeness: list[CompletenessVerdict]


ReplyKind = Literal["adopt", "answer", "keep", "reject"]


class Dispute(_Strict):
    """A unit of the correction round: both positions, the checker's reason and the replies it allows with the ref each names."""

    work: str
    item: str
    worker: Position | None
    objection: str | None
    checker: Position | None
    replies: dict[ReplyKind, schema.Sha256]


class CorrectionTask(_Task):
    """Content of `correction.task.yaml`."""

    disputes: list[Dispute]


class Reply(_Strict):
    """The worker's reply to a dispute; `candidate` only with `answer`, `reason` with every reply but `adopt`."""

    work: str
    item: str
    ref: schema.Sha256
    reply: ReplyKind
    candidate: Candidate | None = None
    reason: _Text | None = None


class CorrectionAnswer(_Strict):
    """Content of `correction.answer.yaml`."""

    replies: list[Reply]


class ArbiterCase(_Strict):
    """A unit still disputed after the correction round: the checker's objection, the worker's reply and the gated options."""

    work: str
    item: str
    objection: str | None  # None for a checker-only addition
    reply: ReplyKind
    reply_reason: _Text
    options: list[Position]


class ArbiterTask(_Task):
    """Content of `arbiter.task.yaml`."""

    cases: list[ArbiterCase]


class Decision(_Strict):
    """The arbiter's decision on a case: the ref of an offered option, or `decline`."""

    work: str
    item: str
    choice: Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{64}|decline)$")]
    reason: _Text


class ArbiterAnswer(_Strict):
    """Content of `arbiter.answer.yaml`."""

    decisions: list[Decision]


class Judged(_Strict):
    """One candidate of a stage with its unit and the gate's result, an entry of `<stage>.gated.yaml`."""

    work: str
    item: str
    candidate: Candidate
    result: Gated | Refused


class ImageWork(_Strict):
    """A work of an image task: its identified bibliography, the binding of its page images and their files in page order."""

    work: str
    title: str
    authors: list[str]
    year: int | None
    doi: str | None
    binding: schema.ImageBinding
    images: list[str]


class ImageTask(_Strict):
    """Content of `image_<role>/image_<role>.task.yaml`, in the reader's own folder: the same instructions and works for every reader."""

    instructions: list[str]
    works: list[ImageWork]


class Regions(_Strict):
    """Short cues where on the title page a reader read the title, byline, version and year (none without a year)."""

    title: _Text
    byline: _Text
    version: _Text
    year: _Text | None = None


class ImageReading(_Strict):
    """One reader's reading of a work's title page from its images, for the binding's image set (`images`, its `images_sha256`).

    `read` gives the physical title page, the version, title and names in byline order, the byline as printed
    (`printed_byline`: printed order and form, no affiliations), the year with its kind (none when no year is visible),
    a visible DOI, for another version the identified byline's fit (`byline`, with `discrepancy` exactly when `wrong`)
    and the region cues; `insufficient_evidence` gives only its reason.
    """

    work: str
    images: schema.Sha256
    status: Literal["read", "insufficient_evidence"]
    reason: _Text | None = None
    page: Annotated[int, Field(ge=1)] | None = None
    version: Literal["published", "other"] | None = None
    title: _Text | None = None
    names: list[schema.AuthorName] = []
    printed_byline: _Text | None = None
    year: int | None = None
    year_kind: Literal["publication", "online_first", "copyright", "submission", "approval", "defense"] | None = None
    doi: _Text | None = None
    byline: Literal["compatible", "wrong", "uncertain"] | None = None
    discrepancy: _Text | None = None
    regions: Regions | None = None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        read, reading = self.status == "read", (self.page, self.version, self.title, self.names or None, self.printed_byline, self.regions)
        extra = (self.year, self.year_kind, self.doi, self.byline, self.discrepancy)
        rules = {
            "read gives page, version, title, names, printed_byline and regions, insufficient_evidence only its reason": (
                all(value is not None for value in reading) if read else not any(value is not None for value in (*reading, *extra))
            ),
            "a reason exactly with insufficient_evidence": read == (self.reason is None),
            "year and year_kind together, with the year's region": (self.year is None) == (self.year_kind is None)
            and (self.regions is None or (self.regions.year is None) == (self.year is None)),
            "byline exactly for another version, discrepancy exactly with wrong": (self.byline is not None) == (self.version == "other")
            and (self.discrepancy is not None) == (self.byline == "wrong"),
        }
        if broken := [rule for rule, holds in rules.items() if not holds]:
            raise ValueError("; ".join(broken))
        return self


class ImageAnswer(_Strict):
    """Content of `image_<role>/image_<role>.answer.yaml`, beside its task: one reading per work of its task."""

    readings: list[ImageReading]


Stage = Literal["worker", "checker", "correction", "arbiter", "image_worker", "image_checker", "image_arbiter", "outcome"]
Role = Literal["worker", "checker", "arbiter"]


class ProjectIdentity(_Strict):
    """The project a stage ran on: its folder name and the sha256 of its `project.yaml`."""

    folder: str
    sha256: schema.Sha256


class StageRecord(_Strict):
    """Content of `<stage>.record.json`: what the stage read and wrote, bound by sha256, and its upstream record.

    `plan` is the sha256 of the canonical JSON of a screening run's pinned selection (`ScreeningPlan`), left out of the
    record of any other pass.
    """

    stage: Stage
    run: str
    group: str
    keys: list[str]
    project: ProjectIdentity
    files: dict[str, schema.Sha256]  # every group file the stage read or wrote, by name
    taxonomy: dict[str, schema.Sha256]  # the taxonomy files by name
    owners: dict[str, schema.Sha256]  # owner records by path in the project (`works/<key>.yaml`, `resources/<key>.yaml`)
    targets: dict[str, schema.Sha256]  # the record of every work the task offers as relation target, by key
    bindings: dict[str, schema.EvidenceBinding]  # the page texts the stage used, by work key
    vocabulary: schema.Sha256
    models: Models
    upstream: Stage | None
    upstream_sha256: schema.Sha256 | None
    items: ItemMode = "statements"
    plan: schema.Sha256 | None = Field(default=None, exclude_if=lambda value: value is None)


class ItemOutcome(_Strict):
    """The terminal state of a unit: accepted with the chosen gated candidate, declined, refused, or its work unresolved.

    A bibliography the image readers agreed on is accepted without candidate: its value the work's metadata fields and
    bibliography, its binding the page images (`schema.ImageBinding`). A work they read but leave open keeps its code
    outcome bound to their page images: a failed image recheck.
    """

    work: str
    item: str
    owner_kind: Literal["work", "resource", "candidate"]
    owner: str
    path: str
    state: Literal["accepted", "declined", "refused", "unresolved"]
    ref: schema.Sha256 | None = None
    candidate: Candidate | None = None
    value: JsonValue = None
    binding: schema.EvidenceBinding | schema.ImageBinding | None = None
    decided: dict[Role, str] = {}  # the model of each role that decided
    reasons: list[str] = []


class GroupOutcome(_Strict):
    """Content of `outcome.yaml`: every unit's terminal state; accepted identity proposals apart, since apply never writes them."""

    run: str
    group: str
    keys: list[str]
    items: list[ItemOutcome]
    identity: list[ItemOutcome]


# ---------------------------------------------------------------- run plan
PLAN = "run.yaml"  # the plan of a review run in its run folder (`RunPlan`)


class PlannedGroup(_Strict):
    """A group of the plan: its folder name and its work keys (candidate ids in the screening pass) in group order."""

    name: str
    works: list[str]


class ScreeningPlan(_Strict):
    """The selection a screening run pins at its first start, which every resume and the apply keep.

    `policy` is `default` (no decision under the current criteria), `all` (`--rescreen-all`) or `named` (`--rescreen`,
    the ids in `named` order); `awaiting` the otherwise selected candidates without abstract (id: title), `skipped` the
    named ones excluded by the owner or held by a work (id: why), `manifests` the sha256 of every planned unit's manifest;
    `search_run` the search run whose hits alone were selected (`--search-run`), with `search_result_sha256` its result
    digest at the first start, which a round after the screening requires that run's record to hold still
    (`sources_search`), and `support` every planned unit's support in it, which the report names; the runner sets the
    three together, and each is left out of the file when None.
    """

    policy: Literal["default", "all", "named"]
    named: list[str] = []
    criteria_sha256: schema.Sha256
    awaiting: dict[str, str]
    skipped: dict[str, str]
    manifests: dict[str, schema.Sha256]
    search_run: str | None = Field(default=None, exclude_if=lambda value: value is None)
    search_result_sha256: schema.Sha256 | None = Field(default=None, exclude_if=lambda value: value is None)
    support: dict[str, Annotated[int, Field(ge=0)]] | None = Field(default=None, exclude_if=lambda value: value is None)


class RunPlan(_Strict):
    """Content of `run.yaml`: the project folder name, the group size asked for, the groups (each name once), the models and what the run reviews.

    `screening` is the pinned selection of a screening run, left out of the file of any other pass; `reclassify` (only
    in the statements pass, left out of the file when false) offers the classification item of every planned work in
    scope, also of one with a current check (`review_manifest.build_manifest`).
    """

    project: str
    group_size: int
    groups: list[PlannedGroup]
    models: Models
    items: ItemMode = "statements"
    screening: ScreeningPlan | None = Field(default=None, exclude_if=lambda value: value is None)
    reclassify: bool = Field(default=False, exclude_if=lambda value: not value)

    @field_validator("groups")
    @classmethod
    def _refuse_repeated_names(cls, value: list[PlannedGroup]) -> list[PlannedGroup]:
        names = [group.name for group in value]
        if repeated := sorted({name for name in names if names.count(name) > 1}):
            msg = f"groups repeat names: {repeated}"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _refuse_unpinned_screening(self) -> Self:
        """Refuse a screening plan without its pinned selection, or whose pinned manifests are not exactly its planned units."""
        if (self.items == "screening") != (self.screening is not None):
            msg = "a plan pins a selection (screening) exactly when it screens"
            raise ValueError(msg)
        if self.screening is not None and sorted(self.screening.manifests) != sorted(key for group in self.groups for key in group.works):
            msg = "the pinned manifests are not exactly the planned candidates"
            raise ValueError(msg)
        if self.reclassify and self.items != "statements":
            msg = "only a statements run reclassifies"
            raise ValueError(msg)
        return self


def canonical_json(value: object) -> str:
    """Return the canonical JSON text of a value (sorted keys, no spaces, characters kept), equal only for equal JSON: `true` is not `1`."""
    return json.dumps(to_jsonable_python(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def candidate_ref(run: str, group: str, owner: str, item: str, candidate: Candidate) -> str:
    """Return the sha256 hex of the canonical JSON of run, group, owner, item id and the whole candidate."""
    payload = {"run": run, "group": group, "owner": owner, "item": item, "candidate": candidate.model_dump(mode="json")}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
