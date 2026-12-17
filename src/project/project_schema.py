"""Records of a literature project: shared types, project settings, taxonomy files, works and resources.

Responsibilities:
  - Declare one frozen pydantic model per record of the project folder (docs/PLAN.md sections 4.2 and 4.4)
  - Validate each record on its own: closed vocabularies, key, implementation-id, list-item-id and OpenAlex-id patterns,
    locator completeness, edge-type weights, matrix codes, the PDF name against the work key, every alternative's and
    check's field path against its own record, unique item ids and check paths, supporting quotes only for held cells,
    and the project's claim slots as distinct `Claims` field names
  - Hold a work's checked title-page bibliography (structured author names, the PDF version, the title, byline and year
    locators) and refuse authors and a citation label that differ from it (`project_keys.citation_label`), a missing
    PDF and a locator that cites anything but the declared PDF
  - Hold the review's records of a work or resource: one check per item path (who checked it and the digest binding the
    item and the PDF text) and the append-only audit of what a correction replaced
  - Resolve a dotted field path on a record (`resolve_field`, a malformed path refused before resolving), the one rule for
    the alternative and check paths and their readers

Design principles:
  - Every model forbids unknown fields and coerces nothing, so a YAML value must have the declared type; `schema_version`
    is the integer 2 (YAML `true` and `2.0` are refused, version 1 with a message naming it) and no number is NaN or infinite
  - Relations, application evidence and resource-work links carry a stable id (`r<n>`, `e<n>`, `l<n>` with n of at most
    nine digits, allocated by `project_ids`), so a field path selects them by id and a selector survives additions and
    removals
  - An audit entry's path and readings are history: they need not resolve on the current record
  - A locator claims only what its fields hold: a verified status needs page, a non-blank place and a non-blank quote,
    `needs_review` a non-blank quote; the strings are kept as given
  - The statuses are the closed set of the quote verification, and the work-key and PDF-name lengths and the label format
    those of `project_keys`, not second definitions
  - A work without bibliography keeps its authors and legacy citation label unchecked against each other
  - An implementation id and a field-path selector share one pattern, so a field path can name every implementation
  - References between records are only strings here; the store checks them, and the uniqueness of matrix codes and column
    keys, where all files are known
  - A record-level refusal names its field, one validation error per problem, so a reader lists them like field errors

This module does NOT:
  - Read or write files, resolve references between records or check quotes against PDFs
"""

import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from src import evidence, layout

from . import project_keys as keys

Artifact = Literal["graph", "workbook", "deck", "catalogue", "pdf", "agent", "openalex", "crossref"]
Language = Literal["de", "en"]
Output = Literal["html", "xlsx", "pptx"]
RelationRole = Literal["cites", "compares", "uses", "extends", "adopts", "uses_block"]
LegacyEdgeKind = Literal["edge", "additional_role", "inheritance", "component_use"]
ResourceKind = Literal["dataset", "software", "benchmark", "industrial"]
ResourceLinkRole = Literal["uses", "describes", "implements", "method_reference"]
ClaimName = Literal["result", "limit", "use", "setup", "hardware", "release", "role", "takeaway", "deck_use"]  # the fields of Claims
WeightKey = Literal["cites", "compares", "uses", "extends", "hierarchy", "block", "describes", "refers"]

# Edge-type weight that draws an edge of the role (docs/PLAN.md section 4.4).
RELATION_WEIGHT_KEY: Mapping[RelationRole, WeightKey] = MappingProxyType(
    {"cites": "cites", "compares": "compares", "uses": "uses", "extends": "extends", "adopts": "extends", "uses_block": "block"},
)
RESOURCE_LINK_WEIGHT_KEY: Mapping[ResourceLinkRole, WeightKey] = MappingProxyType(
    {"uses": "refers", "describes": "describes", "implements": "refers", "method_reference": "refers"},
)

WORK_KEY_PATTERN = r"^(?:[0-9]{4}|nd)[a-z]*_[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*$"
OPENALEX_ID_PATTERN = r"^W[0-9]+$"  # the short form of an OpenAlex work id, without "https://openalex.org/"
MAX_RESOURCE_KEY_CHARS = 60
RESOURCE_KEY_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
COLUMN_KEY_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$"  # snake_case, so an alternative can name a cell
_SELECTOR = r"[A-Za-z0-9_-]+"  # an implementation or list-item id, so a field path can select its item
ITEM_NUMBER_PATTERN = r"[1-9][0-9]{0,8}"  # the number of a list-item id (r<n>, e<n>, l<n>), the one form project_ids counts
_PATH_NAME = rf"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\[{_SELECTOR}\])?"
FIELD_PATH_PATTERN = rf"^{_PATH_NAME}(?:\.{_PATH_NAME})*$"  # "implementations[B023].how"
_PDF_WORDS = r"(?:_[A-Za-z0-9]+)*\.pdf"  # what follows the work key in its PDF name (D6)

