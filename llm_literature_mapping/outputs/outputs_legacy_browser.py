"""Browser export of the layout input and browser check of a legacy literature-network page.

Responsibilities:
  - Run a legacy page in headless Chromium and read the page's own scene, label metrics and cluster atlas
  - Convert that export into the layout input document of `llm_literature_mapping.layout.graph.parse_graph` and validate it there
  - Check a finished page per width and colour scheme: page errors, compact neighbour view over a spread of
    works, every architecture stage, and screenshots of each state

Design principles:
  - Read-only for the page; fail closed: a page error during the export, a literature pair without an edge
    record, a node-less page, an edge type outside the closed weight mapping or a converted document that
    `parse_graph` rejects is refused
  - Screenshots never overwrite: the folder must be empty, the runs differ in width or scheme, stage values that
    repeat or are not plain names fail the run instead of naming files, and each file is published atomically and
    durably under a new name (`common.files.write_new_bytes`), so one that appears during the check raises
    `FileExistsError`
  - playwright is a dev-only dependency, so it is imported inside the functions that launch the browser; the
    browser location is the caller's environment (`PLAYWRIGHT_BROWSERS_PATH`), never set here; the browser starts
    only once the process's temporary folder, which it inherits, lies outside every project
    (`common.locks.temporary_folder`)

This module does NOT:
  - Write the layout input or the report, choose paths, or judge the layout or the page's content

Notes:
  Edge-type weights are the project's defaults (REFERENCE.md section 5); hierarchy nodes are the node kinds
  topic, methodGroup and approach. A run of `check_page` is ok when it has no error and no failed selection
  and every stage has a preset match and no horizontal overflow. Its errors are the page errors and the
  check's own: a compact view that does not switch on, an architecture tab without an enabled stage option,
  and stage values that repeat or do not match `[A-Za-z0-9_-]{1,64}`.

"""

import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from llm_literature_mapping import common, layout

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page

LEGACY_EDGE_TYPE_WEIGHTS = {"extends": 3, "task": 3, "compares": 2, "belongs": 2, "resourceDoc": 2, "cites": 1, "resourceLink": 1}

_HIERARCHY_KINDS = frozenset({"topic", "methodGroup", "approach"})
_LABEL_OFFSET = {"dx": 52, "dy": -14}
_HEIGHT = 900
_LOAD_WAIT_MS = 1500
_SELECT_WAIT_MS = 300
_SETTLE_WAIT_MS = 500
_ARCHITECTURE_WAIT_MS = 1200
_STAGE_WAIT_MS = 700
_MAX_WIDTH = 10000
_SCHEMES = ("light", "dark")
_ARCHITECTURE_TAB = '[data-map-layout="architecture"]'
_STAGE_VALUE = re.compile(r"[A-Za-z0-9_-]{1,64}")  # stage values name screenshots, so they stay plain file-name parts

# Reads the page's runtime structures: ids, endpoints, radii and label sizes are exactly what the page uses.
_EXPORT_JS = """
() => {
  const kindOf = id => resourceById[id] ? 'resource' : papers[id] ? 'paper' : topics.has(id) ? 'topic'
    : methodGroups.has(id) ? 'methodGroup' : groups.has(id) ? 'approach' : 'other';
  const nodes = scene.nodes.map(n => {
    const m = labelMetrics(n.id);
    return {id: n.id, kind: kindOf(n.id), cluster: clusterOf(n.id), r: n.r, hitR: nodeR(n.id), label_w: m.w, label_h: m.h};
  });
  const edges = scene.edges.map(e => ({a: e.a, b: e.b, t: e.t}));
  // every literature pair, whichever record the type filter shows
  const pairs = [...literaturePairs.values()].map(({base, transfers}) => { const e = base || transfers[0]; return [e.a, e.b]; });
  return {nodes, edges, literature_pairs: pairs, groups: clusterAtlas.groups || {}};
}
"""

