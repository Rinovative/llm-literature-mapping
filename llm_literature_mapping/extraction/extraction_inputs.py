"""Inputs the agent steps share: folder containment, PDF page texts, the page file and the quote locator.

Responsibilities:
  - Refuse task, answer and cache folders that resolve into the project folder (`refuse_inside`)
  - Return the PDF name and page texts of a work, refusing a missing PDF record or file and a sha256 mismatch (`pdf_pages`,
    also from the cache alone), and the page layouts of that file for its page texts (`pdf_layouts`)
  - Render the page file an agent reads (`render_pages`: `=== page <n> ===` before each page, the text made quotable as the
    notes say)
  - Check a quote against the page texts and build the PDF locator of an accepted check status (`quote_locator`)

Design principles:
  - One implementation per input rule, so the review's stages, gate and apply and the outputs refuse and locate alike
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
    - a letter before a letter that is not lowercase: one hyphen-minus without the spaces and the line break, as the
      stage reads it, so a quote `Navier-Stokes` verifies as `verified_normalized`; a formula glyph pdfium could not map
      between two letters reads as a hyphen too, a known false reading
    - otherwise, like every other character outside PyYAML's printable set: U+FFFD (in formulas pdfium uses U+FFFE for
      glyphs it cannot map, such as a Δ)
  A quote across a shown U+FFFD never verifies exactly: it gets `needs_review` where the fuzzy stage accepts it,
  otherwise `unverified`. A U+FFFE that ends a page text (only whitespace after it, as `str.rstrip` strips it) is shown
  as if the page break were a line break, as the quote check joins the next page after it: with a letter before the mark,
  the next page's first character after its whitespace (as `str.lstrip` strips it) decides alike if it is a word
  character, as the stage's pattern requires, and the page ends with the word part or with `-`. Otherwise it stays
  U+FFFD: a digit, a symbol or nothing before the mark (a page that holds only the mark), a next page that starts with a
  digit, a symbol or a lowercase character that is no word character (a circled letter, a combining mark), an empty or
  no next page. The next page's own text is rendered unchanged.

"""

import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from llm_literature_mapping import evidence
from llm_literature_mapping.project import project_schema as schema

ACCEPTED_STATUSES: frozenset[evidence.quotes.QuoteStatus] = frozenset({"verified", "verified_normalized", "needs_review"})
# The U+FFFE branch of the quote check's line-break pattern (evidence_quotes._LINE_BREAK_HYPHEN), matched alike, and a mark
# that ends the page text, only whitespace after it (\s, what str.rstrip strips before the quote check joins the next page
# by a line break)
_SOFT_BREAK = re.compile(r"(?<=\w)\ufffe(?:[ \t]*(?:\r\n|\n|\r)?[ \t]*(?=\w)|\s*\Z)")
# What the quote check reads after a page-final mark: the next page's first character after its whitespace (\s, what
# str.lstrip strips), only the word character its pattern requires there
_PAGE_LEAD = re.compile(r"\s*(\w)")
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


def _pdf_file(project: Path, work: schema.Work) -> tuple[schema.PdfFile, Path]:
    """Return the PDF record of the work and the path of its file, refusing a missing record or file."""
    pdf = work.metadata.pdf
    if pdf is None:
        msg = f"work {work.key} has no PDF record"
        raise ValueError(msg)
    path = project / "pdfs" / pdf.name
    if not path.is_file():
        msg = f"work {work.key}: PDF {path} is missing"
        raise FileNotFoundError(msg)
    return pdf, path


def pdf_pages(project: Path, work: schema.Work, cache: Path, *, extract: bool = True) -> tuple[str, evidence.text.PageTexts]:
    """Return the PDF name of the work and its page texts, refusing a missing record or file and a sha256 mismatch.

    The sha256 compared is the one `load_page_texts` computed from the bytes it extracted, so the texts belong to the record;
    with `extract` False the texts come from the cache alone and a PDF without entry is refused (`load_page_texts`).
    """
    pdf, path = _pdf_file(project, work)
    texts = evidence.text.load_page_texts(path, cache, extract=extract)
    if texts.sha256 != pdf.sha256:
        msg = f"work {work.key}: PDF {path} has sha256 {texts.sha256}, the record names {pdf.sha256}"
        raise ValueError(msg)
    return pdf.name, texts


def pdf_layouts(project: Path, work: schema.Work, texts: evidence.text.PageTexts, *, pages: int) -> tuple[evidence.layout.PageLayout | None, ...]:
    """Return the layouts of the first `pages` pages of the work's PDF for its page texts (`evidence.layout.read_layouts`).

    The PDF is read where `pdf_pages` reads it: a missing record or file refuses as there; bytes of another sha256 than
    the page texts' refuse.
    """
    return evidence.layout.read_layouts(_pdf_file(project, work)[1], texts, pages=pages)


def _readable(text: str, following: str = "") -> str:
    """Return a page text an agent can quote into a YAML answer (module notes); `following` is the next page's text, if any."""
    composed = unicodedata.normalize("NFC", text)
    next_word = _PAGE_LEAD.match(unicodedata.normalize("NFC", following))
    lead = next_word[1] if next_word else ""  # what follows a page-final mark across the page break

    def shown(match: re.Match[str]) -> str:
        before, after = composed[match.start() - 1], composed[match.end()] if match.end() < len(composed) else lead
        if before.isalpha() and after.islower():
            return ""
        return "-" if before.isalpha() and after.isalpha() else match[0]

    return _SOFT_BREAK.sub(shown, composed).translate(_UNQUOTABLE)


def render_pages(pages: Sequence[str]) -> str:
    """Return the page file of the page texts: `=== page <n> ===` on its own line before each readable page text."""
    followers = [*pages[1:], ""]
    return "".join(f"=== page {n} ===\n{_readable(text, followers[n - 1])}\n" for n, text in enumerate(pages, start=1))


def quote_locator(  # noqa: PLR0913 - the quote, where it stands, the pages, the PDF and the check's minimum length
    quote: str, page: int, place: str, pages: Sequence[str], pdf: str, *, minimum: int = evidence.quotes.MIN_QUOTE_CHARS
) -> tuple[evidence.quotes.QuoteCheck, schema.Locator | None]:
    """Return the check of a quote on its stated page and, for an accepted status, its locator in the PDF named `pdf`.

    `minimum` is the quote check's minimum length (`evidence.quotes.verify_quote`).

    Raises
    ------
    ValueError
        If `page` lies outside the PDF (`evidence.quotes.verify_quote`).

    """
    check = evidence.quotes.verify_quote(quote, pages, page, minimum=minimum)
    if check.status not in ACCEPTED_STATUSES:
        return check, None
    source = schema.SourceRef(artifact="pdf", ref=pdf)
    return check, schema.Locator(page=check.page or page, place=place, quote=quote, status=check.status, source=source)
