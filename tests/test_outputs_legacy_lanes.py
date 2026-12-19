"""Tests of the lane diagram embedded into a legacy literature-network page, on a synthetic page.

Responsibilities:
  - Check the lane layout through the embedded SVG: lane frames hold their modules, rows follow the edge
    direction, sources sit just above their first consumer, the state bars span the width and carry the state
    label, a node with a long runtime title gets the two-line height, and a one-line title in a two-line box
    is placed the way the page script places it
  - Check that every edge occurs once, carries the ids of its endpoints and the colour of its source lane, runs
    orthogonally from the border of its source box (or the top bar) to the border of its target box (or the
    bottom bar) and stays clear of every box, also on the gutter route a blocked state input forces
  - Check that diagram groups are read whatever their attribute order and extra classes, that the accessibility
    label is carried over escaped, that the four page patches and the style land once and in place, that a lane
    title can neither close the script element nor open a comment, that the output is deterministic, leaves its
    inputs unchanged and keeps the page script syntactically valid
  - Check one refusal per contract branch: lane data, state module and inputs, the diagram literal, groups, ids
    and repeated edges, cycles, a renamed state module, captions beyond two lines, an unroutable layout,
    anchors and a page already embedded

Design principles:
  - One small page string with the anchors of the legacy engine; assertions parse the embedded SVG instead of
    comparing substrings of the whole page
  - The engine's anchor texts are pinned here independently of the module's constants

This module does NOT:
  - Run the page in a browser, compare pixels or test the behaviour of the page script
"""

import copy
import itertools
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llm_literature_mapping.outputs import outputs_legacy_lanes as module

_NODE = Path("/usr/bin/node")
_NS = "{http://www.w3.org/2000/svg}"
_STATE = "S"
_PAD, _BAR_H = 6, 32  # geometry the layout documents: bar inset and height
# The legacy engine's anchor texts, pinned here independently of the module's constants.
_STATEMENT_START = "overview.lastElementChild.innerHTML="
_TITLES_STATEMENT = "const titles={A2:archStageChoiceHas('A2-1')?'Mixer with long buffer name':'Mixer'};"
_VISIBILITY_STATEMENT = "part.style.visibility=ids.every(archStageHas)?'visible':'hidden';"
_LABEL_STATEMENT = (
    "if(text){text.textContent=label;text.setAttribute('textLength',id==='A2'?'77':'72');text.setAttribute('lengthAdjust','spacingAndGlyphs');}"
)
_LANE_ANCHOR = "\n  if(matching&&!all){\n    content.innerHTML=archDetailRow"
_HEAD_END = "</head>"
_LABELS = {"S": "Grain state", "A1": "Source", "A2": "Mixer", "C1": "Check", "B1": "Store", "B2": "Output", "D1": "Clock"}
_FLOW = [("A1", "A2"), ("A2", "B2"), ("B1", "B2"), ("A1", "C1"), ("C1", "S"), ("S", "B1"), ("D1", "B2")]
_LANES: list[dict[str, Any]] = [
    {"key": "a", "title": "Lane A", "signal": "heat", "modules": ["A1", "A2", "C1"]},
    {"key": "b", "title": "Lane B", "signal": "space", "modules": ["B1", "B2"]},
    {"key": "c", "title": "Lane C", "signal": "time", "modules": ["D1"]},
]
# Edge colour: the signal of the source's lane; edges leaving the top state bar use the state signal.
_EDGE_SIGNALS = {
    "A1 A2": "heat",
    "A2 B2": "heat",
    "B1 B2": "space",
    "A1 C1": "heat",
    "C1 S": "heat",
    "S B1": "state",
    "D1 B2": "time",
    "S A1": "state",
    "S B2": "state",
}
# The state at t also feeds A1 and B2, beyond the diagram's own edge to B1; B1 blocks B2 from above, so the
# edge into B2 has to run down the gutter between lanes A and B.
_STATE_INPUTS = ["A1", "B2"]


def _group(kind: str, parts: str, body: str) -> str:
    return f'<g class="{kind}" data-parts="{parts}">\n{body}</g>\n'


