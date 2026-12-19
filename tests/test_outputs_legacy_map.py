"""Tests of the embedding of a map layout into a legacy literature-network page on a synthetic page.

Responsibilities:
  - Check that positions and ellipses are replaced, paths are embedded with points only and the edge type
    weights reach the page script as parsed JSON
  - Check that each insertion follows its anchor in the prototype's order and that embedded JSON can neither
    close the script element nor open an HTML comment
  - Check determinism, that the inputs stay unchanged and that the embedded script is syntactically valid
  - Check in Node that the compact view's ring order calls the page's orderPapers only for two map entities
  - Check one refusal per contract branch: weights, layout and atlas disagreement, malformed layout
    geometry, a non-strict or misshaped atlas, anchors found zero or twice, and a page already embedded

Design principles:
  - One small page string with the anchors of the legacy engine; assertions parse the embedded JSON instead of
    comparing substrings of the whole page

This module does NOT:
  - Run the page in a browser or test the page script beyond the ring order
"""

import copy
import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llm_literature_mapping.outputs import legacy_map
from llm_literature_mapping.outputs import outputs_legacy_map as module

_NODE = Path("/usr/bin/node")
# The legacy engine's anchor texts, pinned here independently of the module's constants.
_WIRE_ANCHOR = "if(signature===lastGeometry){scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));return false}"
_START_ANCHOR = "$('#localMode').onclick=toggleLocalMode;initDepthInput();$('#localCompact').onclick=toggleLocalCompact;"
_ATLAS = {
    "positions": {"a": [0, 0], "b": [1, 1]},
    "groups": {
        "g1": {"x": 0, "y": 0, "rx": 1, "ry": 1, "label": "Page caption one"},
        "g2": {"x": 5, "y": 5, "rx": 2, "ry": 2, "label": "Page caption two"},
    },
    "unrelated": "kept",
}
_ATLAS_BLOCK = f"const clusterAtlas={json.dumps(_ATLAS)};\nconst clusterCoordinates=new Map();\n"
_PAGE = f"<html><script>\n{_ATLAS_BLOCK}function wireGeometry(signature){{\n{_WIRE_ANCHOR}\n}}\n{_START_ANCHOR}\n</script></html>"
_WEIGHTS = {"task": 3, "cites": 1.0, "belongs": 2}
_LAYOUT: dict[str, Any] = {
    "positions": {"a": [10.5, 20.0], "b": [30.0, 40.5]},
    "regions": {
        "g1": {"x": 11.0, "y": 21.0, "rx": 7.0, "ry": 8.0, "label": "Layout caption one"},
        "g2": {"x": 31.0, "y": 41.0, "rx": 9.0, "ry": 6.0, "label": "Layout caption two"},
    },
    "paths": {"a|b": [[10.5, 20.0], [20.0, 30.0], [30.0, 40.5]]},
    "sha256": "0" * 64,
}


def _embed(page: str = _PAGE, layout: dict[str, Any] | None = None, weights: dict[str, float] | None = None) -> str:
    return legacy_map.embed_map_layout(page, _LAYOUT if layout is None else layout, _WEIGHTS if weights is None else weights)


def _json_after(text: str, prefix: str, suffix: str) -> Any:  # noqa: ANN401
    found = re.search(re.escape(prefix) + r"(\{.*?\})" + re.escape(suffix), text, flags=re.DOTALL)
    assert found is not None
    return json.loads(found.group(1))


def test_positions_and_ellipses_are_replaced() -> None:
    atlas = _json_after(_embed(), "const clusterAtlas=", ";\nconst bakedPaths=")
    assert atlas["positions"] == _LAYOUT["positions"]
    for key, region in _LAYOUT["regions"].items():
        assert {field: atlas["groups"][key][field] for field in ("x", "y", "rx", "ry")} == {field: region[field] for field in ("x", "y", "rx", "ry")}
    assert atlas["groups"]["g1"]["label"] == "Page caption one"
    assert atlas["unrelated"] == "kept"


def test_paths_are_embedded_with_points_only() -> None:
    assert _json_after(_embed(), "const bakedPaths=", ";\n") == {"a|b": {"points": _LAYOUT["paths"]["a|b"]}}


def test_edge_type_weights_replace_the_placeholder() -> None:
    output = _embed()
    assert _json_after(output, "const r2Weight=", ";") == _WEIGHTS
    assert module._WEIGHTS_PLACEHOLDER not in output


def test_insertions_follow_their_anchors_in_order() -> None:
    output = _embed()
    assert output.index("const clusterAtlas=") < output.index("function bakedWires(){") < output.index("const clusterCoordinates=")
    after_wire = output.split(_WIRE_ANCHOR, 1)[1]
    overview = "\n if(mapLayoutMode==='clusters'&&!S.localMode){const baked=bakedWires();"
    compact = "\n if(S.localMode&&S.localCompact){const r2=r2CompactWires();"
    assert after_wire.startswith(overview)
    assert after_wire.index(overview) < after_wire.index(compact) < after_wire.index("\n}")
    assert output.index("const r2Weight=") < output.index(_START_ANCHOR)


def test_embedded_json_cannot_close_the_script_or_open_a_comment() -> None:
    key = "<!--<script></script>"
    output = _embed(weights={key: 2})
    assert "<!--" not in output
    assert output.count("<script") == 1  # only the page's own tags
    assert output.count("</script") == 1
    assert _json_after(output, "const r2Weight=", ";") == {key: 2}  # '<' is a valid JSON escape


