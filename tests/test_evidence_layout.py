"""Tests of the page layouts read from the text layer of a PDF and mapped onto its page texts.

Responsibilities:
  - Check that a hand-written PDF's layout gives one line per page-text line with the line's text, its baseline, its
    dominant font (size, also of a font set at 1 pt and scaled by its text matrix, name and a bold weight above the
    regular one) and its words with boxes whose gaps show a gutter; that a word glued from runs in two fonts gives
    each character's font beside its dominant one; that a character beyond the Basic Multilingual
    Plane, two of PDFium's text indices, maps onto its one position; that only the pages a consumer shows are laid out;
    and that one requested page of an open document is laid out alone (`read_page_layout`), none for an OCR entry
  - Check the refusals: PDF bytes of another sha256 raise, an OCR entry, unreadable bytes, a page whose page text
    differs from what its characters rebuild and a page whose text a glyph breaks into lines have no layout, the other
    pages keeping theirs

Design principles:
  - The PDFs are built in the test from text runs placed with `Tm` in Helvetica and Helvetica-Bold, and in Helvetica
    with a ToUnicode map, so pypdfium2 reads real characters; no binary fixture is versioned

This module does NOT:
  - Judge bylines on layouts (test_review_gate owns that) or test the page-text cache (test_evidence_text owns that)
"""

import dataclasses
import hashlib
import itertools
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import pytest

from llm_literature_mapping.evidence import evidence_layout as layout
from llm_literature_mapping.evidence import evidence_ocr as ocr
from llm_literature_mapping.evidence import evidence_text as text

type _Run = tuple[str, float, float, float, str]  # font (F1 Helvetica, F2 Helvetica-Bold, F3 mapped), size, x, y, text
_ONE_POINT = 1.0  # a run set at 1 pt and scaled by its text matrix to its printed size
_TO_UNICODE = (  # F3's codes read as themselves, but B as U+1F600 (beyond the Basic Multilingual Plane) and C as U+2028
    b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS)"
    b" /Supplement 0 >> def /CMapName /Adobe-Identity-UCS def /CMapType 2 def 1 begincodespacerange <00> <FF>"
    b" endcodespacerange 2 beginbfrange <20> <41> <0020> <44> <7E> <0044> endbfrange 2 beginbfchar <42> <D83DDE00>"
    b" <43> <2028> endbfchar endcmap CMapName currentdict /CMap defineresource pop end end"
)


def _pdf(pages: list[list[_Run]], *, scaled: frozenset[int] = frozenset()) -> bytes:
    """Build a PDF with one page per list of runs; a run whose index in `scaled` is set at 1 pt and scaled by `Tm`."""
    count = len(pages)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    fonts = " ".join(
        f"/{key} << /Type /Font /Subtype /Type1 /BaseFont /{name} /FontDescriptor << /Type /FontDescriptor /FontName /{name}"
        f" /Flags 32 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 718 /Descent -207 /CapHeight 718 /StemV {stem}"
        f" /FontWeight {weight} >> >>"
        for key, name, stem, weight in (("F1", "Helvetica", 88, 400), ("F2", "Helvetica-Bold", 140, 700))
    )
    fonts += f" /F3 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode {3 + 2 * count} 0 R >>"  # its map after the contents
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 300] /Contents {3 + count + i} 0 R /Resources << /Font << {fonts} >> >> >>".encode()
        for i in range(count)
    )
    for runs in pages:
        stream = " ".join(
            f"BT /{font} {_ONE_POINT if index in scaled else size} Tf {(scale := size if index in scaled else 1)} 0 0 {scale} {x} {y} Tm"
            f" ({content}) Tj ET"
            for index, (font, size, x, y, content) in enumerate(runs)
        ).encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Length %d >>\nstream\n" % len(_TO_UNICODE) + _TO_UNICODE + b"\nendstream")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


TITLE_PAGE: list[_Run] = [
    ("F2", 14, 20, 260, "Lattice Models"),
    ("F2", 10, 20, 230, "Karl Kappa"),
    ("F2", 10, 200, 230, "Lena Lambda"),
    ("F1", 8, 20, 215, "Flow Institute"),  # set at 1 pt, scaled to 8 by its text matrix
]


@pytest.fixture(scope="module")
def title_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("layout") / "title.pdf"
    path.write_bytes(_pdf([TITLE_PAGE, [("F1", 10, 20, 230, "Second page")]], scaled=frozenset({3})))
    return path


def _line(page: layout.PageLayout, index: int) -> layout.Line:
    return page.lines[index]


def test_a_page_gives_its_lines_fonts_and_word_boxes(title_pdf: Path) -> None:
    texts = text.read_page_texts(title_pdf)
    first, second = layout.read_layouts(title_pdf, texts, pages=2)
    assert first is not None
    assert second is not None
    rows = texts.pages[0].splitlines()
    assert [first.text[line.start : line.end] for line in first.lines] == rows
    assert [line.baseline for line in first.lines] == pytest.approx([260, 230, 215])  # where each line's runs were set
    assert [first.text[word.start : word.end] for word in _line(first, 1).words] == ["Karl", "Kappa", "Lena", "Lambda"]
    title, names, affiliation = (_line(first, index).font for index in range(3))
    assert title is not None
    assert names is not None
    assert affiliation is not None
    assert (title.size, title.name, names.size, names.name) == (14, "Helvetica-Bold", 10, "Helvetica-Bold")
    assert (affiliation.size, affiliation.name) == (8, "Helvetica")  # its printed size, though set at 1 pt
    assert names.weight > affiliation.weight > 0
    words = _line(first, 1).words
    gaps = [right.box[0] - left.box[2] for left, right in itertools.pairwise(words)]
    assert gaps[1] > 10 * max(gaps[0], gaps[2]) > 0  # the gutter between the two persons


