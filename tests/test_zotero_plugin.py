"""Tests of the Zotero plugin that looks for the PDFs of the tool's group, and of its published files.

Responsibilities:
  - Which entries a pass searches: those of the tool's group alone, without a file, the tag, notes and attachments, one
    after the other with a pause; what a found, a missing and a meanwhile filled entry become
  - What stops or repeats a pass: an entry that fails, a group that cannot be edited, no network, two finished syncs
    during a pass, the sync of its own changes, the shutdown
  - A captcha counting as «not found» without a window, while the user's own search keeps its window
  - The published plugin and update file being what the build script makes of the source, in the tool's version

Design principles:
  - `bootstrap.js` runs unchanged in Chromium against an invented `Zotero` that holds only what the plugin calls and
    records it; its `addAvailableFile` reaches the captcha through the same calls as Zotero's own (attachments.js)
  - Timers fire at once, so a pause shows in the record and costs no time

This module does NOT:
  - Prove that Zotero installs the plugin, that its functions behave as invented here, or that a PDF is found
"""

import importlib.util
import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from test_outputs_graph_page import browser as browser  # noqa: PLC0414 - the module's Chromium fixture

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page

_ROOT = Path(__file__).resolve().parents[1]
_TAG = "no-pdf-found"
_GROUP = 7  # the library of the tool's group
# The invented Zotero. An entry is {id, kind, files, tags, outcome, during}: `outcome` is what its search meets, `during`
# what happens while it runs. `record` lists the plugin's calls in their order.
_ZOTERO = """config => {
  window.record = [];
  const note = (...call) => { record.push(call); };
  const entries = new Map();
  for (const group of config.groups) for (const spec of group.entries) {
    const item = {kind: 'work', files: 0, tags: [], outcome: 'missing', during: [], ...spec, libraryID: group.libraryID, key: `KEY${spec.id}`};
    item.isRegularItem = () => item.kind === 'work';
    item.numFileAttachments = () => item.files;
    item.hasTag = tag => item.tags.includes(tag);
    item.addTag = tag => { item.tags.push(tag); };
    item.saveTx = async () => { note('save', item.id, ...item.tags); if (config.autoSync) finish(); };
    entries.set(item.id, item);
  }
  let observer = null;
  window.finish = () => { observer?.notify('start', 'sync', []); observer?.notify('finish', 'sync', []); };
  const events = {finish, shutdown: () => shutdown(), file: item => { item.files = 1; }};
  const timer = window.setTimeout;
  window.setTimeout = (done, delay) => { note('pause', delay); return timer(done, 0); };
  window.Zotero = {
    uiReadyPromise: Promise.resolve(),
    debug: text => note('debug', text),
    Notifier: {
      registerObserver: (ref, types) => { note('observe', ...types); observer = ref; return 'observer-1'; },
      unregisterObserver: id => { note('unobserve', id); observer = null; },
    },
    Groups: {getAll: () => config.groups.map(group => ({editable: true, filesEditable: true, waitForDataLoad: async () => {}, ...group}))},
    Items: {
      get: id => entries.get(id) ?? false,
      getAll: async libraryID => { note('list', libraryID); return [...entries.values()].filter(item => item.libraryID === libraryID); },
    },
    Attachments: {
      async addAvailableFile(item) { return this.addFileFromURLs(item); },
      async addFileFromURLs(item) {
        note('search', item.id);
        for (const event of item.during) events[event](item);
        if (item.outcome === 'error') throw new Error('disk full');
        try {
          await this.downloadFile(item.outcome, 'file.tmp', {enforceFileType: true, shouldDisplayCaptcha: true});
        } catch { return false; }
        item.files = 1;
        return {id: 100 + item.id};
      },
      async downloadFile(url, path, options) {
        if (url === 'captcha' && options.shouldDisplayCaptcha) note('window');
        if (url !== 'found' || !options.enforceFileType) throw new Error(url);
      },
    },
    HTTP: {request: async (method, url) => { if (config.status !== 200) throw Object.assign(new Error('refused'), {status: config.status}); }},
  };
}"""


def _start(browser: "Browser", *entries: dict[str, Any], others: tuple[dict[str, Any], ...] = (), **config: Any) -> "Page":  # noqa: ANN401
    """Start the plugin in a Zotero with the tool's group, spelled in capitals, and other groups; return the page after its first pass."""
    rights = config.pop("rights", {})
    group = {"libraryID": _GROUP, "name": "Literature-Evidence-Map", "entries": entries, **rights}
    page = browser.new_page()
    page.evaluate(_ZOTERO, {"groups": [*others, group], "status": 200, **config})
    page.add_script_tag(path=str(_ROOT / "zotero-plugin" / "bootstrap.js"))
    page.evaluate("startup()")
    page.wait_for_function("!running")
    return page