def _svg(extra: str = "", *, nodes: dict[str, str] | None = None) -> str:
    node_text = "".join(
        _group("node", i, f'<path d="M0,0"/>\n<text text-anchor="middle" x="1" y="2">{t}</text>\n') for i, t in (nodes or _LABELS).items()
    )
    edge_text = "".join(_group("edge", f"{a} {b}", '<path d="M0,0"/>\n<polygon points="0,0"/>\n') for a, b in _FLOW)
    head = '<svg xmlns="http://www.w3.org/2000/svg" aria-label="Test flow" viewBox="0 0 9 9">\n<g class="graph">\n'
    return f"{head}{node_text}{edge_text}{extra}</g>\n</svg>"


def _page(svg: str | None = None) -> str:
    statement = f"{_STATEMENT_START}{json.dumps(_svg() if svg is None else svg)};"
    return (
        "<html><head><title>t</title></head><body><script>\n"
        "function render(overview,matching,all,content,archStageHas,archStageChoiceHas,archDetailRow){\n"
        f"  {statement}\n  {_TITLES_STATEMENT}\n"
        "  for(const [id,label] of Object.entries(titles)){const text=overview.querySelector('.node[data-parts=\"'+id+'\"] text');"
        f"{_LABEL_STATEMENT}}}\n"
        "  for(const part of overview.querySelectorAll('[data-parts]')){\n"
        f"   const ids=part.dataset.parts.split(' ');{_VISIBILITY_STATEMENT}\n"
        f"  }}{_LANE_ANCHOR}(1);\n  }}\n}}\n</script></body></html>"
    )


_PAGE = _page()
_STATEMENT = f"{_STATEMENT_START}{json.dumps(_svg())};"


def _embed(page: str = _PAGE, lanes: list[dict[str, Any]] | None = None, state: str = _STATE, inputs: list[str] | None = None) -> str:
    return module.embed_lane_diagram(page, _LANES if lanes is None else lanes, state, _STATE_INPUTS if inputs is None else inputs)


def _root(page: str) -> ET.Element:
    literal = re.search(r'overview\.lastElementChild\.innerHTML=("(?:[^"\\]|\\.)*");', page)
    assert literal is not None
    return ET.fromstring(json.loads(literal.group(1)))  # noqa: S314 (the string comes from this test's own page)


_Box = tuple[float, float, float, float]


def _box(group: ET.Element) -> _Box:
    rect = group.find(f"{_NS}rect")
    assert rect is not None
    x, y, width, height = (float(rect.get(name, "nan")) for name in ("x", "y", "width", "height"))
    return x, y, width, height


def _groups(root: ET.Element) -> tuple[dict[str, ET.Element], list[ET.Element], dict[str, ET.Element], list[ET.Element]]:
    """Return the module nodes by id, the two state bars (top first), the lane frames by members and the edges."""
    every = list(root.iter(f"{_NS}g"))
    nodes = {g.get("data-parts", ""): g for g in every if g.get("class") == "node"}
    bars = [g for g in every if g.get("class") == "node stateNode"]
    frames = {g.get("data-members", ""): g for g in every if g.get("class") == "cluster"}
    return nodes, sorted(bars, key=lambda g: _box(g)[1]), frames, [g for g in every if g.get("class") == "edge"]


def _tspans(group: ET.Element) -> list[str]:
    return ["".join(t.itertext()) for t in group.iter(f"{_NS}tspan")]


def _inside(inner: _Box, outer: _Box) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[0] + inner[2] <= outer[0] + outer[2] and inner[1] + inner[3] <= outer[1] + outer[3]


def _enters(a: tuple[float, float], b: tuple[float, float], box: _Box) -> bool:
    """Tell whether the axis-aligned segment from a to b reaches into the open interior of the box; touching is fine."""
    x, y, width, height = box
    return min(a[0], b[0]) < x + width and max(a[0], b[0]) > x and min(a[1], b[1]) < y + height and max(a[1], b[1]) > y


def test_lane_frames_hold_their_modules_in_lane_order() -> None:
    nodes, _bars, frames, _edges = _groups(_root(_embed()))
    assert list(frames) == [" ".join(lane["modules"]) for lane in _LANES]
    for members, frame in frames.items():
        assert all(_inside(_box(nodes[m]), _box(frame)) for m in members.split())
    assert [_tspans(frame) for frame in frames.values()] == [["Lane A"], ["Lane B"], ["Lane C"]]
    lefts = [_box(frame)[0] for frame in frames.values()]
    assert lefts == sorted(lefts)
    assert _box(frames["A1 A2 C1"])[2] > _box(frames["B1 B2"])[2]  # A2 and C1 share a row, so lane A gets a second sub-column


