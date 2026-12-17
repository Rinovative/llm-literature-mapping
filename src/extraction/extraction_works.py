"""Extraction of the judgement fields of new works: the prepare and ingest halves of the agent step (docs/PLAN.md 4.3, 4.4, 4.5, D2).

Responsibilities:
  - Refuse every work of a batch that already holds a judgement: claims result or limit, matrix scope, a filled cell or a
    matrix locator, an implementation, a relation other than an OpenAlex `cites` relation, or a classification field
  - Prepare: write the page texts of every work of the batch (`<key>.pages.txt`) and one task (`extraction.task.yaml`) with
    the instructions (the answer structure among them, stated from the answer models' field names), the project title and
    inclusion criteria the judgements serve, the project language, the project vocabulary and per work its context, PDF
    sha256 and relation candidates (its OpenAlex `cites` targets and the other works of the batch)
  - Ingest: check the answer file (`extraction.answer.yaml`) item by item against the vocabulary, the candidates and the PDF
    quotes, publish the report (`extraction_report.md`), then write the accepted items into the work records
  - Return every item's outcome as `ExtractionReport`, the input of the model comparison

Design principles:
  - Fail closed before anything is written: a folder inside the project folder, an unknown, repeated or missing work key, a
    work with a judgement, a missing PDF or a sha256 mismatch, a task that differs from what prepare would write now, an
    answer file that breaks the structure, names a work outside the task or repeats one, an implementation id that another
    work holds (never renumbered), or an existing output file refuses the whole call
  - Ids, codes, roles and targets are plain strings and pages plain integers in the answer, so an unknown value or a page
    outside the PDF refuses only its item; an implementation is accepted or refused as a whole
  - Only works without judgements are extracted, so nothing is merged with legacy values; the `cites` relations stay
  - Every changed work is validated by the schema, and the report is published, before the first record is written, so a
    failed publication leaves every record unchanged; the folder must load afterwards

This module does NOT:
  - Capture bibliographic fields, citation edges or PDF identity, select pages by code (D11), call an agent, or re-check
    legacy statements (the quote back-fill does)

Notes:
  Items and their paths:
    `classification.tier`, `.cluster`, `.also_clusters`, `.method_tags`; `claims.result`, `claims.limit`, `matrix.scope`;
    `matrix.cells.<column>`; `implementations[<n>]` and `relations[<n>]` with n the 1-based answer position; `work` for a
    task work without an answer entry.
  Outcomes:
    `verified`, `verified_normalized` and `needs_review` (quote accepted) and `accepted` (no quote needed) are written;
    `refused` and `unanswered` write nothing. An implementation gets `legacy_id` `<key>-i<n>`, so a refused one leaves a gap.

"""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src import common, evidence
from src.project import project_ids
from src.project import project_schema as schema
from src.project import project_store as store

from . import extraction_inputs as inputs

Outcome = Literal["verified", "verified_normalized", "needs_review", "accepted", "refused", "unanswered"]
OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)
TASK_FILE = "extraction.task.yaml"
ANSWER_FILE = "extraction.answer.yaml"
REPORT_FILE = "extraction_report.md"
ROLES: Mapping[str, str] = MappingProxyType(
    {
        "extends": "builds directly on the cited method and changes or extends it",
        "uses": "uses the cited method, data or software as it is",
        "compares": "compares its results or method with the cited work",
    },
)
_ACCEPTED: Mapping[evidence.quotes.QuoteStatus, Outcome] = MappingProxyType(
    {"verified": "verified", "verified_normalized": "verified_normalized", "needs_review": "needs_review"},
)
_NOT_APPLICABLE = chr(0x2013)  # the en dash code of the matrix, spelled out so no editor turns it into a hyphen
_NO_EVIDENCE = frozenset({"?", _NOT_APPLICABLE})  # the matrix codes "no reliable evidence" and "not applicable"
_TRANSFER_LOCATOR = schema.Locator(status="unverified", source=schema.SourceRef(artifact="agent", ref="extraction"))

