"""D7 acceptance tests of the map layout on both literature projects (docs/PLAN.md section 4.7 and D7).

Responsibilities:
  - Lay out the committed, anonymised graph fixtures of both projects (tests/fixtures/layout/project_a.json
    and project_b.json: legacy node codes and coded clusters, no names) and check the D7 quality
    gates: no disc, label or label-on-disc overlap, no more crossings than the accepted prototype, no worse
    cluster separation and the target screen aspect
  - Check that two runs on the same graph give the same hash

Design principles:
  - References are the numbers of prototype round 2 (2026-12-11), accepted as the basis; a gate is a bound
    on the metric, not an exact value, so numerically equivalent layouts pass
  - Each project is laid out once per module, plus the one rerun of the determinism test

This module does NOT:
  - Test input validation or the metric counters on small cases (test_layout_graph, test_layout_metrics)
"""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from llm_literature_mapping import layout

_FIXTURES = Path(__file__).parent / "fixtures" / "layout"
_SCREEN_ASPECT = 2.6


@dataclass(frozen=True, slots=True)
class _Reference:
    """Metrics of prototype round 2 for one project."""

    crossings: int
    silhouette: float


@dataclass(frozen=True, slots=True)
class _Run:
    """Two layouts of one project and the metrics of the first."""

    first: layout.result.MapLayout
    second: layout.result.MapLayout
    metrics: layout.metrics.LayoutMetrics
    reference: _Reference


_REFERENCES = {
    "project_a": _Reference(crossings=66922, silhouette=0.669),
    "project_b": _Reference(crossings=11165, silhouette=0.680),
}


@pytest.fixture(scope="module", params=sorted(_REFERENCES))
def run(request: pytest.FixtureRequest) -> _Run:
    document = json.loads((_FIXTURES / f"{request.param}.json").read_text(encoding="utf-8"))
    graph = layout.graph.parse_graph(document)
    first = layout.result.compute_map_layout(graph)
    second = layout.result.compute_map_layout(graph)
    return _Run(first, second, layout.metrics.measure_layout(graph, first), _REFERENCES[request.param])


def test_layout_is_deterministic(run: _Run) -> None:
    assert run.first.sha256 == run.second.sha256
    assert run.first.to_document() == run.second.to_document()


def test_no_disc_label_or_label_on_disc_overlaps(run: _Run) -> None:
    metrics = run.metrics
    assert (metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs) == (0, 0, 0)


def test_crossings_stay_within_two_percent_of_the_reference(run: _Run) -> None:
    assert run.metrics.crossings <= 1.02 * run.reference.crossings


def test_cluster_separation_is_not_worse_than_the_reference(run: _Run) -> None:
    assert run.metrics.silhouette >= run.reference.silhouette - 0.01


def test_bounding_box_has_the_screen_aspect(run: _Run) -> None:
    assert abs(run.metrics.aspect - _SCREEN_ASPECT) <= 0.02
