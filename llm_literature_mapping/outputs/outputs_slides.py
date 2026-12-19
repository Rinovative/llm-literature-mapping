"""Slide deck of a literature project from one template: overview tables of all works, detail and figure slides (decision 51).

Responsibilities:
  - Lay out the deck of the shown works (`build_slides`, `outputs_checks.shown_project`: no excluded work): cover,
    contents, the overview tables grouped by the project's `presentation.group_by` element (cluster, tier, method, area
    or contribution) in the project's order of its values, then a group of the works without a value
    (a row per work in the columns of `presentation.slide_columns`: citation, method and short name, the first sentence
    of its description as mechanism (`mechanism`), tier only for a project with tiers, area, contribution, year or
    cluster; sorted by tier and citation, paginated by the rows' heights), then per group the detail slide of each work
    with slide texts (a statement with a non-blank text in its `slide` record) in table order, each followed by its
    figure slides
  - Draw the deck light or dark (`_Palette`): in the built-in design on python-pptx's default template, the dark one
    with a dark master background; or on a slide template, emptied of its slides, of the parts that show or name them
    and of its custom properties, every slide on its first blank layout and on its master's background
  - Give every slide but a figure slide its footer (number, project title, date): on a template in the blank layout's
    own placeholders, so the master's line and logo show; without one as text boxes
  - Link the deck (`_Link`): the footer title to slide 1, a contents entry to its group's first table, an overview's
    header line to the contents, a detail or figure slide's header line to the table listing the work, a work's
    overview entry (citation and method) to its detail slide when it has one; the citation in a detail or figure
    header and every picture to the work's PDF as `../pdfs/<name>` (the deck lies in the project's `outputs/`), none
    without a PDF
  - Give the deck its own core properties: the project title, fixed times and revision 1, every other one empty
  - Fill a detail slide from the work's `slide` record: header with group, citation and tier, title, the four fields
    in two columns, the footnote, the strip of the project's matrix (only when the project has one) and the footer
  - Show a field whose item is not `verified` (`outputs_checks.item_status`) in italic grey followed by its status word
    (`outputs_checks.STATUS_LABELS`), and such a matrix cell with a code in italic grey alone (the word would push the
    code out of its narrow cell); a missing field, or a cell without a code after its label, shows the `missing` word
    in italic grey
  - Mark the overview citation and the detail title of a work whose bibliography was not found
    (`outputs_checks.bibliography_found`) the same way, followed by the label of `outputs_checks.BIBLIOGRAPHY_LABELS`
  - Resolve each figure group on the work's filed PDF and its page texts (`evidence_figures.resolve_figures`,
    `sources_identify.load_texts`) before the layout, so every slide number is known: a pair stands side by side when
    both crops are taller than wide, stacked otherwise, each as large as its cell and `evidence_figures.MAX_UPSCALE`
    allow, with corners rounded by `_CORNER`; a refused figure is left out and named in the summary
  - Shrink a text that does not fit its box down to a floor size, then cut it with an ellipsis and name it in the summary
  - Return the deck's bytes with the slide count, the work-to-slide map, the core works without slide texts
    (`has_texts`, the one test of slide texts), the refused figures and the cut texts

Design principles:
  - The same project, PDFs, page texts, date, theme and template give the same bytes: fixed document times and zip
    member times, shapes added in one order
  - The labels and the date format of a project language live in one mapping (`_LABELS`)
  - A text's fit is estimated from its character count (`_CHAR_WIDTH` of the em of Arial, whose metrics LibreOffice's
    Liberation Sans shares), so the fit needs no font file
  - A crop is resolved against its cell in the area above a footer (`_CHECKED`), so a figure slide, which has none,
    refuses no crop a slide with one would show; it is drawn into its taller cell at most `evidence_figures.MAX_UPSCALE`
    times its pixels, so the limit holds for the shown size
  - Links are shape clicks like those of the owner's earlier decks, so a linked text keeps its look; only a table cell
    and the citation inside a header line link by their text run. A slide jump is set once every slide exists
    (`_Deck.resolve_jumps`)

This module does NOT:
  - Choose works or figures, verify statements, load the project, take its lock or write a file (`outputs_build` does)

Notes:
  Geometry in cm on the 16:9 slide of 33.867 x 19.05 cm, after the owner's deck of A: header at 1.16, title at 2.06,
  fields from 5.16 to 14.6, footnote at 14.98, footer at 17.93 (not on a figure slide); a figure slide hides the
  master's graphics, has its captions in one 11 pt line at 3.56 and its figures from 4.16 down to the slide's bottom
  edge over the content width. Overview tables: heads 14 pt, method 13 pt, the other cells 12.5 pt; a row is as tall
  as its tallest cell needs, from 1.25 up to 2.5 cm, and a slide takes the rows that fit 13.4 cm with the header row.
  Overview columns: citation 6.0, method 6.5, tier 3.0, area 4.5, contribution 4.0, year 2.0, cluster 5.0 cm; the
  mechanism column takes the rest of the 30.58 cm (at least 4.0), else every width is scaled to fill them; a project
  without tiers has no tier column, so its 3.0 cm go to the mechanism column. A missing method or tier shows the
  `missing` word, another missing value an empty cell; the contents' first column names the grouping element and the
  works without a value form the group «Ohne <element>» / «No <element>». A crop's display box in pixels
  is its cell in the 30.58 x 12.5 cm area above a footer at `_DISPLAY_DPI` (a 1920 x 1080 projection).
  A slide template must have this slide size within `_SIZE_TOLERANCE` per side and a layout whose placeholders are only
  date, footer and slide number (python-pptx clones none of them onto a slide); the deck keeps `_FONT` on a template
  too, whose fit estimate assumes it.

"""

