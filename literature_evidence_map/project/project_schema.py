"""Records of a literature project: shared types, project settings, taxonomy files, works and resources.

Responsibilities:
  - Declare one frozen pydantic model per record of the project folder (REFERENCE.md sections 2 and 4)
  - Validate each record on its own: closed vocabularies, key, implementation-id, list-item-id and OpenAlex-id patterns,
    locator completeness, edge-type weights, matrix codes, the PDF name against the work key, every alternative's and
    check's field path against its own record, unique item ids and check paths, a check on page images only at the
    four bibliographic fields (`BIBLIOGRAPHIC_PATHS`) of a work with a bibliography, supporting quotes only for held
    cells, a classification's `method_short` locator only beside its name and beside every checked one, the
    project's claim slots as distinct `Claims` field names, its light outputs as distinct outputs, its slide
    templates as relative paths without `.` or `..` segments (`PROJECT_PATH_PATTERN`; a reader resolves links) and
    its presentation choices (`Presentation`: distinct columns, at least one slide column, a tier choice only with tiers)
    and the name of its aspect list (`aspects_label`: a valid Excel sheet title)
  - Hold a work's checked title-page bibliography (structured author names, the PDF version, the title, byline and year
    locators) and refuse authors and a citation label that differ from it (`project_keys.citation_label`), a missing
    PDF and a locator that cites anything but the declared PDF
  - Hold a work's publication data from Crossref and OpenAlex (`Publication`: one merged set of string values, the
    providers that supplied them), optional so a record without it loads and dumps unchanged
  - Hold the review's records of a work or resource: one check per item path (who checked it and the digest binding the
    item and the PDF text, or for a bibliographic field verified by agent the PDF's page images, `ImageBinding`) and
    the append-only audit of what a correction replaced
  - Hold the slide texts and figure choices of a work's detail slide (`Slide`: four statements, a footnote and at most
    three groups of one or two figures by page and caption)
  - Hold the candidate ledger's records and the search bounds of `project.yaml`: a candidate's discoveries (each route
    with its own fields, no other route's), its normalised DOI and the later hit of a recorded candidate (`CandidateHit`)
  - Hold an entry of the project's one exclusion list (`Exclusion`)
  - Hold a fetch receipt (`FetchReceipt`: every download attempt of a candidate with its https URL and outcome, a reason
    exactly when not fetched, digest and size exactly when fetched, and then HTTP status 200) and the name of a fetched
    PDF (`fetched_pdf_name`), which the receipt's `pdf` must equal for its last fetched attempt
  - Normalise a DOI (`normalize_doi`: lower case, without a `https://doi.org/`, `dx.doi.org` or `doi:` prefix), the one
    normaliser of the repository and the form a candidate's DOI must have
  - Resolve a dotted field path on a record (`resolve_field`, a malformed path refused before resolving), the one rule for
    the alternative and check paths and their readers

Design principles:
  - Every model forbids unknown fields and coerces nothing, so a YAML value must have the declared type; `schema_version`
    is the integer 3 (YAML `true` and `3.0` are refused; `project_store.load_project` names an older format) and no number is
    NaN or infinite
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
  - References between records are only strings here; the store checks them, and the uniqueness of matrix keys, column
    keys and the codes of a matrix, where all files are known
  - A record-level refusal names its field, one validation error per problem, so a reader lists them like field errors

This module does NOT:
  - Read or write files, resolve references between records or check quotes against PDFs
"""

import re
from collections.abc import Collection, Mapping, Sequence
from http import HTTPStatus
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from literature_evidence_map import evidence, layout

from . import project_keys as keys

Artifact = Literal["graph", "workbook", "deck", "catalogue", "pdf", "agent", "openalex", "crossref"]
Language = Literal["de", "en"]
Output = Literal["html", "xlsx", "pptx"]
RelationRole = Literal["cites", "compares", "uses", "extends", "adopts", "uses_block"]
ResourceKind = Literal["dataset", "software", "benchmark", "industrial"]
ResourceLinkRole = Literal["uses", "describes", "implements", "method_reference"]
ClaimName = Literal["result", "limit", "use", "setup", "hardware", "release", "role", "takeaway", "deck_use"]  # the fields of Claims
WeightKey = Literal["cites", "compares", "uses", "extends", "hierarchy", "block", "describes", "refers"]
Column = Literal["citation", "method", "mechanism", "tier", "area", "contribution", "year", "cluster"]  # an overview column of deck or workbook
# The contribution type of a work: one fixed list for every project (`Classification.contribution`)
Contribution = Literal["procedure", "component", "system", "training", "dataset", "evaluation", "software", "measurement", "theory", "review"]
CONTRIBUTION_LABELS: Mapping[str, Mapping[Contribution, str]] = MappingProxyType(  # by project language
    {
        "de": MappingProxyType(
            {
                "procedure": "Verfahren",
                "component": "Komponente",
                "system": "System",
                "training": "Training",
                "dataset": "Datensatz",
                "evaluation": "Bewertung",
                "software": "Software",
                "measurement": "Messung",
                "theory": "Theorie",
                "review": "Übersicht",
            },
        ),
        "en": MappingProxyType(
            {
                "procedure": "Procedure",
                "component": "Component",
                "system": "System",
                "training": "Training",
                "dataset": "Dataset",
                "evaluation": "Evaluation",
                "software": "Software",
                "measurement": "Measurement",
                "theory": "Theory",
                "review": "Review",
            },
        ),
    },
)

