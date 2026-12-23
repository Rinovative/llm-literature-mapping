"""Tests of the figure crops resolved from a caption chosen by physical page and quote.

Responsibilities:
  - Check the crops: a raster figure above its caption (also on a page whose crop box is offset), a vector figure in one
    column and a two-panel figure with panel labels under a full-width caption on a two-column page, each with its
    caption locator, binding, render profile and a PNG of the stated pixels and colours, rendered byte-identically again
  - Check the caption anchor: a body line that refers to the figure is no caption, also with its label in bold, the real
    caption is, also with only its label in bold; a quote that runs over a page break is refused as such
  - Check one refusal per branch: duplicate anchor, competing regions (two sides, also when one may be a table's and the
    other runs to the page's edge without a barrier, two separate drawings on one side), clipped (ink at the edge, a
    figure title set as a heading over or beside the figure, a detached rule), contaminated (a line the boundary cuts, a
    line apart from the artwork, also inside the bounding box of an open frame), no region (none, a table's rows up to
    its header or set like prose), a quote running on into the other column, an OCR page and a rotated page (caption
    verified, no geometry) and too few pixels at exactly the limit; and that a refused member of a pair leaves its
    partner as it resolves alone

Design principles:
  - The PDFs are built in the test from Helvetica text runs placed with `Tm`, vector paths and one raster image made
    by Pillow, so pypdfium2 reads and renders real content; no binary fixture is versioned

This module does NOT:
  - Test the page-local quote location or the page layout themselves (test_evidence_quotes and test_evidence_layout own
    them) or choose figures
"""

import dataclasses
import io
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import pytest
from PIL import Image, features

from literature_evidence_map.evidence import evidence_figures as figures
from literature_evidence_map.evidence import evidence_ocr as ocr
from literature_evidence_map.evidence import evidence_text as text

type _Run = tuple[str, float, float, float, str]  # font (F1 Helvetica, F2 Helvetica-Bold), size, x, y, text
type _Page = tuple[list[_Run], str]  # the page's text runs and its other content (paths, the image)
_FILLER = "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore et dolore "
_DISPLAY = (1200, 900)
_MEDIA = "/MediaBox [0 0 612 792]"
_RASTER = "q 200 0 0 160 200 480 cm /Im1 Do Q"  # the image at x 200..400, y 480..640
_VECTOR = (  # axes at x 70 and y 500, a curve up to (240, 630), a filled square
    "q 1 w 0 0 0 RG 70 500 m 70 640 l S 70 500 m 250 500 l S 0.2 0.4 0.8 RG 2 w 80 510 m 130 600 l 180 560 l 240 630 l S"
    " 0.8 0.2 0.2 rg 150 520 30 30 re f Q"
)