import dataclasses
import datetime as dt
import io
import itertools
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, cast, get_args
from urllib.parse import quote

from pptx import Presentation, presentation
from pptx.action import ActionSetting
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.slide import Slide, SlideLayout
from pptx.text.text import TextFrame
from pptx.util import Cm, Emu, Pt

from llm_literature_mapping import common, evidence, sources
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks

if TYPE_CHECKING:
    from pptx.oxml.shapes.picture import CT_Picture
    from pptx.shapes.placeholder import LayoutPlaceholder, SlidePlaceholder
    from pptx.text.text import _Run

_FIXED_TIME = dt.datetime(2000, 1, 1)  # noqa: DTZ001 - a fixed document time, not a clock reading
_SLIDE = (Emu(12_192_000), Emu(6_858_000))  # 16:9, 33.867 x 19.05 cm
_SIZE_TOLERANCE = Cm(0.1)  # how far a template's slide may differ from `_SLIDE` per side; the geometry is fixed
_FOOTERS = frozenset({PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER})  # what a blank layout may hold
# The relationship types (last URI segment) of the template parts a deck drops: its slides, the parts that show or name them
# and its custom document properties
_TEMPLATE_PARTS = frozenset({"slide", "thumbnail", "extended-properties", "changesInfo", "revisionInfo", "custom-properties"})
_LEFT, _WIDTH = 2.24, 30.58  # cm, the content column
_FONT = "Arial"
_CORNER = 0.25  # cm, the corner radius of a picture
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
_CHAR_WIDTH = 0.52  # the mean advance of a character in ems
_LINE = 1.2  # the line pitch in ems
_STEP = 0.5  # points a text shrinks by per try
_PT_CM = 2.54 / 72
_ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"
_DISPLAY_DPI = 144
_CAPTIONS = (3.56, 0.5)  # top and height of a figure slide's caption line, under its title
_FIGURE_TOP = 4.16
_FIGURES = (_LEFT, _FIGURE_TOP, _WIDTH, _SLIDE[1].cm - _FIGURE_TOP)  # the figure area, down to the slide's bottom edge
_CHECKED = (*_FIGURES[:3], 12.5)  # the area a crop's pixels are checked against: as tall as a figure area above a footer
_GAP = 0.5  # cm between the two figures of a pair
_ROWS = 10  # contents rows per slide; an overview slide takes the rows that fit as many contents rows (`_TABLE_HEIGHT`)
_TABLE_TOP, _HEADER_ROW, _ROW, _ROW_MAX = 3.86, 0.9, 1.25, 2.5
_TABLE_HEIGHT = _HEADER_ROW + _ROWS * _ROW
_HEAD, _METHOD, _ENTRY = 14, 13, 12.5  # points of a table's heads, of an overview's method and of its other cells
_FOOTER_SIZE = 12
_FIELD_ID = "{4EAC321B-7500-4259-A00F-915439A35E15}"  # the slide number field's id, as the owner's template has it
# The width in cm of each overview column; the mechanism column takes the rest of `_WIDTH`, this being its least (module notes)
_COLUMN_WIDTHS: Mapping[str, float] = MappingProxyType(
    {"citation": 6.0, "method": 6.5, "tier": 3.0, "area": 4.5, "contribution": 4.0, "year": 2.0, "cluster": 5.0, "mechanism": 4.0}
)
_GROUP_WIDTH = 20.58  # cm, the contents column of the grouping element, before `_CONTENTS_COLUMNS`
_CONTENTS_COLUMNS = (("works", 5.0), ("slide", 5.0))
_MARKED = frozenset({"method", "tier"})  # the overview columns whose empty cell shows the `missing` word
_LINKED = frozenset({"citation", "method"})  # the overview columns whose cell jumps to the work's detail slide
_FIELDS = (("problem", 2.24, 5.16, 14.07), ("core", 2.24, 9.92, 14.07), ("results", 17.58, 5.16, 15.24), ("scope", 17.58, 9.92, 15.24))
_STRIP = (21.45, 0.15, 11.37, 0.44)  # left, top, width and row height of the matrix strip, two rows
_LABELS: Mapping[str, Mapping[str, str]] = MappingProxyType(
    {
        "de": MappingProxyType(
            {
                "problem": "Problem und Eingaben",
                "core": "Methodischer Kern",
                "results": "Zentrale Ergebnisse",
                "scope": "Geltungsbereich",
                "overview": "Literaturübersicht",
                "contents": "Inhalt",
                "cluster": "Cluster",
                "works": "Arbeiten",
                "slide": "Folie",
                "citation": "Zitation",
                "method": "Methode",
                "mechanism": "Mechanismus",
                "tier": "Stufe",
                "area": "Bereich",
                "contribution": "Beitragsart",
                "year": "Jahr",
                "figure": "Abbildung",
                "page": "S.",
                "without": "Ohne {element}",
                "date": "{day}. {month} {year}",
                "months": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
            },
        ),
        "en": MappingProxyType(
            {
                "problem": "Problem and inputs",
                "core": "Methodical core",
                "results": "Key results",
                "scope": "Scope",
                "overview": "Literature overview",
                "contents": "Contents",
                "cluster": "Cluster",
                "works": "Works",
                "slide": "Slide",
                "citation": "Citation",
                "method": "Method",
                "mechanism": "Mechanism",
                "tier": "Tier",
                "area": "Area",
                "contribution": "Contribution",
                "year": "Year",
                "figure": "Figure",
                "page": "p.",
                "without": "No {lower}",
                "date": "{day} {month} {year}",
                "months": "January February March April May June July August September October November December",
            },
        ),
    },
)