# Edge-type weight that draws an edge of the role (REFERENCE.md section 4).
RELATION_WEIGHT_KEY: Mapping[RelationRole, WeightKey] = MappingProxyType(
    {"cites": "cites", "compares": "compares", "uses": "uses", "extends": "extends", "adopts": "extends", "uses_block": "block"},
)
RESOURCE_LINK_WEIGHT_KEY: Mapping[ResourceLinkRole, WeightKey] = MappingProxyType(
    {"uses": "refers", "describes": "describes", "implements": "refers", "method_reference": "refers"},
)

WORK_KEY_PATTERN = r"^(?:[0-9]{4}|nd)[a-z]*_[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*$"
OPENALEX_ID_PATTERN = r"^W[0-9]+$"  # the short form of an OpenAlex work id, without "https://openalex.org/"
SCHEMA_VERSION = 3  # the one version of the project files this version reads and writes
MAX_RESOURCE_KEY_CHARS = 60
RESOURCE_KEY_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
COLUMN_KEY_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$"  # snake_case, so an alternative can name a cell
COLOUR_PATTERN = r"^#[0-9a-fA-F]{6}$"  # a page colour: nothing but this form reaches a style rule
_SELECTOR = r"[A-Za-z0-9_-]+"  # an implementation or list-item id, so a field path can select its item
ITEM_NUMBER_PATTERN = r"[1-9][0-9]{0,8}"  # the number of a list-item id (r<n>, e<n>, l<n>), the one form project_ids counts
_PATH_NAME = rf"[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:\[{_SELECTOR}\])?"
FIELD_PATH_PATTERN = rf"^{_PATH_NAME}(?:\.{_PATH_NAME})*$"  # "implementations[B023].how"
_PDF_WORDS = r"(?:_[A-Za-z0-9]+)*\.pdf"  # what follows the work key in its PDF name (REFERENCE.md section 2)
SEARCH_RUN_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"  # a search run id, also the name of its cache folder and report
_CHAR, _NOT_DOT = r"[^/\\:\x00-\x1f]", r"[^/\\:\x00-\x1f.]"  # a path character: no slash, backslash, colon or control
_SEGMENT = rf"(?:{_NOT_DOT}{_CHAR}*|\.{_NOT_DOT}{_CHAR}*|\.\.{_CHAR}+)"  # a path segment other than . and .. (no look-ahead in pydantic)
PROJECT_PATH_PATTERN = rf"^{_SEGMENT}(?:/{_SEGMENT})*$"  # a relative path that stays in the project folder, unless a link leads out
PDF_SOURCE_PATTERN = r"^(?:https://.+|[^/\\]+)$"  # a download address or a bare file name, no path
FETCHED_DIGEST_CHARS = 12  # hex characters of the sha256 in a fetched PDF's name
_SHEET_TITLE_MAX, _SHEET_TITLE_FORBIDDEN = 31, "[]:*?/\\"  # Excel's rules for a sheet title, which the project's name for its aspects becomes

WorkKey = Annotated[str, StringConstraints(pattern=WORK_KEY_PATTERN, max_length=keys.MAX_KEY)]
ResourceKey = Annotated[str, StringConstraints(pattern=RESOURCE_KEY_PATTERN, max_length=MAX_RESOURCE_KEY_CHARS)]
Weight = Annotated[float, Field(ge=layout.graph.MIN_WEIGHT, le=layout.graph.MAX_WEIGHT)]
FieldPath = Annotated[str, StringConstraints(pattern=FIELD_PATH_PATTERN)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
OpenAlexId = Annotated[str, StringConstraints(pattern=OPENALEX_ID_PATTERN)]
NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]
ProjectPath = Annotated[str, StringConstraints(pattern=PROJECT_PATH_PATTERN)]
Theme = Literal["dark", "light"]
_VERIFIED = ("verified", "verified_normalized")
_DOI_PREFIXES = ("https://", "http://", "doi:")  # what a normalised DOI no longer starts with
_DOI_RESOLVERS = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:")  # what `normalize_doi` strips
# The fields a discovery route needs; `rank` is optional for a query hit, every other routed field is refused.
_ROUTE_FIELDS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"query": ("query",), "reference": ("parent",), "citation": ("parent",), "seed": ()},
)
# The four fields of a work its title-page bibliography decides, the only paths a check on page images (`ImageBinding`) names
BIBLIOGRAPHIC_PATHS = frozenset({"metadata.title", "metadata.authors", "metadata.year", "metadata.citation_label"})

