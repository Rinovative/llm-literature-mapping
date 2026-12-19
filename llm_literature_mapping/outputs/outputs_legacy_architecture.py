"""Replace the stage model of a legacy literature-network page's architecture tab with the stages of a data document.

Responsibilities:
  - Validate the data document on its own (`check_document`: closed key lists, stage ids, choice groups, variants,
    manual figures, text replacements, overall description), which the revision script also runs before it reads
    the figures, and check it against the page's modules, variants, core, requires, availability rule, flow and
    drawing keys and stage masters
  - Derive the legacy stage objects and rewrite the page's stage config, detail flows, function drawings, variants,
    the overall view's description and, when given, stage masters; patch the engine's hard-coded first and last
    stage ids, its manual-only modules and its legacy base fallback
  - Refuse old stage ids left in the module texts or the overall description and embed the page script that shows
    each stage's question and «Wichtig, wenn …» line

Design principles:
  - Pure text transformation: same page, document and figures give the same text, and the inputs stay unchanged
  - Fail closed: the admitted domain is closed, every anchor matches exactly once, every page literal is strict
    JSON, and a document the page cannot show as given is refused with a message naming the stage, field, master
    or replacement
  - Embedded JSON goes through the map module's `<`-escaping serializer; the page script
    (`outputs_legacy_architecture.js`) is an asset next to this module

This module does NOT:
  - Read or write the page, the document or the figure files, draw the lane diagram or embed the map layout
  - Run the patched engine: preset matching and the overall and custom rows are checked in a browser

Notes:
  Derived stage fields (the page reads them through `archStagePresets`):
    ids: modules of all stages so far, in order of first addition
    added_choices: the variant-id options of the stage's groups, in order, without module-id options
    visible_choices: per module the union of its variant options so far, replaced by the stage's fixed choices
    flattening: modules in `ids` order, then by variant index; options of later stages add to a fixed set again
    reference_choices: the same rule for the groups' variant-id references and the fixed choices
  Admitted document beyond the key lists:
    options: each variant-id option belongs to one group of one stage
    fixed choices: visible before their stage or among the stage's own options
    gated choices: a choice that the page's availability rule gates needs its module in the stage's `ids`
    module-text literals: archData, moduleGuidance and implementation
    text replacements: `old` matches once in the input page, inside unescaped text of a module-text string value
    substitution: every match is replaced at its input position as raw text; matches must not overlap
    masters: the page's keys, section count and path keys, every number within ±1e5
    slots: the effective masters hold a slot for every module and every visible or reference choice
    figures: the root `<svg` start tag first, SVG allowlist elements, no event handler, `href` only as `#…`
    figure markup: no comment, CDATA section, DOCTYPE or processing instruction, which HTML parses differently
  Detail flows:
    stage copy: describes every option of its own stage, so no scope falls back to the legacy base flow
    base: stays for the engine's subtractive fallback
    manual-only modules: the overall view's rows and signals follow `archStageConfig.manual_only`
    manual-only flows: each manual-only module keeps its own detail flow
    manual-only figures: `manual_figures` replaces a manual-only module's drawing by a figure marked like a stage's

"""

import json
import re
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path
from typing import Any, NoReturn
from xml.etree import ElementTree as ET

from .outputs_legacy_map import _is_number, _refuse_constant, script_json