_STAGE_CHECK = """(val) => {
  const preset = archStagePresets.find(p => p.id === val);
  const q = s => document.querySelector(s);
  const rows = document.querySelectorAll('#archStageDetailsBody .archDetailRow');
  return {stage: val, preset_matches: !!preset && archStageCloseToPreset(preset),
    picker_value: q('#archStageSelect').value, picker_title: q('#archStageSelect').title,
    question: q('#archStageDetailsBody .archStageQuestion')?.textContent || null,
    important: q('#archStageDetailsBody .archStageImportant')?.textContent || null,
    rows: [...rows].map(r => r.dataset.detailFlow), figures: document.querySelectorAll('#archStageDetailsBody svg.archFigure').length,
    theme: document.documentElement.dataset.theme,
    overflow_x: document.documentElement.scrollWidth > document.documentElement.clientWidth};
}"""

# Selects a work and reports the exception text instead of throwing, so a failing selection is attributable.
_SELECT_JS = """(id) => {
  try { selectPaper(id, {center: true}); syncLocalControls(); return null; } catch (error) { return String(error); }
}"""

# Only selectable options are stages; the page's own-selection entry is disabled and has no preset.
_ARCH_OPTIONS_JS = "[...document.querySelectorAll('#archStageSelect option:not([disabled])')].map(o => o.value)"


def _load(tab: "Page", page: Path) -> None:
    tab.goto(page.resolve().as_uri(), wait_until="load")
    tab.wait_for_timeout(_LOAD_WAIT_MS)


def _save_screenshot(tab: "Page", stem: Path, state: str) -> None:
    """Publish the viewport as the new file `<stem>-<state>.png`; an existing file raises `FileExistsError` and stays unchanged."""
    image = tab.screenshot()  # captured before anything is staged, so a failed capture leaves no file behind
    common.files.write_new_bytes(stem.with_name(f"{stem.name}-{state}.png"), image)


def _page_error_message(page: Path, errors: list[str]) -> str:
    """Return the export's refusal message, which lists the page errors."""
    return f"page errors during the export of {page.name}: {errors}"


def _layout_document(export: dict[str, Any]) -> dict[str, Any]:
    """Convert the browser export into the layout input document."""
    nodes, edges = export["nodes"], export["edges"]
    if not nodes:
        msg = "the page has no nodes"
        raise ValueError(msg)
    recorded = {frozenset((edge["a"], edge["b"])) for edge in edges}
    missing = [pair for pair in export["literature_pairs"] if frozenset(pair) not in recorded]
    if missing:
        msg = f"{len(missing)} literature pairs without edge record, first: {missing[0]}"
        raise ValueError(msg)
    # compared on the repr, so a non-string type (for example null) is named instead of breaking the sort
    unknown = sorted({repr(edge["t"]) for edge in edges if not isinstance(edge["t"], str) or edge["t"] not in LEGACY_EDGE_TYPE_WEIGHTS})
    if unknown:
        msg = f"edge types {', '.join(unknown)} are not in the legacy weight mapping {sorted(LEGACY_EDGE_TYPE_WEIGHTS)}"
        raise ValueError(msg)
    keys = sorted({node["cluster"] for node in nodes})
    groups = export["groups"]
    return {
        "clusters": {key: {"label": str(groups.get(key, {}).get("label") or key)} for key in keys},
        "edge_type_weights": {kind: LEGACY_EDGE_TYPE_WEIGHTS[kind] for kind in sorted({edge["t"] for edge in edges})},
        "label_offset": dict(_LABEL_OFFSET),
        "nodes": [
            {
                "id": node["id"],
                "cluster": node["cluster"],
                "hierarchy": node["kind"] in _HIERARCHY_KINDS,
                "radius": node["r"],
                "hit_radius": node["hitR"],
                "label_width": node["label_w"],
                "label_height": node["label_h"],
            }
            for node in nodes
        ],
        "edges": [{"source": edge["a"], "target": edge["b"], "type": edge["t"]} for edge in edges],
    }