_Text = Annotated[str, StringConstraints(pattern=r"\S")]  # holds more than whitespace


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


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
    """The values an answer may use; `method_tags` are the method families, `roles` the relation roles with their meaning."""

    tiers: list[TierEntry]
    clusters: list[ClusterEntry]
    questions: list[schema.GuidingQuestion]
    blocks: list[BlockEntry]
    physics: list[schema.CodeLabel]
    method_tags: list[schema.CodeLabel]
    matrix: MatrixEntry | None
    roles: dict[str, str]


class Candidate(_Strict):
    """A work a relation may target; `cited` says whether OpenAlex lists it as cited."""

    key: str
    title: str
    year: int | None
    cited: bool


class TaskWork(_Strict):
    """A work of the task: the context code captured, its page file, the sha256 of its PDF and its relation candidates in key order."""

    key: str
    title: str
    year: int | None
    authors: list[str]
    doi: str | None
    page_file: str
    pages: int
    pdf_sha256: str
    candidates: list[Candidate]


class ExtractionTask(_Strict):
    """Content of `extraction.task.yaml`."""

    instructions: list[str]
    project: str
    inclusion_criteria: list[str]
    language: str
    vocabulary: Vocabulary
    works: list[TaskWork]


class Evidence(_Strict):
    """A statement text with its quote, the page where the quote starts and its place."""

    text: _Text
    page: int
    place: _Text
    quote: _Text


class CellAnswer(_Strict):
    """A matrix cell: its code and, for an evidence code, page, place and quote."""

    code: str
    page: int | None = None
    place: _Text | None = None
    quote: _Text | None = None


class ImplementationAnswer(_Strict):
    """An implementation; `question`, `blocks` and the physics lists hold vocabulary ids and codes."""

    name: _Text
    question: str
    specific_question: _Text | None = None
    task: _Text
    blocks: Annotated[list[str], Field(min_length=1)]
    physics: list[str] = []
    transfer_physics: list[str] = []
    how: Evidence
    transfer: _Text | None = None


class RelationAnswer(_Strict):
    """A typed relation to a candidate with the quote of the citing work."""

    target: str
    role: str
    detail: _Text
    page: int
    place: _Text
    quote: _Text


class WorkAnswer(_Strict):
    """The answers for one task work; a null or empty field is no item."""

    key: str
    tier: str | None = None
    cluster: str | None = None
    also_clusters: list[str] = []
    method_tags: list[str] = []
    result: Evidence | None = None
    limit: Evidence | None = None
    scope: Evidence | None = None
    cells: dict[str, CellAnswer] = {}
    implementations: list[ImplementationAnswer] = []
    relations: list[RelationAnswer] = []


class ExtractionAnswer(_Strict):
    """Content of `extraction.answer.yaml`."""

    works: list[WorkAnswer]


def _fields(model: type[BaseModel]) -> str:
    """Return the field names of an answer model as `{a, b}`, so the instructions state the structure the models check."""
    return "{" + ", ".join(model.model_fields) + "}"


# After the answer models, whose field names the last lines state.
_INSTRUCTIONS = (
    "Read the page texts of the works (<key>.pages.txt); every paper of the batch may be read.",
    "Title, authors, year and DOI are context captured by code; answer only the judgement fields.",
    "Judge tier, cluster, also_clusters and transfer against the project named in project and its inclusion_criteria.",
    "Write text, detail, name, task, specific_question and transfer in the task language; quote verbatim from the page texts "
    "in the language of the PDF, never translated or paraphrased.",
    f"A quote holds at least {evidence.quotes.MIN_QUOTE_CHARS} letters and digits; page is the PDF page (=== page <n> ===) "
    "on which it starts; place names the section, figure or table.",
    "Use only the keys, ids and codes of the vocabulary: tier and cluster are keys, also_clusters a list of cluster keys, "
    "method_tags a list of method family codes, question a guiding question id, blocks a list of block ids, physics and "
    "transfer_physics lists of physics codes; cell codes combine with +.",
    "Write every string in double quotes, because YAML reads an unquoted NO, Yes, On or Off as a boolean; page is a plain integer.",
    "Answer every matrix column: an evidence code with page, place and quote; ? when the paper gives no reliable evidence and "
    f"{_NOT_APPLICABLE} when the quantity does not apply to the model, neither needs a quote.",
    "List a relation only to a candidate of its work, with role extends, uses or compares; a plain citation is not listed.",
    "An implementation names a guiding question id, at least one block id and how with text, page, place and quote; "
    "transfer is the project's own reading of what carries over and has no quote.",
    "Leave a field other than a matrix column null or empty when the paper does not support it.",
    f"Write {ANSWER_FILE} with works: a list with at most one entry per task work, each {_fields(WorkAnswer)}.",
    f"result, limit and scope: null or {_fields(Evidence)}.",
    f"cells: a map from column key to {{code}} or {_fields(CellAnswer)}.",
    f"implementations: a list of {_fields(ImplementationAnswer)}, with how as {_fields(Evidence)}.",
    f"relations: a list of {_fields(RelationAnswer)}.",
)