type _Box = tuple[float, float, float, float]  # left, top, width, height in cm
type _Role = Literal["ink", "accent", "grey", "header"]  # the colour of a text, by its role in the palette
type _Link = int | str | None  # a slide number to jump to, a relative path to open, or no link


@dataclass(frozen=True, slots=True)
class _Palette:
    """The colours of a theme: the background, the text roles (`_Role`), the rules and the table rows (banded and plain).

    `background` fills the built-in design's master (None: its white); a template keeps its master's own.
    """

    background: RGBColor | None
    ink: RGBColor
    accent: RGBColor
    grey: RGBColor
    header: RGBColor
    rule: RGBColor
    band: RGBColor
    row: RGBColor


_LIGHT = _Palette(None, *map(RGBColor.from_string, ("191919", "8C195F", "808080", "FFFFFF", "C9D2DA", "F2F2F2", "FFFFFF")))
# The dark grey is the background of the owner's dark template's master, the accent its link colour
_DARK = _Palette(*map(RGBColor.from_string, ("303030", "F2F2F2", "D72864", "A6A6A6", "FFFFFF", "595959", "3D3D3D", "303030")))


@dataclass(frozen=True, slots=True)
class WorkSlides:
    """Where a work stands in the deck: its overview table slide and its detail slide (None without slide texts)."""

    deck_slide: int
    detail_slide: int | None


@dataclass(frozen=True, slots=True)
class RefusedFigure:
    """A figure left out of the deck: its work, page, caption quote and the refusal reason."""

    work: str
    page: int
    caption: str
    reason: str


@dataclass(frozen=True, slots=True)
class SlidesSummary:
    """Result of a build: slide count, the slides of each work in project order, core works without slide texts, refused figures and cut texts."""

    slides: int
    works: Mapping[str, WorkSlides]
    without_texts: tuple[str, ...]
    refused: tuple[RefusedFigure, ...]
    cut: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Text:
    """A text with its look: the points it starts at and shrinks to at most; a marked one is italic grey, its suffix survives a cut.

    `link` is the text's link (`_Deck.link`); `breaks` are the offsets where an uncut text starts a new run (`_style`).
    """

    text: str
    size: float = 12
    floor: float = 9
    bold: bool = False
    color: _Role = "ink"
    marked: bool = False
    suffix: str = ""
    link: _Link = None
    breaks: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class _Shown:
    """A figure crop to place, in its cell."""

    crop: evidence.figures.FigureCrop
    cell: _Box


def _height(text: str, width: float, size: float) -> float:
    """Return the height in cm of the text wrapped greedily at word boundaries into the width at the font size (module principles: an estimate)."""
    em = size * _PT_CM
    per_line = max(1, math.floor(width / (em * _CHAR_WIDTH)))
    lines = 0
    for paragraph in text.split("\n"):
        lines, used = lines + 1, 0
        for word in paragraph.split():
            if used and used + 1 + len(word) <= per_line:
                used += 1 + len(word)
                continue
            lines += (1 if used else 0) + (len(word) - 1) // per_line  # a new line, and the extra lines of a word longer than one
            used = (len(word) - 1) % per_line + 1
    return lines * em * _LINE


def _fits(text: str, width: float, height: float, size: float) -> bool:
    """Whether the text fits the box at the font size (`_height`)."""
    return _height(text, width, size) <= height


def _fit(text: _Text, width: float, height: float) -> tuple[float, str, bool]:
    """Return the largest size down to the floor at which the text fits, else the text cut by words with an ellipsis, and whether it was cut."""
    for step in range(int((text.size - text.floor) / _STEP) + 1):
        if _fits(text.text + text.suffix, width, height, text.size - step * _STEP):
            return text.size - step * _STEP, text.text + text.suffix, False
    words = text.text.split()
    while words:
        words.pop()
        shown = " ".join(words) + _ELLIPSIS + text.suffix
        if _fits(shown, width, height, text.floor):
            return text.floor, shown, True
    return text.floor, _ELLIPSIS + text.suffix, True


def _style(frame: TextFrame, shown: str, size: float, text: _Text, palette: _Palette) -> list["_Run"]:
    """Set the frame to the shown text at the size in the text's look and the palette's colour, without insets or autofit; return its runs.

    The text is one run, or one per piece between its `breaks` when it was not cut.
    """
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Emu(0)
    bounds = [0, *(text.breaks if shown == text.text + text.suffix else ()), len(shown)]
    runs = []
    for start, end in itertools.pairwise(bounds):
        run = frame.paragraphs[0].add_run()
        run.text = shown[start:end]
        run.font.name, run.font.size, run.font.bold, run.font.italic = _FONT, Pt(size), text.bold, text.marked
        run.font.color.rgb = getattr(palette, "grey" if text.marked else text.color)
        runs.append(run)
    return runs


def _crumb(pieces: Sequence[str], up: int | None = None) -> _Text:
    """Return a header line of its pieces, each its own run, jumping to slide `up` when given."""
    breaks = tuple(itertools.accumulate(len(piece) for piece in pieces[:-1]))
    return _Text("".join(pieces), 18, 12, bold=True, link=up, breaks=breaks)


def _title(text: str) -> _Text:
    """Return a slide title."""
    return _Text(text, 28, 18, bold=True, color="accent")


def _pdf(work: schema.Work) -> str | None:
    """Return the link to the work's filed PDF from the deck in the project's `outputs/`, None without one."""
    return None if work.metadata.pdf is None else f"../pdfs/{quote(work.metadata.pdf.name)}"