def _rect(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"0.3 0.3 0.3 rg {x0} {y0} {x1 - x0} {y1 - y0} re f"


def _body(x: float, top: float, count: int, chars: int = 90) -> list[_Run]:
    """Body lines at 10 pt, 12 pt apart from `top` down, each `chars` characters of filler."""
    return [("F1", 10, x, top - 12 * row, (_FILLER * 3)[row : row + chars].strip()) for row in range(count)]


def _raster() -> bytes:
    image = Image.new("RGB", (32, 24), (200, 40, 40))
    image.paste((30, 60, 160), (8, 6, 24, 18))
    return image.tobytes()


def _pdf(pages: list[_Page], box: str = _MEDIA) -> bytes:
    """Build a PDF of pages with the page boxes `box`, each with its text runs and content, sharing the fonts and the raster image /Im1."""
    count = len(pages)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    fonts = "/F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> /F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"
    resources = f"<< /Font << {fonts} >> /XObject << /Im1 {3 + 2 * count} 0 R >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(f"<< /Type /Page /Parent 2 0 R {box} /Contents {3 + count + i} 0 R /Resources {resources} >>".encode() for i in range(count))
    for runs, content in pages:
        stream = " ".join([content, *(f"BT /{font} {size} Tf 1 0 0 1 {x} {y} Tm ({line}) Tj ET" for font, size, x, y, line in runs)]).encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    raster = _raster()
    image = b"<< /Type /XObject /Subtype /Image /Width 32 /Height 24 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length %d >>"
    objects.append(image % len(raster) + b"\nstream\n" + raster + b"\nendstream")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


RASTER_CAPTION = "Figure 1: Raster image of the generated sample at rest."
RASTER_PAGE: _Page = ([*_body(60, 720, 4), ("F1", 9, 60, 460, RASTER_CAPTION), *_body(60, 430, 6)], _RASTER)
TWO_COLUMN_PAGE: _Page = (
    [
        *_body(50, 720, 6, 48),
        ("F1", 9, 50, 480, "Fig. 2. Vector plot of the left column."),
        *_body(50, 455, 5, 48),
        *_body(316, 720, 27, 48),
        ("F1", 9, 170, 196, "(a)"),
        ("F1", 9, 430, 196, "(b)"),
        ("F1", 9, 150, 180, "Figure 3: Two panels of the flow across both columns of the page."),
        *_body(50, 150, 7, 48),
        *_body(316, 150, 7, 48),
    ],
    f"{_VECTOR} {_rect(60, 210, 290, 320)} {_rect(320, 210, 550, 320)}",
)
REFERENCE_PAGE: _Page = (
    [
        *_body(60, 720, 2),
        ("F1", 10, 60, 696, "Figure 4 shows the measured velocity profile in the channel and the wall region of it."),
        ("F2", 10, 60, 684, "Figure 4"),  # a reference in bold, the body text running on in the regular font
        ("F1", 10, 101, 684, "also gives the wall shear stress along both walls of the channel."),
        *_body(60, 672, 1),
        ("F2", 9, 60, 480, "Figure 4"),  # the caption's label in bold, its text in the regular font and a smaller size
        ("F1", 9, 99, 480, "Measured velocity profile in the channel."),
        *_body(60, 450, 4),
    ],
    _rect(200, 520, 400, 640),
)
SPANNING_PAGES: list[_Page] = [
    ([*_body(60, 720, 4), ("F1", 9, 60, 100, "Figure 5: A caption that continues")], ""),
    ([("F1", 9, 60, 720, "onto the following page of the paper."), *_body(60, 690, 4)], ""),
]
CAPTION = "Figure 11: Measured velocity profile in the channel."
QUOTE = "Figure 11: Measured velocity profile in the channel"
TABLE_CAPTION = "Table 2: Selected parameters of the channel flow."
REFUSAL_PAGES: list[tuple[str, _Page, str, figures.Refusal]] = [
    (
        "two-sides",
        (
            [*_body(60, 720, 4), ("F1", 9, 60, 480, "Figure 6: A caption between two figures."), *_body(60, 270, 4)],
            f"{_rect(200, 520, 400, 640)} {_rect(200, 300, 400, 460)}",
        ),
        "Figure 6: A caption between two figures",
        "competing_regions",
    ),
    (
        "two-drawings",  # no panel label or panel named in the caption joins drawings this far apart
        ([*_body(60, 720, 4), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)], f"{_rect(65, 520, 220, 640)} {_rect(385, 520, 550, 640)}"),
        QUOTE,
        "competing_regions",
    ),
    (
        "duplicate",
        ([*_body(60, 720, 4), *(("F1", 9, 60, y, "Figure 7: The same caption printed twice.") for y in (480, 300))], ""),
        "Figure 7: The same caption printed twice",
        "duplicate_anchor",
    ),
    (
        "bleeding",
        ([*_body(60, 720, 4), ("F1", 9, 60, 480, "Figure 8: A figure bleeding off the page edge."), *_body(60, 450, 4)], _rect(300, 520, 612, 640)),
        "Figure 8: A figure bleeding off the page edge",
        "clipped",
    ),
    (
        "figure-title",  # set larger than the body, the figure's title reads as a heading over the figure
        ([*_body(60, 720, 4), ("F1", 14, 220, 650, "Velocity Profile"), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)], _rect(200, 520, 400, 640)),
        QUOTE,
        "clipped",
    ),
    (
        "detached-rule",  # a thin rule apart from the figure may be the figure's
        ([*_body(60, 720, 4), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)], f"{_rect(200, 520, 400, 620)} {_rect(200, 640, 400, 641)}"),
        QUOTE,
        "clipped",
    ),
    (
        "side-note",  # the side note reaches from the figure's region into the body line above it
        (
            [*_body(60, 720, 4), ("F1", 9, 60, 480, "Figure 9: A figure under a side note."), ("F1", 8, 520, 677, "side note"), *_body(60, 450, 4)],
            _rect(200, 520, 400, 640),
        ),
        "Figure 9: A figure under a side note",
        "contaminated",
    ),
    (
        "stray-text",  # a sentence in a small size wholly inside the region, apart from the artwork
        (
            [*_body(60, 720, 4), ("F1", 8, 420, 590, "See also the results in Appendix B."), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)],
            _rect(65, 520, 220, 640),
        ),
        QUOTE,
        "contaminated",
    ),
    (
        "framed-prose",  # a sentence inside the bounding box of a frame open at its bottom, far from the frame's strokes
        (
            [*_body(60, 720, 4), ("F1", 8, 250, 580, "Unrelated prose inside the region."), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)],
            "0 0 0 RG 2 w 200 520 m 200 640 l 400 640 l 400 520 l S",
        ),
        QUOTE,
        "contaminated",
    ),
    (
        "side-title",  # the figure's title set as a heading beside the figure rather than over it
        ([*_body(60, 720, 4), ("F1", 14, 60, 650, "Velocity Profile"), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)], _rect(200, 520, 400, 640)),
        QUOTE,
        "clipped",
    ),
    (
        "no-figure",
        ([*_body(60, 720, 4), ("F1", 9, 60, 650, "Figure 10: A caption without any figure."), *_body(60, 620, 4)], ""),
        "Figure 10: A caption without any figure",
        "no_region",
    ),
    (
        "table-header",  # the table's header, set larger than the body, stands between the table caption and its rows
        (
            [
                *_body(60, 720, 4),
                ("F1", 9, 60, 660, TABLE_CAPTION),
                ("F1", 11, 60, 640, "Physical parameters"),
                ("F1", 9, 60, 480, CAPTION),
                *_body(60, 450, 4),
            ],
            _rect(200, 520, 400, 620),
        ),
        QUOTE,
        "no_region",
    ),
    (
        "table-rows",  # two rows of the table set like prose between its caption and its graphic
        (
            [*_body(60, 750, 2), ("F1", 9, 60, 710, TABLE_CAPTION), *_body(60, 680, 2), ("F1", 9, 60, 480, CAPTION), *_body(60, 450, 4)],
            _rect(200, 520, 400, 640),
        ),
        QUOTE,
        "no_region",
    ),
    (
        "table-or-figure",  # the paragraph may be the table's rows: that side competes with the one running to the page's edge
        (
            [("F1", 9, 60, 720, TABLE_CAPTION), ("F1", 11, 60, 700, "Physical parameters"), *_body(60, 640, 3), ("F1", 9, 60, 480, CAPTION)],
            f"{_rect(200, 660, 400, 690)} {_rect(200, 520, 400, 600)} {_rect(200, 300, 400, 440)}",  # the table's rows, two figures
        ),
        QUOTE,
        "competing_regions",
    ),
    (
        "cross-column",  # the quote runs on from the left column's caption into a line of the right column
        (
            [
                *_body(55, 720, 4, 48),
                ("F1", 9, 55, 480, CAPTION),
                ("F1", 9, 320, 466, "Independent right column prose."),
                *_body(55, 430, 4, 48),
                *_body(320, 430, 4, 48),
            ],
            _rect(200, 520, 400, 640),
        ),
        f"{CAPTION} Independent right column prose.",
        "not_a_caption",
    ),
]