@dataclass(frozen=True, slots=True)
class ItemOutcome:
    """Outcome of one item: its work and path, the check's or refusal's reason, the stated and found page and the score."""

    work: str
    item: str
    outcome: Outcome
    reason: str
    stated_page: int | None
    found_page: int | None
    score: float | None


@dataclass(frozen=True, slots=True)
class ExtractionReport:
    """The item outcomes per work in task order and the path of the published report."""

    items: tuple[ItemOutcome, ...]
    path: Path

    def totals(self) -> dict[Outcome, int]:
        """Return the number of items per outcome, every outcome listed."""
        counts = Counter(item.outcome for item in self.items)
        return {outcome: counts[outcome] for outcome in OUTCOMES}


@dataclass(frozen=True, slots=True)
class _Work:
    """What the checks of one work's answer need."""

    key: str
    vocabulary: Vocabulary
    core: Mapping[str, bool]  # by tier key
    candidates: frozenset[str]
    pdf: str
    pages: tuple[str, ...]


def _openalex_cites(relation: schema.Relation) -> bool:
    """Whether the relation is a citation edge the identification step took from OpenAlex."""
    return relation.role == "cites" and relation.citing.source.artifact == "openalex"


def _judgements(work: schema.Work) -> list[str]:
    """Return the paths of the judgement fields the work already holds."""
    classification = work.classification
    return [
        *(f"claims.{name}" for name in ("result", "limit") if getattr(work.claims, name) is not None),
        *(["matrix.scope"] if work.matrix.scope is not None else []),
        *(f"matrix.cells.{column}" for column, code in work.matrix.cells.items() if code),
        *(f"matrix.locators.{column}" for column in work.matrix.locators),
        *(["implementations"] if work.implementations else []),
        *(f"relations[{relation.id}]" for relation in work.relations if not _openalex_cites(relation)),
        *(f"classification.{name}" for name in ("tier", "cluster", "also_clusters", "method_tags") if getattr(classification, name)),
    ]


def _vocabulary(loaded: store.Project) -> Vocabulary:
    """Return the vocabulary of the project."""
    taxonomy, matrix = loaded.taxonomy, loaded.settings.matrix
    return Vocabulary(
        tiers=[TierEntry(key=tier.key, label=tier.label, description=tier.description) for tier in loaded.settings.tiers],
        clusters=[ClusterEntry(key=cluster.key, label=cluster.label) for cluster in taxonomy.topic_clusters],
        questions=list(taxonomy.guiding_questions),
        blocks=[BlockEntry(id=block.id, name=block.name, description=block.description) for block in taxonomy.building_blocks],
        physics=list(taxonomy.physics),
        method_tags=list(taxonomy.method_families),
        matrix=None if matrix is None else MatrixEntry(label=matrix.label, columns=list(matrix.columns), codes=list(matrix.codes)),
        roles=dict(ROLES),
    )