def test_only_the_pages_a_consumer_shows_are_laid_out(title_pdf: Path) -> None:
    texts = text.read_page_texts(title_pdf)
    first, second = layout.read_layouts(title_pdf, texts, pages=1)
    assert first == layout.read_layouts(title_pdf, texts, pages=2)[0]
    assert second is None


def test_one_requested_page_is_laid_out_beyond_the_shown_pages(title_pdf: Path) -> None:
    texts = text.read_page_texts(title_pdf)
    document = pdfium.PdfDocument(title_pdf.read_bytes())
    try:
        second = layout.read_page_layout(document, texts, 2)
        assert second is not None
        assert [second.text[line.start : line.end] for line in second.lines] == ["Second page"]
        assert layout.read_page_layout(document, texts, 1) == layout.read_layouts(title_pdf, texts, pages=1)[0]
        assert layout.read_page_layout(document, dataclasses.replace(texts, extractor=ocr.EXTRACTOR), 2) is None
        with pytest.raises(ValueError, match="outside"):
            layout.read_page_layout(document, texts, 3)
    finally:
        document.close()


def test_a_character_beyond_the_basic_plane_maps_onto_its_one_position(tmp_path: Path) -> None:
    pdf = tmp_path / "plane.pdf"
    pdf.write_bytes(_pdf([[("F2", 10, 20, 230, "Karl Kappa"), ("F3", 10, 20, 215, "ABZ Flow Lab")]]))  # B reads U+1F600
    texts = text.read_page_texts(pdf)
    (page,) = layout.read_layouts(pdf, texts, pages=1)
    assert page is not None
    words = [page.text[word.start : word.end] for word in _line(page, 1).words]
    assert words == ["A\U0001f600Z", "Flow", "Lab"]
    boxes = [word.box for word in _line(page, 1).words]
    assert all(left[2] < right[0] for left, right in itertools.pairwise(boxes))  # each word's own characters, in order


def test_a_word_gives_the_font_of_each_of_its_characters(tmp_path: Path) -> None:
    pdf = tmp_path / "glued.pdf"
    pdf.write_bytes(_pdf([[("F2", 10, 20, 230, "Karl Kappa"), ("F1", 10, 72.79, 230, "B")]]))  # the B glued to Kappa's right edge
    texts = text.read_page_texts(pdf)
    (page,) = layout.read_layouts(pdf, texts, pages=1)
    assert page is not None
    word = _line(page, 0).words[-1]
    assert page.text[word.start : word.end] == "KappaB"
    assert len(word.fonts) == word.end - word.start
    assert {font.name for font in word.fonts[:-1]} == {word.font.name} == {"Helvetica-Bold"}  # the dominant font unchanged
    assert word.fonts[-1].name == "Helvetica"


def test_bytes_of_another_pdf_raise(title_pdf: Path, tmp_path: Path) -> None:
    other = tmp_path / "other.pdf"
    other.write_bytes(title_pdf.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="sha256"):
        layout.read_layouts(other, text.read_page_texts(title_pdf), pages=2)


def test_an_ocr_entry_and_unreadable_bytes_have_no_layout(title_pdf: Path, tmp_path: Path) -> None:
    texts = text.read_page_texts(title_pdf)
    assert layout.read_layouts(title_pdf, dataclasses.replace(texts, extractor=ocr.EXTRACTOR), pages=2) == (None, None)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 no objects")
    pages = ("Karl Kappa",)
    sha256 = hashlib.sha256(broken.read_bytes()).hexdigest()
    assert layout.read_layouts(broken, text.PageTexts(sha256, pages, text.TEXT_LAYER, "f" * 64), pages=1) == (None,)


def test_a_page_whose_text_its_characters_do_not_rebuild_has_no_layout(title_pdf: Path) -> None:
    texts = text.read_page_texts(title_pdf)
    changed = dataclasses.replace(texts, pages=(texts.pages[0].replace("Lena", "Lina"), texts.pages[1]))
    first, second = layout.read_layouts(title_pdf, changed, pages=2)
    assert first is None
    assert second is not None


def test_a_page_whose_text_a_glyph_breaks_into_lines_has_no_layout(tmp_path: Path) -> None:
    pdf = tmp_path / "separator.pdf"
    pdf.write_bytes(_pdf([[("F2", 10, 20, 230, "Karl Kappa"), ("F3", 10, 20, 215, "Flow Lab ACZ")], TITLE_PAGE]))  # C reads U+2028
    texts = text.read_page_texts(pdf)
    assert "\N{LINE SEPARATOR}" in texts.pages[0]
    first, second = layout.read_layouts(pdf, texts, pages=2)
    assert first is None
    assert second is not None
