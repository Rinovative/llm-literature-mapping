"""Optional architecture extension of a project: `architecture.json`, its lane diagram and its figures (REFERENCE.md sections 4, 6).

Responsibilities:
  - Declare the shape of `architecture.json` the page's architecture tab reads (`Architecture`): modules with names,
    purposes, linked works and guidance; variants; sections; development stages with their copy and figure; routes and
    inner arrows with their signal family; the project's signal families (any keys, each with a name and a light and a dark
    colour); the two master drawings; conditional texts, hints and lane rules
  - Load the extension of a project folder when `architecture.json` exists (`load`): the document, the lane diagram
    `architecture/lanes.svg` and every figure a stage or manual-only module names, read into the loaded snapshot
  - Check what the renderer relies on beyond the shape: unique stage ids and references to modules, variants (choice
    ids `<module>-<index>`), sections, signal families, master paths, figure files, each of which lies (real path) inside
    `records/architecture/`, and the project's stored work keys

Design principles:
  - Every model forbids unknown fields and coerces nothing; a violation is reported as `architecture.json: <field>: …`
    through the caller's error list, so the store's invalid-project diagnostic names it before any output is written
  - Without `architecture.json` a project has no extension; `init` writes none
  - The signal families are the project's own: a key of 1 to 32 characters (a lower-case letter, then lower-case letters,
    digits, `_` or `-`, so safe as a CSS custom-property suffix and an attribute value) with a name and a validated colour,
    and every `signal` of a section, arrow or route names one
  - A `when` condition holds when every module of `has` is shown, none of `lacks`, every choice of `choices` is chosen,
    none of `no_choices` and, if given, at least one of `any_choices`; the first matching entry of a list wins, except for
    `hints`, which all show when they match

This module does NOT:
  - Filter works by the project's exclusions (the payload does), judge SVG markup or render anything

Notes:
  The document, the lane diagram and the figures lie in the project's `records/`; the figure paths a document names are
  relative to `records/` and must resolve inside `records/architecture/` (an absolute path, a `..` that leaves it or a
  link to a file outside is refused), the lane diagram is `records/architecture/lanes.svg`. A text of a module override may hold
  `{choices}`, which the page replaces by the short labels of the module's chosen variants.

"""

import os
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from literature_evidence_map import common

from . import project_schema as schema

FILE = common.paths.ARCHITECTURE_FILE.as_posix()  # relative to the project folder
LANES = common.paths.ARCHITECTURE / "lanes.svg"
Signal = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]  # the key of a signal family of `Architecture.signals`
Point = tuple[float, float]
Slot = tuple[str, float, float, float]  # id, x, y, width


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class When(_Model):
    """A condition on the shown modules and chosen variants (module notes)."""

    has: tuple[str, ...] = ()
    lacks: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()
    no_choices: tuple[str, ...] = ()
    any_choices: tuple[str, ...] = ()


class Text(_Model):
    """A text that shows when its condition holds; without a condition it always does."""

    when: When | None = None
    text: str


class Override(_Model):
    """Conditional replacements of a module's purpose, guidance (role, input, configuration) and project note."""

    when: When
    purpose: str | None = None
    guidance: tuple[str, str, str] | None = None
    project: str | None = None


class Module(_Model):
    """A building block: stored name, diagram label, optional shown name, purpose, linked works and guidance."""

    name: str
    label: str
    title: str | None = None
    purpose: str
    works: tuple[str, ...]
    guidance: tuple[str, str, str] | None = None
    basis_title: str | None = None
    overrides: tuple[Override, ...] = ()


class Arrow(_Model):
    """An arrow between two modules inside a section; a gutter arrow runs along the section's left edge."""

    source: str = Field(alias="from")
    target: str = Field(alias="to")
    title: str
    label: str | None = None
    gutter: bool = False
    signal: Signal | None = None
    control: bool = False


class Section(_Model):
    """A section of the upper diagram and its group in the module editor (`menu` when that title differs)."""

    title: str
    menu: str | None = None
    titles: tuple[Text, ...] = ()
    optional: bool
    modules: tuple[str, ...]
    signal: Signal | None = None
    arrows: tuple[Arrow, ...] = ()


class Stage(_Model):
    """A development stage: its texts, the modules and choices it shows and adds, its copy and its figure."""

    id: str
    label: str
    description: str
    question: str
    important_when: str
    ids: tuple[str, ...]
    added: tuple[str, ...]
    added_choices: tuple[str, ...]
    visible_choices: tuple[str, ...]
    copy_text: str = Field(alias="copy")
    figure: str


class Route(_Model):
    """A data flow between two sections (indices), drawn along the master path `<from>-<to>` when both modules show."""

    start: int = Field(alias="from")
    end: int = Field(alias="to")
    source: str
    target: str
    title: str
    label: str | None = None
    main: bool = False
    when: When | None = None
    offset: float = 0
    underpass: bool = False
    signal: Signal | None = None
    control: bool = False


