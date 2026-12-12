"""Quote back-fill of the legacy statements of a work: the prepare and ingest halves of the agent step (docs/PLAN.md 4.3, 4.5, 4.8).

Responsibilities:
  - List the statements of a work that still need evidence, each with its field path as id: every filled claim, the matrix
    scope, every matrix cell with a code and the `how` and `transfer` of every implementation, in record order
  - Prepare: write per work the page texts of its PDF (`<key>.pages.txt`) and the task (`<key>.task.yaml`) with the
    statements, the legacy page and place as hints and the answer instructions
  - Ingest: validate the answer files against their tasks, check every quote against the PDF with `evidence.quotes`,
    publish the report of every statement's outcome (`ingest_report.md` next to the answers) and write the accepted
    locators into the work records

Design principles:
  - Fail closed before anything is written: a task, answer or cache folder inside the project folder (checked first, before
    the page-text cache), a work without a PDF record, a missing PDF, a PDF whose sha256 differs from the record, a task that
    no longer matches the record, an answer file with an unknown or repeated statement id, or an existing output file (a
    page, task or report file) refuses the call
  - Nothing is rewritten silently: a replaced locator stays as an alternative on its own path with its own source, and a
    quote that the check does not accept, or a `found: false` answer, leaves the record unchanged and is only reported
  - Every changed work is validated by the schema, and the report is published, before the first record is written, so a
    failed publication leaves every record unchanged; the folder must load afterwards
  - Page, task and report files are never overwritten; the page texts come from the sha256-bound cache of `evidence.text`

This module does NOT:
  - Select pages by code (D11), call an agent, or touch relations, application evidence or resources

Notes:
  Answer file `<key>.answer.yaml`:
    `work: <key>` and `answers:`, a list of `{statement, page, place, quote}` or `{statement, found: false, note}`; a task
    statement without an answer is reported as unanswered.
  Ingest outcomes:
    `verified`, `verified_normalized` and `needs_review` write a locator with the page where the quote starts; `kept`
    (any other check status), `not_found` and `unanswered` leave the statement unchanged.

"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src import common, evidence
from src.project import project_schema as schema
from src.project import project_store as store

from . import extraction_inputs as inputs

Outcome = Literal["verified", "verified_normalized", "needs_review", "kept", "not_found", "unanswered"]
OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)
# Check statuses that give a new locator, with their outcome
_ACCEPTED: Mapping[evidence.quotes.QuoteStatus, Outcome] = MappingProxyType(
    {"verified": "verified", "verified_normalized": "verified_normalized", "needs_review": "needs_review"},
)
_SETTLED = frozenset({"verified", "verified_normalized"})  # statements with these statuses need no quote
_CELL = "matrix.cells."
_PREVIOUS_NOTE = "locator before the quote back-fill"
_INSTRUCTIONS = (
    "Quote verbatim from the page texts in <key>.pages.txt, in the language of the PDF; never translate or paraphrase.",
    f"A quote holds at least {evidence.quotes.MIN_QUOTE_CHARS} letters and digits.",
    "page is the PDF page (=== page <n> ===) on which the quote starts.",
    "place names the section, figure or table the quote stands in.",
    "hint_page and hint_place come from the legacy data and may be wrong.",
    "When the paper does not support the statement, answer found: false with a note instead of a quote.",
    "Write <key>.answer.yaml: work: <key>, answers: a list of {statement, page, place, quote} or {statement, found: false, note}.",
)

_Text = Annotated[str, StringConstraints(pattern=r"\S")]  # holds more than whitespace


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class TaskStatement(_Strict):
    """A statement to evidence: its field path, its text and the legacy page and place as hints."""

    id: str
    text: str
    hint_page: int | None
    hint_place: str | None


class QuoteTask(_Strict):
    """Content of `<key>.task.yaml`."""

    work: str
    title: str
    pdf: str
    pages: int
    instructions: list[str]
    statements: list[TaskStatement]


class Quoted(_Strict):
    """An answer with a quote."""

    statement: str
    page: Annotated[int, Field(ge=1)]
    place: _Text
    quote: _Text


class NotFound(_Strict):
    """An answer that the paper does not support the statement."""

    statement: str
    found: Literal[False]
    note: _Text


class AnswerFile(_Strict):
    """Content of `<key>.answer.yaml`."""

    work: str
    answers: list[Quoted | NotFound]


@dataclass(frozen=True, slots=True)
class StatementOutcome:
    """Outcome of one statement; `reason` is the check's reason, the agent's note or why the statement was kept."""

    statement: str
    outcome: Outcome
    stated_page: int | None
    found_page: int | None
    score: float | None
    reason: str


@dataclass(frozen=True, slots=True)
class WorkOutcome:
    """Outcomes of the statements of one work in task order."""

    key: str
    statements: tuple[StatementOutcome, ...]


@dataclass(frozen=True, slots=True)
class IngestReport:
    """Outcomes of one ingest, per work in key order, and the path of its published report."""

    works: tuple[WorkOutcome, ...]
    path: Path

    def totals(self) -> dict[Outcome, int]:
        """Return the number of statements per outcome, every outcome listed."""
        counts = Counter(row.outcome for work in self.works for row in work.statements)
        return {outcome: counts[outcome] for outcome in OUTCOMES}


def _statements(work: schema.Work, settings: schema.ProjectSettings) -> list[tuple[TaskStatement, schema.Locator | None]]:
    """Return the statements of the work that are not verified yet, in record order, each with its current locator."""
    found: list[tuple[str, str, schema.Locator | None]] = [
        (f"claims.{name}", claim.text, claim.locator) for name in schema.Claims.model_fields if (claim := getattr(work.claims, name)) is not None
    ]
    if work.matrix.scope is not None:
        found.append(("matrix.scope", work.matrix.scope.text, work.matrix.scope.locator))
    spec = settings.matrix
    columns = {column.key: column.label for column in spec.columns} if spec else {}
    meanings = {code.code: code.meaning for code in spec.codes} if spec else {}
    for column, cell in work.matrix.cells.items():
        if cell is not None:
            label = work.matrix.labels.get(column, columns.get(column, column))
            explained = "; ".join(f"{code} = {meanings.get(code, '')}" for code in cell.split("+"))
            found.append((f"{_CELL}{column}", f"{spec.label if spec else ''}, {label}: {cell} ({explained})", work.matrix.locators.get(column)))
    for implementation in work.implementations:
        path = f"implementations[{implementation.legacy_id}]"
        found.append((f"{path}.how", implementation.how.text, implementation.how.locator))
        if implementation.transfer is not None:
            found.append((f"{path}.transfer", implementation.transfer.text, implementation.transfer.locator))
    return [
        (TaskStatement(id=path, text=text, hint_page=locator.page if locator else None, hint_place=locator.place if locator else None), locator)
        for path, text, locator in found
        if locator is None or locator.status not in _SETTLED
    ]


def prepare_quotes(project: Path, keys: Sequence[str], out: Path, cache: Path) -> tuple[QuoteTask, ...]:
    """Write the page texts and the quote task of every named work into `out`.

    Parameters
    ----------
    project : Path
        Project folder; the PDFs are `<project>/pdfs/<metadata.pdf.name>`.
    keys : Sequence[str]
        Work keys, each at most once.
    out : Path
        Task folder outside the project folder, created when missing; `<key>.pages.txt` and `<key>.task.yaml` must not exist.
    cache : Path
        Existing page-text cache folder outside the project folder (`evidence.text.load_page_texts`).

    Returns
    -------
    tuple[QuoteTask, ...]
        The written tasks in the order of `keys`.

    Raises
    ------
    ValueError
        If `out` or `cache` lies inside the project folder, the folder does not load, a key is unknown or repeated, a work
        has no PDF record or its PDF another sha256.
    FileNotFoundError
        If a PDF or the cache folder is missing.
    FileExistsError
        If an output file exists; nothing is written then.

    """
    inputs.refuse_inside(project, out=out, cache=cache)
    loaded = store.load_project(project)
    unknown = [key for key in keys if key not in loaded.works]
    if unknown or len(set(keys)) != len(keys):
        msg = f"the work keys must be known and distinct: unknown {unknown}, given {list(keys)}"
        raise ValueError(msg)
    prepared: list[tuple[QuoteTask, tuple[str, ...]]] = []
    for key in keys:
        work = loaded.works[key]
        name, texts = inputs.pdf_pages(project, work, cache)
        statements = [statement for statement, _ in _statements(work, loaded.settings)]
        task = QuoteTask(
            work=key, title=work.metadata.title, pdf=name, pages=len(texts.pages), instructions=list(_INSTRUCTIONS), statements=statements
        )
        prepared.append((task, texts.pages))
    existing = [str(path) for key in keys for path in (out / f"{key}.pages.txt", out / f"{key}.task.yaml") if path.exists() or path.is_symlink()]
    if existing:
        msg = f"output files exist: {existing}"
        raise FileExistsError(msg)
    out.mkdir(parents=True, exist_ok=True)
    for task, pages in prepared:
        common.files.write_new_text(out / f"{task.work}.pages.txt", inputs.render_pages(pages))
        common.files.write_new_text(out / f"{task.work}.task.yaml", store.dump_record(task))
    return tuple(task for task, _ in prepared)


def _answers(path: Path, task: QuoteTask) -> dict[str, Quoted | NotFound]:
    """Return the answers of the file by statement id, refusing another work, unknown ids and repeated ids."""
    answers = inputs.read_model(path, AnswerFile)
    ids = [answer.statement for answer in answers.answers]
    unknown = sorted(set(ids) - {statement.id for statement in task.statements})
    repeated = sorted(statement for statement, count in Counter(ids).items() if count > 1)
    if answers.work != task.work or unknown or repeated:
        msg = f"{path}: work {answers.work!r} (task {task.work!r}), unknown statement ids {unknown}, repeated statement ids {repeated}"
        raise ValueError(msg)
    return {answer.statement: answer for answer in answers.answers}


def _check(statement: str, answer: Quoted | NotFound | None, pages: Sequence[str], pdf: str) -> tuple[StatementOutcome, schema.Locator | None]:
    """Return the outcome of one statement and the new locator when the quote check accepts it."""
    if answer is None:
        return StatementOutcome(statement, "unanswered", None, None, None, ""), None
    if isinstance(answer, NotFound):
        return StatementOutcome(statement, "not_found", None, None, None, answer.note), None
    try:
        check, locator = inputs.quote_locator(answer.quote, answer.page, answer.place, pages, pdf)
    except ValueError as error:  # the stated page lies outside the PDF
        return StatementOutcome(statement, "kept", answer.page, None, None, str(error)), None
    if locator is None:
        return StatementOutcome(statement, "kept", answer.page, check.page, check.score, f"{check.status}: {check.reason}"), None
    return StatementOutcome(statement, _ACCEPTED[check.status], answer.page, check.page, check.score, check.reason), locator


def _apply(data: dict[str, Any], statement: str, locator: schema.Locator, previous: schema.Locator | None) -> None:
    """Set the new locator of the statement in the work's JSON data and keep the previous one as an alternative."""
    field = f"matrix.locators.{statement.removeprefix(_CELL)}" if statement.startswith(_CELL) else f"{statement}.locator"
    *parents, last = field.split(".")  # column keys and implementation ids hold no dot
    node: Any = data
    for segment in parents:
        name, _, selector = segment.removesuffix("]").partition("[")
        node = node[name]
        if selector:
            node = next(item for item in node if item["legacy_id"] == selector)
    node[last] = locator.model_dump(mode="json")
    if previous is not None:
        source = previous.source.model_dump(mode="json")
        data["alternatives"].append({"field": field, "value": previous.model_dump(mode="json"), "source": source, "note": _PREVIOUS_NOTE})