def _batch(project: Path, loaded: store.Project, keys: Sequence[str], cache: Path) -> tuple[ExtractionTask, dict[str, tuple[str, tuple[str, ...]]]]:
    """Return the task of the batch and the PDF name and page texts per work, refusing what prepare and ingest refuse."""
    unknown = [key for key in keys if key not in loaded.works]
    if not keys or unknown or len(set(keys)) != len(keys):
        msg = f"the work keys must be given, known and distinct: unknown {unknown}, given {list(keys)}"
        raise ValueError(msg)
    filled = {key: found for key in keys if (found := _judgements(loaded.works[key]))}
    if filled:
        named = "; ".join(f"{key}: {', '.join(paths)}" for key, paths in filled.items())
        msg = f"works hold judgements already, only new works are extracted: {named}"
        raise ValueError(msg)
    texts: dict[str, tuple[str, tuple[str, ...]]] = {}
    entries: list[TaskWork] = []
    for key in keys:
        work = loaded.works[key]
        pdf, pages = inputs.pdf_pages(project, work, cache)
        texts[key] = (pdf, pages.pages)
        cited = {relation.target for relation in work.relations if _openalex_cites(relation)}
        candidates = [
            Candidate(key=target, title=loaded.works[target].metadata.title, year=loaded.works[target].metadata.year, cited=target in cited)
            for target in sorted((cited | set(keys)) - {key})
        ]
        metadata = work.metadata
        entries.append(
            TaskWork(
                key=key,
                title=metadata.title,
                year=metadata.year,
                authors=list(metadata.authors),
                doi=metadata.doi,
                page_file=f"{key}.pages.txt",
                pages=len(pages.pages),
                pdf_sha256=pages.sha256,  # the record's value, which pdf_pages compared with the bytes
                candidates=candidates,
            ),
        )
    settings = loaded.settings
    task = ExtractionTask(
        instructions=list(_INSTRUCTIONS),
        project=settings.title,
        inclusion_criteria=list(settings.inclusion_criteria),
        language=settings.language,
        vocabulary=_vocabulary(loaded),
        works=entries,
    )
    return task, texts


def prepare_extraction(project: Path, keys: Sequence[str], out: Path, cache: Path) -> ExtractionTask:
    """Write the page texts of every named work and the extraction task of the batch into `out`.

    Parameters
    ----------
    project : Path
        Project folder; the PDFs are `<project>/pdfs/<metadata.pdf.name>`.
    keys : Sequence[str]
        Work keys of the batch, at least one, each at most once; the task lists the works in this order.
    out : Path
        Task folder outside the project folder, created when missing; `<key>.pages.txt` and `extraction.task.yaml` must not exist.
    cache : Path
        Existing page-text cache folder outside the project folder (`evidence.text.load_page_texts`).

    Returns
    -------
    ExtractionTask
        The written task.

    Raises
    ------
    ValueError
        If `out` or `cache` lies inside the project folder, the folder does not load, a key is unknown or repeated, no key
        is given, a work holds a judgement already (named with its fields), or a work has no PDF record or its PDF another sha256.
    FileNotFoundError
        If a PDF or the cache folder is missing.
    FileExistsError
        If an output file exists; nothing is written then.

    """
    inputs.refuse_inside(project, out=out, cache=cache)
    loaded = store.load_project(project)
    task, texts = _batch(project, loaded, keys, cache)
    paths = [out / entry.page_file for entry in task.works] + [out / TASK_FILE]
    existing = [str(path) for path in paths if path.exists() or path.is_symlink()]
    if existing:
        msg = f"output files exist: {existing}"
        raise FileExistsError(msg)
    out.mkdir(parents=True, exist_ok=True)
    for entry in task.works:
        common.files.write_new_text(out / entry.page_file, inputs.render_pages(texts[entry.key][1]))
    common.files.write_new_text(out / TASK_FILE, store.dump_record(task))
    return task


def _problems(values: Sequence[str], known: Collection[str], what: str) -> list[str]:
    """Return the refusal reasons of a list of vocabulary values: unknown and repeated ones."""
    unknown = [value for value in values if value not in known]
    repeated = sorted(value for value, count in Counter(values).items() if count > 1)
    return [f"unknown {what} {unknown}"] * bool(unknown) + [f"repeated {what} {repeated}"] * bool(repeated)


def _refused(work: _Work, item: str, reasons: Sequence[str], page: int | None = None) -> ItemOutcome:
    return ItemOutcome(work.key, item, "refused", "; ".join(reasons), page, None, None)