type _Problem = tuple[tuple[str | int, ...], object, str]  # location in the record, offending value, message


def _filled(text: str | None) -> bool:
    """Whether the text holds more than whitespace."""
    return bool(text and text.strip())


def _normalised(doi: str) -> bool:
    """Whether the DOI has the normalised form: non-blank, lower case, no surrounding spaces, no resolver or `doi:` prefix."""
    return bool(doi) and doi == doi.strip().lower() and not doi.startswith(_DOI_PREFIXES)


def _refuse_raw_doi(value: str) -> str:
    if not _normalised(value):
        msg = f"doi {value!r} is not normalised: non-blank, lower case, without surrounding spaces and without a resolver or doi: prefix"
        raise ValueError(msg)
    return value


NormalisedDoi = Annotated[str, AfterValidator(_refuse_raw_doi)]  # a DOI in the form `normalize_doi` gives


def normalize_doi(doi: str) -> str:
    """Return the DOI in lower case without surrounding whitespace and without a resolver or `doi:` prefix."""
    text = doi.strip().lower()
    for prefix in _DOI_RESOLVERS:
        text = text.removeprefix(prefix)
    return text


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


class ImageBinding(_Record):
    """The page images two agreeing readers read: the sha256 of the PDF, its physical pages, of their images and the render profile.

    `images_sha256` is the sha256 of the images' sha256 hex digests in page order, joined by line breaks.
    """

    pdf_sha256: Sha256
    pages: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=2)]
    images_sha256: Sha256
    render: NonBlank

    @field_validator("pages")
    @classmethod
    def _ascending(cls, value: list[int]) -> list[int]:
        if value != sorted(set(value)):
            msg = "pages must be ascending and distinct"
            raise ValueError(msg)
        return value


class Check(_Record):
    """Acceptance of one item of a record by the review; `digest` binds the item's value and its evidence (`project_checks`).

    The evidence is the page texts of a check by code, or the page images of a bibliographic field verified by agent,
    which its owner admits only at `BIBLIOGRAPHIC_PATHS` of a work with a bibliography.
    """

    field: FieldPath
    outcome: Literal["confirmed", "corrected", "added"]
    digest: Sha256
    evidence: EvidenceBinding | ImageBinding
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