class MasterSection(_Model):
    """A section's box in a master drawing with the slots of its modules and variants."""

    i: int
    x: float
    y: float
    w: float
    h: float
    items: tuple[Slot, ...]
    variants: tuple[Slot, ...]


class Master(_Model):
    """A measured master drawing: frame, section boxes, route paths, the underpass point and route label positions."""

    frame: tuple[float, float, float, float]
    sections: tuple[MasterSection, ...]
    paths: dict[str, tuple[Point, ...]]
    underpass: Point
    labels: dict[str, Point] = Field(default_factory=dict)


class Masters(_Model):
    """The wide and the narrow (portrait) master drawing."""

    desktop: Master
    portrait: Master


class SignalName(_Model):
    """A signal family: its name in the key, its colour in both themes and an optional glyph (SVG path markup) for section titles."""

    name: str
    colour: schema.Colour
    glyph: str | None = None


class LaneRule(_Model):
    """A lane of the lower diagram (its `data-parts`) hidden while the condition holds."""

    parts: str
    when: When


class Lanes(_Model):
    """Conditional node titles of the lower diagram and its hidden lanes."""

    titles: dict[str, tuple[Text, ...]] = Field(default_factory=dict)
    hidden: tuple[LaneRule, ...] = ()


class Base(_Model):
    """The detail copy shown when an edited stage leaves no flow of its own, and the scopes it names."""

    copy_text: str = Field(alias="copy")
    scopes: tuple[str, ...]


class Card(_Model):
    """The method cards of a module's variants (one per variant) with a title and a note."""

    title: str
    items: tuple[tuple[str, str], ...]
    note: str


class Architecture(_Model):
    """The document `architecture.json`."""

    modules: dict[str, Module]
    core: tuple[str, ...]
    requires: dict[str, tuple[str, ...]]
    choice_requires: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    variants: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]]
    sections: tuple[Section, ...]
    stages: tuple[Stage, ...] = Field(min_length=1)
    manual_only: tuple[str, ...] = ()
    manual_figures: dict[str, str] = Field(default_factory=dict)
    manual_copy: dict[str, str] = Field(default_factory=dict)
    all_description: str
    base: Base
    basis: dict[str, dict[str, str]]
    project: dict[str, str]
    hints: tuple[Text, ...] = ()
    routes: tuple[Route, ...]
    masters: Masters
    signals: dict[Signal, SignalName]
    lanes: Lanes = Field(default_factory=Lanes)
    cards: dict[str, Card] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Extension:
    """A loaded extension: the document, the SVG text of every figure by stage or module id and the lane diagram."""

    document: Architecture
    figures: Mapping[str, str]
    lanes: str


class _Checker:
    """Collects the reference violations of a document as `architecture.json: <field>: …`."""

    def __init__(self, document: Architecture, works: Collection[str]) -> None:
        self.errors: list[str] = []
        self.modules = set(document.modules)
        self.signals = set(document.signals)
        self.choices = {f"{module}-{index}" for module, entries in document.variants.items() for index in range(len(entries))}
        self.works = works

    def need(self, where: str, values: Iterable[str], known: Collection[str], what: str) -> None:
        self.errors += [f"{FILE}: {where}: {value!r} is not {what}" for value in values if value not in known]

    def signal(self, where: str, family: str | None) -> None:
        if family is not None:
            self.need(f"{where}.signal", (family,), self.signals, "a signal family")

    def when(self, where: str, condition: When | None) -> None:
        if condition is not None:
            self.need(f"{where}.when", (*condition.has, *condition.lacks), self.modules, "a module")
            self.need(f"{where}.when", (*condition.choices, *condition.no_choices, *condition.any_choices), self.choices, "a variant choice")


def _check(document: Architecture, works: Collection[str]) -> list[str]:
    check, modules = _Checker(document, works), set(document.modules)
    scopes = modules | check.choices
    for key, module in document.modules.items():
        check.need(f"modules.{key}.works", module.works, works, "a work key")
        for index, override in enumerate(module.overrides):
            check.when(f"modules.{key}.overrides[{index}]", override.when)
    check.need("core", document.core, modules, "a module")
    for key, needed in document.requires.items():
        check.need("requires", (key, *needed), modules, "a module")
    for key, needed in document.choice_requires.items():
        check.need("choice_requires", (key,), check.choices, "a variant choice")
        check.need(f"choice_requires.{key}", needed, modules, "a module")
    for key, entries in document.variants.items():
        check.need("variants", (key,), modules, "a module")
        for index, (_, _, linked) in enumerate(entries):
            check.need(f"variants.{key}[{index}]", linked, works, "a work key")
    for index, section in enumerate(document.sections):
        check.need(f"sections[{index}].modules", section.modules, modules, "a module")
        check.signal(f"sections[{index}]", section.signal)
        for position, text in enumerate(section.titles):
            check.when(f"sections[{index}].titles[{position}]", text.when)
        for position, arrow in enumerate(section.arrows):
            check.need(f"sections[{index}].arrows[{position}]", (arrow.source, arrow.target), section.modules, "a module of the section")
            check.signal(f"sections[{index}].arrows[{position}]", arrow.signal)
    seen: set[str] = set()
    for index, stage in enumerate(document.stages):
        if stage.id in seen:
            check.errors.append(f"{FILE}: stages[{index}].id: {stage.id!r} repeats an earlier stage id")
        seen.add(stage.id)
        check.need(f"stages[{index}]", (*stage.ids, *stage.added), modules, "a module")
        check.need(f"stages[{index}]", (*stage.added_choices, *stage.visible_choices), check.choices, "a variant choice")
    check.need("manual_only", document.manual_only, modules, "a module")
    check.need("base.scopes", document.base.scopes, modules, "a module")
    for scope, reasons in document.basis.items():
        check.need("basis", (scope,), scopes, "a module or variant choice")
        check.need(f"basis.{scope}", reasons, works, "a work key")
    check.need("project", document.project, scopes, "a module or variant choice")
    for index, hint in enumerate(document.hints):
        check.when(f"hints[{index}]", hint.when)
    _check_drawing(document, check)
    return check.errors