def _quoted(work: _Work, item: str, page: int, place: str, quote: str) -> tuple[ItemOutcome, schema.Locator | None]:
    """Return the outcome of a quote on the work's own pages and its locator when the check accepts it."""
    try:
        check, locator = inputs.quote_locator(quote, page, place, work.pages, work.pdf)
    except ValueError as error:  # the stated page lies outside the PDF
        return _refused(work, item, [str(error)], page), None
    if locator is None:
        return ItemOutcome(work.key, item, "refused", f"quote {check.status}: {check.reason}", page, check.page, check.score), None
    return ItemOutcome(work.key, item, _ACCEPTED[check.status], check.reason, page, check.page, check.score), locator


def _classification(work: _Work, answer: WorkAnswer, data: dict[str, Any]) -> list[ItemOutcome]:
    """Check the classification fields and set the accepted ones, the tier with its `core` flag."""
    clusters = {cluster.key for cluster in work.vocabulary.clusters}
    fields: tuple[tuple[str, list[str], Collection[str], str], ...] = (
        ("tier", [] if answer.tier is None else [answer.tier], work.core, "tier"),
        ("cluster", [] if answer.cluster is None else [answer.cluster], clusters, "cluster"),
        ("also_clusters", answer.also_clusters, clusters, "cluster"),
        ("method_tags", answer.method_tags, {family.code for family in work.vocabulary.method_tags}, "method tag"),
    )
    rows: list[ItemOutcome] = []
    for name, values, known, what in fields:
        if not values:
            continue
        reasons = _problems(values, known, what)
        if name == "also_clusters" and answer.cluster in values:
            reasons.append(f"cluster {answer.cluster!r} repeated in also_clusters")
        item = f"classification.{name}"
        if reasons:
            rows.append(_refused(work, item, reasons))
            continue
        rows.append(ItemOutcome(work.key, item, "accepted", "", None, None, None))
        data["classification"][name] = values if name in {"also_clusters", "method_tags"} else values[0]
        if name == "tier":
            data["classification"]["core"] = work.core[values[0]]
    return rows


def _statements(work: _Work, answer: WorkAnswer, data: dict[str, Any]) -> list[ItemOutcome]:
    """Check the result, limit and scope quotes and set the accepted statements."""
    rows: list[ItemOutcome] = []
    for parent, name, given in (("claims", "result", answer.result), ("claims", "limit", answer.limit), ("matrix", "scope", answer.scope)):
        if given is None:
            continue
        row, locator = _quoted(work, f"{parent}.{name}", given.page, given.place, given.quote)
        rows.append(row)
        if locator is not None:
            data[parent][name] = schema.Statement(text=given.text, locator=locator).model_dump(mode="json")
    return rows


def _cells(work: _Work, answer: WorkAnswer, data: dict[str, Any]) -> list[ItemOutcome]:
    """Check the matrix cells and set the accepted codes, an evidence code with its locator."""
    matrix = work.vocabulary.matrix
    columns = {column.key for column in matrix.columns} if matrix else set()
    codes = {code.code for code in matrix.codes} if matrix else set()
    rows: list[ItemOutcome] = []
    for column, cell in answer.cells.items():
        item = f"matrix.cells.{column}"
        parts = cell.code.split("+")
        reasons = [] if column in columns else [f"unknown column {column!r}"]
        reasons += [f"unknown code {part!r}" for part in parts if part not in codes]
        if reasons:
            rows.append(_refused(work, item, reasons, cell.page))
            continue
        locator = None
        if cell.page is not None and cell.place is not None and cell.quote is not None:
            row, locator = _quoted(work, item, cell.page, cell.place, cell.quote)
            if locator is None:
                rows.append(row)
                continue
        elif cell.page is None and cell.place is None and cell.quote is None and set(parts) <= _NO_EVIDENCE:
            row = ItemOutcome(work.key, item, "accepted", "", None, None, None)
        else:
            reason = f"code {cell.code!r} needs page, place and quote together; only ? and {_NOT_APPLICABLE} go without"
            rows.append(_refused(work, item, [reason], cell.page))
            continue
        rows.append(row)
        data["matrix"]["cells"][column] = cell.code
        if locator is not None:
            data["matrix"]["locators"][column] = locator.model_dump(mode="json")
    return rows


