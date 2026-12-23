"""Tests of the slide deck of a literature project on a tiny synthetic project with a PDF built in the test.

Responsibilities:
  - Check the deck order and the work-to-slide map: cover, contents, the overview tables by section titled `1 <label>`
    in taxonomy order (paginated, rows by tier), then the detail slides with their figure slides, and the core works
    without slide texts; a sub-theme's table `1.1 <short> · <label>` after its cluster's, then «Ohne Cluster»
  - Check that the workbook's overview lists the works in exactly the order of the deck's overview tables (two
    clusters, a sub-theme, a work without cluster, rows by tier)
  - Check the presentation choices: chosen columns with area, contribution and year (the
    mechanism column takes the rest of the width, empty values unmarked, the new cells unlinked) and columns without
    mechanism scaled to the content width
  - Check that an excluded work leaves the deck: no row, no slide, no count
  - Check that a work whose bibliography was not found has its overview citation and detail title italic grey with the
    label, and a found one its title plain
  - Check that a slide record without a statement text (a blank statement and a footnote) gives no detail slide and
    counts its core work among those without slide texts
  - Check a detail slide with all four fields: a verified one plain, an unverified one italic grey with its status
    word, a missing one as `missing`
  - Check the strip of the project's first matrix with columns: a cell with a code by its status as a field (a code without a locator
    marked `missing`), a cell without a code as the marked `missing` word
  - Check the figure slides: a pair of wide figures stacked, a pair of tall figures side by side, and a refused figure
    left out and named with its reason; a work whose PDF record has no filed file keeps its detail slide and has each
    figure refused as `no_pdf`
  - Check that a figure slide has no footer and no master graphics, its captions in a small line under the title and
    its figures down to the slide's bottom edge, while a text slide keeps its footer, and that a project without tiers
    has overview tables without the tier column at the same total width
  - Check that a crop the area above a footer accepts stays though the taller figure area alone would refuse it, and
    grows into that area only up to `MAX_UPSCALE` times its pixels
  - Check each link kind once: footer title, contents entry, overview header, overview entry (none without a detail
    slide), detail and figure header up a level, their citation and the pictures to the PDF (none without a PDF)
  - Check the text fit: a text shrinks to a smaller size, then is cut with an ellipsis that keeps its status word, and a
    cut text of the deck is named in the summary
  - Check the overview's method (coarse method and short name, the method alone when it holds the short name), its
    mechanism (the description's first sentence, empty without one), its text sizes and fewer rows per slide when
    they grow; every picture's rounded corners, the dark built-in design (master background, light ink, dark accent),
    a deck on a test-owned template (its slides, its category and its custom properties gone, the slide count as
    without, its master's background, its blank layout, its footer placeholders filled where the built-in design
    draws boxes) and the refusal of a template of another slide size or without a blank layout
  - Check determinism: two builds give the same bytes

Design principles:
  - The project is written by `write_record` from small dictionaries and the PDF is built from text runs and filled
    rectangles in the test, so no fixture file is versioned

This module does NOT:
  - Test the figure crops, the quote rule or the store's validators themselves (their own tests)
"""

import datetime as dt
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Emu

from literature_evidence_map import evidence
from literature_evidence_map.outputs import outputs_checks as checks
from literature_evidence_map.outputs import outputs_slides as slides
from literature_evidence_map.outputs import outputs_xlsx as xlsx
from literature_evidence_map.project import project_pdfs as pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