def test_rows_follow_the_edges_and_sources_sit_just_above_their_consumer() -> None:
    nodes, _bars, _frames, _edges = _groups(_root(_embed()))
    box = {m: _box(g) for m, g in nodes.items()}
    for source, target in (edge for edge in _FLOW if _STATE not in edge):
        assert box[source][1] + box[source][3] <= box[target][1]
    centre = {m: b[1] + b[3] / 2 for m, b in box.items()}
    assert centre["A2"] == centre["C1"] == centre["B1"] == centre["D1"]  # B1 and D1 have no producer: just above B2
    assert centre["A1"] < centre["A2"] < centre["B2"]
    assert box["A2"][0] + box["A2"][2] <= box["C1"][0]  # same row, same lane: side by side


def test_state_bars_span_the_width_and_carry_the_state_label() -> None:
    root = _root(_embed())
    _nodes, bars, frames, _edges = _groups(root)
    top, bottom = (_box(bar) for bar in bars)
    width = float(root.get("width", "nan"))
    assert (top[0], top[2], bottom[0], bottom[2]) == (_PAD, width - 2 * _PAD, _PAD, width - 2 * _PAD)
    assert [_tspans(bar) for bar in bars] == [["Grain state t"], ["Grain state t+Δt"]]
    assert all(top[1] + top[3] < _box(frame)[1] and _box(frame)[1] + _box(frame)[3] < bottom[1] for frame in frames.values())
    assert {bar.get("data-parts") for bar in bars} == {_STATE}


def test_a_node_with_a_long_runtime_title_gets_two_lines() -> None:
    nodes, _bars, _frames, _edges = _groups(_root(_embed()))
    assert _tspans(nodes["A2"]) == ["Mixer with long", "buffer name"]  # sized for the longer of 'Mixer' and the long title
    assert _box(nodes["A2"])[3] > _box(nodes["A1"])[3]
    assert _tspans(nodes["A1"]) == ["Source"]
    assert _tspans(nodes["B2"]) == ["Output"]


def test_a_one_line_title_in_a_two_line_box_sits_where_the_page_script_puts_it() -> None:
    titles = "const titles={A2:archStageChoiceHas('A2-1')?'ABCDEFGHIJKLMNOPQRSTUVWXY':'One two three four five'};"
    nodes, _bars, _frames, _edges = _groups(_root(_embed(_PAGE.replace(_TITLES_STATEMENT, titles))))
    spans = [("".join(span.itertext()), span.get("dy")) for span in nodes["A2"].iter(f"{_NS}tspan")]
    assert spans == [("ABCDEFGHIJKLMNOPQRSTUVWXY", "7.5"), ("", "15")]  # the longer title fits one line, the shorter needs two
    assert _box(nodes["A2"])[3] > _box(nodes["A1"])[3]


def test_edges_carry_their_endpoints_the_source_colour_and_join_the_node_borders() -> None:
    nodes, bars, frames, edges = _groups(_root(_embed()))
    assert Counter(e.get("data-parts") for e in edges) == Counter(_EDGE_SIGNALS.keys())  # each once: the page's edges plus one per state input
    box = {m: _box(g) for m, g in nodes.items()}
    top, bottom = _box(bars[0]), _box(bars[1])
    routes: dict[str, list[tuple[float, float]]] = {}
    for edge in edges:
        parts = edge.get("data-parts", "")
        source, target = parts.split()
        path = edge.find(f"{_NS}path")
        assert path is not None
        assert f"var(--arch-signal-{_EDGE_SIGNALS[parts]})" in path.get("style", "")
        assert path.get("marker-end") == f"url(#ba-{_EDGE_SIGNALS[parts]})"
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.get("d", ""))]
        points = routes[parts] = list(zip(numbers[::2], numbers[1::2], strict=True))
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in itertools.pairwise(points))  # orthogonal
        start = top if source == _STATE else box[source]
        end = bottom if target == _STATE else box[target]
        assert (points[0][1], points[-1][1]) == (start[1] + start[3], end[1])  # from the bottom border to the top border
        assert start[0] <= points[0][0] <= start[0] + start[2]  # within the source box, or the top bar
        assert end[0] <= points[-1][0] <= end[0] + end[2]  # within the target box, or the bottom bar
        assert not any(_enters(a, b, other) for a, b in itertools.pairwise(points) for other in [*box.values(), top, bottom])
    lane_a, lane_b = _box(frames["A1 A2 C1"]), _box(frames["B1 B2"])
    assert lane_a[0] + lane_a[2] < routes["S B2"][0][0] < lane_b[0]  # the fixture forces a gutter route


