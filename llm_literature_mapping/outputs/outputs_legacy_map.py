"""Embed a computed map layout into the HTML of a legacy literature-network page.

Responsibilities:
  - Replace the node positions and cluster ellipses of the page's `clusterAtlas` literal with the layout
  - Embed the layout's paths as `bakedPaths`, the two `wireGeometry` branches and the page script, which
    adds label halos, edge strength by type weight, cluster captions outside the ellipses and the radial
    compact neighbour view
  - Fail closed when the layout and the page disagree or the page does not have the expected anchors
  - Serialise a value as strict, script-safe JSON for an inline script (`script_json`), shared by the legacy outputs

Design principles:
  - Pure text transformation: same page, layout and weights give the same text, and the inputs stay unchanged
  - Every anchor in the page must match exactly once, so a page is never embedded twice or half embedded
  - The page script (`outputs_legacy_map.js`) is an asset next to this module; only the edge type weights are
    substituted into it

This module does NOT:
  - Compute the layout, read or write the page file, or change anything of the page except the listed anchors
"""

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypeGuard

from llm_literature_mapping import layout

_FLOAT_MAX = sys.float_info.max  # larger integers would become Infinity in the page
_REGION_FIELDS = ("x", "y", "rx", "ry")
_ATLAS_PATTERN = re.compile(r"const clusterAtlas=(\{.*?\});\nconst clusterCoordinates=", flags=re.DOTALL)
_EMBEDDED_MARKER = "const bakedPaths="
_WIRE_ANCHOR = "if(signature===lastGeometry){scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));return false}"
_START_ANCHOR = "$('#localMode').onclick=toggleLocalMode;initDepthInput();$('#localCompact').onclick=toggleLocalCompact;"
_WEIGHTS_PLACEHOLDER = "__EDGE_TYPE_WEIGHTS__"
_PATHS_PLACEHOLDER = "__PATHS__"
# The overview uses baked paths while every node sits at its baked position; the compact view uses its own
# straight or bundled edges until a node is dragged. Either falls back to the page's router otherwise.
_WIRE_BRANCH = (
    "\n if(mapLayoutMode==='clusters'&&!S.localMode){const baked=bakedWires();"
    "if(baked){wireCache=baked;scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));lastGeometry=signature;return true}}"
    "\n if(S.localMode&&S.localCompact){const r2=r2CompactWires();"
    "if(r2){wireCache=r2;scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));lastGeometry=signature;return true}}"
)
_BAKED_JS = r"""
const bakedPaths=__PATHS__;
function bakedRoute(p,rev){
 const pts=rev?p.points.slice().reverse():p.points;
 const d=pts.map((x,i)=>(i?'L':'M')+x[0]+' '+x[1]).join(' ');
 const a=pts[0],b=pts[pts.length-1],m=pts[Math.floor(pts.length/2)];
 const angle=Math.atan2(b[1]-a[1],b[0]-a[0])*180/Math.PI;
 return {d,points:pts,label:{x:m[0],y:m[1],angle},mx:m[0],my:m[1],angle};
}
function bakedWires(){
 for(const n of scene.nodes){const q=clusterAtlas.positions[n.id];if(!q||Math.abs(q[0]-n.x)>.5||Math.abs(q[1]-n.y)>.5)return null}
 const cache=new Map();
 for(const e of scene.edges){
  const f=bakedPaths[e.a+'|'+e.b],r=f?null:bakedPaths[e.b+'|'+e.a];
  if(!f&&!r)return null;
  cache.set(e.id,bakedRoute(f||r,!f));
 }
 return cache;
}
"""


def _is_number(value: object, low: float, high: float) -> TypeGuard[int | float]:
    """Tell whether the value is a real number in [low, high]; bool is refused, and NaN fails both comparisons."""
    return isinstance(value, int | float) and not isinstance(value, bool) and low <= value <= high


def _geometry(value: object, where: str) -> float:
    if not _is_number(value, -_FLOAT_MAX, _FLOAT_MAX):
        msg = f"embed_map_layout: {where} must be a finite number, got {value!r}"
        raise ValueError(msg)
    return value


def _refuse_constant(name: str) -> None:
    msg = f"non-standard JSON constant {name}"
    raise ValueError(msg)


