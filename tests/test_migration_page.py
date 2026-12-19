"""Tests of the legacy graph-page reader.

Responsibilities:
  - Check that the dataset element and both script constants are parsed from a synthetic page, that a page
    without `paperWebAccess` gives None, and that every refused page form raises ValueError naming the page
  - Check that the dataset element is found by its parsed attributes and the constants only in executable scripts

Design principles:
  - One synthetic page string per case, written to `tmp_path`; no real page content

This module does NOT:
  - Read a real legacy page (the real-file acceptance of the migration owns that)
"""

from pathlib import Path

import pytest

from llm_literature_mapping.migration import migration_page

_DATASET = '<script id="dataset" type="application/json">\n{"papers": [{"id": "P1", "cite": "Alpha (2020)"}]}\n</script>'
_SWAPPED = "<script type='application/json' id=dataset>{\"papers\": []}</script>"  # other attribute order and quoting
_ATLAS = 'const clusterAtlas = {"groups": {"alpha": {"label": "Alpha"}}, "of": {"P1": "alpha"}};'
_ACCESS = 'const paperWebAccess={"P1": [{"label": "Beta", "url": "https://example.org/beta"}]};'


def _page(tmp_path: Path, *parts: str) -> Path:
    path = tmp_path / "page.html"
    path.write_text("<html><body>" + "\n".join(parts) + "</body></html>", encoding="utf-8")
    return path


def test_read_legacy_page_reads_dataset_and_constants(tmp_path: Path) -> None:
    page = migration_page.read_legacy_page(_page(tmp_path, _DATASET, f"<script>{_ATLAS}\n{_ACCESS}</script>"))
    assert page.dataset == {"papers": [{"id": "P1", "cite": "Alpha (2020)"}]}
    assert page.cluster_atlas == {"groups": {"alpha": {"label": "Alpha"}}, "of": {"P1": "alpha"}}
    assert page.web_access == {"P1": [{"label": "Beta", "url": "https://example.org/beta"}]}


def test_read_legacy_page_without_web_access_gives_none(tmp_path: Path) -> None:
    assert migration_page.read_legacy_page(_page(tmp_path, _DATASET, f"<script>{_ATLAS}</script>")).web_access is None


def test_read_legacy_page_finds_dataset_by_parsed_attributes(tmp_path: Path) -> None:
    assert migration_page.read_legacy_page(_page(tmp_path, _SWAPPED, f"<script>{_ATLAS}</script>")).dataset == {"papers": []}


def test_read_legacy_page_reads_constants_only_in_executable_scripts(tmp_path: Path) -> None:
    shadow = '<script id="dataset" type="application/json">{"note": "const clusterAtlas={}"}</script>'
    code = '<script type="text/javascript">const clusterAtlas = {"of": {}}\nconst other = 1;</script>'
    assert migration_page.read_legacy_page(_page(tmp_path, shadow, code)).cluster_atlas == {"of": {}}


@pytest.mark.parametrize(
    ("parts", "reason"),
    [
        ((f"<script>{_ATLAS}</script>",), "expected one dataset"),
        ((_DATASET, _DATASET, f"<script>{_ATLAS}</script>"), "expected one dataset"),
        ((_DATASET, _SWAPPED, f"<script>{_ATLAS}</script>"), "expected one dataset"),
        (('<script id="dataset" type="application/json">[1]</script>', f"<script>{_ATLAS}</script>"), "dataset is not a JSON object"),
        (('<script id="dataset" type="application/json">{} {}</script>', f"<script>{_ATLAS}</script>"), "content after"),
        ((_DATASET,), "clusterAtlas is missing"),
        ((_DATASET, f"<script>{_ATLAS}</script>", f"<script>{_ATLAS}</script>"), "clusterAtlas is declared 2 times"),
        ((_DATASET, "<script>const clusterAtlas = [];</script>"), "not a JSON object literal"),
        ((_DATASET, "<script>const clusterAtlas = {groups: {}};</script>"), "clusterAtlas is not valid JSON"),
        ((_DATASET, '<script>const clusterAtlas = {} + "text";</script>'), "clusterAtlas has content after"),
        ((_DATASET, f"<script>{_ATLAS}\nconst paperWebAccess = [];</script>"), "paperWebAccess is not a JSON object literal"),
    ],
)
def test_read_legacy_page_refuses(tmp_path: Path, parts: tuple[str, ...], reason: str) -> None:
    path = _page(tmp_path, *parts)
    with pytest.raises(ValueError, match=reason) as error:
        migration_page.read_legacy_page(path)
    assert str(path) in str(error.value)