def _shared_problems(
    record: BaseModel, alternatives: Sequence[Alternative], checks: Sequence[Check], lists: Sequence[str], imaged: Collection[str] = ()
) -> list[_Problem]:
    """Return a problem for every alternative or check whose path names nothing, every repeated check path and list-item id.

    A check on page images (`ImageBinding`) at a path outside `imaged`, the paths of the record that take one, is one too.
    """
    paths = [("alternatives", index, item.field) for index, item in enumerate(alternatives)]
    paths += [("checks", index, item.field) for index, item in enumerate(checks)]
    problems: list[_Problem] = [
        ((name, index, "field"), path, f"{path!r} does not resolve: {reason}") for name, index, path in paths if (reason := _unresolved(record, path))
    ]
    imaging = "on page images: only the four bibliographic fields of a work with a bibliography take one"
    problems += [
        (("checks", index, "evidence"), check.field, f"a check of {check.field!r} {imaging}")
        for index, check in enumerate(checks)
        if isinstance(check.evidence, ImageBinding) and check.field not in imaged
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
    """A literature tier; `core` marks the tiers that count as core works; key and label name its PDF subfolder."""

    key: str
    label: str
    description: str
    core: bool

    @field_validator("key", "label")
    @classmethod
    def _check_folder_name(cls, value: str) -> str:
        keys.folder_name(value)  # refused at load, not at the first filing (`project_sorting.pdf_folder`)
        return value


class MatrixColumn(_Record):
    """One column of a matrix; the key is a field-path name (`matrix.cells.<key>`), unique over all matrices of the project."""

    key: Annotated[str, StringConstraints(pattern=COLUMN_KEY_PATTERN)]
    label: str


class Colour(_Record):
    """A colour the page draws in its light and in its dark theme, each as `#rrggbb`."""

    light: Annotated[str, StringConstraints(pattern=COLOUR_PATTERN)]
    dark: Annotated[str, StringConstraints(pattern=COLOUR_PATTERN)]


class MatrixCode(_Record):
    """One code of a matrix's code list; codes combine with `+` in a cell, so a code is not empty and holds no `+`.

    A code with a `colour` is drawn in it on the matrix card of a work.
    """

    code: Annotated[str, StringConstraints(pattern=r"^[^+]+$")]
    meaning: str
    colour: Colour | None = None


class MatrixSpec(_Record):
    """One matrix of a project: its columns and the code list of their cells (the store checks key, columns and codes for repetitions)."""

    key: str
    label: str
    columns: list[MatrixColumn] = []
    codes: list[MatrixCode] = []


class SearchSettings(_Record):
    """Bounds of a search (`search` in `project.yaml`): the query pages, the parents read and the references and citation pages per parent."""

    pages_per_query: Annotated[int, Field(ge=1, le=10)] = 2
    parents_per_level: Annotated[int, Field(ge=1, le=200)] = 40
    references_per_parent: Annotated[int, Field(ge=1, le=500)] = 50
    citation_pages_per_parent: Annotated[int, Field(ge=0, le=10)] = 2


class Presentation(_Record):
    """How the outputs order a project's works (`presentation` in `project.yaml`); the defaults are the look before the choice.

    `slide_columns` and `xlsx_columns` are the overview columns of deck and workbook in their order, `graph_colours` the
    colouring the graph page starts with; a work without a value of a column gets an empty cell. The deck's overview
    groups by the project's topic clusters and sub-themes, the one sorting of the outputs (`project_sorting`).
    """

    slide_columns: Annotated[list[Column], Field(min_length=1)] = ["citation", "method", "mechanism", "tier"]
    xlsx_columns: list[Column] = ["citation", "year", "tier", "cluster", "method", "area", "contribution"]
    graph_colours: Literal["year", "tier"] = "year"

    @field_validator("slide_columns", "xlsx_columns")
    @classmethod
    def _refuse_repeated_columns(cls, value: list[str], info: ValidationInfo) -> list[str]:
        if repeated := sorted({name for name in value if value.count(name) > 1}):
            msg = f"{info.field_name} repeat columns: {repeated}"
            raise ValueError(msg)
        return value


class ProjectSettings(_Record):
    """Content of `project.yaml`; `search` is optional, its defaults apply to a project that does not set it.

    `light_outputs` names the outputs built light, every other one is built dark; `slide_templates` names per theme a
    pptx relative to the project folder that the deck of that theme is built on (without one, its built-in design);
    `presentation` chooses the order and columns of the outputs (`Presentation`), a tier choice only with tiers;
    `aspects_label` is the project's name for its optional aspect list (`aspects.yaml`), which the workbook shows as a
    sheet title: 1 to 31 characters without a character Excel forbids there (`[`, `]`, `:`, `*`, `?`, `/`, backslash) and
    without leading or trailing whitespace. `literature` names the existing literature the project starts from
    (`sources_collect`): files and folders, absolute or relative to the project folder, and `zotero:<collection>`; with `search_allowed` false the
    project only orders these works, with true it may search further.
    """

    schema_version: Annotated[int, Field(ge=SCHEMA_VERSION, le=SCHEMA_VERSION)]  # a strict int: Literal[3] would take YAML `3.0` for 3
    name: str
    title: str
    language: Language
    outputs: list[Output] = []
    light_outputs: list[Output] = []
    slide_templates: dict[Theme, ProjectPath] = {}
    literature: list[NonBlank] = []
    search_allowed: bool
    search: SearchSettings = SearchSettings()
    inclusion_criteria: list[str] = []
    edge_type_weights: EdgeTypeWeights
    tiers: list[Tier] = []
    matrices: list[MatrixSpec] = []
    claims: list[ClaimName] = ["result", "limit"]  # the claim slots the project uses, each a review item of every work
    presentation: Presentation = Presentation()
    aspects_label: str | None = None

    @field_validator("aspects_label")
    @classmethod
    def _check_aspects_label(cls, value: str | None) -> str | None:
        if value is not None and not (
            0 < len(value) <= _SHEET_TITLE_MAX and value == value.strip() and not any(char in _SHEET_TITLE_FORBIDDEN for char in value)
        ):
            msg = f"aspects_label must be 1 to {_SHEET_TITLE_MAX} characters without any of [ ] : * ? / \\ and without leading or trailing whitespace"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _check_tier_choices(self) -> Self:
        """Refuse a tier colouring of a project without tiers, and slide columns that would then be empty."""
        if not self.tiers:
            presentation = self.presentation
            problems: list[_Problem] = []
            if presentation.graph_colours == "tier":
                problems.append((("presentation", "graph_colours"), "tier", "presentation.graph_colours tier needs the project's tiers"))
            if presentation.slide_columns == ["tier"]:  # the deck drops the tier column without tiers
                columns = presentation.slide_columns
                problems.append((("presentation", "slide_columns"), columns, "presentation.slide_columns needs a column besides tier"))
            _refuse(self, problems)
        return self

    @field_validator("claims", "light_outputs")
    @classmethod
    def _refuse_repeated_names(cls, value: list[str], info: ValidationInfo) -> list[str]:
        if repeated := sorted({name for name in value if value.count(name) > 1}):
            msg = f"{info.field_name} repeat names: {repeated}"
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
    """Entry of `topic_clusters.yaml`; the memberships live on the works.

    An entry with a `parent` is a sub-theme of the cluster it names (two levels; the store checks the parent); `short`
    names its folder below `pdfs/`.
    """

    key: str
    label: str
    short: str
    parent: str | None = None

    @field_validator("short")
    @classmethod
    def _check_folder_name(cls, value: str) -> str:
        keys.folder_name(value)  # refused at load, not at the first filing (`project_sorting.sections`)
        return value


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
    """Entry of `building_blocks.yaml`."""

    id: str
    name: str
    description: str
    hierarchy: list[HierarchyChild] = []


class CodeLabel(_Record):
    """Entry of `method_families.yaml` and `aspects.yaml`."""

    code: str
    label: str


class KeywordGroup(_Record):
    """Entry of `keywords.yaml`; with `menu` the page shows the group as a filter menu of its own instead of among the keywords."""

    group: str
    terms: list[str] = []
    menu: bool = False


class VocabularyEntry(_Record):
    """Entry of `areas.yaml` and, with its family, `methods.yaml`: a value a classification stores (`name`), when to choose it, whether it is retired.

    A retired entry is no new choice; a work that stores it keeps it valid (`project_store.classification_problems`).
    """

    name: NonBlank
    description: str
    retired: bool = False


class MethodEntry(VocabularyEntry):
    """Entry of `methods.yaml`: `family` is a code of `method_families.yaml`, a method tag of every work of the method in the graph projection."""

    family: str | None = None


# ---------------------------------------------------------------- works/<key>.yaml
class PdfFile(_Record):
    """The filed PDF of a work; `source` is the download address of a fetched one, else the bare name of the file given, never a path."""

    name: str
    sha256: str | None = None
    source: Annotated[str, StringConstraints(pattern=PDF_SOURCE_PATTERN)] | None = None


class OpenAccess(_Record):
    """Open-access status of a work as its bibliographic source reports it, with the source's best open-access URL."""

    is_oa: bool
    url: str | None = None


class Publication(_Record):
    """The publication data of a work as the databases give it, not checked against the PDF (`sources_publication`).

    `providers` names the providers that supplied at least one value: `["crossref"]` (Crossref alone),
    `["crossref", "openalex"]` (OpenAlex filled fields Crossref left empty) or `["openalex"]` (OpenAlex alone). `type`
    is the work type in the vocabulary of the first provider (Crossref `journal-article`, `proceedings-article`,
    `book-chapter`, ...; OpenAlex `article`, `book-chapter`, ...). `container` is the journal, proceedings or book title
    and `container_kind` its kind as OpenAlex reports it. Numbering is kept as given, as strings: `pages` is a range
    `first-last` or a lone page.
    """

    providers: list[Literal["crossref", "openalex"]]
    type: NonBlank | None = None
    container: NonBlank | None = None
    container_kind: Literal["journal", "proceedings", "book", "repository"] | None = None
    volume: NonBlank | None = None
    issue: NonBlank | None = None
    pages: NonBlank | None = None
    article_number: NonBlank | None = None
    publisher: NonBlank | None = None

    @field_validator("providers")
    @classmethod
    def _check_providers(cls, value: list[str]) -> list[str]:
        if value not in (["crossref"], ["openalex"], ["crossref", "openalex"]):
            msg = "providers is ['crossref'], ['openalex'] or ['crossref', 'openalex']"
            raise ValueError(msg)
        return value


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


class SourceCandidate(_Record):
    """A source row of an earlier record's identity item, kept as the earlier lookup pinned it; nothing writes it any more.

    `venue` is the source's journal or proceedings, `locations` its landing-page and PDF URLs, `year_doi` a DOI-dated
    year string the earlier lookup recorded, and `doi_refused` why the row's DOI is not its own (None when it is or the
    row has none).
    """

    source: Literal["openalex", "crossref"]
    id: Annotated[str, StringConstraints(pattern=OPENALEX_ID_PATTERN)] | None = None
    doi: str | None = None
    title: str | None = None
    authors: list[str] = []
    year: int | None = None
    publication_date: str | None = None
    venue: str | None = None
    type: str | None = None
    locations: list[str] = []
    open_access: OpenAccess | None = None
    year_doi: str | None = None
    doi_refused: str | None


class IdentityLookup(_Record):
    """A completed bounded lookup an accepted identity proposal requested: what was queried, its outcome and the rows it pinned.

    `outcome` is `exact` (the DOI or arXiv id resolved), `related` (a title search answered) or `miss` (no row); `ref`
    names the proposal, which the lookup consumes (a failed lookup records nothing and is retried).
    """

    kind: Literal["doi", "arxiv", "title"]
    query: NonBlank
    outcome: Literal["exact", "related", "miss"]
    run: str
    ref: Sha256
    candidates: list[SourceCandidate] = []


class Identification(_Record):
    """The pinned identity inputs of a work the code could not identify: why, the rows its route found and the lookups since."""

    reason: str
    candidates: list[SourceCandidate] = []
    lookups: list[IdentityLookup] = []


class IdentityEvidence(_Record):
    """The PDF evidence an accepted identity proposal stood on (`review_gate`), kept so later passes need not repeat the title check.

    `branch` is `select` (an offered source row) or `pdf` (the document identified from its PDF alone); `ref` names the
    proposal (`review_model.candidate_ref`), which this evidence in a record marks as consumed; `link` names the checked
    version link of a selected row whose title the PDF does not print; `binding` the page texts it was verified on, or
    the title-page images two agreeing image readers read (`ImageBinding`, its locators `unverified`).
    """

    branch: Literal["select", "pdf"]
    run: str
    ref: Sha256
    title: Locator | None = None
    byline: Locator
    identifier: Locator | None = None
    year: Locator | None = None
    link: str | None = None
    binding: EvidenceBinding | ImageBinding


class Metadata(_Record):
    """Bibliographic data of a work.

    `authors` holds the display names in author order, `openalex_id` the short OpenAlex work id (`W` and digits) and
    `open_access` the status OpenAlex reports. `identified_from` names the source chosen by the work's first successful
    identification (OpenAlex with the work id, else Crossref with the DOI); that identification replaced each bibliographic
    field the source reports, and a field the source omits kept its existing value. None means no identification has
    succeeded yet; the fields may still hold earlier values. `bibliography` holds the title-page bibliography the review
    checked; when it is set, `authors` are its names' display names, `citation_label` is `project_keys.citation_label`
    of its families and the year, and `pdf` is declared, which every locator of the bibliography cites (artifact `pdf`,
    ref the PDF name), so renaming the PDF rewrites the refs with it. `identification` holds the pinned identity inputs of
    a work not identified yet with a filed PDF (cleared by its identification), `looked_up` the refs of the completed
    lookups those inputs held, and `identity`
    the PDF evidence of an identification by an accepted identity proposal. A work identified from its PDF alone names
    the PDF in `identified_from` (artifact `pdf`). `publication` holds the publication data from the databases
    (`Publication`), None when not looked up or nothing found.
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
    publication: Publication | None = None
    identification: Identification | None = None
    looked_up: list[Sha256] | None = None
    identity: IdentityEvidence | None = None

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
    """Tier, topic cluster, area, contribution type and method classification of a work, the one bundle the review checks.

    `contribution` is None in a record no review classified yet (a legacy or imported one). `method_short_locator` is
    the verified quote of `method_short` the review's gate stored with it, part of the bundle its check binds; a
    legacy or imported `method_short` has none, a checked one always (`Work`).
    """

    tier: str | None = None
    core: bool
    area: str | None = None
    contribution: Contribution | None = None
    method: str | None = None
    method_short: str | None = None
    method_short_locator: Locator | None = None
    method_tags: list[str] = []
    cluster: str | None = None
    also_clusters: list[str] = []

    @model_validator(mode="after")
    def _check_locator(self) -> Self:
        if self.method_short_locator is not None and self.method_short is None:
            msg = "a method_short_locator needs its method_short"
            raise ValueError(msg)
        return self


class Display(_Record):
    """Texts and slide numbers the outputs show."""

    title: str
    description: str | None = None
    keywords: list[str] = []
    specific_terms: list[str] = []
    display_keywords: list[str] = []
    deck_slide: int | None = None
    detail_slide: int | None = None


class Claims(_Record):
    """Authored statements about the work by slot; a project uses the slots it needs."""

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

    The columns of all matrices of the project share the mappings, since a column key names its matrix.
    `labels` holds, by column key, the label the source writes for this work, only where it names a specific form that
    differs from the column's label in `project.yaml` (a contrast column written as "Kontrast" or "Bildkontrast").
    `locators` holds, by column key, the PDF evidence of a cell (REFERENCE.md section 4: a verified cell has a PDF
    locator); a cell without an entry has none yet. `supporting` holds, by column key of a held cell, further quotes.
    """

    scope: Statement | None = None
    cells: dict[str, str | None] = {}
    labels: dict[str, str] = {}
    locators: dict[str, Locator] = {}
    supporting: dict[str, list[Locator]] = {}


class Assignment(_Record):
    """Assignment of an implementation to a building block for a guiding question, each named by its id."""

    block: str
    question: str


class Implementation(_Record):
    """One implementation of a work; its `legacy_id` selects it in a field path, its `how` locator comes from the legacy paper page and spot."""

    legacy_id: Annotated[str, StringConstraints(pattern=rf"^{_SELECTOR}$")]
    name: str
    question: str
    task: str
    how: Statement
    transfer: Statement | None = None
    aspects: list[str] = []
    transfer_aspects: list[str] = []
    assignments: list[Assignment] = []
    target: Link | None = None


class Relation(_Record):
    """Relation of the citing work to a work, or to a building block for `uses_block`; `id` selects it in a field path."""

    id: Annotated[str, StringConstraints(pattern=rf"^r{ITEM_NUMBER_PATTERN}$")]
    role: RelationRole
    target: str
    detail: str
    citing: Locator
    cited: Locator | None = None


class ApplicationEvidence(_Record):
    """Experiment or application evidence of a work; `id` selects it in a field path."""

    id: Annotated[str, StringConstraints(pattern=rf"^e{ITEM_NUMBER_PATTERN}$")]
    role: str
    description: str
    locators: list[Locator] = []


class SlideFigure(_Record):
    """A figure the agent chose for a slide: its 1-based physical page and a quote of its caption from the caption's start."""

    page: Annotated[int, Field(ge=1)]
    caption: NonBlank


class Slide(_Record):
    """The texts and figures of a work's detail slide, as the agent filed them; a work with a statement text gets one.

    The four statements fill the slide's fields, `footnote` the line below them; `figures` holds at most three groups
    of one or two figures, each group a figure slide. The deck build verifies the captions and crops the figures.
    """

    problem: Statement | None = None
    core: Statement | None = None
    results: Statement | None = None
    scope: Statement | None = None
    footnote: str | None = None
    figures: Annotated[list[Annotated[list[SlideFigure], Field(min_length=1, max_length=2)]], Field(max_length=3)] = []


class Work(_Record):
    """Content of `works/<key>.yaml`."""

    key: WorkKey
    legacy_id: str
    metadata: Metadata
    classification: Classification
    display: Display
    claims: Claims = Claims()  # plain defaults, no factories: `project_store.dump_record` leaves out only those
    links: WorkLinks = WorkLinks()
    matrix: WorkMatrix = WorkMatrix()
    implementations: list[Implementation] = []
    relations: list[Relation] = []
    application_evidence: list[ApplicationEvidence] = []
    slide: Slide | None = None
    alternatives: list[Alternative] = []
    checks: list[Check] = []
    audit: list[AuditEntry] = []

    @model_validator(mode="after")
    def _check_own_names(self) -> Self:
        """Refuse a bad PDF name, unresolved or repeated paths, repeated item ids and supporting quotes of no held cell.

        The PDF name must be the key with further `_word` parts; alternative and check paths must name something here; a
        check on page images names one of `BIBLIOGRAPHIC_PATHS` of a work with a bibliography; a checked classification's
        `method_short` has its locator.
        """
        imaged = BIBLIOGRAPHIC_PATHS if self.metadata.bibliography is not None else ()
        problems = _shared_problems(self, self.alternatives, self.checks, ("relations", "application_evidence"), imaged)
        problems += [
            (("matrix", "supporting", column), column, f"supporting quotes of column {column!r}, which cells does not hold")
            for column in self.matrix.supporting
            if column not in self.matrix.cells
        ]
        checked = any(check.field == "classification" for check in self.checks)
        if checked and self.classification.method_short is not None and self.classification.method_short_locator is None:
            problems.append((("classification", "method_short_locator"), None, "a checked classification's method_short needs its locator"))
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
        """Refuse alternative and check paths naming nothing on the resource, repeated check paths and work-link ids, any check on page images."""
        _refuse(self, _shared_problems(self, self.alternatives, self.checks, ("work_links",)))
        return self


# ---------------------------------------------------------------- candidates/
class OaLocation(_Record):
    """An open-access location of a candidate as OpenAlex reports it: PDF and landing URL, version and licence."""

    pdf_url: str | None = None
    landing_url: str | None = None
    is_oa: bool
    version: str | None = None
    license: str | None = None


class Discovery(_Record):
    """How a search run found a candidate: a query hit, or a reference or citation of a parent.

    A query hit names its query text and optional rank, the 1-based position of the hit in its query's results across
    pages; a reference or citation names its parent's OpenAlex id. The route `seed` carries no further field: the fetch
    records a work it looked up by name this way.
    """

    run: Annotated[str, StringConstraints(pattern=SEARCH_RUN_PATTERN)]  # also the name of its file (`project_candidates`)
    route: Literal["query", "reference", "citation", "seed"]
    query: NonBlank | None = None
    parent: OpenAlexId | None = None
    rank: Annotated[int, Field(ge=1)] | None = None

    @model_validator(mode="after")
    def _check_route(self) -> Self:
        """Refuse a route without its fields and a field another route uses."""
        needed = _ROUTE_FIELDS[self.route]
        allowed = {*needed, "rank"} if self.route == "query" else set(needed)
        problems: list[_Problem] = [((name,), None, f"route {self.route} needs {name}") for name in needed if getattr(self, name) is None]
        problems += [
            ((name,), getattr(self, name), f"route {self.route} does not use {name}")
            for name in ("query", "parent", "rank")
            if name not in allowed and getattr(self, name) is not None
        ]
        _refuse(self, problems)
        return self


class Candidate(_Record):
    """A work a search found, keyed by its OpenAlex id, with its provenance (the ledger `project_candidates`).

    `doi` is normalised (`normalize_doi`: lower case, no resolver or `doi:` prefix); `discoveries` are append-only.
    """

    id: OpenAlexId
    doi: NormalisedDoi | None = None
    title: str
    authors: list[str] = []
    year: int | None = None
    type: str | None = None
    abstract: str | None = None
    locations: list[OaLocation] = []
    discoveries: Annotated[list[Discovery], Field(min_length=1)]


class CandidateHit(_Record):
    """A later hit of a candidate the ledger holds: its discovery and, only where it fills a missing one, the DOI."""

    id: OpenAlexId
    discoveries: Annotated[list[Discovery], Field(min_length=1)]
    doi: NormalisedDoi | None = None


# ---------------------------------------------------------------- exclusions.yaml
class Exclusion(_Record):
    """Entry of `exclusions.yaml`: a candidate (OpenAlex id), work or resource (key) the project leaves out, with the reason."""

    id: NonBlank
    reason: NonBlank


# ---------------------------------------------------------------- fetched/
def fetched_pdf_name(candidate: str, sha256: str) -> str:
    """Return the file name of a fetched PDF: `<candidate id>-<first 12 hex of its sha256>.pdf`."""
    return f"{candidate}-{sha256[:FETCHED_DIGEST_CHARS]}.pdf"


class FetchAttempt(_Record):
    """A download of one open-access location of a candidate: the https PDF URL, the outcome and the location's version and licence.

    `fetched` holds HTTP status 200, the sha256 and size of the published PDF and no reason; `rejected` (never tried
    again) and `failed` (transient, tried again) hold the reason and neither digest nor size; `status` is the last HTTP
    status where there was one.
    """

    url: Annotated[str, StringConstraints(pattern=r"^https://")]
    outcome: Literal["fetched", "rejected", "failed"]
    reason: NonBlank | None = None
    status: int | None = None
    sha256: Sha256 | None = None
    size: Annotated[int, Field(ge=1)] | None = None
    version: str | None = None
    license: str | None = None

    @model_validator(mode="after")
    def _check_outcome(self) -> Self:
        """Refuse a digest or size unless fetched, a reason or a status other than 200 when fetched, and the lack of either where it belongs."""
        fetched = self.outcome == "fetched"
        problems: list[_Problem] = [
            ((name,), getattr(self, name), f"{name} is set exactly when the outcome is fetched")
            for name in ("sha256", "size")
            if (getattr(self, name) is not None) != fetched
        ]
        if (self.reason is not None) == fetched:
            problems.append((("reason",), self.reason, "a reason is set exactly when the outcome is not fetched"))
        if fetched and self.status != HTTPStatus.OK:
            problems.append((("status",), self.status, f"a fetched attempt has HTTP status {HTTPStatus.OK.value}"))
        _refuse(self, problems)
        return self


class FetchReceipt(_Record):
    """Content of `fetched/<id>.yaml`: every download attempt of a candidate in order and the name of its published PDF.

    `pdf` is set exactly when an attempt is fetched, as the name (`fetched_pdf_name`) of the PDF of the last such attempt.
    """

    candidate: OpenAlexId
    attempts: Annotated[list[FetchAttempt], Field(min_length=1)]
    pdf: str | None = None

    @model_validator(mode="after")
    def _check_pdf(self) -> Self:
        """Refuse a PDF name that is not the name of the last fetched attempt's PDF, or none."""
        digests = [attempt.sha256 for attempt in self.attempts if attempt.sha256 is not None]
        expected = fetched_pdf_name(self.candidate, digests[-1]) if digests else None
        if self.pdf != expected:
            _refuse(self, [(("pdf",), self.pdf, f"pdf must be {expected!r}, the PDF of the last fetched attempt")])
        return self
