"""Embed a computed lane diagram into the HTML of a legacy literature-network page.

Responsibilities:
  - Read the page's lower architecture diagram (a Graphviz SVG literal, parsed as XML) and the runtime titles
    of its nodes
  - Lay the diagram out as framed lanes between a state bar on top (state at t) and one at the bottom (t+Δt):
    rows by longest path, sub-columns per lane, edges routed orthogonally through the row gaps and lane gutters
  - Check every finished route: axis-aligned, inside the diagram and its state bars, clear of every node box
  - Replace the SVG literal and patch the page script so inactive modules and lanes turn faint instead of
    vanishing, node labels wrap in two lines and the lane diagram has its style
  - Fail closed when the lane data and the diagram disagree, a caption or a route does not fit, or the page does
    not have the expected anchors

Design principles:
  - Pure text transformation: same page and lane data give the same text, and the inputs stay unchanged
  - Lane titles, module groups and all texts come from the page and the lane data; only geometry lives here
  - Every anchor in the page must match exactly once, so a page is never embedded twice or half embedded
  - Every id is a token the page script's split on single spaces returns unchanged
  - No set iteration order reaches the output: ties are broken by the lane order and module order of the data

This module does NOT:
  - Read or write the page file, build stages, variants or figures, or touch the upper block diagram
  - Grow a row gap or lane gutter whose tracks run out; such a layout is refused
"""

import json
import re
from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from html import escape
from itertools import pairwise
from typing import Any, NamedTuple, NoReturn
from xml.etree import ElementTree as ET

from .outputs_legacy_map import script_json

_COL_W, _NODE_W, _GUTTER = 168, 146, 22
_ROW_H, _NODE_H1, _NODE_H2 = 70, 30, 44
_TITLE_H, _BAR_H, _BAR_GAP, _PAD = 44, 32, 26, 6
_WRAP = 17  # characters per node label line; the page script wraps runtime titles at the same width
_TRACK = 4  # distance between parallel edge tracks
_EDGE_IDS, _MAX_LINES = 2, 2  # ids of an edge group; lines of a node label or lane title
_LANE_TITLE_CHAR_W, _LANE_TITLE_MIN_CHARS = 7.6, 14
_SIGNALS = ("state", "heat", "space", "time", "correction")
_COLOUR = {signal: f"var(--arch-signal-{signal})" for signal in _SIGNALS}
_LANE_KEYS = frozenset({"key", "title", "signal", "modules"})
_S_IN, _S_OUT = " in", " out"  # the two state bars as edge ends; a space never occurs in a module id
_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*")  # the page script splits data-parts and data-members on single spaces

