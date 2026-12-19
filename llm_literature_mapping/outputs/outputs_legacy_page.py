"""Writer of projected payloads into a revised legacy graph page, and reader of the same payloads from a page.

Responsibilities:
  - Read the dataset, `clusterAtlas`, `paperWebAccess` and the matrix legend `evidenceNames` of a page (`read_payloads`)
  - Write projected payloads into a copy of the template page under a new path and prove the result by re-reading it
    (`write_page`)

Design principles:
  - The three JSON payloads are replaced at exactly the spans `migration_page.locate_payloads` finds, the reader's discovery;
    the legend literal is the one `const evidenceNames=` of the page; every other byte of the template stays, line endings
    included (the template is read and the page written without newline translation)
  - In `clusterAtlas` only the semantic parts are replaced (`of`, `also`, group `key`, `label`, `short`, `size`); group
    geometry and colour, `basis` and `positions` stay the template's, and the atlas nodes must be the positioned nodes
  - The rows of the tables the renderer walks in array order (`ORDERED_TABLES`) keep the template's order; rows the
    template lacks follow by identity (`row_key`)
  - The legend keeps the template's label of the empty cell (`EMPTY_CELL`); values are written as script-safe JSON, and a
    legend is read as JSON to its end (labels may hold braces) or else as the template's legacy literal without braces
  - Fail closed: a missing or repeated anchor, groups or nodes that differ from the template, an existing output and a
    re-read that differs from the written payloads raise; a failed re-read removes the written file

This module does NOT:
  - Project records, compare payloads with the template or change the page's renderer code
"""

import json
import re
from pathlib import Path
from typing import Any

from llm_literature_mapping import common
from llm_literature_mapping.migration import migration_page

from .outputs_legacy_dataset import EMPTY_CELL, ORDERED_TABLES, PagePayloads, row_key
from .outputs_legacy_map import script_json

_LEGEND = "const evidenceNames="
_LITERAL = re.compile(r"\{[^{}]*\}")  # the template's legacy legend literal: no braces inside
_STRING = r"""'(?P<{0}s>[^'\\]*)'|"(?P<{0}d>(?:[^"\\]|\\.)*)\""""
_ENTRY = re.compile(rf"\s*(?:{_STRING.format('k')}|(?P<kb>[A-Za-z_$][\w$]*))\s*:\s*(?:{_STRING.format('v')})\s*(?:,|\Z)")


def _string(match: re.Match[str], name: str) -> str:
    """Return a single-quoted string as written, a double-quoted one as JSON decodes it, or a bare key."""
    if match[f"{name}s"] is not None:
        return match[f"{name}s"]
    if match[f"{name}d"] is not None:
        return json.loads(f'"{match[f"{name}d"]}"')
    return match[f"{name}b"]


def _legacy_literal(text: str, start: int, path: Path) -> tuple[dict[str, str], int]:
    """Return the template's legacy legend literal at `start` (`{key: 'label', ...}`, no braces inside) and its end."""
    literal = _LITERAL.match(text, start)
    if literal is None:
        msg = f"{path}: legend literal is neither JSON nor a flat object literal"
        raise ValueError(msg)
    body, legend, position = literal[0][1:-1], {}, 0
    while position < len(body.rstrip()):
        entry = _ENTRY.match(body, position)
        if entry is None or entry.end() == position:
            msg = f"{path}: legend literal is not a flat object of string labels at {body[position : position + 40]!r}"
            raise ValueError(msg)
        legend[_string(entry, "k")] = _string(entry, "v")
        position = entry.end()
    return legend, literal.end()


def _legend(text: str, path: Path) -> tuple[dict[str, str], int, int]:
    """Return the `evidenceNames` object of a page with the offsets of its `{...}` text: JSON to its end, else the legacy literal."""
    if (count := text.count(_LEGEND)) != 1:
        msg = f"{path}: expected one legend literal `{_LEGEND}{{...}};`, found {count}"
        raise ValueError(msg)
    start = text.index(_LEGEND) + len(_LEGEND)
    try:
        legend, end = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError:
        legend, end = _legacy_literal(text, start, path)
    if not (isinstance(legend, dict) and all(isinstance(label, str) for label in legend.values()) and text.startswith(";", end)):
        msg = f"{path}: legend literal is not a flat object of string labels followed by `;`"
        raise ValueError(msg)
    return legend, start, end