def test_ports_that_round_apart_get_a_bend_instead_of_a_diagonal() -> None:
    grid = module._Grid({"A": 0, "B": 0}, {"A": 0, "B": 1}, {"A": (0, 0, 146, 30), "B": (0, 70, 146, 30)}, [6], [1], 0, 140, 166)
    points = grid.route("A", "B", 25.06, 24.98)  # 0.08 apart, but drawn at 25.1 and 25.0
    assert len(points) == 4
    assert all(round(a[0], 1) == round(b[0], 1) or a[1] == b[1] for a, b in itertools.pairwise(points))


def test_groups_are_read_whatever_their_attribute_order_and_extra_classes() -> None:
    svg = _svg().replace('<g class="edge" data-parts="A1 A2">', '<g data-parts="A1 A2" class="edge">')
    svg = svg.replace('<g class="node" data-parts="B1">', '<g data-parts="B1" class="node extra">')
    assert svg.count('<g data-parts="A1 A2" class="edge">') == svg.count('class="node extra"') == 1
    assert _embed(_page(svg)) == _embed()


def test_the_accessibility_label_is_decoded_and_carried_over_escaped() -> None:
    svg = _svg().replace('aria-label="Test flow"', "aria-label='A &amp; \"B\" &lt;c&gt;'")  # single quotes around double quotes
    assert _root(_embed(_page(svg))).get("aria-label") == 'A & "B" <c>'


def test_patches_land_once_and_in_place() -> None:
    output = _embed()
    assert _VISIBILITY_STATEMENT not in output
    assert output.count("{const on=(ids.every(archStageHas));part.classList.toggle('ghost',!on);") == 1
    assert "part.style.visibility=(on||part.classList.contains('node'))?'visible':'hidden';}" in output
    assert _LABEL_STATEMENT not in output
    assert output.count("lastIndexOf(' ',17)") == 1  # the same wrap width as the layout
    ghost = "classList.toggle('ghost',!c.dataset.members.split(' ')"
    assert output.count(ghost) == 1
    assert output.index(ghost) < output.index(_LANE_ANCHOR)
    assert output.count(_LANE_ANCHOR) == 1
    assert output.count('<style id="legacyLaneDiagram">') == 1
    assert output.index('<style id="legacyLaneDiagram">') < output.index(_HEAD_END)
    assert output.startswith(_PAGE.split(_HEAD_END)[0] + '<style id="legacyLaneDiagram">')
    assert output.endswith(_PAGE.rsplit("archDetailRow", 1)[1])  # nothing after the last anchor changed


def test_lane_titles_are_escaped_and_cannot_close_the_script() -> None:
    title = '</script><!-- "x" & y'
    output = _embed(lanes=_with_lane(0, title=title))
    assert (output.count("<script"), output.count("</script"), "<!--" in output) == (1, 1, False)  # only the page's own tags
    _nodes, _bars, frames, _edges = _groups(_root(output))
    assert _tspans(frames["A1 A2 C1"]) == [title]  # the SVG parses and carries the title as text


def test_embedding_is_deterministic_and_leaves_inputs_unchanged() -> None:
    lanes = copy.deepcopy(_LANES)
    assert _embed(lanes=lanes) == _embed()
    assert lanes == _LANES
    assert _embed(lanes=[dict(reversed(lane.items())) for lane in _LANES]) == _embed()


@pytest.mark.skipif(not _NODE.exists(), reason=f"{_NODE} is not installed")
def test_patched_page_script_is_syntactically_valid(tmp_path: Path) -> None:
    script = re.search(r"<script>(.*)</script>", _embed(), flags=re.DOTALL)
    assert script is not None
    source = tmp_path / "page.js"
    source.write_text(script.group(1), encoding="utf-8")
    subprocess.run([str(_NODE), "--check", str(source)], check=True, capture_output=True, text=True)  # noqa: S603