_EMBEDDED_MARKER = 'id="legacyLaneDiagram"'
_STATEMENT = re.compile(r'overview\.lastElementChild\.innerHTML=("(?:[^"\\]|\\.)*");')
_TITLES = re.compile(r"const titles=\{([^}]*)\};")
_TITLE_ENTRY = re.compile(r"(\w+):[^,?]*\?'([^'\\]*)':'([^'\\]*)'")
_VISIBILITY = re.compile(r"part\.style\.visibility=(.*?)\?'visible':'hidden';")
_LABEL_STATEMENT = re.compile(
    r"if\(text\)\{text\.textContent=label;text\.setAttribute\('textLength',[^;]*\);text\.setAttribute\('lengthAdjust','spacingAndGlyphs'\);\}"
)
_LANE_ANCHOR = re.compile(re.escape("\n  if(matching&&!all){\n    content.innerHTML=archDetailRow"))
_HEAD = re.compile(re.escape("</head>"))
# Inactive modules keep their node as a faint placeholder; only their edges disappear.
_GHOST_VISIBILITY = (
    "{const on=(__CONDITION__);part.classList.toggle('ghost',!on);part.style.visibility=(on||part.classList.contains('node'))?'visible':'hidden';}"
)
# The page script cuts a runtime title at the last space within the wrap width, or after a longer first word,
# like the layout's greedy wrap does.
_LABEL_PATCH = (
    "if(text){const sp=text.querySelectorAll('tspan');const at=label.lastIndexOf(' ',__WRAP__),cut=at>0?at:label.indexOf(' ');"
    "if(sp.length===2&&label.length>__WRAP__&&cut>0){sp[0].textContent=label.slice(0,cut);sp[1].textContent=label.slice(cut+1);"
    "sp[0].setAttribute('dy','0');}"
    "else if(sp.length===2){sp[0].textContent=label;sp[1].textContent='';sp[0].setAttribute('dy','7.5');}"
    "else if(sp.length){sp[0].textContent=label;}}"
).replace("__WRAP__", str(_WRAP))
_LANE_GHOST = "\n  for(const c of overview.querySelectorAll('.cluster'))c.classList.toggle('ghost',!c.dataset.members.split(' ').some(archStageHas));"
_STYLE = (
    '<style id="legacyLaneDiagram">\n'
    ".builtScroll svg.builtGrouped{width:100%;height:auto;display:block;margin:0 auto;font-family:inherit}\n"
    ".builtScroll .builtGrouped .node rect{fill:var(--light,#fff);stroke:currentColor;stroke-width:1.1}\n"
    ".builtScroll .builtGrouped .stateNode rect{fill:color-mix(in srgb,var(--arch-signal-state) 16%,var(--light,#fff));"
    "stroke:var(--arch-signal-state);stroke-width:1.6}\n"
    ".builtScroll .builtGrouped .fresh.node rect{stroke:var(--arch-new);stroke-width:2.6;fill:var(--arch-new-bg)}\n"
    ".builtScroll .builtGrouped .ghost{opacity:.2}\n"
    ".builtScroll .builtGrouped .ghost.node rect{stroke-dasharray:4 3}\n"
    "</style>"
)

_Box = tuple[float, float, float, float]


class _Lane(NamedTuple):
    title: str
    signal: str
    modules: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Diagram:
    labels: dict[str, str]  # node id to label, in page order
    edges: list[tuple[str, str]]  # (source, target) in page order
    aria_label: str | None  # decoded


def _refuse(message: str) -> NoReturn:
    msg = f"embed_lane_diagram: {message}"
    raise ValueError(msg)


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _is_list(value: object) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _single(pattern: re.Pattern[str], text: str, what: str) -> re.Match[str]:
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        _refuse(f"{what}: expected exactly one match, found {len(matches)}")
    return matches[0]


def _patch(text: str, pattern: re.Pattern[str], build: Callable[[re.Match[str]], str], what: str) -> str:
    match = _single(pattern, text, what)
    return text[: match.start()] + build(match) + text[match.end() :]


# --- reading the page ------------------------------------------------------------------------------------------