def export_layout_input(page: Path) -> dict[str, Any]:
    """Export the layout input document of a legacy page by running it in headless Chromium.

    Parameters
    ----------
    page : Path
        Legacy literature-network page (read only).

    Returns
    -------
    dict[str, Any]
        Layout input in the form `llm_literature_mapping.layout.graph.parse_graph` accepts, nodes and edges in the page's scene order.

    Raises
    ------
    RuntimeError
        The page raised errors while loading or exporting; the message lists them. When they made the load or the
        export script fail, the browser's exception is the cause.
    TypeError
        The converted document holds a value of the wrong JSON type (`parse_graph`).
    ValueError
        No nodes, a literature pair without an edge record, an edge type outside `LEGACY_EDGE_TYPE_WEIGHTS`, or
        another violation of the layout input contract (`parse_graph`), for example an edge to a node outside the scene.
    common.locks.LockError
        The process's temporary folder lies inside a project folder; before the browser starts.

    """
    from playwright.sync_api import Error, sync_playwright  # noqa: PLC0415 - dev-only dependency, imported where the browser starts

    errors: list[str] = []
    common.locks.temporary_folder()  # the browser inherits TMPDIR and writes there
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            tab = browser.new_page(viewport={"width": 1440, "height": _HEIGHT})
            tab.on("pageerror", lambda error: errors.append(str(error)))
            _load(tab, page)
            export = tab.evaluate(_EXPORT_JS)
        except Error as error:
            if not errors:
                raise
            # the page's own errors explain the failure, for example a page that threw before defining its scene
            raise RuntimeError(_page_error_message(page, errors)) from error
        finally:
            browser.close()
    if errors:
        raise RuntimeError(_page_error_message(page, errors))
    document = _layout_document(export)
    layout.graph.parse_graph(document)  # validation only: the returned document keeps the page's scene order
    return document


def _select_works(tab: "Page", works: Sequence[str], errors: list[str]) -> list[str]:
    """Select each work and return those whose selection raised an error (also appended to `errors`)."""
    failed = []
    for work in works:
        before = len(errors)
        message = tab.evaluate(_SELECT_JS, work)
        if message is not None:
            errors.append(message)
        tab.wait_for_timeout(_SELECT_WAIT_MS)  # lets asynchronous page errors of the selection arrive
        if len(errors) > before:
            failed.append(work)
    return failed