WorkKey = Annotated[str, StringConstraints(pattern=WORK_KEY_PATTERN, max_length=keys.MAX_KEY)]
ResourceKey = Annotated[str, StringConstraints(pattern=RESOURCE_KEY_PATTERN, max_length=MAX_RESOURCE_KEY_CHARS)]
Weight = Annotated[float, Field(ge=layout.graph.MIN_WEIGHT, le=layout.graph.MAX_WEIGHT)]
FieldPath = Annotated[str, StringConstraints(pattern=FIELD_PATH_PATTERN)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
_VERIFIED = ("verified", "verified_normalized")

type _Problem = tuple[tuple[str | int, ...], object, str]  # location in the record, offending value, message


def _filled(text: str | None) -> bool:
    """Whether the text holds more than whitespace."""
    return bool(text and text.strip())


def resolve_field(record: BaseModel, path: str) -> object:
    """Return the value at a dotted field path of the record.

    A segment names a field of the model reached so far or an existing key of a mapping field (`matrix.cells.<column>`);
    a `[x]` selector names the item of that list whose `legacy_id` (an implementation) or `id` (a relation, application
    evidence or resource-work link) is `x`.

    Raises
    ------
    LookupError
        If the path does not match `FIELD_PATH_PATTERN` (checked before resolving) or names nothing on the record; the
        message says which segment fails and why.

    """
    if not re.fullmatch(FIELD_PATH_PATTERN, path):
        msg = f"{path!r} is no field path: dotted snake_case names, each with an optional [<id>] selector"
        raise LookupError(msg)
    node: object = record
    for segment in path.split("."):
        name, _, selector = segment.removesuffix("]").partition("[")
        if isinstance(node, BaseModel) and name in type(node).model_fields:
            node = getattr(node, name)
        elif isinstance(node, dict) and name in node:
            node = node[name]
        else:
            msg = f"{name!r} names no field or key" + (", its parent is null" if node is None else "")
            raise LookupError(msg)
        if selector:
            items = node if isinstance(node, list) else []
            node = next((item for item in items if selector in (getattr(item, "legacy_id", None), getattr(item, "id", None))), None)
            if node is None:
                msg = f"{name!r} holds no item with legacy_id or id {selector!r}"
                raise LookupError(msg)
    return node


def _unresolved(record: BaseModel, path: str) -> str:
    """Return why the dotted field path names nothing on the record, or an empty string when it resolves."""
    try:
        resolve_field(record, path)
    except LookupError as error:
        return str(error)
    return ""


def _refuse(record: BaseModel, problems: Sequence[_Problem]) -> None:
    """Raise one validation error with a line per problem at its location (pydantic keeps the lines of a raised one)."""
    if problems:
        details = [
            InitErrorDetails(type=PydanticCustomError("record_rule", "{problem}", {"problem": message}), loc=loc, input=value)
            for loc, value, message in problems
        ]
        raise ValidationError.from_exception_data(type(record).__name__, details)


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


# ---------------------------------------------------------------- shared types
class SourceRef(_Record):
    """Where a value was read: a legacy artifact, a PDF, the agent, OpenAlex or Crossref, and a short path inside it (an OpenAlex id, a DOI)."""

    artifact: Artifact
    ref: str


class Locator(_Record):
    """Evidence position of a statement; the status says how far the quote is verified against the PDF."""

    page: Annotated[int, Field(ge=1)] | None = None
    place: str | None = None
    quote: str | None = None
    status: evidence.quotes.QuoteStatus
    source: SourceRef

    @model_validator(mode="after")
    def _check_completeness(self) -> Self:
        msg = ""
        if self.status in _VERIFIED and not (self.page and _filled(self.place) and _filled(self.quote)):
            msg = f"status {self.status} needs page, a non-blank place and a non-blank quote"
        elif self.status == "needs_review" and not _filled(self.quote):
            msg = "status needs_review needs a non-blank quote"
        if msg:
            raise ValueError(msg)
        return self


class Statement(_Record):
    """A claim with its locator, the primary evidence, and further quotes that support it."""

    text: str
    locator: Locator
    supporting: list[Locator] = []


class Link(_Record):
    """A labelled URL."""

    label: str
    url: str
    kind: str | None = None


class Alternative(_Record):
    """Another reading of a field that disagrees with the canonical value; `field` is a dotted path inside the record."""

    field: FieldPath
    value: JsonValue
    source: SourceRef
    note: str | None = None


class EvidenceBinding(_Record):
    """The PDF text an item was checked against: the sha256 of the PDF, of its page list, and the extractor that read it."""

    pdf_sha256: Sha256
    pages_sha256: Sha256
    extractor: Annotated[str, StringConstraints(min_length=1)]


class Check(_Record):
    """Acceptance of one item of a record by the review; `digest` binds the item's value and its evidence (`project_checks`)."""

    field: FieldPath
    outcome: Literal["confirmed", "corrected", "added"]
    digest: Sha256
    evidence: EvidenceBinding
    worker: str
    checker: str
    arbiter: str | None = None
    run: str


class AuditEntry(_Record):
    """What a review run replaced, removed or resolved at a field path; the path and readings are history and need not resolve."""

    run: str
    field: FieldPath
    action: Literal["corrected", "removed", "alternative_resolved", "check_withdrawn"]
    previous: JsonValue = None
    readings: list[Alternative] = []
    reason: str
    decided_by: str


def _shared_problems(record: BaseModel, alternatives: Sequence[Alternative], checks: Sequence[Check], lists: Sequence[str]) -> list[_Problem]:
    """Return a problem for every alternative or check whose path names nothing, every repeated check path and list-item id."""
    paths = [("alternatives", index, item.field) for index, item in enumerate(alternatives)]
    paths += [("checks", index, item.field) for index, item in enumerate(checks)]
    problems: list[_Problem] = [
        ((name, index, "field"), path, f"{path!r} does not resolve: {reason}") for name, index, path in paths if (reason := _unresolved(record, path))
    ]
    seen: set[str] = set()
    for index, check in enumerate(checks):
        if check.field in seen:
            problems.append((("checks", index, "field"), check.field, f"a check of {check.field!r} is listed before"))
        seen.add(check.field)
    for name in lists:
        ids: set[str] = set()
        for index, item in enumerate(getattr(record, name)):
            if item.id in ids:
                problems.append(((name, index, "id"), item.id, f"id {item.id!r} is used by an earlier item of {name}"))
            ids.add(item.id)
    return problems


# ---------------------------------------------------------------- project.yaml
class EdgeTypeWeights(_Record):
    """Weight of every edge type: the layout pulls by it and the display draws by it."""

    cites: Weight
    compares: Weight
    uses: Weight
    extends: Weight
    hierarchy: Weight
    block: Weight
    describes: Weight
    refers: Weight


class Tier(_Record):
    """A literature tier; `core` marks the tiers that count as core works."""

    key: str
    label: str
    description: str
    core: bool


class MatrixColumn(_Record):
    """One column of the matrix: a conserved quantity (A) or an input (B); the key is a field-path name (`matrix.cells.<key>`)."""

    key: Annotated[str, StringConstraints(pattern=COLUMN_KEY_PATTERN)]
    label: str


class MatrixCode(_Record):
    """One code of the matrix code list; codes combine with `+` in a cell, so a code is not empty and holds no `+`."""

    code: Annotated[str, StringConstraints(pattern=r"^[^+]+$")]
    meaning: str


class MatrixSpec(_Record):
    """The matrix of a project: its columns and the code list of its cells (the store checks both for repetitions)."""

    key: str
    label: str
    columns: list[MatrixColumn] = []
    codes: list[MatrixCode] = []


class ProjectSettings(_Record):
    """Content of `project.yaml`."""

    schema_version: Annotated[int, Field(ge=1, le=2)]  # a strict int: Literal[2] would take YAML `2.0` for 2; 1 is refused below
    name: str
    title: str
    language: Language
    outputs: list[Output] = []
    search_allowed: bool
    inclusion_criteria: list[str] = []
    exclusions: list[WorkKey] = []
    edge_type_weights: EdgeTypeWeights
    tiers: list[Tier] = []
    matrix: MatrixSpec | None = None
    claims: list[ClaimName] = ["result", "limit"]  # the claim slots the project uses, each a review item of every work

    @field_validator("schema_version")
    @classmethod
    def _refuse_version_1(cls, value: int) -> int:
        if value == 1:
            msg = "schema_version 1 is the format before checks and audit; migrate the legacy project again"
            raise ValueError(msg)
        return value

    @field_validator("claims")
    @classmethod
    def _refuse_repeated_claims(cls, value: list[ClaimName]) -> list[ClaimName]:
        if repeated := sorted({name for name in value if value.count(name) > 1}):
            msg = f"claims repeat names: {repeated}"
            raise ValueError(msg)
        return value


# ---------------------------------------------------------------- taxonomy/
class GuidingQuestion(_Record):
    """Entry of `guiding_questions.yaml`."""

    id: str
    name: str
    task: str
    description: str


class TopicCluster(_Record):
    """Entry of `topic_clusters.yaml`; the memberships live on the works."""

    key: str
    label: str
    short: str


class MethodGroup(_Record):
    """Entry of `method_groups.yaml`: the guiding questions it serves, its building blocks and its subgroups."""

    id: str
    name: str
    description: str
    guides: list[str] = []
    members: list[str] = []
    children: list[str] = []


class HierarchyChild(_Record):
    """A child block in the hierarchy of a building block, with the implementations that evidence it."""

    child: str
    detail: str
    evidence: list[str] = []


class BuildingBlock(_Record):
    """Entry of `building_blocks.yaml`; `appended` marks blocks added after the legacy sort."""

    id: str
    name: str
    description: str
    appended: bool
    hierarchy: list[HierarchyChild] = []


class CodeLabel(_Record):
    """Entry of `method_families.yaml` and `physics.yaml`."""

    code: str
    label: str


class KeywordGroup(_Record):
    """Entry of `keywords.yaml`."""

    group: str
    terms: list[str] = []


# ---------------------------------------------------------------- works/<key>.yaml
class PdfFile(_Record):
    """The filed PDF of a work."""

    name: str
    sha256: str | None = None


class OpenAccess(_Record):
    """Open-access status of a work as its bibliographic source reports it, with the source's best open-access URL."""

    is_oa: bool
    url: str | None = None


class AuthorName(_Record):
    """An author's name split into family and given parts (after `typography.clean_name`); the family forms the citation label."""

    family: Annotated[str, StringConstraints(pattern=r"^[^,()]*[^,()\s][^,()]*$")]  # non-blank, without the label grammar's , ( )
    given: Annotated[str, StringConstraints(pattern=r"\S")] | None = None

    @property
    def display(self) -> str:
        """Return the display name: the given names and the family, or the family alone."""
        return self.family if self.given is None else f"{self.given} {self.family}"


class BibliographicEvidence(_Record):
    """The title-page bibliography the review checked: the authors in byline order, the PDF version and the locators.

    `version` is `published` when the filed PDF is the published version and `other` for a preprint, a report or an
    unclear version. `names` is the structured form of the record's display authors in byline order: the printed form
    for the published version, or, for another version naming the same people in the same order, the identified form
    split into family and given parts. A published version needs the title and year locators; for another version title
    and year stay as identified and need none.
    """

    version: Literal["published", "other"]
    names: Annotated[list[AuthorName], Field(min_length=1)]
    title: Locator | None = None
    byline: Locator
    year: Locator | None = None

    @model_validator(mode="after")
    def _check_published(self) -> Self:
        if self.version == "published" and (missing := [name for name in ("title", "year") if getattr(self, name) is None]):
            msg = f"a published version needs the {' and '.join(missing)} locator"
            raise ValueError(msg)
        return self


class Metadata(_Record):
    """Bibliographic data of a work.

    `authors` holds the display names in author order, `openalex_id` the short OpenAlex work id (`W` and digits) and
    `open_access` the status OpenAlex reports. `identified_from` names the source chosen by the work's first successful
    identification (OpenAlex with the work id, else Crossref with the DOI); that identification replaced each bibliographic
    field the source reports, and a field the source omits kept its existing value. None means no identification has
    succeeded yet; the fields may still hold earlier values. `bibliography` holds the title-page bibliography the review
    checked; when it is set, `authors` are its names' display names, `citation_label` is `project_keys.citation_label`
    of its families and the year, and `pdf` is declared, which every locator of the bibliography cites (artifact `pdf`,
    ref the PDF name), so renaming the PDF rewrites the refs with it.
    """

    title: str
    citation_label: str
    authors: list[str] = []
    year: int | None = None
    publication_date: str | None = None
    doi: str | None = None
    openalex_id: Annotated[str, StringConstraints(pattern=OPENALEX_ID_PATTERN)] | None = None
    url: str | None = None
    open_access: OpenAccess | None = None
    pdf: PdfFile | None = None
    identified_from: SourceRef | None = None
    bibliography: BibliographicEvidence | None = None

    @model_validator(mode="after")
    def _check_bibliography(self) -> Self:
        """Refuse authors or a citation label that differ from what the bibliography gives, and locators citing no declared PDF."""
        bibliography, pdf = self.bibliography, self.pdf
        if bibliography is None:
            return self
        displays = [name.display for name in bibliography.names]
        label = keys.citation_label([name.family for name in bibliography.names], self.year)
        problems: list[_Problem] = []
        if self.authors != displays:
            problems.append((("authors",), self.authors, f"authors must be the bibliography's display names {displays}"))
        if self.citation_label != label:
            problems.append((("citation_label",), self.citation_label, f"citation_label must be {label!r}, from the bibliography and the year"))
        if pdf is None:
            problems.append((("pdf",), pdf, "a work with a bibliography needs its PDF, which the bibliography's locators cite"))
        else:
            cited = SourceRef(artifact="pdf", ref=pdf.name)
            problems += [
                (("bibliography", name, "source"), locator.source, f"the {name} locator must cite the declared PDF: artifact 'pdf', ref {pdf.name!r}")
                for name, locator in (("title", bibliography.title), ("byline", bibliography.byline), ("year", bibliography.year))
                if locator is not None and locator.source != cited
            ]
        _refuse(self, problems)
        return self


class Classification(_Record):
    """Tier, topic cluster and method classification of a work."""

    tier: str | None = None
    core: bool
    area: str | None = None
    method: str | None = None
    method_short: str | None = None
    method_tags: list[str] = []
    cluster: str | None = None
    also_clusters: list[str] = []


class Display(_Record):
    """Texts and slide numbers the outputs show."""

    title: str
    description: str | None = None
    keywords: list[str] = []
    specific_terms: list[str] = []
    display_keywords: list[str] = []
    date_rank: int | None = None
    deck_slide: int | None = None
    detail_slide: int | None = None


class Claims(_Record):
    """Authored statements about the work; project B uses all, project A result and limit."""

    result: Statement | None = None
    limit: Statement | None = None
    use: Statement | None = None
    setup: Statement | None = None
    hardware: Statement | None = None
    release: Statement | None = None
    role: Statement | None = None
    takeaway: Statement | None = None
    deck_use: Statement | None = None


class WorkLinks(_Record):
    """Code, weights and access links of a work with their status texts."""

    code: list[Link] = []
    weights: list[Link] = []
    access: list[Link] = []
    code_status: str | None = None
    weights_status: str | None = None
    note: str | None = None


class WorkMatrix(_Record):
    """Matrix readings of a work: the scope statement, the cell codes by column key (combined with `+`), column labels and cell evidence.

    `labels` holds, by column key, the label the source writes for this work, only where it names a specific form that
    differs from the column's label in `project.yaml` (an energy column written as "Innere Energie" or "Kontaktwärme").
    `locators` holds, by column key, the PDF evidence of a cell (docs/PLAN.md section 4.4: a verified cell has a PDF
    locator); a cell without an entry has none yet. `supporting` holds, by column key of a held cell, further quotes.
    """

    scope: Statement | None = None
    cells: dict[str, str | None] = {}
    labels: dict[str, str] = {}
    locators: dict[str, Locator] = {}
    supporting: dict[str, list[Locator]] = {}


class Assignment(_Record):
    """Assignment of an implementation to a building block."""

    block: str
    task: str


class Implementation(_Record):
    """One implementation of a work; its `legacy_id` selects it in a field path, its `how` locator comes from the legacy paper page and spot."""

    legacy_id: Annotated[str, StringConstraints(pattern=rf"^{_SELECTOR}$")]
    name: str
    kind: str | None = None
    family: str | None = None
    subfamily: str | None = None
    model_family: str | None = None
    variant: str | None = None
    additional_families: list[str] = []
    question: str
    specific_question: str | None = None
    task: str
    how: Statement
    transfer: Statement | None = None
    physics: list[str] = []
    transfer_physics: list[str] = []
    assignments: list[Assignment] = []
    target: Link | None = None


class RelationLegacy(_Record):
    """Position of a relation in the legacy dataset, with the component labels at the ends of a legacy inheritance row."""

    kind: LegacyEdgeKind
    index: int | None = None
    from_implementation: str | None = None
    to_implementation: str | None = None
    from_label: str | None = None
    to_label: str | None = None


class Relation(_Record):
    """Relation of the citing work to a work, or to a building block for `uses_block`; `id` selects it in a field path."""

    id: Annotated[str, StringConstraints(pattern=rf"^r{ITEM_NUMBER_PATTERN}$")]
    role: RelationRole
    target: str
    detail: str
    citing: Locator
    cited: Locator | None = None
    legacy: RelationLegacy | None = None


class ApplicationEvidence(_Record):
    """Experiment or application evidence of a work; `id` selects it in a field path."""

    id: Annotated[str, StringConstraints(pattern=rf"^e{ITEM_NUMBER_PATTERN}$")]
    role: str
    description: str
    locators: list[Locator] = []


class Work(_Record):
    """Content of `works/<key>.yaml`."""

    key: WorkKey
    legacy_id: str
    metadata: Metadata
    classification: Classification
    display: Display
    claims: Claims = Field(default_factory=Claims)
    links: WorkLinks = Field(default_factory=WorkLinks)
    matrix: WorkMatrix = Field(default_factory=WorkMatrix)
    implementations: list[Implementation] = []
    relations: list[Relation] = []
    application_evidence: list[ApplicationEvidence] = []
    alternatives: list[Alternative] = []
    checks: list[Check] = []
    audit: list[AuditEntry] = []

    @model_validator(mode="after")
    def _check_own_names(self) -> Self:
        """Refuse a bad PDF name, unresolved or repeated paths, repeated item ids and supporting quotes of no held cell.

        The PDF name must be the key with further `_word` parts; alternative and check paths must name something here.
        """
        problems = _shared_problems(self, self.alternatives, self.checks, ("relations", "application_evidence"))
        problems += [
            (("matrix", "supporting", column), column, f"supporting quotes of column {column!r}, which cells does not hold")
            for column in self.matrix.supporting
            if column not in self.matrix.cells
        ]
        pdf = self.metadata.pdf
        if pdf is not None and not (len(pdf.name) <= keys.MAX_PDF_NAME and re.fullmatch(re.escape(self.key) + _PDF_WORDS, pdf.name)):
            message = f"{pdf.name!r} is not the work key with optional _<letters or digits> parts and .pdf, at most {keys.MAX_PDF_NAME} characters"
            problems.append((("metadata", "pdf", "name"), pdf.name, message))
        _refuse(self, problems)
        return self


# ---------------------------------------------------------------- resources/<key>.yaml
class DescribedBy(_Record):
    """The work that describes a resource."""

    work: str
    reason: str
    locator: Locator


class ResourceWorkLink(_Record):
    """Link of a resource to a work with its role; `id` selects it in a field path, `origin_url` is the connection's origin outside the work's URL."""

    id: Annotated[str, StringConstraints(pattern=rf"^l{ITEM_NUMBER_PATTERN}$")]
    work: str
    role: ResourceLinkRole
    reason: str
    locator: Locator
    origin_url: str | None = None


class Price(_Record):
    """Price observation of a product: the text as recorded, the amount where it is a number, and a status otherwise."""

    text: str
    amount: float | None = None
    currency: str | None = None
    status: str | None = None


class Product(_Record):
    """Catalogue row of an industrial resource."""

    category: str
    configuration: str
    model: str
    price: Price
    setup: Statement | None = None


class Resource(_Record):
    """Content of `resources/<key>.yaml`; `origin_url` is the origin of the description where it is not among the links."""

    key: ResourceKey
    legacy_id: str | None = None
    kind: ResourceKind
    name: str
    description: str
    provider: str | None = None
    publisher: str | None = None
    year: int | None = None
    citation: str | None = None
    tags: list[str] = []
    links: list[Link] = []
    origin_url: str | None = None
    access_note: str | None = None
    described_by: DescribedBy | None = None
    work_links: list[ResourceWorkLink] = []
    product: Product | None = None
    alternatives: list[Alternative] = []
    checks: list[Check] = []
    audit: list[AuditEntry] = []

    @model_validator(mode="after")
    def _check_own_names(self) -> Self:
        """Refuse alternative and check paths that name nothing on the resource, repeated check paths and work-link ids."""
        _refuse(self, _shared_problems(self, self.alternatives, self.checks, ("work_links",)))
        return self