def _read_diagram(page: str) -> tuple[re.Match[str], _Diagram]:
    """Return the statement match and the nodes and edges of the page's diagram."""
    statement = _single(_STATEMENT, page, "diagram statement")
    try:
        svg = json.loads(statement.group(1))
    except ValueError as error:
        msg = "embed_lane_diagram: diagram literal is not a JSON string"
        raise ValueError(msg) from error
    try:
        # The page is the caller's own file; the standard parser resolves no external entities.
        root = ET.fromstring(svg)  # noqa: S314
    except ET.ParseError as error:
        msg = f"embed_lane_diagram: diagram literal is not well-formed XML ({error})"
        raise ValueError(msg) from error
    labels: dict[str, str] = {}
    edges: list[tuple[str, str]] = []
    for group in root.iter():
        classes = (group.get("class") or "").split()
        kind = next((name for name in ("node", "edge") if name in classes), None)
        if kind is None or _local(group.tag) != "g":
            continue
        ids = group.get("data-parts", "").split(" ")  # decoded by the parser, split like the page script splits it
        if not all(_ID.fullmatch(part) for part in ids):
            _refuse(f"{kind} group ids must start with a letter and hold only letters and digits, got {ids}")
        if kind == "node":
            texts = ("".join(element.itertext()) for element in group.iter() if _local(element.tag) == "text")
            label = " ".join(" ".join(texts).split())
            if len(ids) != 1 or not label:
                _refuse(f"node group needs exactly one id and a label, got ids {ids} and label {label!r}")
            if ids[0] in labels:
                _refuse(f"node {ids[0]!r} occurs twice in the diagram")
            labels[ids[0]] = label
        elif len(ids) != _EDGE_IDS or ids[0] == ids[1]:
            _refuse(f"edge group needs exactly two different ids, got {ids}")
        elif (ids[0], ids[1]) in edges:
            _refuse(f"edge {ids[0]} {ids[1]} occurs twice in the diagram")
        else:
            edges.append((ids[0], ids[1]))
    for source, target in edges:
        if source not in labels or target not in labels:
            _refuse(f"edge {source} {target} has an endpoint that is not a node of the diagram")
    return statement, _Diagram(labels, edges, root.get("aria-label"))