def test_embedding_is_deterministic_and_leaves_inputs_unchanged() -> None:
    layout, weights = copy.deepcopy(_LAYOUT), dict(reversed(_WEIGHTS.items()))
    assert _embed(layout=layout, weights=weights) == _embed()
    assert layout == _LAYOUT
    assert weights == dict(reversed(_WEIGHTS.items()))


@pytest.mark.skipif(not _NODE.exists(), reason=f"{_NODE} is not installed")
def test_embedded_script_is_syntactically_valid(tmp_path: Path) -> None:
    script = re.search(r"<script>(.*)</script>", _embed(), flags=re.DOTALL)
    assert script is not None
    source = tmp_path / "page.js"
    source.write_text(script.group(1), encoding="utf-8")
    subprocess.run([str(_NODE), "--check", str(source)], check=True, capture_output=True, text=True)  # noqa: S603


@pytest.mark.skipif(not _NODE.exists(), reason=f"{_NODE} is not installed")
def test_ring_order_calls_the_page_order_only_for_map_entities() -> None:
    script = Path(module.__file__).with_suffix(".js").read_text(encoding="utf-8")
    found = re.search(r"^function r2Order\(a,b\)\{\n.*?\n\}\n", script, flags=re.DOTALL | re.MULTILINE)
    assert found is not None
    # A legacy page's orderPapers may index papers directly and so throws for any other node, including one whose
    # id is an inherited property name; every rotation of the input must sort to the same ring.
    probe = (
        "const papers={w1:{year:2020},w2:{year:2021},r1:{year:0}},calls=[];\n"
        "function orderPapers(a,b){calls.push(a,b);return papers[b].year-papers[a].year}\n"
        f"{found.group(0)}"
        "const ids=['idea','w1','constructor','r1','alpha','w2'];\n"
        "const rings=ids.map((_,k)=>[...ids.slice(k),...ids.slice(0,k)].sort(r2Order).join(' '));\n"
        "console.log(JSON.stringify({rings:[...new Set(rings)],compared:[...new Set(calls)].sort()}));\n"
    )
    result = subprocess.run([str(_NODE), "-e", probe], check=True, capture_output=True, text=True)  # noqa: S603
    assert json.loads(result.stdout) == {"rings": ["w2 w1 r1 alpha constructor idea"], "compared": ["r1", "w1", "w2"]}


def _layout_without(section: str, key: str) -> dict[str, Any]:
    layout = copy.deepcopy(_LAYOUT)
    del layout[section][key]
    return layout


def _layout_with(section: str, key: str, value: object) -> dict[str, Any]:
    layout = copy.deepcopy(_LAYOUT)
    layout[section][key] = value
    return layout


def _layout_without_field(region: str, field: str) -> dict[str, Any]:
    layout = copy.deepcopy(_LAYOUT)
    del layout["regions"][region][field]
    return layout


@pytest.mark.parametrize(
    ("call", "token"),
    [
        pytest.param(lambda: _embed(weights={}), "must not be empty", id="weights-empty"),
        pytest.param(lambda: _embed(weights={"task": 10**400}), "must be a number in", id="weights-out-of-range"),
        pytest.param(lambda: _embed(layout=_layout_without("positions", "b")), "layout lacks positions", id="position-missing"),
        pytest.param(lambda: _embed(layout=_layout_with("positions", "c", [0.0, 0.0])), "nodes the atlas lacks", id="position-extra"),
        pytest.param(lambda: _embed(layout=_layout_with("positions", "a", [1.0])), r"positions\['a'\] must be \[x, y\]", id="position-shape"),
        pytest.param(lambda: _embed(layout=_layout_without_field("g1", "rx")), r"regions\['g1'\]\.rx must be a finite number", id="region-field"),
        pytest.param(lambda: _embed(layout=_layout_without("regions", "g2")), r"no layout region: \['g2'\]", id="region-missing"),
        pytest.param(lambda: _embed(layout=_layout_with("regions", "g3", _LAYOUT["regions"]["g1"])), r"no atlas group: \['g3'\]", id="group-missing"),
        pytest.param(lambda: _embed(_PAGE.replace('"kept"', "NaN")), "not a strict JSON object", id="atlas-not-strict-json"),
        pytest.param(lambda: _embed(_PAGE.replace('"groups": {', '"groups": {"g0": 1, ')), "lacks the objects", id="atlas-shape"),
        pytest.param(lambda: _embed(_PAGE.replace("const clusterAtlas=", "const other=")), r"clusterAtlas literal: .* found 0", id="atlas-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_ATLAS_BLOCK, _ATLAS_BLOCK * 2)), r"clusterAtlas literal: .* found 2", id="atlas-twice"),
        pytest.param(lambda: _embed(_PAGE.replace(_WIRE_ANCHOR, "")), r"wireGeometry anchor: .* found 0", id="wire-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_WIRE_ANCHOR, _WIRE_ANCHOR * 2)), r"wireGeometry anchor: .* found 2", id="wire-twice"),
        pytest.param(lambda: _embed(_PAGE.replace(_START_ANCHOR, "")), r"start-up anchor: .* found 0", id="start-zero"),
        pytest.param(lambda: _embed(_PAGE.replace(_START_ANCHOR, _START_ANCHOR * 2)), r"start-up anchor: .* found 2", id="start-twice"),
        pytest.param(lambda: _embed(_embed()), "already embedded", id="embedded-twice"),
    ],
)
def test_contract_violations_are_refused(call: Callable[[], str], token: str) -> None:
    with pytest.raises(ValueError, match=token):
        call()