def _row_height(columns: Sequence[tuple[str, float]], cells: Sequence[_Text]) -> float:
    """Return a table row's height: its tallest cell's text at its start size with the cell margins, from `_ROW` up to `_ROW_MAX`."""
    needed = max(_height(text.text + text.suffix, width - 0.3, text.size) for (_, width), text in zip(columns, cells, strict=True)) + 0.1
    return min(max(needed, _ROW), _ROW_MAX)


def _pages(columns: Sequence[tuple[str, float]], rows: Sequence[tuple[str, Sequence[_Text]]]) -> list[list[tuple[str, Sequence[_Text]]]]:
    """Split table rows into slides: each takes the rows that fit `_TABLE_HEIGHT` at their heights (`_row_height`), at least one."""
    pages: list[list[tuple[str, Sequence[_Text]]]] = [[]]
    used = _HEADER_ROW
    for row in rows:
        height = _row_height(columns, row[1])
        if pages[-1] and used + height > _TABLE_HEIGHT + 1e-6:  # the tolerance absorbs the float sum of equal rows
            pages.append([])
            used = _HEADER_ROW
        pages[-1].append(row)
        used += height
    return pages


def _pixels(cell: _Box) -> tuple[int, int]:
    """Return the display box of a cell in pixels at `_DISPLAY_DPI`."""
    return round(cell[2] / 2.54 * _DISPLAY_DPI), round(cell[3] / 2.54 * _DISPLAY_DPI)


def _pair_cells(crops: Sequence[evidence.figures.FigureCrop], area: _Box) -> tuple[_Box, _Box]:
    """Return the cells of a pair in an area: side by side when both crops are taller than wide, stacked otherwise."""
    left, top, width, height = area
    if all(crop.box is not None and crop.box[3] - crop.box[1] > crop.box[2] - crop.box[0] for crop in crops):
        half = (width - _GAP) / 2
        return (left, top, half, height), (left + half + _GAP, top, half, height)
    half = (height - _GAP) / 2
    return (left, top, width, half), (left, top + half + _GAP, width, half)


def _serialize(deck: presentation.Presentation) -> bytes:
    """Return the deck's pptx bytes with every zip member time fixed (`common.files.fix_zip_times`; python-pptx stamps the clock)."""
    raw = io.BytesIO()
    deck.save(raw)
    return common.files.fix_zip_times(raw.getvalue())


def _empty(deck: presentation.Presentation) -> None:
    """Remove a template's slides, the parts that show or name them and its custom properties (`_TEMPLATE_PARTS`), so none reaches the saved deck."""
    package = deck.part.package
    package_rels = package._rels  # noqa: SLF001 - python-pptx has no public reader of the package's own relationships
    for rels, drop in ((package_rels, package.drop_rel), (deck.part.rels, deck.part.drop_rel)):
        for rid in [rid for rid, rel in rels.items() if rel.reltype.rsplit("/", 1)[-1] in _TEMPLATE_PARTS]:
            drop(rid)
    listed = deck.element.find(qn("p:sldIdLst"))
    if listed is not None:
        deck.element.remove(listed)  # python-pptx adds an empty list with the first slide


def _base(template: Path | None, palette: _Palette) -> tuple[presentation.Presentation, SlideLayout]:
    """Return the empty deck and its blank layout: the template without its slides, or python-pptx's default in the palette's background.

    Raises
    ------
    ValueError
        If the template's slide differs from `_SLIDE` by more than `_SIZE_TOLERANCE` or it has no layout whose
        placeholders are only date, footer and slide number.

    """
    if template is None:
        deck = Presentation()
        deck.slide_width, deck.slide_height = _SLIDE
        if palette.background is not None:
            fill = deck.slide_master.background.fill
            fill.solid()
            fill.fore_color.rgb = palette.background
    else:
        deck = Presentation(str(template))
        size = (Emu(deck.slide_width or 0), Emu(deck.slide_height or 0))
        if any(abs(have - want) > _SIZE_TOLERANCE for have, want in zip(size, _SLIDE, strict=True)):
            msg = f"slide template {template} has slides of {size[0].cm:.2f} x {size[1].cm:.2f} cm, not the deck's 33.87 x 19.05 cm"
            raise ValueError(msg)
        _empty(deck)
    layouts = [
        layout for layout in deck.slide_layouts if {shape.placeholder_format.type for shape in layout.shapes if shape.is_placeholder} <= _FOOTERS
    ]
    if not layouts:
        msg = f"slide template {template} has no blank layout: none whose placeholders are only date, footer and slide number"
        raise ValueError(msg)
    return deck, layouts[0]