FIRST, SECOND, OTHER = "2020_Smith_Diffusion_flow", "2021_Lee_Graph_networks", "2019_Kim_Image_editing"
QUOTE = "The coupled networks predict the pixel noise field accurately."
FILLER = "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore et dolore magna "
WIDE, TALL = "q 0.3 0.3 0.3 rg 200 480 200 160 re f Q", "q 0.3 0.3 0.3 rg 250 440 100 200 re f Q"
SMALL = "q 0.3 0.3 0.3 rg 200 480 176 84 re f Q"  # a 750 x 366 px crop: 12.5 cm show it at 1.94x, 13.2 cm at 2.04x
CAPTIONS = tuple(
    f"Figure {number}: The {kind} drawing of the generated sample at rest."
    for number, kind in enumerate(("first wide", "second wide", "first tall", "second tall", "small"), 1)
)
SETTINGS = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo Literature",
    "language": "de",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "tiers": [{"key": key, "label": key, "description": key, "core": key != "V"} for key in ("K1", "K2", "V")],
    "matrices": [
        {"key": "open", "label": "Offen"},  # no columns yet
        {
            "key": "criteria",
            "label": "Kriterien",
            "columns": [{"key": "mass", "label": "Masse"}, {"key": "energy", "label": "Energie"}],
            "codes": [{"code": "R", "meaning": "representation"}, {"code": "T", "meaning": "training"}],
        },
        {"key": "later", "label": "Weitere", "columns": [{"key": "volume", "label": "Volumen"}]},
    ],
}
TAXONOMY = ("guiding_questions", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
UNVERIFIED = {"status": "unverified", "source": {"artifact": "agent", "ref": "a"}}
FOUND = {"artifact": "openalex", "ref": "W1"}  # a work's bibliography found, so its citation and title stay unmarked
NOT_FOUND = checks.BIBLIOGRAPHY_LABELS["de"]
CUSTOM = (  # a template's custom-properties part as the owner's template has one: a SharePoint content type id
    b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"'
    b' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    b'<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="ContentTypeId"><vt:lpwstr>0x0101</vt:lpwstr></property>'
    b"</Properties>"
)


def _page(content: str, caption: str, top: float, extra: str = "") -> str:
    """Return a page stream: four body lines, the drawing, its 9 pt caption at `top`, four body lines below, an extra line."""
    lines = [(10, 60, 720 - 12 * row, FILLER[row : row + 80]) for row in range(4)]
    lines += [(9, 60, top, caption), *((10, 60, top - 30 - 12 * row, FILLER[row : row + 80]) for row in range(4))]
    lines += [(10, 60, 200, extra)] if extra else []
    return " ".join([content, *(f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({text}) Tj ET" for size, x, y, text in lines)])


def _pdf() -> bytes:
    """Build a PDF of five pages, two wide, two tall and a small drawing under their captions, the quote on page 1."""
    streams = [
        _page(WIDE, CAPTIONS[0], 460, QUOTE),
        _page(WIDE, CAPTIONS[1], 460),
        _page(TALL, CAPTIONS[2], 420),
        _page(TALL, CAPTIONS[3], 420),
        _page(SMALL, CAPTIONS[4], 460),
    ]
    count = len(streams)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    font = "<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects += [
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {3 + count + i} 0 R /Resources {font} >>".encode() for i in range(count)
    ]
    objects += [b"<< /Length %d >>\nstream\n" % len(stream) + stream.encode() + b"\nendstream" for stream in streams]
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def _work(key: str, cluster: str, tier: str, *, core: bool, **extra: Any) -> schema.Work:  # noqa: ANN401 - record fields
    label = f"{key.split('_')[1]} ({key[:4]})"
    classification = {"tier": tier, "core": core, "cluster": cluster, "method": f"Method {key[-4:]}", "method_short": "A one-line mechanism"}
    metadata = {"title": key, "citation_label": label, "identified_from": FOUND}
    data = {"key": key, "legacy_id": key, "metadata": metadata, "classification": classification}
    return schema.Work.model_validate(data | {"display": {"title": f"Title {key[-4:]}"}} | extra)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project of two clusters: c1 with a core work with slide texts and figures, a core work without and ten fillers, c2 with one work."""
    folder = tmp_path / "project"
    for name in ("records/taxonomy", "records/works", "records/resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache" / "pages").mkdir(parents=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    clusters = [schema.TopicCluster(key=key, label=label, short=label) for key, label in (("c1", "Rauschen"), ("c2", "Transport"))]
    store.write_record(folder / "records" / "taxonomy" / "topic_clusters.yaml", clusters)
    data = _pdf()
    (folder / "pdfs" / f"{FIRST}.pdf").write_bytes(data)
    pdf = {"artifact": "pdf", "ref": f"{FIRST}.pdf"}
    verified = {"page": 1, "place": "page 1", "quote": QUOTE, "status": "verified", "source": pdf}
    groups = [[{"page": 1, "caption": CAPTIONS[0][:-1]}, {"page": 2, "caption": CAPTIONS[1][:-1]}]]
    groups += [
        [{"page": 3, "caption": CAPTIONS[2][:-1]}, {"page": 4, "caption": CAPTIONS[3][:-1]}],
        [{"page": 2, "caption": "Figure 9: Not on this page"}],
    ]
    slide = {
        "problem": {"text": "Pixels exchange noise.", "locator": verified},
        "core": {"text": "Two coupled networks.", "locator": UNVERIFIED | {"quote": "a quote the PDF does not hold"}},
        "results": {"text": "Accurate temperature.", "locator": verified},
        "footnote": "Energy is not conserved exactly.",
        "figures": groups,
    }
    metadata = {"title": FIRST, "citation_label": "Smith (2020)", "pdf": {"name": f"{FIRST}.pdf"}, "identified_from": FOUND}
    matrix = {"cells": {"mass": "R", "energy": "T"}, "locators": {"energy": verified}}  # the mass cell has no locator
    works = [
        _work(FIRST, "c1", "K1", core=True, slide=slide, matrix=matrix, metadata=metadata),
        _work(SECOND, "c1", "K2", core=True),
        _work(OTHER, "c2", "K1", core=False, slide={"scope": {"text": "Image editing.", "locator": UNVERIFIED}, "footnote": "word " * 400}),
        *(_work(f"2001_Filler_{index:02d}", "c1", "V", core=False) for index in range(10)),
    ]
    for work in works:
        store.write_record(folder / "records" / "works" / f"{work.key}.yaml", work)
    return folder


def _build(project: Path, name: str = "deck.pptx", *, dark: bool = False, template: Path | None = None) -> tuple[slides.SlidesSummary, Path]:
    """Build the deck as `build` does: the PDFs filed into their folders first, their paths below `pdfs/` passed on."""
    out = project.parent / name
    loaded = store.load_project(project)
    pdfs.file_pdfs(project, loaded)
    paths = {pdf: path.relative_to(project / "pdfs").as_posix() for pdf, path in pdfs.pdf_files(project).items()}
    data, summary = slides.build_slides(loaded, project, project.parent / "cache", paths, date=dt.date(2026, 12, 10), dark=dark, template=template)
    out.write_bytes(data)
    return summary, out


def _texts(slide: Any) -> dict[str, Any]:  # noqa: ANN401 - a python-pptx slide
    """Return the first run of every text box of the slide by its text."""
    return {shape.text_frame.text: shape.text_frame.paragraphs[0].runs[0] for shape in slide.shapes if shape.has_text_frame and shape.text_frame.text}


def test_the_deck_orders_tables_then_details_with_figures_and_maps_every_work(project: Path) -> None:
    summary, out = _build(project)
    fillers = [f"2001_Filler_{index:02d}" for index in range(10)]
    assert summary.slides == 9  # cover, contents, c1 in two tables, c2, the first work's detail and two figures, the other's detail
    assert summary.works[FIRST] == slides.WorkSlides(3, 6)
    assert summary.works[SECOND] == slides.WorkSlides(3, None)
    assert summary.works[OTHER] == slides.WorkSlides(5, 9)
    assert [summary.works[key].deck_slide for key in fillers] == [3] * 8 + [4] * 2  # rows by tier: K1, K2, then V
    assert summary.without_texts == (SECOND,)
    deck = Presentation(str(out))
    rows = [row.cells[0].text for row in deck.slides[2].shapes[-1].table.rows]  # the table is the last shape of a table slide
    assert rows[:3] == ["Zitation", "Smith (2020)", "Lee (2021)"]
    contents = [[cell.text for cell in row.cells] for row in deck.slides[1].shapes[-1].table.rows]
    assert contents == [["Cluster", "Arbeiten", "Folie"], ["1 Rauschen", "12", "3"], ["2 Transport", "1", "5"]]


def test_a_slide_record_without_statement_text_gives_no_detail_slide(project: Path) -> None:
    textless = {"problem": {"text": " ", "locator": UNVERIFIED}, "footnote": "A footnote alone."}
    store.write_record(project / "records" / "works" / f"{SECOND}.yaml", _work(SECOND, "c1", "K2", core=True, slide=textless))
    summary, _ = _build(project)
    assert (summary.slides, summary.works[SECOND], summary.without_texts) == (9, slides.WorkSlides(3, None), (SECOND,))


def test_an_excluded_work_leaves_the_deck(project: Path) -> None:
    store.write_record(project / "records" / "exclusions.yaml", [schema.Exclusion(id=SECOND, reason="off topic")])
    summary, out = _build(project)
    assert (SECOND in summary.works, summary.without_texts, summary.slides) == (False, (), 9)
    contents = [[cell.text for cell in row.cells] for row in Presentation(str(out)).slides[1].shapes[-1].table.rows]
    assert contents[1] == ["1 Rauschen", "11", "3"]


def test_a_detail_slide_shows_each_field_by_its_status(project: Path) -> None:
    _, out = _build(project)
    texts = _texts(Presentation(str(out)).slides[5])
    plain, marked, missing = texts["Pixels exchange noise."], texts["Two coupled networks. [ungeprüft]"], texts["fehlt"]
    assert (plain.font.italic, marked.font.italic, missing.font.italic) == (False, True, True)
    assert str(marked.font.color.rgb) == str(missing.font.color.rgb) == "808080"
    assert {"Problem und Eingaben", "Methodischer Kern", "Zentrale Ergebnisse", "Geltungsbereich"} <= set(texts)
    assert "1 Rauschen \N{EN DASH} Smith (2020) \N{MIDDLE DOT} K1" in texts
    assert "Energy is not conserved exactly." in texts


def test_the_strip_shows_a_cell_with_a_code_by_its_status_and_one_without_as_missing(project: Path) -> None:
    deck = Presentation(str(_build(project)[1]))
    first, other = _texts(deck.slides[5]), _texts(deck.slides[8])  # the detail slides of the first work and of the other
    marked, plain, empty = first["Masse R"], first["Energie T"], other["Masse fehlt"]  # a code keeps its cell: no status word
    assert (marked.font.italic, plain.font.italic, empty.font.italic) == (True, False, True)
    assert str(marked.font.color.rgb) == str(empty.font.color.rgb) == "808080"
    assert not [text for text in first if "Volumen" in text]  # only the first matrix with columns has its strip


def test_a_work_whose_bibliography_was_not_found_has_its_citation_and_detail_title_marked(project: Path) -> None:
    other = store.load_project(project).works[OTHER]
    unidentified = other.metadata.model_copy(update={"identified_from": None})
    store.write_record(project / "records" / "works" / f"{OTHER}.yaml", other.model_copy(update={"metadata": unidentified}))
    deck = Presentation(str(_build(project)[1]))
    citation = deck.slides[4].shapes[-1].table.cell(1, 0).text_frame.paragraphs[0].runs[0]  # the c2 table holds the other work alone
    title = _texts(deck.slides[8])[f"Title ting [{NOT_FOUND}]"]
    assert (citation.text, citation.font.italic, title.font.italic) == (f"Kim (2019) [{NOT_FOUND}]", True, True)
    assert str(citation.font.color.rgb) == str(title.font.color.rgb) == "808080"
    first = _texts(deck.slides[5])["Title flow"]  # a found bibliography stays unmarked
    assert (first.font.italic, str(first.font.color.rgb)) == (False, "8C195F")


def test_a_pair_is_stacked_or_side_by_side_by_aspect_and_a_refused_figure_is_named(project: Path) -> None:
    summary, out = _build(project)
    deck = Presentation(str(out))
    wide, tall = ([shape for shape in deck.slides[index].shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE] for index in (6, 7))
    assert len(wide) == len(tall) == 2
    assert wide[0].left == wide[1].left
    assert wide[0].top < wide[1].top  # stacked
    assert tall[0].top == tall[1].top
    assert tall[0].left < tall[1].left  # side by side
    assert Emu(tall[0].height).cm > Emu(wide[0].height).cm  # each as large as its cell allows
    assert summary.refused == (slides.RefusedFigure(FIRST, 2, "Figure 9: Not on this page", "caption_not_on_page"),)
    assert any(text.startswith("S. 1: Figure 1") for text in _texts(deck.slides[6]))


def test_a_work_whose_pdf_record_has_no_filed_file_keeps_its_detail_slide_and_refuses_its_figures_as_no_pdf(project: Path) -> None:
    (project / "pdfs" / f"{FIRST}.pdf").unlink()  # the record stays, `pdf_paths` holds no file for it
    summary, _ = _build(project)
    requests = [*((page, CAPTIONS[page - 1][:-1]) for page in (1, 2, 3, 4)), (2, "Figure 9: Not on this page")]
    assert summary.refused == tuple(slides.RefusedFigure(FIRST, page, caption, "no_pdf") for page, caption in requests)
    assert (summary.slides, summary.works[FIRST]) == (7, slides.WorkSlides(3, 6))  # its detail slide, no figure slide


def _shape(slide: Any, text: str) -> Any:  # noqa: ANN401 - a python-pptx shape
    """Return the text box of the slide holding the text."""
    (shape,) = [shape for shape in slide.shapes if shape.has_text_frame and shape.text_frame.text == text]
    return shape


def _target(deck: Any, item: Any) -> int | str | None:  # noqa: ANN401 - a python-pptx deck and a shape or text run
    """Return where a shape's click or a text run links: the slide number of a jump, the address of a hyperlink, None without link."""
    if hasattr(item, "click_action"):
        action = item.click_action
        return deck.slides.index(action.target_slide) + 1 if action.target_slide is not None else action.hyperlink.address
    click = None if item._r.rPr is None else item._r.rPr.hlinkClick
    if click is None:
        return None
    relationship = item.part.rels[click.rId]
    if relationship.is_external:
        return relationship.target_ref
    assert click.action == "ppaction://hlinksldjump"
    return [slide.part for slide in deck.slides].index(relationship.target_part) + 1


def test_a_figure_slide_has_no_footer_and_master_graphics_its_captions_under_the_title_and_figures_to_the_bottom_edge(project: Path) -> None:
    deck = Presentation(str(_build(project)[1]))
    title, date = "Demo Literature", "10. Dezember 2026"
    assert {title, date, "6"} <= set(_texts(deck.slides[5]))  # the detail slide: the number, the project title and the date
    assert deck.slides[5].element.get("showMasterSp") is None
    for index in (6, 7):
        figure = deck.slides[index]
        assert not {title, date, str(index + 1)} & set(_texts(figure))
        assert figure.element.get("showMasterSp") == "0"  # no line or logo of the master
        (captions,) = [shape for shape in figure.shapes if shape.has_text_frame and shape.text_frame.text.startswith("S. ")]
        assert (Emu(captions.top).cm, captions.text_frame.paragraphs[0].runs[0].font.size.pt) == (pytest.approx(3.56, abs=0.01), 11)
        pictures = [shape for shape in figure.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert all(Emu(shape.top).cm > Emu(captions.top + captions.height).cm for shape in pictures)
    tall = [shape for shape in deck.slides[7].shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert Emu(tall[0].top + tall[0].height).cm == pytest.approx(19.05, abs=0.01)  # down to the slide's bottom edge


def test_the_deck_links_footer_contents_headers_overview_entries_and_pdfs(project: Path) -> None:
    deck = Presentation(str(_build(project)[1]))
    pdf = f"../pdfs/01_Rauschen/{FIRST}.pdf"  # filed by the build into its section folder
    assert _target(deck, _shape(deck.slides[5], "Demo Literature")) == 1  # the footer title
    contents = deck.slides[1].shapes[-1].table
    assert [_target(deck, contents.cell(row, 0).text_frame.paragraphs[0].runs[0]) for row in (1, 2)] == [3, 5]  # each section
    assert _target(deck, _shape(deck.slides[2], "Literaturübersicht")) == 2  # an overview's header line: the contents
    overview = deck.slides[2].shapes[-1].table
    entries = [[_target(deck, overview.cell(row, column).text_frame.paragraphs[0].runs[0]) for column in (0, 1, 2)] for row in (1, 2)]
    assert entries == [[6, 6, None], [None, None, None]]  # citation and method to the detail slide, none without one
    header = _shape(deck.slides[5], "1 Rauschen \N{EN DASH} Smith (2020) \N{MIDDLE DOT} K1")
    citation = header.text_frame.paragraphs[0].runs[1]
    assert (_target(deck, header), citation.text, _target(deck, citation)) == (3, "Smith (2020)", pdf)  # up a level; the citation to the PDF
    figure = deck.slides[6]
    figure_header = _shape(figure, header.text_frame.text)  # a figure slide's header line links as its detail slide's
    assert (_target(deck, figure_header), _target(deck, figure_header.text_frame.paragraphs[0].runs[1])) == (3, pdf)
    pictures = [shape for shape in figure.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert [_target(deck, picture) for picture in pictures] == [pdf, pdf]
    other = _shape(deck.slides[8], "2 Transport \N{EN DASH} Kim (2019) \N{MIDDLE DOT} K1")  # a work without PDF
    assert (_target(deck, other), _target(deck, other.text_frame.paragraphs[0].runs[1])) == (5, None)


def test_a_crop_too_small_for_the_taller_area_stays_and_is_drawn_at_max_upscale(project: Path) -> None:
    work = store.load_project(project).works[FIRST]
    assert work.slide is not None
    figures = [[schema.SlideFigure(page=5, caption=CAPTIONS[4][:-1])]]
    store.write_record(
        project / "records" / "works" / f"{FIRST}.yaml", work.model_copy(update={"slide": work.slide.model_copy(update={"figures": figures})})
    )
    summary, out = _build(project)
    assert summary.refused == ()  # checked against the area above a footer, as on a slide with one
    figure = Presentation(str(out)).slides[6]  # the figure slide after the first work's detail slide
    (picture,) = [shape for shape in figure.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
    height = picture.image.size[1]
    assert slides._pixels(slides._FIGURES)[1] > evidence.figures.MAX_UPSCALE * height  # the taller area alone would refuse it
    assert Emu(picture.height).cm == pytest.approx(evidence.figures.MAX_UPSCALE * height / slides._DISPLAY_DPI * 2.54)  # grown to the limit


def test_a_project_without_tiers_has_no_tier_column_and_keeps_the_table_width(project: Path) -> None:
    def table(path: Path) -> Any:  # noqa: ANN401 - a python-pptx table
        return Presentation(str(_build(path)[1])).slides[2].shapes[-1].table

    tiered = table(project)
    for work in store.load_project(project).works.values():
        untiered = work.classification.model_copy(update={"tier": None})
        store.write_record(project / "records" / "works" / f"{work.key}.yaml", work.model_copy(update={"classification": untiered}))
    store.write_record(project / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"tiers": []}))
    plain = table(project)
    assert [cell.text for cell in tiered.rows[0].cells] == ["Zitation", "Methode", "Mechanismus", "Stufe"]
    assert [cell.text for cell in plain.rows[0].cells] == ["Zitation", "Methode", "Mechanismus"]
    widths = [sum(column.width for column in shown.columns) for shown in (tiered, plain)]
    assert abs(widths[0] - widths[1]) <= len(tiered.columns)  # Cm() truncates each column to whole EMU
    assert len(plain.rows[1].cells) == 3


def _present(project: Path, **choices: Any) -> None:  # noqa: ANN401 - presentation fields
    """Write the project's settings with these presentation choices."""
    settings = store.load_project(project).settings
    store.write_record(project / "records" / "project.yaml", settings.model_copy(update={"presentation": schema.Presentation(**choices)}))


def _classify(project: Path, key: str, **fields: Any) -> None:  # noqa: ANN401 - classification fields
    """Write the work back with these classification fields changed."""
    work = store.load_project(project).works[key]
    store.write_record(
        project / "records" / "works" / f"{key}.yaml", work.model_copy(update={"classification": work.classification.model_copy(update=fields)})
    )


def _contents(out: Path) -> list[list[str]]:
    return [[cell.text for cell in row.cells] for row in Presentation(str(out)).slides[1].shapes[-1].table.rows]


def test_a_deck_groups_by_cluster_then_its_sub_themes_then_the_works_without_cluster(project: Path) -> None:
    clusters = [*store.load_project(project).taxonomy.topic_clusters, schema.TopicCluster(key="c1a", label="Fluss", short="Fl", parent="c1")]
    store.write_record(project / "records" / "taxonomy" / "topic_clusters.yaml", clusters)  # the sub-theme listed last, shown after c1
    _classify(project, SECOND, cluster="c1a")
    _classify(project, "2001_Filler_09", cluster=None)
    summary, out = _build(project)
    rows = [["Cluster", "Arbeiten", "Folie"], ["1 Rauschen", "10", "3"], ["1.1 Rauschen \N{MIDDLE DOT} Fluss", "1", "4"], ["2 Transport", "1", "5"]]
    assert _contents(out) == [*rows, ["Ohne Cluster", "1", "6"]]
    assert (summary.works[SECOND].deck_slide, summary.works["2001_Filler_09"].deck_slide) == (4, 6)


def test_the_workbook_overview_lists_the_works_in_the_decks_order(project: Path) -> None:
    clusters = [*store.load_project(project).taxonomy.topic_clusters, schema.TopicCluster(key="c1a", label="Fluss", short="Fl", parent="c1")]
    store.write_record(project / "records" / "taxonomy" / "topic_clusters.yaml", clusters)
    _classify(project, SECOND, cluster="c1a")
    _classify(project, "2001_Filler_09", cluster=None)
    summary, out = _build(project)
    deck = Presentation(str(out))
    tables = sorted({placed.deck_slide for placed in summary.works.values()})
    shown = [row.cells[0].text for number in tables for row in list(deck.slides[number - 1].shapes[-1].table.rows)[1:]]
    loaded = store.load_project(project)
    sheet = load_workbook(BytesIO(xlsx.build_xlsx(loaded, {}, dark=False)[0]))["Übersicht"]
    keys = [row[0] for row in sheet.iter_rows(min_row=3, values_only=True)]
    fillers = [f"2001_Filler_{index:02d}" for index in range(9)]
    assert keys == [FIRST, *fillers, SECOND, OTHER, "2001_Filler_09"]  # c1 by tier (K1, then V), its sub-theme, c2, no cluster
    assert shown == [loaded.works[key].metadata.citation_label for key in keys]


def test_chosen_slide_columns_show_area_contribution_and_year_and_the_mechanism_takes_the_rest(project: Path) -> None:
    _classify(project, FIRST, area="Diffusion models", contribution="procedure")
    work = store.load_project(project).works[FIRST]
    store.write_record(
        project / "records" / "works" / f"{FIRST}.yaml", work.model_copy(update={"metadata": work.metadata.model_copy(update={"year": 2020})})
    )
    _present(project, slide_columns=["citation", "area", "contribution", "year", "mechanism"])
    deck = Presentation(str(_build(project)[1]))
    table = deck.slides[2].shapes[-1].table
    assert [[table.cell(row, column).text for column in range(5)] for row in (0, 1, 2)] == [
        ["Zitation", "Bereich", "Beitragsart", "Jahr", "Mechanismus"],
        ["Smith (2020)", "Diffusion models", "Verfahren", "2020", ""],
        ["Lee (2021)", "", "", "", ""],  # an empty value stays empty, unmarked
    ]
    widths = [Emu(column.width).cm for column in table.columns]
    assert widths == pytest.approx([6.0, 4.5, 4.0, 2.0, 14.08], abs=0.001)
    links = [_target(deck, table.cell(1, column).text_frame.paragraphs[0].runs[0]) for column in range(4)]
    assert links == [6, None, None, None]  # the citation to the detail slide, the new cells unlinked


def test_slide_columns_without_mechanism_are_scaled_to_the_content_width(project: Path) -> None:
    _present(project, slide_columns=["citation", "method", "year"])
    table = Presentation(str(_build(project)[1])).slides[2].shapes[-1].table
    widths = [Emu(column.width).cm for column in table.columns]
    assert widths == pytest.approx([6.0 * 30.58 / 14.5, 6.5 * 30.58 / 14.5, 2.0 * 30.58 / 14.5], abs=0.001)


def test_text_shrinks_to_its_floor_then_is_cut_keeping_its_status_word(project: Path) -> None:
    short = slides._Text("A short field.", 16, 10)
    longer = slides._Text("word " * 30, 16, 10)
    endless = slides._Text("word " * 300, 16, 10, suffix=" [ungeprüft]")
    assert slides._fit(short, 14, 3.5) == (16, "A short field.", False)
    size, shown, cut = slides._fit(longer, 14, 2)
    assert (10 <= size < 16, shown, cut) == (True, longer.text, False)
    size, shown, cut = slides._fit(endless, 14, 2)
    assert (size, cut) == (10, True)
    assert shown.endswith("\N{HORIZONTAL ELLIPSIS} [ungeprüft]")
    summary, _ = _build(project)
    assert f"{OTHER}: footnote" in summary.cut


def test_the_overview_shows_method_with_short_name_and_the_first_sentence_of_the_description(project: Path) -> None:
    works = store.load_project(project).works
    described = works[FIRST].display.model_copy(update={"description": "Couples two graph networks. It then predicts noise! Fast?"})
    store.write_record(project / "records" / "works" / f"{FIRST}.yaml", works[FIRST].model_copy(update={"display": described}))
    for key, short in ((SECOND, "Method orks"), ("2001_Filler_00", "r_00")):  # equal to the method, and inside it
        repeated = works[key].classification.model_copy(update={"method_short": short})
        store.write_record(project / "records" / "works" / f"{key}.yaml", works[key].model_copy(update={"classification": repeated}))
    table = Presentation(str(_build(project)[1])).slides[2].shapes[-1].table
    rows = [[table.cell(row, column).text for column in (1, 2)] for row in (1, 2, 3)]
    assert rows == [["Method flow \N{MIDDLE DOT} A one-line mechanism", "Couples two graph networks."], ["Method orks", ""], ["Method r_00", ""]]


def test_the_overview_has_the_text_sizes_of_the_earlier_decks_and_fewer_rows_when_they_grow(project: Path) -> None:
    table = Presentation(str(_build(project)[1])).slides[2].shapes[-1].table
    sizes = [[table.cell(row, column).text_frame.paragraphs[0].runs[0].font.size.pt for column in range(4)] for row in (0, 1)]
    assert sizes == [[14, 14, 14, 14], [12.5, 13, 12.5, 12.5]]  # heads; citation, method, mechanism and tier
    for work in store.load_project(project).works.values():  # a first sentence of four lines makes every row taller
        long = work.display.model_copy(update={"description": FILLER * 2 + "end."})
        store.write_record(project / "records" / "works" / f"{work.key}.yaml", work.model_copy(update={"display": long}))
    summary, _ = _build(project)
    assert [summary.works[f"2001_Filler_{index:02d}"].deck_slide for index in range(10)] == [3, 3, 3, 4, 4, 4, 4, 4, 5, 5]


def test_a_dark_deck_without_template_has_a_dark_master_background_and_light_ink(project: Path) -> None:
    deck = Presentation(str(_build(project, dark=True)[1]))
    assert str(deck.slide_master.background.fill.fore_color.rgb) == "303030"
    assert all(slide.follow_master_background for slide in deck.slides)
    texts = _texts(deck.slides[5])
    assert (str(texts["Pixels exchange noise."].font.color.rgb), str(texts["Title flow"].font.color.rgb)) == ("F2F2F2", "D72864")


def _template(path: Path, size: tuple[int, int] = (12_192_000, 6_858_000), *, blank: bool = True) -> Path:
    """Write a template of the slide size with a marked master background, two example slides, a category and custom properties; return its path.

    Without `blank` it lacks python-pptx's one layout whose placeholders are only date, footer and slide number.
    """
    template = Presentation()
    template.slide_width, template.slide_height = Emu(size[0]), Emu(size[1])
    fill = template.slide_master.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(0x11, 0x22, 0x33)
    for _ in range(2):
        template.slides.add_slide(template.slide_layouts[0]).shapes.title.text = "Example of another project"
    if not blank:
        template.slide_layouts.remove(template.slide_layouts.get_by_name("Blank"))
    template.core_properties.category = "Template category"
    package = template.part.package
    custom = Part(PackURI("/docProps/custom.xml"), CONTENT_TYPE.OFC_CUSTOM_PROPERTIES, package, CUSTOM)
    package.relate_to(custom, RELATIONSHIP_TYPE.CUSTOM_PROPERTIES)
    template.save(str(path))
    return path


def test_a_deck_on_a_template_drops_its_slides_and_metadata_and_keeps_its_master_background(project: Path) -> None:
    summary, out = _build(project, template=_template(project.parent / "template.pptx"), dark=True)
    deck = Presentation(str(out))
    assert summary.slides == len(deck.slides) == 9  # as without template
    assert str(deck.slide_master.background.fill.fore_color.rgb) == "112233"
    assert all(slide.follow_master_background and slide.slide_layout.name == "Blank" for slide in deck.slides)
    assert not any("Example" in shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
    assert deck.core_properties.category == ""  # the template's document properties do not travel into the deck
    with zipfile.ZipFile(out) as archive:
        assert len([name for name in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]) == 9
        assert "docProps/custom.xml" not in archive.namelist()


def test_a_deck_on_a_template_fills_its_footer_placeholders_where_the_built_in_design_draws_boxes(project: Path) -> None:
    deck = Presentation(str(_build(project, template=_template(project.parent / "template.pptx"))[1]))
    detail = deck.slides[5]
    footers = {shape.placeholder_format.type: shape for shape in detail.placeholders}
    texts = {PP_PLACEHOLDER.DATE: "10. Dezember 2026", PP_PLACEHOLDER.FOOTER: "Demo Literature", PP_PLACEHOLDER.SLIDE_NUMBER: "6"}
    assert {kind: shape.text_frame.text for kind, shape in footers.items()} == texts
    assert footers[PP_PLACEHOLDER.SLIDE_NUMBER]._element.xpath(".//a:fld/@type") == ["slidenum"]  # a field, numbered by the viewer
    assert _target(deck, footers[PP_PLACEHOLDER.FOOTER]) == 1
    assert not [shape for shape in detail.shapes if not shape.is_placeholder and Emu(shape.top).cm > 17]  # no drawn footer box
    assert not list(deck.slides[6].placeholders)  # a figure slide has no footer
    plain = Presentation(str(_build(project, "plain.pptx")[1])).slides[5]
    assert not list(plain.placeholders)
    assert {"Demo Literature", "10. Dezember 2026", "6"} <= {shape.text_frame.text for shape in plain.shapes if Emu(shape.top).cm > 17}


def test_a_template_of_another_slide_size_is_refused(project: Path) -> None:
    with pytest.raises(ValueError, match=r"slide template .* has slides of 25\.40 x 19\.05 cm"):
        _build(project, template=_template(project.parent / "four-three.pptx", (9_144_000, 6_858_000)))


def test_a_template_without_a_blank_layout_is_refused(project: Path) -> None:
    with pytest.raises(ValueError, match=r"slide template .* has no blank layout"):
        _build(project, template=_template(project.parent / "no-blank.pptx", blank=False))


def test_every_picture_has_rounded_corners_of_a_quarter_centimetre(project: Path) -> None:
    deck = Presentation(str(_build(project)[1]))
    pictures = [shape for index in (6, 7) for shape in deck.slides[index].shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert len(pictures) == 4
    for picture in pictures:
        assert picture.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
        (guide,) = picture._element.spPr.prstGeom.gd_lst
        radius = int(guide.fmla.removeprefix("val ")) / 100_000 * min(Emu(picture.width).cm, Emu(picture.height).cm)
        assert radius == pytest.approx(0.25, abs=0.001)


def test_the_same_project_gives_the_same_bytes(project: Path) -> None:
    _, first = _build(project, "first.pptx")
    _, second = _build(project, "second.pptx")
    assert first.read_bytes() == second.read_bytes()