def _with_lane(index: int, **changes: Any) -> list[dict[str, Any]]:  # noqa: ANN401
    lanes = copy.deepcopy(_LANES)
    lanes[index].update(changes)
    return lanes


def _lanes_with_extra_module(module_id: str, lane: int = 2) -> list[dict[str, Any]]:
    lanes = copy.deepcopy(_LANES)
    lanes[lane]["modules"].append(module_id)
    return lanes


def _node_text(node_id: str, label: str) -> str:
    return _group("node", node_id, f'<text x="1" y="2">{label}</text>\n')


def _embed_fan_out(count: int) -> str:
    """Embed the page with `count` more edges from A1 into the row below, so their tracks overflow that row gap."""
    targets = [f"N{k}" for k in range(count)]
    extra = "".join(_node_text(target, target) + _group("edge", f"A1 {target}", "") for target in targets)
    return _embed(_page(_svg(extra)), lanes=_with_lane(2, modules=["D1", *targets]))


@pytest.mark.parametrize(
    ("call", "token"),
    [
        pytest.param(lambda: _embed(lanes=[]), "lanes must be a non-empty list", id="lanes-empty"),
        pytest.param(lambda: _embed(lanes=_with_lane(0, extra=1)), "exactly the keys", id="lane-extra-key"),
        pytest.param(lambda: _embed(lanes=_with_lane(0, key="")), "lane key must be a non-empty string", id="lane-key-empty"),
        pytest.param(lambda: _embed(lanes=_with_lane(1, key="a")), "lane key 'a' is used twice", id="lane-key-twice"),
        pytest.param(lambda: _embed(lanes=_with_lane(0, title="")), "lane 'a' needs a non-empty title", id="lane-title-empty"),
        pytest.param(lambda: _embed(lanes=_with_lane(0, signal="cold")), "unknown signal 'cold'", id="signal-unknown"),
        pytest.param(lambda: _embed(lanes=_with_lane(2, modules=[])), "needs a non-empty list of module ids", id="modules-empty"),
        pytest.param(lambda: _embed(lanes=_lanes_with_extra_module("A1")), "module 'A1' is in lanes 'a' and 'c'", id="module-in-two-lanes"),
        pytest.param(lambda: _embed(state=[]), r"state module must be a non-empty string, got \[\]", id="state-not-a-string"),  # type: ignore[arg-type]
        pytest.param(lambda: _embed(lanes=_lanes_with_extra_module("S")), "state module 'S' is in lane 'c'", id="state-in-lane"),
        pytest.param(lambda: _embed(state="Z9"), "state module 'Z9' is not a diagram node", id="state-not-a-node"),
        pytest.param(
            lambda: _embed(_PAGE.replace("{A2:", "{S:archStageChoiceHas('S-1')?'Grains':'Grain',A2:")),
            "state module 'S' is renamed by the runtime titles",
            id="state-renamed",
        ),
        pytest.param(lambda: _embed(lanes=_lanes_with_extra_module("Z9")), "lane module 'Z9' is not a diagram node", id="lane-module-unknown"),
        pytest.param(lambda: _embed(lanes=_LANES[:2]), r"diagram nodes in no lane: \['D1'\]", id="node-in-no-lane"),
        pytest.param(lambda: _embed(inputs=["S"]), "state input 'S' is not a lane module", id="state-input-unknown"),
        pytest.param(lambda: _embed(inputs=["A1", "A1"]), "state input 'A1' is listed twice", id="state-input-twice"),
        pytest.param(lambda: _embed(inputs=["B1"]), "state input 'B1' already has an edge from the state", id="state-input-drawn"),
        pytest.param(lambda: _embed(inputs="A1"), "list of module ids, got 'A1'", id="state-inputs-a-string"),  # type: ignore[arg-type]
        pytest.param(lambda: _embed(inputs=b""), "list of module ids, got b''", id="state-inputs-bytes"),  # type: ignore[arg-type]
        pytest.param(lambda: _embed(_page(_svg(nodes={**_LABELS, "E1": ""}))), r"got ids \['E1'\] and label ''", id="node-without-label"),
        pytest.param(lambda: _embed(_page(_svg().replace('data-parts="B1"', 'data-parts="B1 X"'))), r"got ids \['B1', 'X'\]", id="node-two-ids"),
        pytest.param(lambda: _embed(_page(_svg(_node_text("A1", "Again")))), "node 'A1' occurs twice", id="node-twice"),
        pytest.param(
            lambda: _embed(_page(_svg(nodes={**_LABELS, "A&#32;1": "Spaced"}))), r"start with a letter .* got \['A', '1'\]", id="id-decoded-space"
        ),
        pytest.param(
            lambda: _embed(_page(_svg(_group("edge", "A1 A2 B1", "")))), r"two different ids, got \['A1', 'A2', 'B1'\]", id="edge-three-ids"
        ),
        pytest.param(lambda: _embed(_page(_svg(_group("edge", "A1 A1", "")))), r"two different ids, got \['A1', 'A1'\]", id="edge-same-ids"),
        pytest.param(lambda: _embed(_page(_svg(_group("edge", "A1 A2", "")))), "edge A1 A2 occurs twice", id="edge-twice"),
        pytest.param(
            lambda: _embed(_page(_svg(_group("edge", "A1 Z9", "")))), "edge A1 Z9 has an endpoint that is not a node", id="edge-endpoint-unknown"
        ),
        pytest.param(lambda: _embed(_page(_svg(_group("edge", "A2 A1", "")))), "edges contain a cycle through", id="edge-cycle"),
        pytest.param(
            lambda: _embed(_page(_svg(nodes={**_LABELS, "B1": "one two three four five six seven eight"}))),
            "label or runtime title needs more than 2 lines",
            id="label-three-lines",
        ),
        pytest.param(
            lambda: _embed(lanes=_with_lane(2, title="alpha beta gamma delta epsilon zeta eta theta iota")),
            "lane title .* needs more than 2 lines",
            id="lane-title-three-lines",
        ),
        pytest.param(lambda: _embed_fan_out(8), "a segment through a node box", id="route-through-a-box"),
        pytest.param(lambda: _embed(_PAGE.replace(_STATEMENT, f'{_STATEMENT_START}"\\x";')), "not a JSON string", id="literal-not-json"),
        pytest.param(lambda: _embed(_PAGE.replace(_STATEMENT, f'{_STATEMENT_START}"<svg>";')), "not well-formed XML", id="literal-not-xml"),
        pytest.param(lambda: _embed(_PAGE.replace(_STATEMENT_START, "const other=")), r"diagram statement: .* found 0", id="statement-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_STATEMENT, _STATEMENT * 2)), r"diagram statement: .* found 2", id="statement-twice"),
        pytest.param(lambda: _embed(_PAGE.replace(_TITLES_STATEMENT, "")), r"runtime titles: .* found 0", id="titles-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_TITLES_STATEMENT, _TITLES_STATEMENT * 2)), r"runtime titles: .* found 2", id="titles-twice"),
        pytest.param(lambda: _embed(_PAGE.replace("'Mixer with", "42,'Mixer with")), "entries must read", id="titles-malformed"),
        pytest.param(lambda: _embed(_PAGE.replace("{A2:", "{Z9:")), "rename nodes that are not in the diagram", id="titles-unknown-node"),
        pytest.param(lambda: _embed(_PAGE.replace(_VISIBILITY_STATEMENT, "")), r"visibility statement: .* found 0", id="visibility-zero"),
        pytest.param(
            lambda: _embed(_PAGE.replace(_VISIBILITY_STATEMENT, _VISIBILITY_STATEMENT * 2)),
            r"visibility statement: .* found 2",
            id="visibility-twice",
        ),
        pytest.param(lambda: _embed(_PAGE.replace(_LABEL_STATEMENT, "")), r"runtime label statement: .* found 0", id="label-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_LABEL_STATEMENT, _LABEL_STATEMENT * 2)), r"runtime label statement: .* found 2", id="label-twice"),
        pytest.param(lambda: _embed(_PAGE.replace(_LANE_ANCHOR, "")), r"lane ghosting anchor: .* found 0", id="lane-anchor-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_HEAD_END, _HEAD_END * 2)), r"head end tag: .* found 2", id="head-twice"),
        pytest.param(lambda: _embed(_embed()), "already embedded", id="embedded-twice"),
    ],
)
def test_contract_violations_are_refused(call: Callable[[], str], token: str) -> None:
    with pytest.raises(ValueError, match=token):
        call()