def _implementations(work: _Work, answer: WorkAnswer, data: dict[str, Any]) -> list[ItemOutcome]:
    """Check every implementation as a whole and append the accepted ones with their block assignments."""
    questions = {question.id: question for question in work.vocabulary.questions}
    blocks = {block.id for block in work.vocabulary.blocks}
    physics = {code.code for code in work.vocabulary.physics}
    rows: list[ItemOutcome] = []
    for number, given in enumerate(answer.implementations, start=1):
        item = f"implementations[{number}]"
        reasons = [] if given.question in questions else [f"unknown guiding question {given.question!r}"]
        reasons += _problems(given.blocks, blocks, "block") + _problems(given.physics, physics, "physics code")
        reasons += _problems(given.transfer_physics, physics, "transfer physics code")
        if reasons:
            rows.append(_refused(work, item, reasons, given.how.page))
            continue
        row, locator = _quoted(work, item, given.how.page, given.how.place, given.how.quote)
        rows.append(row)
        if locator is None:
            continue
        question = questions[given.question]
        transfer = None if given.transfer is None else schema.Statement(text=given.transfer, locator=_TRANSFER_LOCATOR)
        implementation = schema.Implementation(
            legacy_id=f"{work.key}-i{number}",
            name=given.name,
            question=question.name,
            specific_question=given.specific_question,
            task=given.task,
            how=schema.Statement(text=given.how.text, locator=locator),
            transfer=transfer,
            physics=list(given.physics),
            transfer_physics=list(given.transfer_physics),
            assignments=[schema.Assignment(block=block, task=question.task) for block in given.blocks],
        )
        data["implementations"].append(implementation.model_dump(mode="json"))
    return rows


def _relations(work: _Work, answer: WorkAnswer, data: dict[str, Any]) -> list[ItemOutcome]:
    """Check every typed relation and append the accepted ones with the citing locator."""
    seen: set[tuple[str, str]] = set()
    rows: list[ItemOutcome] = []
    for number, given in enumerate(answer.relations, start=1):
        item = f"relations[{number}]"
        reasons = [] if given.role in ROLES else [f"role {given.role!r} is not one of {sorted(ROLES)}"]
        if given.target not in work.candidates or given.target == work.key:
            reasons.append(f"target {given.target!r} is not a candidate of the work")
        if (given.role, given.target) in seen:
            reasons.append(f"a relation with role {given.role!r} and target {given.target!r} is listed before")
        seen.add((given.role, given.target))
        if reasons:
            rows.append(_refused(work, item, reasons, given.page))
            continue
        row, locator = _quoted(work, item, given.page, given.place, given.quote)
        rows.append(row)
        if locator is not None:
            relation: dict[str, Any] = {"id": project_ids.next_id("relations", project_ids.taken_ids(data, "relations")), "role": given.role}
            relation |= {"target": given.target, "detail": given.detail, "citing": locator.model_dump(mode="json")}
            data["relations"].append(relation)  # the role is checked against ROLES, the schema validates the work
    return rows


