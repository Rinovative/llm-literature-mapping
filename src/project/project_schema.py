"""Records of a literature project: shared types, project settings, taxonomy files, works and resources.

Responsibilities:
  - Declare one frozen pydantic model per record of the project folder (docs/PLAN.md sections 4.2 and 4.4)
  - Validate each record on its own: closed vocabularies, key, implementation-id and OpenAlex-id patterns, locator completeness, edge-type weights,
    matrix codes, the PDF name against the work key and every alternative's field path against its own record
  - Resolve a dotted field path on a record (`resolve_field`), the one rule for the alternative check and its readers

Design principles:
  - Every model forbids unknown fields and coerces nothing, so a YAML value must have the declared type; `schema_version`
    is the integer 1 (YAML `true` and `1.0` are refused) and no number is NaN or infinite
  - A locator claims only what its fields hold: a verified status needs page, a non-blank place and a non-blank quote,
    `needs_review` a non-blank quote; the strings are kept as given
  - The statuses are the closed set of the quote verification, and the work-key and PDF-name lengths those of `project_keys`,
    not second definitions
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

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, ValidationError, model_validator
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
_SELECTOR = r"[A-Za-z0-9_-]+"  # an implementation id, so a field path can select its implementation
_PATH_NAME = rf"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\[{_SELECTOR}\])?"
FIELD_PATH_PATTERN = rf"^{_PATH_NAME}(?:\.{_PATH_NAME})*$"  # "implementations[B023].how"
_PDF_WORDS = r"(?:_[A-Za-z0-9]+)*\.pdf"  # what follows the work key in its PDF name (D6)

WorkKey = Annotated[str, StringConstraints(pattern=WORK_KEY_PATTERN, max_length=keys.MAX_KEY)]
ResourceKey = Annotated[str, StringConstraints(pattern=RESOURCE_KEY_PATTERN, max_length=MAX_RESOURCE_KEY_CHARS)]
Weight = Annotated[float, Field(ge=layout.graph.MIN_WEIGHT, le=layout.graph.MAX_WEIGHT)]
_VERIFIED = ("verified", "verified_normalized")

type _Problem = tuple[tuple[str | int, ...], object, str]  # location in the record, offending value, message


def _filled(text: str | None) -> bool:
    """Whether the text holds more than whitespace."""
    return bool(text and text.strip())


def resolve_field(record: BaseModel, path: str) -> object:
    """Return the value at a dotted field path of the record.

    A segment names a field of the model reached so far or an existing key of a mapping field (`matrix.cells.<column>`);
    a `[id]` selector names the item of that list whose `legacy_id` is the id.

    Raises
    ------
    LookupError
        If the path names nothing on the record; the message says which segment fails and why.

    """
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
            node = next((item for item in items if getattr(item, "legacy_id", None) == selector), None)
            if node is None:
                msg = f"{name!r} holds no item with legacy_id {selector!r}"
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
    """A claim with its locator."""

    text: str
    locator: Locator


class Link(_Record):
    """A labelled URL."""

    label: str
    url: str
    kind: str | None = None


class Alternative(_Record):
    """Another reading of a field that disagrees with the canonical value; `field` is a dotted path inside the record."""

    field: Annotated[str, StringConstraints(pattern=FIELD_PATH_PATTERN)]
    value: JsonValue
    source: SourceRef
    note: str | None = None


def _alternative_problems(record: BaseModel, alternatives: Sequence[Alternative]) -> list[_Problem]:
    """Return a problem for every alternative whose field path names nothing on its record."""
    return [
        (("alternatives", index, "field"), alternative.field, f"{alternative.field!r} does not resolve: {reason}")
        for index, alternative in enumerate(alternatives)
        if (reason := _unresolved(record, alternative.field))
    ]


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

    schema_version: Annotated[int, Field(ge=1, le=1)]  # a strict int: Literal[1] would take YAML `true` and `1.0` for 1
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


class Metadata(_Record):
    """Bibliographic data of a work.

    `authors` holds the display names in author order, `openalex_id` the short OpenAlex work id (`W` and digits) and
    `open_access` the status OpenAlex reports; all three are empty until the work is identified in a bibliographic source.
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
    locator); a cell without an entry has none yet.
    """

    scope: Statement | None = None
    cells: dict[str, str | None] = {}
    labels: dict[str, str] = {}
    locators: dict[str, Locator] = {}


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
    """Position of a relation in the legacy dataset."""

    kind: LegacyEdgeKind
    index: int | None = None
    from_implementation: str | None = None
    to_implementation: str | None = None


class Relation(_Record):
    """Relation of the citing work to a work, or to a building block for `uses_block`."""

    role: RelationRole
    target: str
    detail: str
    citing: Locator
    cited: Locator | None = None
    legacy: RelationLegacy | None = None


class ApplicationEvidence(_Record):
    """Experiment or application evidence of a work."""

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

    @model_validator(mode="after")
    def _check_own_names(self) -> Self:
        """Refuse a PDF name other than the key with further `_word` parts, and alternative paths that name nothing here."""
        problems = _alternative_problems(self, self.alternatives)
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
    """Link of a resource to a work with its role."""

    work: str
    role: ResourceLinkRole
    reason: str
    locator: Locator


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
    """Content of `resources/<key>.yaml`."""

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
    access_note: str | None = None
    described_by: DescribedBy | None = None
    work_links: list[ResourceWorkLink] = []
    product: Product | None = None
    alternatives: list[Alternative] = []

    @model_validator(mode="after")
    def _check_own_names(self) -> Self:
        """Refuse alternative paths that name nothing on the resource."""
        _refuse(self, _alternative_problems(self, self.alternatives))
        return self