def _compact_view(tab: "Page", stem: Path, selections: int, errors: list[str]) -> list[str]:
    """Select a spread of works in the compact neighbour view, screenshot it and return the failed works.

    A compact view that does not switch on is a run error; the spread selections and the screenshot are skipped.
    """
    works = tab.evaluate("Object.keys(originalWorks)")
    chosen = works[:: max(1, len(works) // selections)][:selections] if selections else []
    if not chosen:
        return []
    failed = _select_works(tab, chosen[:1], errors)
    tab.wait_for_timeout(_SETTLE_WAIT_MS)
    for control, flag in (("#localMode", "localMode"), ("#localCompact", "localCompact")):
        if not tab.evaluate(f"S.{flag}"):
            tab.evaluate("(selector) => document.querySelector(selector)?.click()", control)
            tab.wait_for_timeout(_SETTLE_WAIT_MS)
    if not tab.evaluate("!!(S.localMode && S.localCompact)"):
        errors.append("compact view did not switch on")
        return failed
    failed += _select_works(tab, chosen, errors)
    _save_screenshot(tab, stem, "compact")
    return sorted(set(failed))


def _stages(tab: "Page", stem: Path, errors: list[str]) -> list[dict[str, Any]]:
    """Open the architecture tab, check and screenshot every stage option.

    A missing picker, a picker without enabled options and stage values that repeat or do not match `_STAGE_VALUE`
    are a run error; no stage is then checked or screenshot.
    """
    tab.click(_ARCHITECTURE_TAB)
    tab.wait_for_timeout(_ARCHITECTURE_WAIT_MS)
    values = tab.evaluate(_ARCH_OPTIONS_JS)
    if not values:
        errors.append("the architecture tab has no stage picker #archStageSelect with an enabled option")
        return []
    if len(set(values)) < len(values) or not all(_STAGE_VALUE.fullmatch(value) for value in values):
        errors.append(f"architecture stage values {values} must be unique and each match {_STAGE_VALUE.pattern}")
        return []
    checks = []
    for value in values:
        tab.select_option("#archStageSelect", value)
        tab.wait_for_timeout(_STAGE_WAIT_MS)
        checks.append(tab.evaluate(_STAGE_CHECK, value))
        _save_screenshot(tab, stem, f"stage-{value}")
    return checks


def _check_run(browser: "Browser", page: Path, out_dir: Path, variant: tuple[int, str], selections: int) -> dict[str, Any]:
    width, scheme = variant
    context = browser.new_context(
        viewport={"width": width, "height": _HEIGHT},
        color_scheme=cast("Literal['light', 'dark']", scheme),
        device_scale_factor=1,
    )
    errors: list[str] = []
    stem = out_dir / f"w{width}-{scheme}"
    failed: list[str] = []
    stages: list[dict[str, Any]] = []
    try:
        tab = context.new_page()
        tab.on("pageerror", lambda error: errors.append(str(error)))
        _load(tab, page)
        _save_screenshot(tab, stem, "start")
        if tab.evaluate("typeof selectPaper === 'function'"):
            failed = _compact_view(tab, stem, selections, errors)
        if tab.locator(_ARCHITECTURE_TAB).count():
            stages = _stages(tab, stem, errors)
    finally:
        context.close()
    return {"width": width, "scheme": scheme, "errors": errors, "failed_selections": failed, "stages": stages}


def check_page(
    page: Path,
    out_dir: Path,
    *,
    widths: Sequence[int] = (1440, 2560, 390),
    schemes: Sequence[str] = ("light", "dark"),
    selections: int = 20,
) -> dict[str, Any]:
    """Check a legacy page in headless Chromium per width and colour scheme and screenshot each state.

    Parameters
    ----------
    page : Path
        Page to check (read only).
    out_dir : Path
        Existing, empty folder for the viewport screenshots ``w<width>-<scheme>-start|compact|stage-<value>.png``.
    widths : Sequence[int]
        Distinct viewport widths in pixels, each in 1..10000; the height is 900.
    schemes : Sequence[str]
        Distinct colour schemes, each ``light`` or ``dark``.
    selections : int
        Number of works to select, spread over the page's works, in the compact neighbour view.

    Returns
    -------
    dict[str, Any]
        ``{"page", "runs", "ok"}``; each run holds width, scheme, errors (the page's and the check's own), failed
        selections and stage checks.

    Raises
    ------
    ValueError
        A scheme, width or selection count outside its domain, or a repeated width or scheme.
    FileNotFoundError
        If `out_dir` is not a folder.
    FileExistsError
        If `out_dir` is not empty, or a screenshot's file appears in it during the check: each screenshot is published
        under a new name and never overwrites a file.
    common.locks.LockError
        If the process's temporary folder lies inside a project folder; before the browser starts.

    """
    if len(set(schemes)) < len(schemes) or any(scheme not in _SCHEMES for scheme in schemes):
        msg = f"schemes {list(schemes)} must be distinct and each one of {_SCHEMES}"
        raise ValueError(msg)
    if len(set(widths)) < len(widths) or any(not 1 <= width <= _MAX_WIDTH for width in widths):
        msg = f"widths {list(widths)} must be distinct and each in 1..{_MAX_WIDTH}"
        raise ValueError(msg)
    if selections < 0:
        msg = f"selections must not be negative, got {selections}"
        raise ValueError(msg)
    if not out_dir.is_dir():
        msg = f"screenshot folder {out_dir} does not exist"
        raise FileNotFoundError(msg)
    if any(out_dir.iterdir()):
        msg = f"screenshot folder {out_dir} must be empty"
        raise FileExistsError(msg)
    from playwright.sync_api import sync_playwright  # noqa: PLC0415 - dev-only dependency, imported where the browser starts

    common.locks.temporary_folder()  # the browser inherits TMPDIR and writes there
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            runs = [_check_run(browser, page, out_dir, (width, scheme), selections) for width in widths for scheme in schemes]
        finally:
            browser.close()
    ok = all(
        not run["errors"] and not run["failed_selections"] and all(s["preset_matches"] and not s["overflow_x"] for s in run["stages"]) for run in runs
    )
    return {"page": page.name, "runs": runs, "ok": ok}