def _in_template_order(table: str, rows: Any, template: Any) -> Any:  # noqa: ANN401 - any JSON value
    """Return the rows of an ordered table in the template's order, rows the template lacks after them by identity."""
    if table not in ORDERED_TABLES or not (isinstance(rows, list) and isinstance(template, list)):
        return rows
    place = {row_key(table, row): index for index, row in enumerate(template)}
    return sorted(rows, key=lambda row: (place.get(row_key(table, row), len(place)), row_key(table, row)))


def read_payloads(path: Path) -> PagePayloads:
    """Read the payloads of a legacy graph page.

    Raises
    ------
    ValueError
        If `migration_page.read_legacy_page` refuses the page, the page has no `paperWebAccess` or not exactly one legend literal.

    """
    page = migration_page.read_legacy_page(path)
    if page.web_access is None:
        msg = f"{path}: constant paperWebAccess is missing"
        raise ValueError(msg)
    legend, _, _ = _legend(path.read_text(encoding="utf-8"), path)
    return PagePayloads(page.dataset, page.cluster_atlas, page.web_access, legend)


def _merge_atlas(template: dict[str, Any], semantics: dict[str, Any], path: Path) -> dict[str, Any]:
    """Return the template atlas with the projected semantic parts; groups and nodes must be the template's."""
    groups, projected = template.get("groups", {}), semantics["groups"]
    if set(groups) != set(projected):
        msg = f"{path}: topic clusters {sorted(projected)} differ from the template's atlas groups {sorted(groups)}"
        raise ValueError(msg)
    nodes = set(template.get("positions", {}))
    for part in ("of", "also"):
        if set(semantics[part]) != nodes:
            missing, extra = sorted(nodes - set(semantics[part])), sorted(set(semantics[part]) - nodes)
            msg = f"{path}: clusterAtlas.{part} nodes differ from the positioned nodes; missing {missing[:5]}, without position {extra[:5]}"
            raise ValueError(msg)
    merged_groups = {key: {**group, **projected[key]} for key, group in groups.items()}
    return {**template, "groups": merged_groups, "of": semantics["of"], "also": semantics["also"]}


def write_page(template: Path, payloads: PagePayloads, out: Path) -> PagePayloads:
    """Write the projected payloads into a copy of the template page under a new path.

    Parameters
    ----------
    template : Path
        The revised legacy page whose renderer, layout and geometry are kept.
    payloads : PagePayloads
        A projection: the full dataset and web access, the semantic atlas parts and the legend without the empty cell.
    out : Path
        New file for the page; its folder must exist.

    Returns
    -------
    PagePayloads
        The payloads as written and re-read: the atlas merged with the template, the ordered tables in the template's row
        order, the legend with its empty-cell entry.

    Raises
    ------
    ValueError
        If the template's anchors are missing or repeated or its atlas groups or nodes differ from the projection.
    FileExistsError
        If `out` exists.
    RuntimeError
        If the re-read page differs from the written payloads; the written file is removed.

    """
    text = template.read_bytes().decode("utf-8")  # as newline="": CRLF stays, so the bytes outside the spans stay
    spans = migration_page.locate_payloads(text, template)
    if spans.web_access is None:
        msg = f"{template}: constant paperWebAccess is missing"
        raise ValueError(msg)
    old_legend, legend_start, legend_end = _legend(text, template)
    if EMPTY_CELL not in old_legend:
        msg = f"{template}: legend has no entry for the empty cell {EMPTY_CELL!r}"
        raise ValueError(msg)
    atlas = _merge_atlas(spans.cluster_atlas.value, dict(payloads.cluster_atlas), template)
    dataset = {table: _in_template_order(table, rows, spans.dataset.value.get(table)) for table, rows in payloads.dataset.items()}
    written = PagePayloads(dataset, atlas, dict(payloads.web_access), {**payloads.legend, EMPTY_CELL: old_legend[EMPTY_CELL]})
    parts = [
        (spans.dataset.start, spans.dataset.end, written.dataset),
        (spans.cluster_atlas.start, spans.cluster_atlas.end, written.cluster_atlas),
        (spans.web_access.start, spans.web_access.end, written.web_access),
        (legend_start, legend_end, written.legend),
    ]
    page, position = [], 0
    for start, end, value in sorted(parts, key=lambda part: part[0]):
        if start < position:
            msg = f"{template}: the payload spans overlap at offset {start}"
            raise ValueError(msg)
        page += [text[position:start], script_json(value, sort_keys=False)]
        position = end
    common.files.write_new_text(out, "".join([*page, text[position:]]))
    try:
        same = read_payloads(out) == written
    except ValueError:
        same = False
    if not same:
        out.unlink()
        msg = f"{out}: the re-read payloads differ from the written ones; the file was removed"
        raise RuntimeError(msg)
    return written