def _write(folder: Path, name: str, pages: list[_Page], box: str = _MEDIA) -> Path:
    path = folder / name
    path.write_bytes(_pdf(pages, box))
    return path


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("figures")


def _resolve(pdf: Path, *requests: figures.FigureRequest, display: tuple[int, int] = _DISPLAY) -> tuple[figures.FigureCrop, ...]:
    return figures.resolve_figures(pdf, text.read_page_texts(pdf), requests, display=display)


def _contains(outer: tuple[float, ...], inner: tuple[float, ...]) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


@pytest.mark.parametrize("box", [_MEDIA, f"{_MEDIA} /CropBox [40 50 572 742]"], ids=["media-box", "offset-crop-box"])
def test_a_raster_figure_above_its_caption_is_cropped_and_rendered(tmp_path: Path, box: str) -> None:
    pdf = _write(tmp_path, "raster.pdf", [RASTER_PAGE], box)
    texts = text.read_page_texts(pdf)
    (crop,) = _resolve(pdf, figures.FigureRequest(1, "Figure 1: Raster image of the generated sample"))
    assert crop.refusal is None
    assert crop.box == pytest.approx((198, 478, 402, 642), abs=1.0)  # the image padded by 2 pt, in the unrotated page's points
    assert crop.caption is not None
    assert texts.pages[0][crop.caption.start : crop.caption.end] == "Figure 1: Raster image of the generated sample"
    assert (crop.caption.page, crop.caption.status) == (1, "verified")
    assert (crop.pdf_sha256, crop.pages_sha256, crop.render, crop.coordinates) == (
        texts.sha256,
        texts.pages_sha256,
        figures.RENDER,
        figures.COORDINATES,
    )
    assert {f"pdfium/{pdfium.PDFIUM_INFO}", f"zlib/{features.version_codec('zlib')}"} <= set(figures.RENDER.split())
    assert crop.image is not None
    assert crop.pixels is not None
    with Image.open(io.BytesIO(crop.image)) as image:
        assert (image.format, image.mode, image.size) == ("PNG", "RGB", crop.pixels)
        red, blue, white = (image.getpixel(point) for point in ((50, 50), (425, 342), (3, 3)))  # at (210, 630), (300, 560), (199, 641) pt
    assert crop.pixels == pytest.approx((204 * 300 / 72, 164 * 300 / 72), abs=8)
    assert (red, blue, white) == (pytest.approx((200, 40, 40), abs=8), pytest.approx((30, 60, 160), abs=8), (255, 255, 255))