def ingest_quotes(project: Path, answers: Path, cache: Path) -> IngestReport:
    """Check the answers of every task in `answers` against the PDFs, publish the report and write the accepted locators.

    Parameters
    ----------
    project : Path
        Project folder the tasks were prepared from.
    answers : Path
        Task folder outside the project folder with `<key>.task.yaml` and, where answered, `<key>.answer.yaml`; the
        report is published there as `ingest_report.md`.
    cache : Path
        Existing page-text cache folder outside the project folder.

    Returns
    -------
    IngestReport
        The outcome of every task statement and the path of the published report.

    Raises
    ------
    ValueError
        If `answers` or `cache` lies inside the project folder, the folder does not load before or after the writes, a
        task or answer file is invalid, does not match its file name or no longer matches its work record or PDF (prepare
        again), an answer file has no task, or a PDF check fails. Every refusal before the writes leaves all records
        unchanged and publishes no report.
    FileNotFoundError
        If a PDF or the cache folder is missing.
    FileExistsError
        If `ingest_report.md` exists in `answers`; it is refused before any PDF is read.

    Notes
    -----
    The report is published once every outcome is known and every changed work is validated, before the first record is
    written, so a failed publication leaves every record unchanged. When a record write or the final load fails after
    it, the error propagates and the report shows what the ingest attempted.

    """
    inputs.refuse_inside(project, answers=answers, cache=cache)
    loaded = store.load_project(project)
    tasks = sorted(answers.glob("*.task.yaml"))
    tasked = {path.name.removesuffix(".task.yaml") for path in tasks}
    orphans = sorted({path.name.removesuffix(".answer.yaml") for path in answers.glob("*.answer.yaml")} - tasked)
    if not tasks or orphans:
        msg = f"{answers} must hold task files and no answer file without its task: answers without task {orphans}"
        raise ValueError(msg)
    report_path = answers / "ingest_report.md"
    if report_path.exists() or report_path.is_symlink():
        msg = f"{report_path} exists; an ingest never overwrites its report"
        raise FileExistsError(msg)
    changed: dict[str, schema.Work] = {}
    works: list[WorkOutcome] = []
    for path in tasks:
        task = inputs.read_model(path, QuoteTask)
        work = loaded.works.get(task.work)
        if work is None or path.name != f"{task.work}.task.yaml":
            msg = f"{path} names work {task.work!r}, which is not a work of the project or not the file name"
            raise ValueError(msg)
        located = _statements(work, loaded.settings)
        pdf, texts = inputs.pdf_pages(project, work, cache)
        if [statement for statement, _ in located] != task.statements or (pdf, len(texts.pages)) != (task.pdf, task.pages):
            msg = f"{path} does not match the current record or PDF of work {task.work!r}; prepare it again"
            raise ValueError(msg)
        answer_path = answers / f"{task.work}.answer.yaml"
        given = _answers(answer_path, task) if answer_path.exists() else {}
        data = work.model_dump(mode="json")
        rows: list[StatementOutcome] = []
        for statement, previous in located:
            row, locator = _check(statement.id, given.get(statement.id), texts.pages, pdf)
            if locator is not None:
                _apply(data, statement.id, locator, previous)
            rows.append(row)
        if any(row.outcome in _ACCEPTED.values() for row in rows):
            changed[task.work] = schema.Work.model_validate(data)
        works.append(WorkOutcome(task.work, tuple(rows)))
    report = IngestReport(tuple(works), report_path)
    common.files.write_new_text(report.path, render_ingest_report(report))  # before the records, so a failed publication changes none
    for key, record in changed.items():
        store.write_record(project / "works" / f"{key}.yaml", record)
    store.load_project(project)
    return report


def render_ingest_report(report: IngestReport) -> str:
    """Return the report as Markdown in English: the totals by outcome, then a table per work (no timestamps)."""
    lines = ["# Quote back-fill report", "", "| Outcome | Statements |", "| --- | ---: |"]
    lines += [f"| {outcome} | {count} |" for outcome, count in report.totals().items()]
    header = ["| Statement | Outcome | Stated page | Found page | Score | Reason or note |", "| --- | --- | ---: | ---: | ---: | --- |"]
    for work in report.works:
        lines += ["", f"## {work.key}", "", *header]
        lines += [
            f"| `{row.statement}` | {row.outcome} | {inputs.table_cell(row.stated_page)} | {inputs.table_cell(row.found_page)} | "
            f"{inputs.table_cell(None if row.score is None else f'{row.score:.0f}')} | {inputs.table_cell(row.reason)} |"
            for row in work.statements
        ]
    return "\n".join(lines) + "\n"