_SCHEMA = "legacy-architecture-1"
_EMBEDDED_MARKER = "const archDocBaseSummary="
_ARCH_DATA = '<script type="application/json" id="archData">'
_CONFIG = "const archStageConfig = "
_FLOWS = "const archDetailFlows="
_DRAWINGS = "const functionDrawings="
_MASTERS = "const archStageMasters="
_VARIANTS = "const archVariants="
_PARTS = "const architectureParts="
_PRESETS = "const archStagePresets = [...archStageConfig.stages,{"  # opens the overall view's preset
_PRESETS_END = "\n}];"
_AVAILABLE = "function archSemanticChoiceAvailable(choice){"
_ASSET_ANCHOR = "initArchStageControls();\nfor(const button of document.querySelectorAll('[data-map-layout]'))"
# Literals whose string values are module texts: text replacements and the stale-id check work on them.
_TEXT_LITERALS = {
    "archData": (_ARCH_DATA, "</script>"),
    "moduleGuidance": ("const moduleGuidance=", ";"),
    "implementation": ("const implementation=", ";"),
}
# The engine hard-codes the legacy manual-only modules; the patched lines read archStageConfig.manual_only instead.
_MANUAL_PATCHES = (
    ("const archSignalsByScope={B06:'B06',B11:'B11'};", "const archSignalsByScope=Object.fromEntries(archStageConfig.manual_only.map(id=>[id,id]));"),
    (
        "content.innerHTML=['B06','B11'].map(id=>archDetailRow(id,[id],true)).join('');",
        "content.innerHTML=archStageConfig.manual_only.map(id=>archDetailRow(id,[id],true)).join('');",
    ),
    (
        "else if(all&&refs.some(ref=>ref==='B06'||ref==='B11'))for(const ref of refs.filter(r=>r==='B06'||r==='B11'))refsByFlow.set(ref,[ref]);",
        "else if(all&&refs.some(ref=>archStageConfig.manual_only.includes(ref)))"
        "for(const ref of refs.filter(r=>archStageConfig.manual_only.includes(r)))refsByFlow.set(ref,[ref]);",
    ),
)
_REQUIRED_KEYS = frozenset({"schema", "manual_only", "variants", "stages", "text_replacements", "all_description"})
_OPTIONAL_KEYS = frozenset({"note", "masters", "lanes", "state_module", "state_inputs", "manual_figures"})
_TEXT_KEYS = ("id", "label", "question", "important_when", "description", "copy")
_STAGE_KEYS = frozenset({*_TEXT_KEYS, "added", "choice_groups", "fixed_choices", "figure", "source_slides"})
_GROUP_KEYS = frozenset({"title", "options", "reference"})
_MASTER_KEYS = frozenset({"frame", "sections", "paths", "underpass"})
_SECTION_KEYS = frozenset({"i", "x", "y", "w", "h", "items", "variants"})
_RESERVED_IDS = frozenset({"all", "custom", "base"})
# Lower-case local names: the page inserts a figure through innerHTML, whose parser ignores the case of tag names.
_SVG_ELEMENTS = frozenset(
    {"svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "marker", "stop"}
    | {"lineargradient", "radialgradient", "clippath", "use"}
)
_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*")  # stage ids and the module keys of archVariants
_VARIANT_ID = re.compile(r"([A-Za-z][A-Za-z0-9]*)-(0|[1-9][0-9]*)")
_JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|[\w$]+|\S""", flags=re.DOTALL)
_JSON_STRING = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"(\s*:)?')  # in strict JSON; group 2 marks an object key
_JSON_ESCAPE = re.compile(r"\\(?:u[0-9A-Fa-f]{4}|.)")
_FIGURE_START = re.compile(r"\s*(?:<\?xml[^>]*\?>\s*)?<svg(?=[\s/>])")
_ALL_DESCRIPTION = re.compile(r"description:'[^'\\\n]*'")
_GATE = re.compile(r"&&\(choice!=='([^'\\]*)'\|\|archStageHas\('([^'\\]*)'\)\)")
_AVAILABILITY = re.compile(r"\n  return archStageHas\(choice\.split\('-'\)\[0\]\)((?:" + _GATE.pattern + r")*);\n\}")
_FORBIDDEN = ('"', "'", "\\", "<")  # with the control characters: a text stays safe in any JSON or JavaScript string
_VARIANT_FIELDS = 3  # [short, long, papers]
_PAIR = 2  # [old, new]
_ENTRY_DEPTH = 2  # an archVariants entry is an array inside the module's array
_BOX, _POINT, _SLOT = 4, 2, 4  # numbers of a frame or section box, of a point or underpass; length of a slot [id, x, y, w]
_PATH_POINTS = 2  # a path needs a start and an end
_LIMIT = 1e5  # bound of the master coordinates
_DECODER = json.JSONDecoder(parse_constant=_refuse_constant)


def _fail(message: str) -> NoReturn:
    msg = f"embed_architecture: {message}"
    raise ValueError(msg)


def _strings(value: object, where: str, *, non_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value) or (non_empty and not value):
        _fail(f"{where} must be a {'non-empty ' if non_empty else ''}list of strings, got {value!r}")
    return value


def _is_strings(value: object, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(isinstance(item, str) for item in value)


def _plain(text: str) -> bool:
    """Tell whether the text holds neither a forbidden nor a control character."""
    return not any(char in _FORBIDDEN or char < " " for char in text)


def _numbers(value: object, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(_is_number(item, -_LIMIT, _LIMIT) for item in value)


def _check_stage(stage: object, index: int, seen: set[str]) -> None:
    if not isinstance(stage, dict):
        _fail(f"stages[{index}] must be an object")
    unknown, missing = sorted(set(stage) - _STAGE_KEYS), sorted(_STAGE_KEYS - set(stage))
    if unknown or missing:
        _fail(f"stages[{index}] keys differ from the closed stage key list: unknown {unknown}, missing {missing}")
    for key in _TEXT_KEYS:
        if not isinstance(stage[key], str) or not stage[key]:
            _fail(f"stages[{index}].{key} must be a non-empty string")
    stage_id = stage["id"]
    if stage_id in _RESERVED_IDS:
        _fail(f"stages[{index}].id {stage_id!r} is a reserved stage id")
    if not _ID.fullmatch(stage_id) or stage_id in seen:
        _fail(f"stages[{index}].id {stage_id!r} does not match {_ID.pattern} or repeats an earlier stage id")
    seen.add(stage_id)
    where = f"stage {stage_id!r}"
    _strings(stage["added"], f"{where}.added")
    _strings(stage["fixed_choices"], f"{where}.fixed_choices")
    groups, slides = stage["choice_groups"], stage["source_slides"]
    if not isinstance(groups, list) or not all(isinstance(group, dict) and set(group) == _GROUP_KEYS for group in groups):
        _fail(f"{where}.choice_groups must be a list of objects with exactly the keys {sorted(_GROUP_KEYS)}")
    for group in groups:
        _strings(group["options"], f"{where}.choice_groups options", non_empty=True)
        if not isinstance(group["title"], str) or not isinstance(group["reference"], str):
            _fail(f"{where}.choice_groups: title and reference must be strings")
    if not isinstance(stage["figure"], str) or not isinstance(slides, list) or not all(type(slide) is int for slide in slides):
        _fail(f"{where}: figure must be a string and source_slides a list of integers")


def _index_once(text: str, needle: str, what: str) -> int:
    count = text.count(needle)
    if count != 1:
        _fail(f"{what} {needle!r}: expected exactly one match, found {count}")
    return text.index(needle)


def _replace_once(text: str, old: str, new: str, what: str) -> str:
    start = _index_once(text, old, what)
    return text[:start] + new + text[start + len(old) :]


def _literal(html: str, prefix: str, terminator: str = ";") -> tuple[dict[str, Any], int, int]:
    """Parse the strict JSON object after the anchor and return it with its start and end offsets."""
    start = _index_once(html, prefix, "anchor") + len(prefix)
    try:
        value, end = _DECODER.raw_decode(html, start)
    except ValueError as error:
        msg = f"embed_architecture: the literal after {prefix!r} is not strict JSON"
        raise ValueError(msg) from error
    if not isinstance(value, dict) or not html.startswith(terminator, end):
        _fail(f"the literal after {prefix!r} must be a JSON object followed by {terminator!r}")
    return value, start, end


def _replace_literal(html: str, prefix: str, value: object) -> str:
    _, start, end = _literal(html, prefix)
    return html[:start] + script_json(value, sort_keys=False) + html[end:]


def _text_runs(html: str) -> list[tuple[int, int]]:
    """Return the page spans of unescaped text in the JSON string values (not keys) of the module-text literals."""
    runs: list[tuple[int, int]] = []
    for prefix, terminator in _TEXT_LITERALS.values():
        _, start, end = _literal(html, prefix, terminator)
        for string in _JSON_STRING.finditer(html, start, end):
            if string.group(2) is None:
                escapes = [edge for escape in _JSON_ESCAPE.finditer(html, *string.span(1)) for edge in escape.span()]
                bounds = [string.start(1), *escapes, string.end(1)]
                runs += zip(bounds[::2], bounds[1::2], strict=True)
    return runs


def _replace_texts(html: str, pairs: list[list[str]]) -> str:
    """Substitute every text replacement at its single match in the input page, which must lie inside one text run."""
    runs = _text_runs(html)
    edits: list[tuple[int, int, str, str]] = []
    for old, new in pairs:
        start = _index_once(html, old, "text replacement in the input page")
        if not any(low <= start and start + len(old) <= high for low, high in runs):
            _fail(f"text replacement {old!r} lies outside the unescaped text of the string values of {', '.join(_TEXT_LITERALS)}")
        edits.append((start, start + len(old), old, new))
    edits.sort()
    for before, after in pairwise(edits):
        if after[0] < before[1]:
            _fail(f"text replacements {before[2]!r} and {after[2]!r} overlap in the input page")
    page = html
    for start, end, _, new in reversed(edits):
        page = page[:start] + new + page[end:]
    return page


def _page_variant_counts(html: str) -> dict[str, int]:
    """Count the entries per module key of the archVariants region; comments and strings are skipped, a later key wins."""
    start = _index_once(html, _VARIANTS, "anchor") + len(_VARIANTS)
    end = _index_once(html, _PARTS, "anchor")
    if end < start:
        _fail(f"{_PARTS!r} must follow {_VARIANTS!r}")
    counts: dict[str, int] = {}
    depth, key, recent = 0, "", ("", "")
    for match in _JS_TOKEN.finditer(html, start, end):
        lexeme = match.group()
        if lexeme in {"`", "'", '"'}:
            _fail("archVariants region: a template literal or an unterminated string is not supported")
        if lexeme.startswith(("//", "/*")):
            continue
        if lexeme == "[":
            name = recent[0][1:-1] if recent[0].startswith('"') else recent[0]
            if not depth and recent[1] == ":" and _ID.fullmatch(name):
                key, counts[name] = name, 0
            depth += 1
            if key and depth == _ENTRY_DEPTH:
                counts[key] += 1
        elif lexeme == "]":
            depth -= 1
            if depth < 0:
                break
            key = key if depth else ""
        recent = (recent[1], lexeme)
    if depth:
        _fail("archVariants region: unbalanced brackets")
    return counts


def _variant(choice: str, counts: Mapping[str, int]) -> tuple[str, int] | None:
    """Return module and index of a variant id whose module has variants and whose index is in range, else None."""
    match = _VARIANT_ID.fullmatch(choice)
    if match is None or int(match.group(2)) >= counts.get(match.group(1), 0):
        return None
    return match.group(1), int(match.group(2))


def _stage_choices(
    stage: Mapping[str, Any], cumulative: set[str], counts: Mapping[str, int], chosen: dict[str, dict[str, set[int]]], offered: set[str]
) -> list[str]:
    """Check the stage's groups and fixed choices, update the visible, reference and offered sets in place, return added_choices."""
    where = f"stage {stage['id']!r}"
    added_choices: list[str] = []
    for group in stage["choice_groups"]:
        title = f"{where}.choice_groups {group['title']!r}"
        for option in group["options"]:
            parsed = _variant(option, counts)
            if parsed is None and option in stage["added"]:
                continue
            if parsed is None or parsed[0] not in cumulative:
                _fail(f"{title}: option {option!r} is not admissible (a variant id of a present module or a module added by this stage)")
            if option in offered:
                _fail(f"{title}: option {option!r} is offered again; each variant option belongs to one group of one stage")
            offered.add(option)
            added_choices.append(option)
            chosen["visible"].setdefault(parsed[0], set()).add(parsed[1])
        if group["reference"] not in group["options"]:
            _fail(f"{title}: reference {group['reference']!r} is not among the options")
        if (reference := _variant(group["reference"], counts)) is not None:
            chosen["reference"].setdefault(reference[0], set()).add(reference[1])
    for module in stage["added"]:
        if module in counts and not any(choice.startswith(f"{module}-") for choice in added_choices):
            _fail(f"{where}.added: module {module!r} has variants but no visible variant among this stage's options")
    fixed: dict[str, set[int]] = {}
    for choice in stage["fixed_choices"]:
        parsed = _variant(choice, counts)
        if parsed is None or parsed[0] not in cumulative:
            _fail(f"{where}.fixed_choices: fixed choice {choice!r} is not a variant id of a module present at this stage")
        if parsed[1] not in chosen["visible"].get(parsed[0], set()):
            _fail(f"{where}.fixed_choices: fixed choice {choice!r} is neither visible before this stage nor among its options")
        fixed.setdefault(parsed[0], set()).add(parsed[1])
    for sets in chosen.values():
        sets.update({module: set(indices) for module, indices in fixed.items()})
    return added_choices


def _derive_stages(
    stages: list[dict[str, Any]], modules: set[str], requires: Mapping[str, list[str]], counts: Mapping[str, int]
) -> list[dict[str, Any]]:
    ids: list[str] = []
    chosen: dict[str, dict[str, set[int]]] = {"visible": {}, "reference": {}}
    offered: set[str] = set()
    derived = []
    for stage in stages:
        where = f"stage {stage['id']!r}"
        for module in stage["added"]:
            if module not in modules:
                _fail(f"{where}.added: unknown module {module!r}")
            if module in ids:
                _fail(f"{where}.added: module {module!r} is added more than once")
            ids.append(module)
        cumulative = set(ids)
        for module in ids:
            gap = [need for need in requires.get(module, []) if need not in cumulative]
            if gap:
                _fail(f"{where}: requires gap: {module!r} needs {gap}, which no stage up to this one adds")
        added_choices = _stage_choices(stage, cumulative, counts, chosen, offered)
        flat = {kind: [f"{module}-{index}" for module in ids for index in sorted(sets.get(module, ()))] for kind, sets in chosen.items()}
        derived.append(
            {"id": stage["id"], "label": stage["label"], "ids": list(ids), "added": list(stage["added"]), "added_choices": added_choices}
            | {"visible_choices": flat["visible"], "reference_choices": flat["reference"]}
            | {key: stage[key] for key in ("description", "question", "important_when")}
        )
    return derived


def _check_coverage(stages: list[dict[str, Any]], manual: list[str], modules: set[str]) -> None:
    added = [module for stage in stages for module in stage["added"]] + manual
    if unknown := sorted(set(manual) - modules):
        _fail(f"manual_only: unknown module {unknown}")
    if twice := sorted({module for module in added if added.count(module) > 1}):
        _fail(f"modules added more than once (by stages or manual_only): {twice}")
    if gap := sorted(modules - set(added)):
        _fail(f"coverage gap: modules neither added by a stage nor manual-only: {gap}")


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def _figure(stage_id: str, svg: object) -> str:
    where = f"figures[{stage_id!r}]"
    if not isinstance(svg, str):
        _fail(f"{where} must be SVG text")
    start = _FIGURE_START.match(svg)
    if start is None:
        _fail(f"{where} must begin with its root <svg> start tag (only an XML declaration before it, no namespace prefix)")
    if "<!" in svg or "<?" in svg[start.end() :]:
        _fail(f"{where} contains a comment, CDATA section, DOCTYPE or processing instruction, which HTML parses differently")
    try:
        # The figures are the caller's own files; no DOCTYPE is admitted, so no entity is declared or resolved.
        root = ET.fromstring(svg)  # noqa: S314
    except ET.ParseError as error:
        msg = f"embed_architecture: {where} is not well-formed XML"
        raise ValueError(msg) from error
    if any(_local(name) == "class" for name in root.attrib):
        _fail(f"{where}: the root <svg> element must not have a class attribute")
    for element in root.iter():
        tag = _local(element.tag)
        if tag not in _SVG_ELEMENTS:
            _fail(f"{where}: element <{tag}> is not in the SVG allowlist {sorted(_SVG_ELEMENTS)}")
        for name, value in element.attrib.items():
            if _local(name).startswith("on"):
                _fail(f"{where} contains an event-handler attribute on <{tag}>")
            if _local(name) == "href" and not value.startswith("#"):
                _fail(f"{where}: <{tag}> has the href {value!r}; only a fragment reference '#…' is admitted")
    return svg[: start.end()] + ' class="archFigure"' + svg[start.end() :]


def _check_masters(masters: object, page: Mapping[str, Any], label: str, modules: set[str], choices: set[str]) -> None:
    """Check stage masters against the page's: keys, section count, path keys, numbers and the ids of the slots."""
    if not isinstance(masters, dict) or set(masters) != set(page):
        _fail(f"{label} keys must equal the page's archStageMasters keys {sorted(page)}")
    for name, master in masters.items():
        where = f"{label}[{name!r}]"
        if not isinstance(master, dict) or set(master) != _MASTER_KEYS:
            _fail(f"{where} must be an object with exactly the keys {sorted(_MASTER_KEYS)}")
        if not _numbers(master["frame"], _BOX) or not _numbers(master["underpass"], _POINT):
            _fail(f"{where}: frame must be {_BOX} and underpass {_POINT} numbers within ±{_LIMIT:g}")
        paths, sections = master["paths"], master["sections"]
        if not isinstance(paths, dict) or set(paths) != set(page[name]["paths"]):
            _fail(f"{where}.paths must be an object with the path keys of the page's master")
        for key, points in paths.items():
            if not isinstance(points, list) or len(points) < _PATH_POINTS or not all(_numbers(point, _POINT) for point in points):
                _fail(f"{where}.paths[{key!r}] must be a list of at least {_PATH_POINTS} points [x, y]")
        if not isinstance(sections, list) or len(sections) != len(page[name]["sections"]):
            _fail(f"{where}.sections must be a list as long as the page master's")
        for index, section in enumerate(sections):
            spot = f"{where}.sections[{index}]"
            if not isinstance(section, dict) or set(section) != _SECTION_KEYS or type(section["i"]) is not int or section["i"] != index:
                _fail(f"{spot} must be an object with exactly the keys {sorted(_SECTION_KEYS)} and i equal to its index")
            if not _numbers([section[key] for key in ("x", "y", "w", "h")], _BOX):
                _fail(f"{spot}: x, y, w and h must be numbers within ±{_LIMIT:g}")
            for kind, known in (("items", modules), ("variants", choices)):
                slots = section[kind]
                if not isinstance(slots, list) or not all(
                    isinstance(slot, list) and len(slot) == _SLOT and isinstance(slot[0], str) and slot[0] in known and _numbers(slot[1:], _SLOT - 1)
                    for slot in slots
                ):
                    _fail(f"{spot}.{kind} must be a list of [id, x, y, w] with a known {kind[:-1]} id and numbers")


def _check_stale(value: object, pattern: re.Pattern[str], path: str) -> None:
    if isinstance(value, str) and (found := pattern.search(value)):
        _fail(f"stale stage id {found.group(0)!r} in {path} after the rewrite; replace it by a text replacement or in the document")
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, item in items:
        _check_stale(item, pattern, f"{path}.{key}" if isinstance(value, dict) else f"{path}[{key}]")


def _page_stage_config(config: Mapping[str, Any]) -> tuple[list[str], set[str], dict[str, list[str]]]:
    """Return the old stage ids, the core modules and the requires map of archStageConfig, refusing other shapes."""
    stages, requires = config.get("stages"), config.get("requires")
    if not isinstance(stages, list) or not all(isinstance(stage, dict) for stage in stages):
        _fail("archStageConfig.stages must be a list of objects")
    old_ids = _strings([stage.get("id") for stage in stages], "archStageConfig stage ids", non_empty=True)
    if len(set(old_ids)) != len(old_ids):
        _fail(f"archStageConfig stage ids must be unique, got {old_ids}")
    if not isinstance(requires, dict):
        _fail("archStageConfig.requires must be an object of module id lists")
    needs = {module: _strings(value, f"archStageConfig.requires[{module!r}]") for module, value in requires.items()}
    return old_ids, set(_strings(config.get("core"), "archStageConfig.core")), needs


def _check_availability(page: str, derived: list[dict[str, Any]]) -> None:
    """Refuse a stage that shows a choice whose availability rule needs a module the stage does not show."""
    start = _index_once(page, _AVAILABLE, "anchor") + len(_AVAILABLE)
    rule = _AVAILABILITY.match(page, start)
    if rule is None:
        _fail(f"the body after {_AVAILABLE!r} is not the known availability rule (module visible, then choice gates)")
    for stage in derived:
        for choice, needed in _GATE.findall(rule.group(1)):
            if needed not in stage["ids"] and choice in stage["visible_choices"] + stage["reference_choices"]:
                _fail(f"stage {stage['id']!r}: choice {choice!r} needs module {needed!r}, which is not among the stage's ids")


def _validated_page(page: str, document: Mapping[str, Any], figures: Mapping[str, str]) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    """Check the document against the page; return the rewritten stage config, the old stage ids and the figures."""
    modules = set(_literal(page, _ARCH_DATA, "</script>")[0])
    config, flows, drawings, masters = (_literal(page, prefix)[0] for prefix in (_CONFIG, _FLOWS, _DRAWINGS, _MASTERS))
    old_ids, core, requires = _page_stage_config(config)
    counts = _page_variant_counts(page)
    for module in document["variants"]:
        if module not in modules or module in counts:
            _fail(f"variants[{module!r}]: the module is unknown or already has variants in the page")
    counts |= {module: len(entries) for module, entries in document["variants"].items()}
    stages, manual = document["stages"], document["manual_only"]
    stage_ids, taken = [stage["id"] for stage in stages], set(old_ids) | set(flows) | set(drawings)
    if clash := sorted(taken & set(stage_ids)):
        _fail(f"stage ids {clash} collide with old stage ids or flow or drawing keys of the page")
    derived = _derive_stages(stages, modules, requires, counts)
    _check_coverage(stages, manual, modules)
    if missing_core := sorted(core - set(stages[0]["added"])):
        _fail(f"stage {stage_ids[0]!r}.added lacks the core modules {missing_core} of archStageConfig.core")
    if flowless := sorted(set(manual) - set(flows).difference(old_ids)):
        _fail(f"manual_only modules {flowless} have no archDetailFlows entry besides the old stages")
    _check_availability(page, derived)
    figure_ids = stage_ids + list(document.get("manual_figures", {}))
    if set(figures) != set(figure_ids):
        _fail(f"figure keys {sorted(figures)} must equal the stage ids and manual_figures ids {sorted(figure_ids)}")
    choices = {f"{module}-{index}" for module, count in counts.items() for index in range(count)}
    label, effective = ("masters", document["masters"]) if "masters" in document else ("archStageMasters", masters)
    _check_masters(masters, masters, "archStageMasters", modules, choices)
    _check_masters(effective, masters, label, modules, choices)
    shown = {choice for stage in derived for key in ("visible_choices", "reference_choices") for choice in stage[key]}
    for name, master in effective.items():
        slots = [{slot[0] for section in master["sections"] for slot in section[kind]} for kind in ("items", "variants")]
        if missing := sorted(modules - slots[0]) + sorted(shown - slots[1]):
            _fail(f"{label}[{name!r}] lacks slots for {missing}; every module and every visible or reference choice needs one")
    return config | {"stages": derived, "manual_only": list(manual)}, old_ids, {key: _figure(key, figures[key]) for key in figure_ids}


def check_document(document: Mapping[str, Any]) -> None:
    """Refuse a data document that breaks its closed schema; the checks that need the page or the figures follow later.

    Parameters
    ----------
    document : Mapping[str, Any]
        Parsed data document of schema ``legacy-architecture-1``.

    Raises
    ------
    ValueError
        The document is not an object, a top-level key is unknown or missing, the schema differs, or a field has
        the wrong shape: the note, ``manual_only``, ``manual_figures`` (not an object of path strings, or naming a
        module outside ``manual_only``), the variants, a stage (closed key list, texts, reserved or repeated id,
        choice groups, figure, source slides), the text replacements or the overall description.

    """
    if not isinstance(document, Mapping):
        _fail("the data document must be an object")
    unknown, missing = sorted(set(document) - _REQUIRED_KEYS - _OPTIONAL_KEYS), sorted(_REQUIRED_KEYS - set(document))
    if unknown or missing:
        _fail(f"data document: unknown top-level keys {unknown}, missing top-level keys {missing}")
    if document["schema"] != _SCHEMA:
        _fail(f"data document: schema must be {_SCHEMA!r}, got {document['schema']!r}")
    if not isinstance(document.get("note", ""), str):
        _fail("note must be a string")
    _strings(document["manual_only"], "manual_only")
    manual_figures = document.get("manual_figures", {})
    if not isinstance(manual_figures, dict) or not all(isinstance(path, str) for path in manual_figures.values()):
        _fail("manual_figures must be an object of manual-only module id to figure path string")
    if outside := sorted(set(manual_figures) - set(document["manual_only"])):
        _fail(f"manual_figures {outside} are not in manual_only")
    variants = document["variants"]
    if not isinstance(variants, dict):
        _fail("variants must be an object of module id to variant list")
    for module, entries in variants.items():
        if not isinstance(entries, list) or not entries or not all(_is_strings(entry, _VARIANT_FIELDS) for entry in entries):
            _fail(f"variants[{module!r}] must be a non-empty list of [short, long, papers] strings")
    stages = document["stages"]
    if not isinstance(stages, list) or not stages:
        _fail("stages must be a non-empty list")
    seen: set[str] = set()
    for index, stage in enumerate(stages):
        _check_stage(stage, index, seen)
    pairs = document["text_replacements"]
    if not isinstance(pairs, list) or not all(_is_strings(pair, _PAIR) for pair in pairs):
        _fail("text_replacements must be a list of [old, new] string pairs")
    for old, new in pairs:
        if not old or not _plain(old) or not _plain(new):
            _fail(f"text replacement {old!r}: old is empty, or old or new holds a control or forbidden character {list(_FORBIDDEN)}")
    description = document["all_description"]
    if not isinstance(description, str) or not description or not _plain(description):
        _fail(f"all_description must be a non-empty string without control characters and {list(_FORBIDDEN)}")


def embed_architecture(html: str, architecture: Mapping[str, Any], figures: Mapping[str, str]) -> str:
    """Return the page with the architecture stages of the data document.

    Parameters
    ----------
    html : str
        Text of a legacy literature-network page whose architecture tab has not been embedded before.
    architecture : Mapping[str, Any]
        Parsed data document of schema ``legacy-architecture-1``: stages, manual-only modules, added variants,
        text replacements, the description of the overall view, optional stage masters and optional
        ``manual_figures`` (manual-only module id to figure path, read by the caller).
    figures : Mapping[str, str]
        Stage id to the SVG text of the stage's figure, plus the module id of each ``manual_figures`` entry to the
        SVG text that replaces the module's drawing.

    Returns
    -------
    str
        The revised page text.

    Raises
    ------
    ValueError
        The page is already embedded, lacks an anchor or has it more than once, a literal is not strict JSON, or
        its stage config, variant region or availability rule has an unknown shape; the document breaks its closed
        schema or disagrees with the page (unknown or uncovered modules, core, requires, options offered twice,
        fixed choices not visible before, choices gated by an absent module, variants, masters shape or slots,
        manual-only modules without a detail flow, ``manual_figures`` that are not an object of strings or name a
        module outside ``manual_only``); the figure keys differ from the stage and manual figure ids; a figure is
        not admitted SVG; a text replacement does not match exactly once inside the unescaped text of a string
        value of archData, moduleGuidance or implementation, or overlaps another; or an old stage id remains in a
        module text or in all_description.

    """
    if _EMBEDDED_MARKER in html:
        _fail(f"the page is already embedded (it contains {_EMBEDDED_MARKER!r})")
    check_document(architecture)
    page = _replace_texts(html, architecture["text_replacements"])
    config, old_ids, svgs = _validated_page(page, architecture, figures)
    stage_ids, old = [stage["id"] for stage in architecture["stages"]], set(old_ids)
    page = _replace_literal(page, _CONFIG, config)
    flows = _literal(page, _FLOWS)[0]
    blank: dict[str, list[str]] = {"nodes": [], "edges": []}  # the engine's dead code still reads flow.nodes[1]
    new_flows = {key: value for key, value in flows.items() if key not in old} | {
        stage["id"]: [blank, stage["copy"]] for stage in architecture["stages"]
    }
    page = _replace_literal(page, _FLOWS, new_flows)
    page = _replace_literal(page, _DRAWINGS, {key: value for key, value in _literal(page, _DRAWINGS)[0].items() if key not in old} | svgs)
    if architecture["variants"]:
        assign = f"Object.assign(archVariants,{script_json(architecture['variants'], sort_keys=False)});\n"
        page = _replace_once(page, _PARTS, assign + _PARTS, "anchor")
    if "masters" in architecture:
        page = _replace_literal(page, _MASTERS, architecture["masters"])
    patches = (
        (f"functionDrawings[id]||functionDrawings.{old_ids[0]})", f"functionDrawings[id]||functionDrawings.{stage_ids[0]})"),
        (f"return id==='{old_ids[0]}'&&!archStageChoiceHas('B01-0')?'base':id;", "return id;"),  # no legacy base fallback
        (f"'Zusätzlich gegenüber {old_ids[-1]}'", f"'Zusätzlich gegenüber {stage_ids[-1]}'"),
        *_MANUAL_PATCHES,
    )
    for anchor, patch in patches:
        page = _replace_once(page, anchor, patch, "engine anchor")
    start = _index_once(page, _PRESETS, "anchor")
    end = page.find(_PRESETS_END, start)
    found = list(_ALL_DESCRIPTION.finditer(page, start, end)) if end > start else []
    if len(found) != 1:
        _fail(f"the overall preset after {_PRESETS!r} must hold exactly one description:'…' before {_PRESETS_END!r}, found {len(found)}")
    page = page[: found[0].start()] + f"description:'{architecture['all_description']}'" + page[found[0].end() :]
    alternatives = "|".join(re.escape(stage_id) for stage_id in sorted(old, key=len, reverse=True))
    pattern = re.compile(rf"(?<![A-Za-z0-9])(?:{alternatives})(?![A-Za-z0-9])")
    for name, (prefix, terminator) in _TEXT_LITERALS.items():
        _check_stale(_literal(page, prefix, terminator)[0], pattern, name)
    _check_stale(architecture["all_description"], pattern, "all_description")
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    return _replace_once(page, _ASSET_ANCHOR, script + _ASSET_ANCHOR, "stage-picker anchor")