def test_the_rendering_is_byte_identical(folder: Path) -> None:
    pdf = _write(folder, "again.pdf", [RASTER_PAGE])
    request = figures.FigureRequest(1, RASTER_CAPTION)
    first, second = _resolve(pdf, request), _resolve(pdf, request)
    assert first[0].image is not None
    assert first == second


def test_a_two_column_page_gives_a_column_figure_and_a_two_panel_figure(folder: Path) -> None:
    pdf = _write(folder, "columns.pdf", [TWO_COLUMN_PAGE])
    column, panels = _resolve(
        pdf, figures.FigureRequest(1, "Fig. 2. Vector plot of the left column"), figures.FigureRequest(1, "Figure 3: Two panels of the flow")
    )
    assert (column.refusal, panels.refusal) == (None, None)
    assert column.box is not None
    assert panels.box is not None
    assert _contains(column.box, (70, 500, 240, 640))  # the vector artwork of the left column
    assert _contains((60, 490, 255, 650), column.box)  # nothing of the other column or the text around it
    assert _contains(panels.box, (60, 196, 550, 320))  # both panels joined by their labels
    assert _contains((50, 185, 560, 330), panels.box)


def test_a_body_reference_is_no_caption_and_the_real_caption_is(folder: Path) -> None:
    pdf = _write(folder, "reference.pdf", [REFERENCE_PAGE])
    plain, bold = _resolve(
        pdf,
        figures.FigureRequest(1, "Figure 4 shows the measured velocity profile"),
        figures.FigureRequest(1, "Figure 4 also gives the wall shear stress"),
    )
    (caption,) = _resolve(pdf, figures.FigureRequest(1, "Figure 4 Measured velocity profile in the channel"))
    assert (plain.refusal, bold.refusal, caption.refusal) == ("not_a_caption", "not_a_caption", None)
    assert caption.box == pytest.approx((198, 518, 402, 642), abs=1.0)