def _runtime_titles(page: str, labels: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    """Return the two titles the page script gives each renamed node."""
    body = _single(_TITLES, page, "runtime titles").group(1)
    if _TITLE_ENTRY.sub("", body).replace(",", "").strip():
        _refuse(f"runtime titles: entries must read <id>:<condition>?'<title>':'<title>', got {body[:80]!r}")
    titles = {node: (first, second) for node, first, second in _TITLE_ENTRY.findall(body)}
    unknown = sorted(set(titles) - set(labels))
    if unknown:
        _refuse(f"runtime titles rename nodes that are not in the diagram: {unknown}")
    return titles


def _check_lanes(lanes: Sequence[Mapping[str, Any]], state_module: str, nodes: Mapping[str, str]) -> list[_Lane]:
    """Validate the lane data and the state module against the diagram nodes and return the lanes in order."""
    if not _is_list(lanes) or not lanes:
        _refuse("lanes must be a non-empty list")
    if not _is_text(state_module):
        _refuse(f"state module must be a non-empty string, got {state_module!r}")
    keys: set[str] = set()
    lane_of: dict[str, str] = {}
    checked: list[_Lane] = []
    for lane in lanes:
        if not isinstance(lane, Mapping) or set(lane) != _LANE_KEYS:
            _refuse(f"a lane must be an object with exactly the keys {sorted(_LANE_KEYS)}, got {lane!r}")
        key, title, modules = lane["key"], lane["title"], lane["modules"]
        if not _is_text(key):
            _refuse(f"lane key must be a non-empty string, got {key!r}")
        if key in keys:
            _refuse(f"lane key {key!r} is used twice")
        keys.add(key)
        if not _is_text(title):
            _refuse(f"lane {key!r} needs a non-empty title, got {title!r}")
        if lane["signal"] not in _SIGNALS:
            _refuse(f"lane {key!r} has an unknown signal {lane['signal']!r}, expected one of {_SIGNALS}")
        if not _is_list(modules) or not modules or not all(_is_text(m) for m in modules):
            _refuse(f"lane {key!r} needs a non-empty list of module ids, got {modules!r}")
        for module in modules:
            if module in lane_of:
                _refuse(f"module {module!r} is in lanes {lane_of[module]!r} and {key!r}")
            lane_of[module] = key
        checked.append(_Lane(title, lane["signal"], tuple(modules)))
    if state_module in lane_of:
        _refuse(f"state module {state_module!r} is in lane {lane_of[state_module]!r}")
    if state_module not in nodes:
        _refuse(f"state module {state_module!r} is not a diagram node")
    unknown = [m for m in lane_of if m not in nodes]
    if unknown:
        _refuse(f"lane module {unknown[0]!r} is not a diagram node (all: {unknown})")
    missing = [n for n in nodes if n != state_module and n not in lane_of]
    if missing:
        _refuse(f"diagram nodes in no lane: {missing}")
    return checked


# --- layout ----------------------------------------------------------------------------------------------------


def _wrap(text: str, limit: int) -> list[str]:
    """Greedy word wrap; a word longer than the limit stays whole."""
    lines, current = [], ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > limit:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    return [*lines, current]


def _rows(inner: list[str], edges: list[tuple[str, str]]) -> dict[str, int]:
    """Longest-path rows; a node without predecessor is pulled down to just above its first consumer."""
    preds: dict[str, list[str]] = defaultdict(list)
    succs: dict[str, list[str]] = defaultdict(list)
    for source, target in edges:
        if source != _S_IN and target != _S_OUT:
            preds[target].append(source)
            succs[source].append(target)
    waiting = {n: len(preds[n]) for n in inner}
    queue = deque(n for n in inner if not waiting[n])
    rows: dict[str, int] = {}
    while queue:
        node = queue.popleft()
        rows[node] = 1 + max((rows[p] for p in preds[node]), default=-1)
        for target in succs[node]:
            waiting[target] -= 1
            if not waiting[target]:
                queue.append(target)
    if len(rows) != len(inner):
        _refuse(f"the diagram edges contain a cycle through {[n for n in inner if n not in rows]}")
    for node in inner:
        if not preds[node] and succs[node]:
            rows[node] = max(rows[node], min(rows[t] for t in succs[node]) - 1)
    return {n: rows[n] for n in inner}


def _spread(edges: list[tuple[str, str]], box: Mapping[str, _Box], end: int) -> dict[int, float]:
    """Return the x of each edge's port on its node at `end` (0 source, 1 target): spread over the width by the other end's x."""

    def centre(node: str) -> float:
        return box[node][0] + box[node][2] / 2

    other_x = {k: centre(e[1 - end] if e[1 - end] in box else e[end]) for k, e in enumerate(edges) if e[end] in box}
    by_node: dict[str, list[int]] = defaultdict(list)
    for k in other_x:
        by_node[edges[k][end]].append(k)
    ports: dict[int, float] = {}
    for node, ks in by_node.items():
        ks.sort(key=other_x.__getitem__)
        for j, k in enumerate(ks):
            ports[k] = box[node][0] + box[node][2] * (j + 1) / (len(ks) + 1)
    return ports


@dataclass(slots=True)
class _Grid:
    """Geometry of the lane grid and the router that keeps track of the horizontal and vertical tracks it handed out."""

    lane_of: dict[str, int]
    rows: dict[str, int]
    box: dict[str, _Box]
    col_x0: list[int]
    n_sub: list[int]
    grid_top: int
    bottom_lanes: int
    bar_out_y: int
    gap_tracks: dict[int, int] = field(default_factory=lambda: defaultdict(int))
    gutter_tracks: dict[float, int] = field(default_factory=lambda: defaultdict(int))

    def gap_y(self, row: int) -> float:
        """Return y of the next free horizontal track in the gap above `row` (past the last row: above the bottom bar)."""
        base = self.grid_top + row * _ROW_H - 18 if row <= max(self.rows.values()) else self.bottom_lanes + 4
        offset = _TRACK * self.gap_tracks[row]
        self.gap_tracks[row] += 1
        return base + offset

    def gutter_x(self, lane: int, *, left: bool) -> float:
        """Return x of the next free vertical track in the gutter left or right of `lane`."""
        if left:
            base = self.col_x0[lane] - _GUTTER / 2 if lane > 0 else self.col_x0[lane] - 3
        else:
            base = self.col_x0[lane] + self.n_sub[lane] * _COL_W + _GUTTER / 2
        offset = _TRACK * self.gutter_tracks[base]
        self.gutter_tracks[base] += 1
        return base + offset if left else base - offset

    def column_free(self, x: float, y1: float, y2: float, skip: set[str]) -> bool:
        """Tell whether the vertical segment at x between y1 and y2 crosses no node box except those skipped."""
        return not any(bx - 2 <= x <= bx + bw + 2 and by < y2 and by + bh > y1 for n, (bx, by, bw, bh) in self.box.items() if n not in skip)

    def route(self, source: str, target: str, source_x: float, target_x: float) -> list[tuple[float, float]]:
        """Return the points of the orthogonal route from the source port to the target port."""
        top = _PAD + _BAR_H
        if source == _S_IN:
            end_y = self.box[target][1]
            if self.column_free(target_x, top, end_y, {target}):
                return [(target_x, top), (target_x, end_y)]
            gutter, gap = self.gutter_x(self.lane_of[target], left=True), self.gap_y(self.rows[target])
            return [(gutter, top), (gutter, gap), (target_x, gap), (target_x, end_y)]
        start_y = self.box[source][1] + self.box[source][3]
        if target == _S_OUT:
            if self.column_free(source_x, start_y, self.bar_out_y, {source}):
                return [(source_x, start_y), (source_x, self.bar_out_y)]
            gap, gutter = self.gap_y(self.rows[source] + 1), self.gutter_x(self.lane_of[source], left=False)
            return [(source_x, start_y), (source_x, gap), (gutter, gap), (gutter, self.bar_out_y)]
        end_y = self.box[target][1]
        free = self.column_free(source_x, start_y, end_y, {source, target}) and self.column_free(target_x, start_y, end_y, {source, target})
        if self.rows[target] == self.rows[source] + 1 or free:
            gap = self.gap_y(self.rows[target])  # reserved even when the edge runs straight
            if round(source_x, 1) == round(target_x, 1):  # straight only when the drawn ends share their x
                return [(source_x, start_y), (target_x, end_y)]
            return [(source_x, start_y), (source_x, gap), (target_x, gap), (target_x, end_y)]
        first_gap = self.gap_y(self.rows[source] + 1)
        gutter = self.gutter_x(self.lane_of[target], left=self.lane_of[target] <= self.lane_of[source])
        gap = self.gap_y(self.rows[target])
        return [(source_x, start_y), (source_x, first_gap), (gutter, first_gap), (gutter, gap), (target_x, gap), (target_x, end_y)]


def _enters(a: tuple[float, float], b: tuple[float, float], box: _Box) -> bool:
    """Tell whether the axis-aligned segment from a to b reaches into the open interior of the box; touching is fine."""
    x, y, w, h = box
    return min(a[0], b[0]) < x + w and max(a[0], b[0]) > x and min(a[1], b[1]) < y + h and max(a[1], b[1]) > y


def _check_route(parts: str, points: list[tuple[float, float]], boxes: list[_Box], size: tuple[int, int], bar_xs: list[float]) -> None:
    """Refuse a drawn route that bends diagonally, leaves the diagram, misses its state bar or reaches into a node box.

    `boxes` are the boxes as drawn, the state bars included; an edge only touches its own boxes at its ends.
    `bar_xs` are the x of the route's ends at a state bar, which spans the width inside the pad.
    """
    width, height = size
    segments = list(pairwise(points))
    problems = {
        "a diagonal segment": any(a[0] != b[0] and a[1] != b[1] for a, b in segments),
        "a point outside the diagram": not all(0 <= x <= width and 0 <= y <= height for x, y in points),
        "an end outside its state bar": not all(_PAD <= x <= width - _PAD for x in bar_xs),
        "a segment through a node box": any(_enters(a, b, box) for a, b in segments for box in boxes),
    }
    found = [problem for problem, failed in problems.items() if failed]
    if found:
        _refuse(f"edge {parts} cannot be routed: {', '.join(found)} in {points}")


def _layout(
    lanes: list[_Lane], state_module: str, labels: Mapping[str, str], renamed: Mapping[str, tuple[str, str]], edges: list[tuple[str, str]]
) -> dict[str, Any]:
    """Return width, height, lane frames, nodes (with the two state bars) and routed edges of the lane diagram."""
    lane_of = {m: i for i, lane in enumerate(lanes) for m in lane.modules}
    rows = _rows(list(lane_of), edges)
    sub_of: dict[str, int] = {}
    n_sub: list[int] = []
    for lane in lanes:
        used: dict[int, set[int]] = defaultdict(set)
        for module in sorted(lane.modules, key=rows.__getitem__):  # stable: equal rows keep the lane's order
            sub_of[module] = next(k for k in range(len(lane.modules)) if k not in used[rows[module]])
            used[rows[module]].add(sub_of[module])
        n_sub.append(1 + max(sub_of[m] for m in lane.modules))
    col_x0: list[int] = []
    x = _PAD
    for i, count in enumerate(n_sub):
        col_x0.append(x)
        x += count * _COL_W + (_GUTTER if i < len(lanes) - 1 else 0)
    width = x + _PAD
    lane_top = _PAD + _BAR_H + _BAR_GAP
    grid_top = lane_top + _TITLE_H
    bottom_lanes = grid_top + (max(rows.values()) + 1) * _ROW_H
    bar_out_y = bottom_lanes + _BAR_GAP
    height = bar_out_y + _BAR_H + _PAD

    nodes: list[dict[str, Any]] = []
    box: dict[str, _Box] = {}
    for module, i in lane_of.items():
        titles: tuple[str, ...] = renamed.get(module, (labels[module],))
        lines = _wrap(max(titles, key=len), _WRAP)  # a renamed node shows its longer title until the page script runs
        needed = max(len(_wrap(title, _WRAP)) for title in titles)
        if needed > _MAX_LINES:
            _refuse(f"node {module!r}: label or runtime title needs more than {_MAX_LINES} lines of {_WRAP} characters: {titles}")
        lines += [""] * (needed - len(lines))  # a one-line title in a two-line box, as the page script writes it
        node_h = _NODE_H1 if needed == 1 else _NODE_H2
        centre_x = col_x0[i] + sub_of[module] * _COL_W + _COL_W / 2
        centre_y = grid_top + rows[module] * _ROW_H + _ROW_H / 2 - 6
        box[module] = (centre_x - _NODE_W / 2, centre_y - node_h / 2, _NODE_W, node_h)
        nodes.append({"x": box[module][0], "y": box[module][1], "w": _NODE_W, "h": node_h, "lines": lines, "parts": module, "cls": ""})
    bar = {"x": _PAD, "w": width - 2 * _PAD, "h": _BAR_H, "parts": state_module, "cls": "stateNode"}
    nodes.append({**bar, "y": _PAD, "lines": [f"{labels[state_module]} t"]})
    nodes.append({**bar, "y": bar_out_y, "lines": [f"{labels[state_module]} t+Δt"]})
    clusters = [
        {
            "x": col_x0[i] - 3,
            "y": lane_top,
            "w": n_sub[i] * _COL_W + 6,
            "h": bottom_lanes - lane_top + 4,
            "label": lane.title,
            "family": lane.signal,
            "members": list(lane.modules),
        }
        for i, lane in enumerate(lanes)
    ]

    ports_out, ports_in = _spread(edges, box, 0), _spread(edges, box, 1)
    grid = _Grid(lane_of, rows, box, col_x0, n_sub, grid_top, bottom_lanes, bar_out_y)
    signal_of = {m: lanes[i].signal for m, i in lane_of.items()}
    name = {_S_IN: state_module, _S_OUT: state_module}
    boxes = [(node["x"], node["y"], node["w"], node["h"]) for node in nodes]
    routed = []
    for k, (source, target) in enumerate(edges):
        points = [(round(a, 1), round(b, 1)) for a, b in grid.route(source, target, ports_out.get(k, 0.0), ports_in.get(k, 0.0))]
        parts = f"{name.get(source, source)} {name.get(target, target)}"
        _check_route(parts, points, boxes, (width, height), [x for (x, _y), end in ((points[0], source), (points[-1], target)) if end in name])
        routed.append({"points": [list(point) for point in points], "family": "state" if source == _S_IN else signal_of[source], "parts": parts})
    return {"width": width, "height": height, "clusters": clusters, "nodes": nodes, "edges": routed}


def _state_inputs(state_inputs: Sequence[str], inner: list[str], edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return the edges from the top state bar to the modules the data names as fed by the state at t."""
    if not _is_list(state_inputs):
        _refuse(f"state_inputs must be a list of module ids, got {state_inputs!r}")
    for module in state_inputs:
        if module not in inner:
            _refuse(f"state input {module!r} is not a lane module")
        if state_inputs.count(module) > 1:
            _refuse(f"state input {module!r} is listed twice")
        if (_S_IN, module) in edges:
            _refuse(f"state input {module!r} already has an edge from the state")
    return [(_S_IN, module) for module in state_inputs]


# --- rendering -------------------------------------------------------------------------------------------------


def _tspans(lines: Sequence[str], x: float) -> str:
    # A one-line title in a two-line box sits half a line lower above an empty second line, as the page script places it.
    first_dy = "7.5" if len(lines) == _MAX_LINES and not lines[-1] else "0"
    return "".join(f'<tspan x="{x:.1f}" dy="{first_dy if i == 0 else 15}">{escape(line)}</tspan>' for i, line in enumerate(lines))


def _render(layout: Mapping[str, Any], aria_label: str | None) -> str:
    """Return the SVG text of the lane diagram."""
    width, height = int(layout["width"]), int(layout["height"])
    aria = f' aria-label="{escape(aria_label)}"' if aria_label is not None else ""
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="builtGrouped" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'style="max-width:{width}px;min-width:{int(width * 0.75)}px" role="img"{aria}>',
        "<defs>"
        + "".join(
            f'<marker id="ba-{signal}" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
            f'<path d="M0 0L10 5L0 10z" style="fill:{colour}"/></marker>'
            for signal, colour in _COLOUR.items()
        )
        + "</defs>",
    ]
    for cluster in layout["clusters"]:
        colour = _COLOUR[cluster["family"]]
        limit = max(_LANE_TITLE_MIN_CHARS, int(cluster["w"] / _LANE_TITLE_CHAR_W))
        lines = _wrap(cluster["label"], limit)
        if len(lines) > _MAX_LINES:
            _refuse(f"lane title {cluster['label']!r} needs more than {_MAX_LINES} lines of {limit} characters")
        tspans = _tspans(lines, cluster["x"] + 10)
        out.append(
            f'<g class="cluster" data-members="{escape(" ".join(cluster["members"]))}">'
            f'<rect x="{cluster["x"]:.1f}" y="{cluster["y"]:.1f}" width="{cluster["w"]:.1f}" height="{cluster["h"]:.1f}" rx="10" '
            f'style="fill:color-mix(in srgb,{colour} 7%,transparent);stroke:{colour};stroke-width:1.3"/>'
            f'<text y="{cluster["y"] + 18:.1f}" font-size="12.5" font-weight="650" style="fill:{colour}">{tspans}</text></g>'
        )
    for edge in layout["edges"]:
        path = "M" + " L".join(f"{x} {y}" for x, y in edge["points"])
        out.append(
            f'<g class="edge" data-parts="{escape(edge["parts"])}"><path d="{path}" '
            f'style="fill:none;stroke:{_COLOUR[edge["family"]]};stroke-width:1.5;stroke-linejoin:round" marker-end="url(#ba-{edge["family"]})"/></g>'
        )
    for node in layout["nodes"]:
        lines = node["lines"]
        text_y = node["y"] + node["h"] / 2 + 4.5 - (len(lines) - 1) * 7.5
        tspans = _tspans(lines, node["x"] + node["w"] / 2)
        out.append(
            f'<g class="{("node " + node["cls"]).strip()}" data-parts="{escape(node["parts"])}">'
            f'<rect x="{node["x"]:.1f}" y="{node["y"]:.1f}" width="{node["w"]:.1f}" height="{node["h"]:.1f}" rx="7"/>'
            f'<text y="{text_y:.1f}" text-anchor="middle" font-size="12.5">{tspans}</text></g>'
        )
    out.append("</svg>")
    return "".join(out)


# --- public API ------------------------------------------------------------------------------------------------


def embed_lane_diagram(html: str, lanes: Sequence[Mapping[str, Any]], state_module: str, state_inputs: Sequence[str]) -> str:
    """Return the page with its lower architecture diagram replaced by the lane diagram.

    Parameters
    ----------
    html : str
        Text of a legacy literature-network page whose lane diagram has not been embedded before.
    lanes : Sequence[Mapping[str, Any]]
        Non-empty list of lanes, each an object with exactly the keys ``key`` (non-empty and unique), ``title``
        (non-empty), ``signal`` (``state``, ``heat``, ``space``, ``time`` or ``correction``) and ``modules``
        (non-empty list of module ids; no module is in two lanes).
    state_module : str
        Id of the diagram node that is the grain state; it is in no lane, the runtime titles do not rename it,
        and it is drawn as the two state bars.
    state_inputs : Sequence[str]
        Lane modules that read the state at t beyond the diagram's own edges, none listed twice or already fed by
        the state in the diagram; each gets an edge from the top bar.

    Returns
    -------
    str
        The revised page text.

    Raises
    ------
    ValueError
        The lane data, the state module or the state inputs are malformed or disagree with the diagram; the
        diagram literal is not a JSON string of well-formed XML, or it holds a malformed group, an id that is not
        a letter followed by letters and digits, a repeated edge, an edge to an unknown node or a cycle; the
        runtime titles rename the state module; a node label, runtime title or lane title needs more than two
        lines; an edge cannot be routed axis-aligned, inside the diagram and its state bars and clear of every
        node box; or the page is already embedded or lacks an anchor (or has it more than once).

    Notes
    -----
    The state bars read ``<label of the state node> t`` and ``<label> t+Δt``. A node the page script renames
    at runtime shows the longer of its two titles and is sized for whichever of them wraps to more lines; a
    one-line title in a two-line box is drawn as the page script draws it (half a line lower, second line empty).

    """
    if _EMBEDDED_MARKER in html:
        _refuse(f"the page is already embedded (it contains {_EMBEDDED_MARKER!r})")
    statement, diagram = _read_diagram(html)
    checked = _check_lanes(lanes, state_module, diagram.labels)
    renamed = _runtime_titles(html, diagram.labels)
    if state_module in renamed:
        _refuse(f"state module {state_module!r} is renamed by the runtime titles, which would overwrite a state bar's caption")
    edges = [(_S_IN if s == state_module else s, _S_OUT if t == state_module else t) for s, t in diagram.edges]
    edges += _state_inputs(state_inputs, [m for lane in checked for m in lane.modules], edges)
    new_svg = _render(_layout(checked, state_module, diagram.labels, renamed, edges), diagram.aria_label)
    page = html[: statement.start(1)] + script_json(new_svg, sort_keys=False) + html[statement.end(1) :]
    page = _patch(page, _VISIBILITY, lambda m: _GHOST_VISIBILITY.replace("__CONDITION__", m.group(1)), "visibility statement")
    page = _patch(page, _LABEL_STATEMENT, lambda _m: _LABEL_PATCH, "runtime label statement")
    page = _patch(page, _LANE_ANCHOR, lambda m: _LANE_GHOST + m.group(0), "lane ghosting anchor")
    return _patch(page, _HEAD, lambda m: _STYLE + m.group(0), "head end tag")