def ingest_extraction(project: Path, answers: Path, cache: Path) -> ExtractionReport:
    """Check the answers of the task in `answers` item by item, publish the report and write the accepted items.

    Parameters
    ----------
    project : Path
        Project folder the task was prepared from.
    answers : Path
        Task folder outside the project folder with `extraction.task.yaml` and `extraction.answer.yaml`; the report is
        published there as `extraction_report.md`.
    cache : Path
        Existing page-text cache folder outside the project folder.

    Returns
    -------
    ExtractionReport
        The outcome of every item per work in task order and the path of the published report.

    Raises
    ------
    ValueError
        If `answers` or `cache` lies inside the project folder, the folder does not load before or after the writes, the
        task or answer file is invalid, a task work holds a judgement now, its PDF another sha256 or the task differs from
        what prepare would write now (prepare again), the answer file names a work outside the task or one twice, or an
        implementation id to be written is held by another work (named with that work; nothing is renumbered). Every
        refusal before the writes leaves all records unchanged and publishes no report.
    FileNotFoundError
        If the task file, the answer file, a PDF or the cache folder is missing.
    FileExistsError
        If `extraction_report.md` exists in `answers`; it is refused before any PDF is read.

    Notes
    -----
    The report is published once every outcome is known and every changed work is validated, before the first record is
    written, so a failed publication leaves every record unchanged. When a record write or the final load fails after
    it, the error propagates and the report shows what the ingest attempted.

    """
    inputs.refuse_inside(project, answers=answers, cache=cache)
    loaded = store.load_project(project)
    report_path = answers / REPORT_FILE
    if report_path.exists() or report_path.is_symlink():
        msg = f"{report_path} exists; an ingest never overwrites its report"
        raise FileExistsError(msg)
    task = inputs.read_model(answers / TASK_FILE, ExtractionTask)
    current, texts = _batch(project, loaded, [entry.key for entry in task.works], cache)
    if current != task:
        msg = f"{answers / TASK_FILE} does not match the current records, PDFs or vocabulary; prepare it again"
        raise ValueError(msg)
    given = inputs.read_model(answers / ANSWER_FILE, ExtractionAnswer)
    keys = [entry.key for entry in given.works]
    outside = sorted(set(keys) - {entry.key for entry in task.works})
    repeated = sorted(key for key, count in Counter(keys).items() if count > 1)
    if outside or repeated:
        msg = f"{answers / ANSWER_FILE}: works outside the task {outside}, works answered twice {repeated}"
        raise ValueError(msg)
    by_key = {entry.key: entry for entry in given.works}
    core = {tier.key: tier.core for tier in loaded.settings.tiers}
    items: list[ItemOutcome] = []
    changed: dict[str, schema.Work] = {}
    for entry in task.works:
        answer = by_key.get(entry.key)
        if answer is None:
            items.append(ItemOutcome(entry.key, "work", "unanswered", "no entry in the answer file", None, None, None))
            continue
        work = _Work(entry.key, task.vocabulary, core, frozenset(candidate.key for candidate in entry.candidates), *texts[entry.key])
        data = loaded.works[entry.key].model_dump(mode="json")
        rows = [*_classification(work, answer, data), *_statements(work, answer, data), *_cells(work, answer, data)]
        rows += [*_implementations(work, answer, data), *_relations(work, answer, data)]
        if any(row.outcome != "refused" for row in rows):
            changed[entry.key] = schema.Work.model_validate(data)
        items.extend(rows)
    held = {implementation.legacy_id: key for key, work in loaded.works.items() for implementation in work.implementations}
    new_ids = [implementation.legacy_id for record in changed.values() for implementation in record.implementations]  # task works had none
    clashes = [f"{legacy_id} held by {held[legacy_id]}" for legacy_id in new_ids if legacy_id in held]
    if clashes:
        msg = f"implementation ids exist in the project already and are never renumbered: {clashes}"
        raise ValueError(msg)
    report = ExtractionReport(tuple(items), report_path)
    common.files.write_new_text(report.path, render_extraction_report(report))  # before the records, so a failed publication changes none
    for key, record in changed.items():
        store.write_record(project / "works" / f"{key}.yaml", record)
    store.load_project(project)
    return report


def render_extraction_report(report: ExtractionReport) -> str:
    """Return the report as Markdown in English: the totals by outcome, then one table row per item (no timestamps).

    Every free text of a row (work, item path, reason) is escaped by `inputs.table_cell`, so no answer value breaks a row.
    """
    lines = ["# Extraction report", "", "| Outcome | Items |", "| --- | ---: |"]
    lines += [f"| {outcome} | {count} |" for outcome, count in report.totals().items()]
    lines += ["", "| Work | Item | Outcome | Stated page | Found page | Score | Reason |", "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    cell = inputs.table_cell
    lines += [
        f"| {cell(row.work)} | {cell(row.item)} | {row.outcome} | {cell(row.stated_page)} | {cell(row.found_page)} | "
        f"{cell(None if row.score is None else f'{row.score:.0f}')} | {cell(row.reason)} |"
        for row in report.items
    ]
    return "\n".join(lines) + "\n"