def test_a_caption_running_over_a_page_break_is_refused(folder: Path) -> None:
    pdf = _write(folder, "spanning.pdf", SPANNING_PAGES)
    quote = "Figure 5: A caption that continues onto the following page"
    stated_first, stated_second = _resolve(pdf, figures.FigureRequest(1, quote), figures.FigureRequest(2, quote))
    assert (stated_first.refusal, stated_second.refusal) == ("caption_spans_pages", "caption_spans_pages")
    assert stated_first.caption is None


@pytest.mark.parametrize(("name", "page", "quote", "refusal"), REFUSAL_PAGES, ids=[name for name, _, _, _ in REFUSAL_PAGES])
def test_a_caption_without_one_clean_region_is_refused(folder: Path, name: str, page: _Page, quote: str, refusal: figures.Refusal) -> None:
    pdf = _write(folder, f"{name}.pdf", [page])
    (crop,) = _resolve(pdf, figures.FigureRequest(1, quote))
    assert (crop.refusal, crop.box, crop.image) == (refusal, None, None)


def test_an_ocr_page_and_a_rotated_page_verify_the_caption_but_give_no_crop(folder: Path) -> None:
    pdf = _write(folder, "ocr.pdf", [RASTER_PAGE])
    request = figures.FigureRequest(1, RASTER_CAPTION)
    texts = dataclasses.replace(text.read_page_texts(pdf), extractor=ocr.EXTRACTOR)
    (recognised,) = figures.resolve_figures(pdf, texts, [request], display=_DISPLAY)
    (rotated,) = _resolve(_write(folder, "rotated.pdf", [RASTER_PAGE], f"{_MEDIA} /Rotate 90"), request)
    for crop in (recognised, rotated):
        assert (crop.refusal, crop.box) == ("no_geometry", None)
        assert crop.caption is not None


def test_a_display_that_enlarges_the_rendered_crop_too_far_is_refused(folder: Path) -> None:
    pdf = _write(folder, "small.pdf", [RASTER_PAGE])
    request = figures.FigureRequest(1, RASTER_CAPTION)
    (crop,) = _resolve(pdf, request)
    assert crop.pixels is not None
    width, height = crop.pixels
    (limit,) = _resolve(pdf, request, display=(2 * width, 10 * height))  # exactly twice the width PDFium rendered
    (over,) = _resolve(pdf, request, display=(2 * width + 1, 10 * height))
    assert (limit.refusal, over.refusal, over.image) == (None, "too_few_pixels", None)


def test_a_refused_member_leaves_its_partner_as_it_resolves_alone(folder: Path) -> None:
    pdf = _write(folder, "pair.pdf", [RASTER_PAGE])
    good, missing = figures.FigureRequest(1, RASTER_CAPTION), figures.FigureRequest(1, "Figure 2: A caption this page does not hold")
    partner, refused = _resolve(pdf, good, missing)
    assert refused.refusal == "caption_not_on_page"
    assert partner == _resolve(pdf, good)[0]
    assert partner.image is not None
    with pytest.raises(ValueError, match="one or two"):
        _resolve(pdf, good, good, missing)
