"""Inputs the agent steps share: folder containment, PDF page texts, the page file, YAML answer reading and the quote locator.

Responsibilities:
  - Refuse task, answer and cache folders that resolve into the project folder (`refuse_inside`)
  - Return the PDF name and page texts of a work, refusing a missing PDF record or file and a sha256 mismatch (`pdf_pages`)
  - Render the page file an agent reads (`render_pages`: `=== page <n> ===` before each page, the text made quotable as the
    notes say) and a Markdown table cell of a report (`table_cell`)
  - Read a YAML file through the store's loader into a pydantic model, every refusal a ValueError naming the file (`read_model`)
  - Check a quote against the page texts and build the PDF locator of an accepted check status (`quote_locator`)

Design principles:
  - One implementation per input rule, so the quote back-fill and the extraction step refuse and locate alike
  - The sha256 compared is the one `evidence.text.load_page_texts` computed from the bytes it extracted, so the texts belong
    to the record
  - A locator is built only for the statuses `verified`, `verified_normalized` and `needs_review`; its page is where the
    quote starts, its source the PDF

This module does NOT:
  - Decide outcomes, write task, report or record files, or select pages by code (D11)

Notes:
  The page file shows each page text so that a verbatim quote fits into a YAML answer; the quote check stays the judge
  and reads the extracted text unchanged. The page text is composed (NFC) and every U+FFFE the quote check's line-break
  stage sees (a word character, U+FFFE, spaces or tabs around at most one line break, a word character) is shown with
  that stage's own predicates:
    - a letter before a lowercase letter: the word joined, as the stage joins it, so a quote across it verifies as
      `verified_normalized`
    - a letter before another letter: a hyphen with the whitespace kept, a real hyphen such as `Navier-Stokes`
    - otherwise, like every other character outside PyYAML's printable set: U+FFFD (in formulas pdfium uses U+FFFE for
      glyphs it cannot map, such as a Δ)
  A quote across a shown hyphen or U+FFFD never verifies exactly: it gets `needs_review` where the fuzzy stage accepts
  it, otherwise `unverified`. Reading U+FFFE as a hyphen in the quote check itself is a separate decision (Fable t3379).

"""

import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import BaseModel

from src import evidence
from src.project import project_schema as schema
from src.project import project_store as store

ACCEPTED_STATUSES: frozenset[evidence.quotes.QuoteStatus] = frozenset({"verified", "verified_normalized", "needs_review"})
# The U+FFFE branch of the quote check's line-break pattern (evidence_quotes._LINE_BREAK_HYPHEN), matched alike
_SOFT_BREAK = re.compile(r"(?<=\w)\ufffe[ \t]*(?:\r\n|\n|\r)?[ \t]*(?=\w)")
# Characters outside PyYAML's printable set, a remaining U+FFFE among them: shown as U+FFFD
_UNQUOTABLE = dict.fromkeys(
    [*range(0x09), 0x0B, 0x0C, *range(0x0E, 0x20), 0x7F, *range(0x80, 0x85), *range(0x86, 0xA0), *range(0xD800, 0xE000), 0xFFFE, 0xFFFF],
    "\ufffd",
)


def refuse_inside(project: Path, **folders: Path) -> None:
    """Refuse every folder, named by its role, that resolves into the project folder: tasks, answers, reports and caches are no project data."""
    inside = [f"{role} folder {path}" for role, path in folders.items() if path.resolve().is_relative_to(project.resolve())]
    if inside:
        msg = f"{' and '.join(inside)} must lie outside the project folder {project}"
        raise ValueError(msg)


def pdf_pages(project: Path, work: schema.Work, cache: Path) -> tuple[str, evidence.text.PageTexts]:
    """Return the PDF name of the work and its page texts, refusing a missing record or file and a sha256 mismatch.

    The sha256 compared is the one `load_page_texts` computed from the bytes it extracted, so the texts belong to the record.
    """
    pdf = work.metadata.pdf
    if pdf is None:
        msg = f"work {work.key} has no PDF record"
        raise ValueError(msg)
    path = project / "pdfs" / pdf.name
    if not path.is_file():
        msg = f"work {work.key}: PDF {path} is missing"
        raise FileNotFoundError(msg)
    texts = evidence.text.load_page_texts(path, cache)
    if texts.sha256 != pdf.sha256:
        msg = f"work {work.key}: PDF {path} has sha256 {texts.sha256}, the record names {pdf.sha256}"
        raise ValueError(msg)
    return pdf.name, texts


def _readable(text: str) -> str:
    """Return a page text an agent can quote into a YAML answer (module notes)."""
    composed = unicodedata.normalize("NFC", text)

    def shown(match: re.Match[str]) -> str:
        before, after = composed[match.start() - 1], composed[match.end()]
        if before.isalpha() and after.islower():
            return ""
        return "-" + match[0][1:] if before.isalpha() and after.isalpha() else match[0]

    return _SOFT_BREAK.sub(shown, composed).translate(_UNQUOTABLE)


def render_pages(pages: Sequence[str]) -> str:
    """Return the page file of the page texts: `=== page <n> ===` on its own line before each readable page text."""
    return "".join(f"=== page {n} ===\n{_readable(text)}\n" for n, text in enumerate(pages, start=1))


def table_cell(value: object) -> str:
    """Return a value as a Markdown table cell of a report: empty for None, one line, backslashes, pipes and backticks escaped."""
    return "" if value is None else " ".join(str(value).split()).replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`")


def read_model[M: BaseModel](path: Path, model: type[M]) -> M:
    """Return the validated content of a YAML file read with the store's loader; any refusal is a ValueError naming the file."""
    try:
        return model.model_validate(store.read_yaml(path))
    except (ValueError, yaml.YAMLError) as error:  # ValidationError and repeated keys are ValueErrors
        msg = f"{path}: {error}"
        raise ValueError(msg) from error


def quote_locator(quote: str, page: int, place: str, pages: Sequence[str], pdf: str) -> tuple[evidence.quotes.QuoteCheck, schema.Locator | None]:
    """Return the check of a quote on its stated page and, for an accepted status, its locator in the PDF named `pdf`.

    Raises
    ------
    ValueError
        If `page` lies outside the PDF (`evidence.quotes.verify_quote`).

    """
    check = evidence.quotes.verify_quote(quote, pages, page)
    if check.status not in ACCEPTED_STATUSES:
        return check, None
    source = schema.SourceRef(artifact="pdf", ref=pdf)
    return check, schema.Locator(page=check.page or page, place=place, quote=quote, status=check.status, source=source)
