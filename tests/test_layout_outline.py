"""Tests of the rounded convex outlines and of the bundling ports on them.

Responsibilities:
  - Check that an outline is convex and counter-clockwise, holds every rect grown by the margin minus the arc sag and
    is the same polygon for the same rects in another order
  - Check that a port lies on its outline on the ray from the outline's centroid toward the other outline's centroid

Design principles:
  - Three small hand-made rects of different shapes; containment is checked exactly against every edge's half-plane

This module does NOT:
  - Lay out a graph (test_layout_result) or test the caption placement (test_outputs_graph_layout)
"""

import math

import numpy as np

from literature_evidence_map import layout

_RECTS = np.array([[0.0, 0.0, 120.0, 40.0], [150.0, 80.0, 190.0, 95.0], [-30.0, 60.0, 10.0, 160.0]])
_MARGIN = 12.0


def test_an_outline_is_convex_counter_clockwise_holds_its_grown_rects_and_ignores_their_order() -> None:
    outline = layout.outline.get_outline(_RECTS, _MARGIN)
    edge = np.roll(outline, -1, 0) - outline
    turns = edge[:, 0] * np.roll(edge, -1, 0)[:, 1] - edge[:, 1] * np.roll(edge, -1, 0)[:, 0]
    assert (turns > 0).all()  # every corner turns left: convex and counter-clockwise
    normal = np.stack([edge[:, 1], -edge[:, 0]], 1) / np.hypot(edge[:, 0], edge[:, 1])[:, None]
    sag = _MARGIN * (1 - math.cos(math.radians(layout.outline.ARC_STEP) / 2))
    corners = _RECTS[:, [[0, 1], [2, 1], [2, 3], [0, 3]]].reshape(-1, 2)
    # a corner's disc of radius margin - sag lies in every edge's half-plane, so every rounded grown rect lies inside
    reach = (corners @ normal.T).max(0) + (_MARGIN - sag) - (outline * normal).sum(1)
    assert reach.max() <= 1e-9
    again = layout.outline.get_outline(_RECTS[[2, 0, 1]], _MARGIN)
    assert np.array_equal(outline, again)


def test_a_port_lies_on_its_outline_toward_the_other_centroid() -> None:
    own = layout.outline.get_outline(_RECTS[:1], 40.0)
    other = layout.outline.get_outline(_RECTS[1:2] + np.array([300.0, 200.0, 300.0, 200.0]), 40.0)
    port = layout.bundling.get_port(own, other)
    centre, target = own.mean(0), other.mean(0)
    direction = (target - centre) / np.hypot(*(target - centre))
    offset = port - centre
    assert abs(offset[0] * direction[1] - offset[1] * direction[0]) < 1e-9  # on the ray
    assert offset @ direction > 0
    assert layout.outline.get_distances(np.hstack([port, port])[None, :], own)[0] < 1e-9  # on or in the outline ...
    beyond = port + 1e-6 * direction
    assert layout.outline.get_distances(np.hstack([beyond, beyond])[None, :], own)[0] > 0.0  # ... and just beyond it outside