def script_json(value: object, *, sort_keys: bool) -> str:
    r"""Strict JSON for an inline <script>: every '<' is written as '<', so no value can close the element or open a comment."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":"), allow_nan=False)
    return text.replace("<", "\\u003c")  # '<' occurs only inside JSON strings, where the escape is valid


def _weights_json(edge_type_weights: Mapping[str, float]) -> str:
    if not edge_type_weights:
        msg = "embed_map_layout: edge_type_weights must not be empty"
        raise ValueError(msg)
    low, high = layout.graph.MIN_WEIGHT, layout.graph.MAX_WEIGHT
    for edge_type, weight in edge_type_weights.items():
        if not _is_number(weight, low, high):
            msg = f"embed_map_layout: edge_type_weights[{edge_type!r}] must be a number in [{low}, {high}] as for the layout, got {weight!r}"
            raise ValueError(msg)
    return script_json(dict(edge_type_weights), sort_keys=True)


def _replace_once(text: str, old: str, new: str, what: str) -> str:
    count = text.count(old)
    if count != 1:
        msg = f"embed_map_layout: {what}: expected exactly one match, found {count}"
        raise ValueError(msg)
    return text.replace(old, new)


def _retarget_atlas(atlas: dict[str, Any], layout_document: Mapping[str, Any]) -> None:
    """Replace the positions and ellipses of the parsed atlas in place (the atlas is private to the caller)."""
    positions, regions = layout_document["positions"], layout_document["regions"]
    missing = sorted(set(atlas["positions"]) - set(positions))
    if missing:
        msg = f"embed_map_layout: layout lacks positions for {len(missing)} atlas nodes, e.g. {missing[:5]}"
        raise ValueError(msg)
    extra = sorted(set(positions) - set(atlas["positions"]))
    if extra:
        msg = f"embed_map_layout: layout has {len(extra)} nodes the atlas lacks (a layout of another graph), e.g. {extra[:5]}"
        raise ValueError(msg)
    no_region = sorted(set(atlas["groups"]) - set(regions))
    no_group = sorted(set(regions) - set(atlas["groups"]))
    if no_region or no_group:
        msg = f"embed_map_layout: atlas groups with no layout region: {no_region}; layout regions with no atlas group: {no_group}"
        raise ValueError(msg)
    new_positions = {}
    for node_id in atlas["positions"]:
        point = positions[node_id]
        if not isinstance(point, list | tuple) or len(point) != 2:  # noqa: PLR2004 (a point is [x, y])
            msg = f"embed_map_layout: positions[{node_id!r}] must be [x, y], got {point!r}"
            raise ValueError(msg)
        new_positions[node_id] = [_geometry(value, f"positions[{node_id!r}]") for value in point]
    geometry = {}
    for key in atlas["groups"]:
        region = regions[key] if isinstance(regions[key], Mapping) else {}
        geometry[key] = {field: _geometry(region.get(field), f"regions[{key!r}].{field}") for field in _REGION_FIELDS}
    atlas["positions"] = new_positions
    for key, group in atlas["groups"].items():
        group.update(geometry[key])


def embed_map_layout(html: str, layout_document: Mapping[str, Any], edge_type_weights: Mapping[str, float]) -> str:
    """Return the page with the layout embedded.

    Parameters
    ----------
    html : str
        Text of a legacy literature-network page that has not been embedded before.
    layout_document : Mapping[str, Any]
        ``MapLayout.to_document()``: ``positions``, ``regions`` (``x, y, rx, ry, label``) and ``paths``.
    edge_type_weights : Mapping[str, float]
        Edge type to weight, as given to the layout; the page draws edges by this weight.

    Returns
    -------
    str
        The revised page text.

    Raises
    ------
    ValueError
        The page already carries an embedded layout, lacks an anchor (or has it more than once) or its
        atlas is not strict JSON of the expected shape; the weights are empty or outside the layout's
        weight range; the layout and the atlas disagree on node ids or cluster keys; or a layout position
        or region field is not a finite number.

    """
    if _EMBEDDED_MARKER in html:
        msg = f"embed_map_layout: the page is already embedded (it contains {_EMBEDDED_MARKER!r})"
        raise ValueError(msg)
    weights = _weights_json(edge_type_weights)
    matches = list(_ATLAS_PATTERN.finditer(html))
    if len(matches) != 1:
        msg = f"embed_map_layout: clusterAtlas literal: expected exactly one match, found {len(matches)}"
        raise ValueError(msg)
    match = matches[0]
    try:
        atlas = json.loads(match.group(1), parse_constant=_refuse_constant)
        groups = atlas.get("groups")
        shaped = isinstance(atlas.get("positions"), dict) and isinstance(groups, dict) and all(isinstance(group, dict) for group in groups.values())
    except (ValueError, AttributeError) as error:
        msg = "embed_map_layout: clusterAtlas literal is not a strict JSON object"
        raise ValueError(msg) from error
    if not shaped:
        msg = "embed_map_layout: clusterAtlas literal lacks the objects 'positions' and 'groups' (each group an object)"
        raise ValueError(msg)
    _retarget_atlas(atlas, layout_document)
    paths = {key: {"points": points} for key, points in layout_document["paths"].items()}
    baked = _BAKED_JS.replace(_PATHS_PLACEHOLDER, script_json(paths, sort_keys=True))
    atlas_json = script_json(atlas, sort_keys=False)
    embedded = html[: match.start(1)] + atlas_json + ";" + baked + "const clusterCoordinates=" + html[match.end() :]
    embedded = _replace_once(embedded, _WIRE_ANCHOR, _WIRE_ANCHOR + _WIRE_BRANCH, "wireGeometry anchor")
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8").replace(_WEIGHTS_PLACEHOLDER, weights)
    return _replace_once(embedded, _START_ANCHOR, script + _START_ANCHOR, "start-up anchor")