def _calls(page: "Page", *names: str) -> list[list[Any]]:
    """Return the recorded calls of these names in their order."""
    return [call for call in page.evaluate("record") if call[0] in names]


def test_only_open_entries_of_the_tools_group_are_searched_one_after_the_other(browser: "Browser") -> None:
    other = {"libraryID": 3, "name": "literature-evidence-map copy", "entries": [{"id": 1}]}
    entries = [
        {"id": 2, "outcome": "found"},
        {"id": 3, "files": 1},
        {"id": 4, "tags": [_TAG]},
        {"id": 5, "kind": "note"},
        {"id": 6, "kind": "attachment"},
        {"id": 7, "tags": ["own"]},
        {"id": 8, "during": ["file"]},  # the user adds a file during the search
    ]
    page = _start(browser, *entries, others=(other,))
    assert _calls(page, "observe", "list", "search", "pause", "save") == [
        ["observe", "sync"],
        ["list", _GROUP],
        ["search", 2],
        ["pause", 5000],
        ["search", 7],
        ["save", 7, "own", _TAG],
        ["pause", 5000],
        ["search", 8],
    ]


def test_without_the_group_nothing_happens(browser: "Browser") -> None:
    page = browser.new_page()
    page.evaluate(_ZOTERO, {"groups": [], "status": 200})
    page.add_script_tag(path=str(_ROOT / "zotero-plugin" / "bootstrap.js"))
    page.evaluate("startup()")
    page.wait_for_function("!running")
    assert _calls(page, "list", "search", "save", "debug") == []


@pytest.mark.parametrize("right", ["editable", "filesEditable"])
def test_a_group_that_cannot_be_edited_is_left_alone(browser: "Browser", right: str) -> None:
    assert _calls(_start(browser, {"id": 1}, rights={right: False}), "search", "save") == []


def test_a_failing_entry_is_logged_untagged_and_the_pass_goes_on(browser: "Browser") -> None:
    page = _start(browser, {"id": 1, "outcome": "error"}, {"id": 2})
    assert _calls(page, "search", "save") == [["search", 1], ["search", 2], ["save", 2, _TAG]]
    assert any("entry 1 failed" in text and "disk full" in text for _, text in _calls(page, "debug"))


@pytest.mark.parametrize(("status", "tagged"), [(0, False), (503, False), (403, True)])
def test_nothing_is_tagged_and_the_pass_ends_when_doi_org_does_not_answer(browser: "Browser", status: int, tagged: bool) -> None:  # noqa: FBT001
    page = _start(browser, {"id": 1}, {"id": 2}, status=status)
    assert _calls(page, "search", "save") == ([["search", 1], ["save", 1, _TAG], ["search", 2], ["save", 2, _TAG]] if tagged else [["search", 1]])


def test_two_syncs_during_a_pass_lead_to_one_further_pass(browser: "Browser") -> None:
    page = _start(browser, {"id": 1, "during": ["finish", "finish"]}, {"id": 2})
    assert _calls(page, "list", "search") == [["list", _GROUP], ["search", 1], ["search", 2], ["list", _GROUP]]
    page.evaluate("finish()")  # a later sync is looked at again
    page.wait_for_function("!running")
    assert len(_calls(page, "list")) == 3


def test_the_sync_of_its_own_changes_leads_to_one_more_pass_and_the_chain_ends(browser: "Browser") -> None:
    page = _start(browser, {"id": 1}, {"id": 2, "outcome": "error"}, autoSync=True)
    first = [["list", _GROUP], ["search", 1], ["search", 2]]
    assert _calls(page, "list", "search") == [*first, ["list", _GROUP], ["search", 2]]  # the failed one again, then nothing changes


def test_a_shutdown_ends_the_pass_without_a_tag(browser: "Browser") -> None:
    page = _start(browser, {"id": 1, "during": ["finish", "shutdown"]}, {"id": 2})
    assert _calls(page, "list", "search", "save", "unobserve") == [["list", _GROUP], ["search", 1], ["unobserve", "observer-1"]]


def test_a_captcha_counts_as_not_found_and_opens_no_window(browser: "Browser") -> None:
    page = _start(browser, {"id": 1, "outcome": "captcha"})
    assert _calls(page, "window", "save") == [["save", 1, _TAG]]
    page.evaluate("Zotero.Attachments.addAvailableFile(Zotero.Items.get(1))")
    assert _calls(page, "window") == [["window"]]  # the user's own search still asks


def test_the_published_plugin_is_built_from_the_source_in_the_tools_version() -> None:
    spec = importlib.util.spec_from_file_location("zotero_plugin", _ROOT / "scripts" / "zotero_plugin.py")
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    built = script.build()
    assert {path.name: path.read_bytes() for path in (_ROOT / "docs" / "zotero").iterdir()} == built
    manifest = json.loads((_ROOT / "zotero-plugin" / "manifest.json").read_text(encoding="utf-8"))
    project = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert manifest["version"] == project["version"]