def _check_drawing(document: Architecture, check: _Checker) -> None:
    """Check the references of the routes, the master drawings, the lane rules and the cards."""
    modules = check.modules
    for index, route in enumerate(document.routes):
        check.need(f"routes[{index}]", (route.source, route.target), modules, "a module")
        check.signal(f"routes[{index}]", route.signal)
        check.when(f"routes[{index}]", route.when)
        if not (0 <= route.start < len(document.sections) and 0 <= route.end < len(document.sections)):
            check.errors.append(f"{FILE}: routes[{index}]: section {route.start} or {route.end} does not exist")
        for name, master in (("desktop", document.masters.desktop), ("portrait", document.masters.portrait)):
            check.need(f"masters.{name}.paths", (f"{route.start}-{route.end}",), master.paths, f"a path of route {index}")
    for name, master in (("desktop", document.masters.desktop), ("portrait", document.masters.portrait)):
        for index, box in enumerate(master.sections):
            if not 0 <= box.i < len(document.sections):
                check.errors.append(f"{FILE}: masters.{name}.sections[{index}].i: section {box.i} does not exist")
            check.need(f"masters.{name}.sections[{index}].items", (slot[0] for slot in box.items), modules, "a module")
            check.need(f"masters.{name}.sections[{index}].variants", (slot[0] for slot in box.variants), check.choices, "a variant choice")
    check.need("lanes.titles", document.lanes.titles, modules, "a module")
    for index, rule in enumerate(document.lanes.hidden):
        check.need(f"lanes.hidden[{index}].parts", rule.parts.split(), modules, "a module")
        check.when(f"lanes.hidden[{index}]", rule.when)
    for key, texts in document.lanes.titles.items():
        for index, text in enumerate(texts):
            check.when(f"lanes.titles.{key}[{index}]", text.when)
    check.need("cards", document.cards, modules, "a module")


def _text(path: Path, relative: str, where: str, errors: list[str]) -> str | None:
    """Return the UTF-8 text of a project file (`relative` is how the error names it), or None after reporting a missing one."""
    if not path.is_file():
        errors.append(f"{FILE}: {where}: {relative!r} is no file inside the project")
        return None
    return path.read_text(encoding="utf-8")


def load(folder: Path, works: Collection[str], errors: list[str]) -> Extension | None:
    """Return the project's architecture extension, None without `architecture.json` or after reporting its violations.

    Parameters
    ----------
    folder : Path
        The project folder.
    works : Collection[str]
        The project's stored work keys, which every linked work must be.
    errors : list[str]
        The store's error list; each violation is appended as `architecture.json: <field>: <message>`.

    """
    path = folder / common.paths.ARCHITECTURE_FILE
    if not path.exists():
        return None
    try:
        document = Architecture.model_validate_json(path.read_bytes())
    except ValidationError as error:
        for item in error.errors(include_url=False):
            field = ".".join(str(part) for part in item["loc"])
            errors.append(f"{FILE}: {field + ': ' if field else ''}{item['msg']}")
        return None
    found = _check(document, works)
    named = {stage.id: (f"stages[{index}].figure", stage.figure) for index, stage in enumerate(document.stages)}
    named |= {module: (f"manual_figures.{module}", figure) for module, figure in document.manual_figures.items()}
    home = Path(os.path.realpath(folder / common.paths.ARCHITECTURE))
    figures: dict[str, str | None] = {}
    for key, (where, relative) in named.items():
        file = Path(os.path.realpath(folder / common.paths.RECORDS / relative))
        if file.is_relative_to(home):
            figures[key] = _text(file, relative, where, found)
        else:
            found.append(f"{FILE}: {where}: {relative!r} lies outside {common.paths.ARCHITECTURE.as_posix()}/")
    lanes = _text(folder / LANES, LANES.as_posix(), "lane diagram", found)
    errors += found
    if found or lanes is None:
        return None
    return Extension(document, {key: text for key, text in figures.items() if text is not None}, lanes)