class _Deck:
    """The deck of one project while it is laid out, with what the summary reports."""

    def __init__(  # noqa: PLR0913 - the arguments of `build_slides`
        self, project: store.Project, folder: Path, cache: Path, date: dt.date, *, dark: bool, template: Path | None
    ) -> None:
        self.project, self.folder, self.cache = project, folder, cache
        language = project.settings.language
        self.words, self.statuses = _LABELS[language], checks.STATUS_LABELS[language]
        months = self.words["months"].split()
        self.date = self.words["date"].format(day=date.day, month=months[date.month - 1], year=date.year)
        self.palette = _DARK if dark else _LIGHT
        self.deck, self.layout = _base(template, self.palette)
        self.template = template is not None
        self.jumps: list[tuple[ActionSetting | _Run, int]] = []  # slide jumps set once every slide exists
        properties = self.deck.core_properties
        properties.created = properties.modified = properties.last_printed = _FIXED_TIME
        properties.title = project.settings.title
        properties.revision = 1
        # Every other core property empty: none of a template's own metadata (author, editor, notes, category) travels into a deck built on it.
        properties.author = properties.category = properties.comments = properties.content_status = properties.identifier = ""
        properties.keywords = properties.language = properties.last_modified_by = properties.subject = properties.version = ""
        self.cut: list[str] = []
        self.refused: list[RefusedFigure] = []

    def slide(self, *, footer: bool = True) -> Slide:
        """Add a blank slide with the footer (number, project title linked to slide 1, date); a figure slide without footer and master graphics."""
        slide = self.deck.slides.add_slide(self.layout)
        number, title = len(self.deck.slides), self.project.settings.title
        if not footer:
            slide.element.set("showMasterSp", "0")  # no line or logo of the master peeks out under a narrower picture
        elif not self.template:
            for left, width, text, link in ((0.75, 1.49, str(number), None), (2.24, 14.9, title, 1), (18.04, 9.38, self.date, None)):
                self.text(slide, (left, 17.93, width, 0.6), _Text(text, color="grey", link=link), "footer")
        else:  # the layout's own placeholders, in the template's look; python-pptx clones none of them
            for layout_shape in self.layout.shapes:  # `_base` chose a layout whose placeholders are footer ones
                if layout_shape.is_placeholder:
                    slide.shapes.clone_placeholder(cast("LayoutPlaceholder", layout_shape))
            for shape in cast("list[SlidePlaceholder]", list(slide.placeholders)):
                kind, paragraph = shape.placeholder_format.type, shape.text_frame.paragraphs[0]
                if kind == PP_PLACEHOLDER.SLIDE_NUMBER:
                    field = f'<a:fld {nsdecls("a")} id="{_FIELD_ID}" type="slidenum"><a:rPr sz="{_FOOTER_SIZE * 100}"><a:latin typeface="{_FONT}"/>'
                    paragraph._p.append(parse_xml(f"{field}</a:rPr><a:t>{number}</a:t></a:fld>"))  # noqa: SLF001 - python-pptx adds no field
                    continue
                run = paragraph.add_run()
                run.text = title if kind == PP_PLACEHOLDER.FOOTER else self.date
                run.font.name, run.font.size = _FONT, Pt(_FOOTER_SIZE)
                if kind == PP_PLACEHOLDER.FOOTER:
                    self.link(shape.click_action, 1)
        return slide

    def link(self, target: "ActionSetting | _Run", link: _Link) -> None:
        """Link a shape's click action or a text run: to a relative path at once, to a slide number once every slide exists (`resolve_jumps`)."""
        if isinstance(link, str):
            target.hyperlink.address = link
        elif link is not None:
            self.jumps.append((target, link))

    def resolve_jumps(self) -> None:
        """Set every slide jump of the laid-out deck."""
        for target, number in self.jumps:
            slide = self.deck.slides[number - 1]
            if isinstance(target, ActionSetting):
                target.target_slide = slide
            else:
                click = target._r.get_or_add_rPr().add_hlinkClick(target.part.relate_to(slide.part, RELATIONSHIP_TYPE.SLIDE))  # noqa: SLF001 - python-pptx jumps from shapes only
                click.action = "ppaction://hlinksldjump"

    def text(self, slide: Slide, box: _Box, text: _Text, what: str) -> list["_Run"]:
        """Add a text box linked by a click on it, the text fitted (`_fit`) and a cut named in the summary as `what`; return its runs."""
        fitted, shown, cut = _fit(text, box[2], box[3])
        if cut:
            self.cut.append(what)
        shape = slide.shapes.add_textbox(Cm(box[0]), Cm(box[1]), Cm(box[2]), Cm(box[3]))
        self.link(shape.click_action, text.link)
        return _style(shape.text_frame, shown, fitted, text, self.palette)

    def head(self, slide: Slide, crumb: _Text, title: _Text, what: str, cite: str | None = None) -> None:
        """Add the header line (`_crumb`) and the title of a slide; the header's second run, a citation, links to `cite` unless the line was cut."""
        runs = self.text(slide, (_LEFT, 1.16, _WIDTH, 0.8), crumb, f"{what}: header")
        if len(runs) > 1:
            self.link(runs[1], cite)
        self.text(slide, (_LEFT, 2.06, _WIDTH, 1.5), title, f"{what}: title")

    def bibliographic(self, work: schema.Work, text: _Text) -> _Text:
        """Return a citation or title of the work as given when its bibliography was found, else marked with the label (`outputs_checks`)."""
        if checks.bibliography_found(work):
            return text
        return dataclasses.replace(text, marked=True, suffix=f" [{checks.BIBLIOGRAPHY_LABELS[self.project.settings.language]}]")

    def table(self, slide: Slide, columns: Sequence[tuple[str, float]], rows: Sequence[tuple[str, Sequence[_Text]]]) -> None:
        """Add a table with a header row and one row per (name, cells) of `_row_height`, each cell fitted and linked by its run.

        A cut names the row and column in the summary.
        """
        heights = [_HEADER_ROW, *(_row_height(columns, cells) for _, cells in rows)]
        frame = slide.shapes.add_table(len(rows) + 1, len(columns), Cm(_LEFT), Cm(_TABLE_TOP), Cm(_WIDTH), Cm(sum(heights)))
        table = frame.table
        table.horz_banding = False
        for index, (_, width) in enumerate(columns):
            table.columns[index].width = Cm(width)
        header = ("header", [_Text(self.words[name], _HEAD, bold=True, color="header") for name, _ in columns])
        palette = self.palette
        for number, ((name, cells), height) in enumerate(zip([header, *rows], heights, strict=True)):
            table.rows[number].height = Cm(height)
            for index, ((column, width), text) in enumerate(zip(columns, cells, strict=True)):
                cell = table.cell(number, index)
                cell.margin_left = cell.margin_right = Cm(0.15)
                cell.margin_top = cell.margin_bottom = Cm(0.05)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                cell.fill.fore_color.rgb = palette.accent if number == 0 else (palette.band if number % 2 == 0 else palette.row)
                fitted, shown, cut = _fit(text, width - 0.3, height - 0.1)
                if cut:
                    self.cut.append(f"{name}: {column}")
                for run in _style(cell.text_frame, shown, fitted, text, palette):
                    self.link(run, text.link)

    def row(self, work: schema.Work, names: Sequence[str]) -> list[_Text]:
        """Return a work's overview cells in the named columns (`_cell`) in their sizes.

        A missing method or tier is marked, another missing value stays empty (a mechanism by decision 91.1), the
        citation is marked by its bibliography.
        """
        cells = []
        for name in names:
            text, size = _cell(self.project, work, name), _METHOD if name == "method" else _ENTRY
            cell = _Text(self.statuses["missing"], size, marked=True) if not text and name in _MARKED else _Text(text or "", size)
            cells.append(self.bibliographic(work, cell) if name == "citation" else cell)
        return cells

    def item(self, work: schema.Work, path: str, text: str, size: float, floor: float) -> _Text:
        """Return the text of the work's item at the path: plain when `verified`, marked with its status word otherwise."""
        status = checks.item_status(work, path)
        marked = status != "verified"
        return _Text(text, size, floor, marked=marked, suffix=f" [{self.statuses[status]}]" if marked else "")

    def statement(self, work: schema.Work, name: str) -> _Text:
        """Return a slide field by its status (`item`), the `missing` word when absent."""
        statement = getattr(work.slide, name)
        if statement is None:
            return _Text(self.statuses["missing"], 16.5, 11, marked=True)
        return self.item(work, f"slide.{name}", statement.text, 16.5, 11)

    def strip(self, slide: Slide, work: schema.Work) -> None:
        """Add the matrix strip in two rows when the project has a matrix: per column the label and the code, italic grey unless `verified`."""
        matrix = self.project.settings.matrix
        if matrix is None or not matrix.columns:
            return
        left, top, width, height = _STRIP
        per_row = math.ceil(len(matrix.columns) / 2)
        for index, column in enumerate(matrix.columns):
            code = work.matrix.cells.get(column.key)
            label = work.matrix.labels.get(column.key, column.label)
            if code:  # marked by its look alone: a status word would push the code out of the narrow cell
                text = _Text(f"{label} {code}", 10, 7, marked=checks.item_status(work, f"matrix.cells.{column.key}") != "verified")
            else:
                text = _Text(f"{label} {self.statuses['missing']}", 10, 7, marked=True)
            box = (left + (index % per_row) * width / per_row, top + (index // per_row) * height, width / per_row, height)
            self.text(slide, box, text, f"{work.key}: {matrix.label}")

    def detail(self, work: schema.Work, crumb: _Text) -> None:
        """Add the detail slide of a work with slide texts (module notes); its title marked when its bibliography was not found."""
        slide = self.slide()
        self.strip(slide, work)
        self.head(slide, crumb, self.bibliographic(work, _title(work.display.title)), work.key, _pdf(work))
        for name, left, top, width in _FIELDS:
            self.text(slide, (left, top, width, 0.8), _Text(self.words[name], 18, 14, bold=True, color="accent"), f"{work.key}: label")
            rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Cm(left), Cm(top + 0.94), Cm(width), Cm(0.03))
            rule.fill.solid()
            rule.fill.fore_color.rgb = self.palette.rule
            rule.line.fill.background()
            self.text(slide, (left, top + 1.19, width, 3.5), self.statement(work, name), f"{work.key}: {name}")
        assert work.slide is not None  # noqa: S101 - a detail slide is laid out only for a work with slide texts
        if work.slide.footnote:
            self.text(slide, (_LEFT, 14.98, _WIDTH, 1.45), _Text(work.slide.footnote, 14.5, 10), f"{work.key}: footnote")

    def resolve(self, work: schema.Work) -> list[list[_Shown]]:
        """Return the shown figures of each group of the work's slide that keeps one, naming every refused figure."""
        assert work.slide is not None  # noqa: S101 - figures belong to a work with slide texts
        groups = [[evidence.figures.FigureRequest(item.page, item.caption) for item in group] for group in work.slide.figures]
        pdf = work.metadata.pdf
        if pdf is None:
            self.refused += [RefusedFigure(work.key, request.page, request.caption, "no_pdf") for group in groups for request in group]
            return []
        path = self.folder / "pdfs" / pdf.name
        texts = sources.identify.load_texts(path, self.cache) if groups else None
        shown: list[list[_Shown]] = []
        for group in groups:
            assert texts is not None  # noqa: S101 - read above for any group
            first = [evidence.figures.resolve_figures(path, texts, [request], display=_pixels(_CHECKED))[0] for request in group]
            boxed = [crop for crop in first if crop.box is not None]  # the crops found, also those too small for the whole area
            if len(boxed) == len(group) == 2:  # noqa: PLR2004 - a pair, each resolved again against its own cell
                cells = zip(_pair_cells(boxed, _CHECKED), _pair_cells(boxed, _FIGURES), strict=True)  # the cell checked, the cell drawn into
                final = [
                    _Shown(evidence.figures.resolve_figures(path, texts, [c.request], display=_pixels(checked))[0], cell)
                    for c, (checked, cell) in zip(boxed, cells, strict=True)
                ]
            else:
                final = [_Shown(crop, _FIGURES) for crop in boxed]
            for crop in [*(crop for crop in first if crop.box is None), *(item.crop for item in final)]:
                if crop.refusal is not None:
                    self.refused.append(RefusedFigure(work.key, crop.request.page, crop.request.caption, crop.refusal))
            if kept := [item for item in final if item.crop.image is not None]:
                shown.append(kept)
        return shown

    def figure(self, work: schema.Work, crumb: _Text, title: str, items: Sequence[_Shown]) -> None:
        """Add a figure slide without footer: captions under the title, each crop fitted into its cell up to `MAX_UPSCALE`, linked to the PDF."""
        slide = self.slide(footer=False)
        self.head(slide, crumb, _title(title), work.key, _pdf(work))
        captions = "   \N{MIDDLE DOT}   ".join(f"{self.words['page']} {item.crop.request.page}: {item.crop.request.caption}" for item in items)
        self.text(slide, (_LEFT, _CAPTIONS[0], _WIDTH, _CAPTIONS[1]), _Text(captions, 11, 8, color="grey"), f"{work.key}: captions")
        for item in items:
            image, pixels = item.crop.image, item.crop.pixels
            assert image is not None  # noqa: S101 - only rendered crops are shown
            assert pixels is not None  # noqa: S101
            left, top, width, height = item.cell
            scale = min(width / pixels[0], height / pixels[1], evidence.figures.MAX_UPSCALE * 2.54 / _DISPLAY_DPI)  # cm per pixel
            shown = (pixels[0] * scale, pixels[1] * scale)
            position = (Cm(left + (width - shown[0]) / 2), Cm(top + (height - shown[1]) / 2))
            picture = slide.shapes.add_picture(io.BytesIO(image), *position, Cm(shown[0]), Cm(shown[1]))
            picture.auto_shape_type = MSO_SHAPE.ROUNDED_RECTANGLE  # a mask of rounded corners, `_CORNER` in radius
            geometry = cast("CT_Picture", picture.element).spPr.prstGeom
            assert geometry is not None  # noqa: S101 - the mask just set is a preset geometry
            geometry.rewrite_guides([("adj", min(50_000, round(_CORNER / min(shown) * 100_000)))])  # the radius in 1/100000 of the shorter side
            self.link(picture.click_action, _pdf(work))


def has_texts(work: schema.Work) -> bool:
    """Return whether the work's slide record holds a statement with a non-blank text, which gives it a detail slide (`status` counts by it too)."""
    statements = [getattr(work.slide, name) for name, *_ in _FIELDS] if work.slide is not None else []
    return any(statement is not None and statement.text.strip() for statement in statements)


def _work_columns(project: store.Project) -> tuple[tuple[str, float], ...]:
    """Return the overview columns of `slide_columns` with their widths (`_COLUMN_WIDTHS`), the tier column only when the project defines tiers.

    The mechanism column takes the rest of `_WIDTH` when it is at least the column's least width; otherwise, or
    without a mechanism column, every width is scaled to fill `_WIDTH`.
    """
    settings = project.settings
    widths = {name: _COLUMN_WIDTHS[name] for name in settings.presentation.slide_columns if name != "tier" or settings.tiers}
    rest = _WIDTH - sum(width for name, width in widths.items() if name != "mechanism")
    if "mechanism" in widths and rest >= widths["mechanism"]:
        return tuple((name, rest if name == "mechanism" else width) for name, width in widths.items())
    scale = _WIDTH / sum(widths.values())
    return tuple((name, width * scale) for name, width in widths.items())


def mechanism(work: schema.Work) -> str:
    """Return the work's description up to its first `.`, `!` or `?` before a space or the end, all of it without one; empty without one."""
    text = (work.display.description or "").strip()
    end = _SENTENCE_END.search(text)
    return text[: end.end()] if end else text


def _values(project: store.Project, element: str) -> dict[str, str]:
    """Return the values of a grouping element in the project's order with their labels (the vocabulary's names are their own labels)."""
    taxonomy = project.taxonomy
    match element:
        case "cluster":
            return {cluster.key: cluster.label for cluster in taxonomy.topic_clusters}
        case "tier":
            return {tier.key: tier.label for tier in project.settings.tiers}
        case "method":
            return {entry.name: entry.name for entry in taxonomy.methods}
        case "area":
            return {entry.name: entry.name for entry in taxonomy.areas}
    labels = schema.CONTRIBUTION_LABELS[project.settings.language]
    return {value: labels[value] for value in get_args(schema.Contribution)}


def _cell(project: store.Project, work: schema.Work, name: str) -> str | None:
    """Return the text of a work's overview cell in the named column, None or empty without a value.

    The method is the coarse method and the short name, as far as present, joined by a middle dot, the method alone when
    it holds the short name; the mechanism the first sentence of the work's description (`mechanism`); a cluster and a
    contribution by their label, a tier by its key and the other values as given.
    """
    classification = work.classification
    match name:
        case "citation":
            return work.metadata.citation_label
        case "method":
            method, short = classification.method, classification.method_short
            return method if method and short and short in method else " \N{MIDDLE DOT} ".join(part for part in (method, short) if part)
        case "mechanism":
            return mechanism(work)
        case "year":
            return None if work.metadata.year is None else str(work.metadata.year)
        case "cluster" | "contribution":
            value = getattr(classification, name)
            return _values(project, name).get(value, value) if value else None
    return getattr(classification, name)  # tier and area


def _groups(project: store.Project, without: str) -> list[tuple[str, list[schema.Work]]]:
    """Return the works by their value of the `group_by` element in the project's order, then the rest as `without`.

    Each group is sorted by tier and citation label; a value outside the project's order counts as none.
    """
    element = project.settings.presentation.group_by
    tiers = {tier.key: index for index, tier in enumerate(project.settings.tiers)}
    labels = _values(project, element)
    grouped: dict[str | None, list[schema.Work]] = {}
    for work in project.works.values():
        value = getattr(work.classification, element)
        grouped.setdefault(value if value in labels else None, []).append(work)

    def order(work: schema.Work) -> tuple[int, str, str]:
        return tiers.get(work.classification.tier or "", len(tiers)), work.metadata.citation_label, work.key

    keys = [key for key in [*labels, None] if key in grouped]
    return [(labels[key] if key is not None else without, sorted(grouped[key], key=order)) for key in keys]


def build_slides(  # noqa: PLR0913 - the project, its folder, the cache, and the date, theme and template the deck shows
    project: store.Project, folder: Path, cache: Path, *, date: dt.date, dark: bool, template: Path | None
) -> tuple[bytes, SlidesSummary]:
    """Lay out the deck of a loaded project and return its pptx bytes with the summary.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    folder : Path
        Its folder, whose `pdfs/` holds the filed PDFs of the figures.
    cache : Path
        Existing cache folder outside every project, whose `pages/` serves the page texts (`sources_identify.load_texts`).
    date : datetime.date
        The date the cover and the footers show, an input so the same input gives the same bytes.
    dark : bool
        Whether the deck's texts and tables take the dark palette, and the built-in design a dark background.
    template : Path | None
        A pptx of the deck's slide size to build on (module notes); None for the built-in design.

    Returns
    -------
    tuple[bytes, SlidesSummary]
        The deck's bytes; slide count, the slides of every work, the core works without slide texts, the refused figures
        and the cut texts.

    Raises
    ------
    ValueError
        If a work's filed PDF cannot be read or its page texts are refused (`sources_identify.load_texts`), or the
        template's slide size or layouts do not fit the deck (`_base`).

    """
    project = checks.shown_project(project)
    deck = _Deck(project, folder, cache, date, dark=dark, template=template)
    words = deck.words
    element = project.settings.presentation.group_by
    groups = _groups(project, words["without"].format(element=words[element], lower=words[element].lower()))
    shown = {work.key: deck.resolve(work) for _, works in groups for work in works if has_texts(work)}  # the figures fix the detail slides
    columns = _work_columns(project)
    names = [name for name, _ in columns]
    tables = [(label, _pages(columns, [(work.key, deck.row(work, names)) for work in works])) for label, works in groups]
    contents = math.ceil(len(groups) / _ROWS)
    *first, number = itertools.accumulate((len(pages) for _, pages in tables), initial=2 + contents)  # each group's first table slide
    table_slide = {key: start + index for (_, pages), start in zip(tables, first, strict=True) for index, page in enumerate(pages) for key, _ in page}
    detail_slide: dict[str, int] = {}
    for key, figures in shown.items():
        detail_slide[key], number = number, number + 1 + len(figures)
    cover = deck.slide()
    deck.text(cover, (_LEFT, 4.8, _WIDTH, 1.0), _Text(words["overview"], 20, 14, bold=True), "cover")
    deck.text(cover, (_LEFT, 6.0, _WIDTH, 3.2), _Text(project.settings.title, 36, 24, bold=True, color="accent"), "cover: title")
    deck.text(cover, (_LEFT, 9.6, _WIDTH, 1.0), _Text(deck.date, 18, 14), "cover: date")
    rows = [
        (label, [_Text(label, link=start), _Text(str(len(works))), _Text(str(start))]) for (label, works), start in zip(groups, first, strict=True)
    ]
    for start in range(0, len(rows), _ROWS):
        slide = deck.slide()
        deck.head(slide, _crumb([project.settings.title]), _title(words["contents"]), "contents")
        deck.table(slide, ((element, _GROUP_WIDTH), *_CONTENTS_COLUMNS), rows[start : start + _ROWS])
    for label, pages in tables:
        for index, page in enumerate(pages):
            slide = deck.slide()
            deck.head(slide, _crumb([words["overview"]], 2), _title(label if len(pages) == 1 else f"{label} ({index + 1}/{len(pages)})"), label)
            linked: list[tuple[str, Sequence[_Text]]] = []  # a work's entry, its citation and method, jumps to its detail slide
            for key, cells in page:
                jump = detail_slide.get(key)
                linked.append((key, [dataclasses.replace(cell, link=jump) if n in _LINKED else cell for n, cell in zip(names, cells, strict=True)]))
            deck.table(slide, columns, linked)
    for label, works in groups:
        for work in works:
            if work.key not in shown:
                continue
            tier = work.classification.tier
            pieces = [f"{label} \N{EN DASH} ", work.metadata.citation_label, f" \N{MIDDLE DOT} {tier}" if tier else ""]
            crumb = _crumb(pieces, table_slide[work.key])
            deck.detail(work, crumb)
            groups_shown = shown[work.key]
            for index, items in enumerate(groups_shown, start=1):
                title = f"{work.display.title} \N{MIDDLE DOT} {words['figure']}" + (f" {index}" if len(groups_shown) > 1 else "")
                deck.figure(work, crumb, title, items)
    deck.resolve_jumps()
    placed = MappingProxyType({key: WorkSlides(table_slide[key], detail_slide.get(key)) for key in project.works})
    without = tuple(key for key, work in project.works.items() if work.classification.core and not has_texts(work))
    return _serialize(deck.deck), SlidesSummary(len(deck.deck.slides), placed, without, tuple(deck.refused), tuple(deck.cut))
