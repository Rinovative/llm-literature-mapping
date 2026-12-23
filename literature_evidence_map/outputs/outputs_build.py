"""Build of a project's outputs: the literature-network page, the workbook, the deck and the `.bib`, written into `<project>/outputs/`.

Responsibilities:
  - Refuse a cache inside a project (`common.locks.require_outside`) before anything is locked or written
  - Hold the project lock (`common.locks.hold_project`, on a local file system) from the one load of the project to the
    last publication, so every output shows one state of the project
  - Right after the load, move the PDFs into the folders of the sorting (`project_pdfs.file_pdfs`), so a taxonomy edit
    made directly in the records is followed, and pass page, workbook and deck each PDF's path below `pdfs/` by name
  - Build the outputs `settings.outputs` names, each in memory: the page (`outputs_graph_data.project_graph`,
    `outputs_graph_layout.compute_overview`, `outputs_graph_page.render_page` with the PDF base `../pdfs/` and the
    project's architecture extension), the workbook (`outputs_xlsx.build_xlsx`) and the deck
    (`outputs_slides.build_slides`), each dark unless `settings.light_outputs` names it, the deck on the project's
    slide template of its theme when one is set; and on every build, whatever `settings.outputs` lists, the `.bib` of
    the shown works (`outputs_bib.render`)
  - Render the check report (`outputs_report.render_report`) from the same load, with the `.bib` diagnostics
  - Publish each as `outputs/<name>.<html|xlsx|pptx|bib>` and the report as `records/reports/build.md` (both folders
    created when missing) in place of the previous build's, through the project's write slot (`common.paths.SLOT`), and
    return the written paths with each output's summary
  - Keep the build state `records/build_state.json` (`BuildState`: the sha256 of every output written, the record hashes
    of the works), and share it with `outputs_bib_subset` with the publication of an output (`publish`), the path of a
    file in a project's own folder (`own_target`) and the reading of the state (`read_state`)

Design principles:
  - No change by hand is lost: an output whose bytes differ from the sha256 the state records, or that the state does
    not know, first gets the further name `<name>_edited_<YYYY-MM-DD_HHMM>.<ext>` (`-2` and so on when taken), which no
    command writes again
  - Every path is checked and every output and the report are rendered before the first file is replaced; each file is
    replaced atomically
  - The state is written after each output and gets the record hashes last, after the report: after an interrupted build
    the next report still lists the changes since the last complete one, and at worst one output is kept as if edited;
    a missing or unreadable state counts as a first build
  - One implementation per output: this module only orchestrates the builders and owns no layout or marking; it alone
    reads the theme settings and passes each builder its theme explicitly

This module does NOT:
  - Choose the build time or the deck's date (the caller passes them), verify quotes, change a record, or touch any other
    file in `outputs/` (one of another name, an output no longer listed)

"""

import datetime as dt
import hashlib
import itertools
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from literature_evidence_map import common
from literature_evidence_map.project import project_pdfs as pdfs
from literature_evidence_map.project import project_store as store

from . import outputs_bib as bib
from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout
from . import outputs_graph_page as graph_page
from . import outputs_report as report_module
from . import outputs_slides as slides
from . import outputs_xlsx as xlsx

REPORT = common.paths.REPORTS / "build.md"
HELD = "another writer of the project runs"
_STAMP = "%Y-%m-%d_%H%M"  # the build time in the report's title and in the name of a kept file
_PDF_BASE = f"../{common.paths.PDFS.as_posix()}/"  # from `outputs/` to the project's PDFs (siblings of `outputs/`), as the workbook links them
_ORDER = ("html", "xlsx", "pptx", "bib")  # the `.bib` is written by every build


class BuildState(BaseModel):
    """Content of `records/build_state.json`: the sha256 of each output by file name and the last build's record hashes (None without a build)."""

    outputs: dict[str, str] = {}
    works: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class BuildResult:
    """The written outputs in order (the `.bib` last), the check report, the path each changed output is kept at, and the output summaries."""

    files: tuple[Path, ...]
    report: Path
    kept: Mapping[Path, Path]
    page: graph_page.PageDiagnostics | None
    xlsx: xlsx.XlsxSummary | None
    slides: slides.SlidesSummary | None


def own_target(folder: Path, subfolder: Path, file_name: str) -> Path:
    """Return the path of `file_name` in the project's own `subfolder` (created); refuse an entry there that is no regular file."""
    parent = folder / subfolder
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        msg = f"{parent} is no real folder; a build writes only into the project's own folders"
        raise ValueError(msg)
    common.files.ensure_folders(parent)
    if (owner := common.locks.enclosing_project(parent)) != folder:
        msg = f"{parent} lies in {owner}, not in the project {folder} the build holds"
        raise common.locks.LockError(msg)
    path = parent / file_name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        msg = f"{path} is no regular file; move it away, a build replaces only its own files"
        raise ValueError(msg)
    return path


def read_state(folder: Path) -> BuildState:
    """Return the project's build state, an empty one when it is missing or unreadable."""
    try:
        return BuildState.model_validate_json((folder / common.paths.BUILD_STATE).read_bytes())
    except (OSError, ValueError):
        return BuildState()


def _write_state(folder: Path, state: BuildState) -> None:
    text = state.model_dump_json(indent=1) + "\n"
    common.files.replace_text(folder / common.paths.BUILD_STATE, text, temporary=folder / common.paths.SLOT)


def _keep(path: Path, now: dt.datetime) -> Path:
    """Give the file the further name `<stem>_edited_<stamp><suffix>`, never one in use, and return it."""
    stem = f"{path.stem}_edited_{now.strftime(_STAMP)}"
    names = itertools.chain([stem], (f"{stem}-{number}" for number in itertools.count(2)))
    kept = next(free for name in names if not os.path.lexists(free := path.with_name(f"{name}{path.suffix}")))
    os.link(path, kept)  # unlike a rename it fails on an existing name, and the output is never missing
    common.files.sync_folder(path.parent)  # durable before the old name is replaced
    return kept


def publish(folder: Path, state: BuildState, path: Path, data: bytes, now: dt.datetime) -> Path | None:
    """Write an output in place of the previous one and record it in the state; return where a changed previous one is kept.

    Parameters
    ----------
    folder : Path
        The project folder; the caller holds its lock.
    state : BuildState
        The state as `read_state` returned it; its `outputs` gain the file and it is written.
    path : Path
        The output's path, as `own_target` returned it.
    data : bytes
        The new content.
    now : datetime.datetime
        The time that names a kept file.

    Returns
    -------
    Path | None
        The kept file (module Design principles), None when the previous one was unchanged or there was none.

    """
    changed = path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() != state.outputs.get(path.name)
    kept = _keep(path, now) if changed else None
    common.files.replace_bytes(path, data, temporary=folder / common.paths.SLOT)
    state.outputs[path.name] = hashlib.sha256(data).hexdigest()
    _write_state(folder, state)
    return kept


def _template(folder: Path, name: str | None) -> Path | None:
    """Return the real path of the project's slide template `name`, None without one; refuse one that is no file inside the project."""
    if name is None:
        return None
    path = Path(os.path.realpath(folder / name))
    if not (path.is_relative_to(folder) and path.is_file()):
        msg = f"slide template {name!r} is no file inside the project {folder}"
        raise ValueError(msg)
    return path


def build_outputs(project: Path, cache: Path, *, now: dt.datetime, date: dt.date) -> BuildResult:
    """Build the outputs a project lists and its `.bib` and write them into its `outputs/` under the project lock, in place of the previous ones.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; its real path is locked, loaded and written into.
    cache : Path
        Existing cache folder outside every project, whose `pages/` serves the deck's page texts.
    now : datetime.datetime
        The build time, which the report shows and which names a kept file (`<name>_edited_<YYYY-MM-DD_HHMM>`).
    date : datetime.date
        The date the deck shows.

    Returns
    -------
    BuildResult
        The written files, the written check report, the kept files and the summary of each built output.

    Raises
    ------
    ValueError
        If the project does not load, its name is no file name, `outputs/` is no real folder, a path to write holds an
        entry that is no regular file, the deck's slide template is no file inside the project, or a builder refuses;
        before any file is replaced.
    common.locks.LockError
        If the cache lies inside a project folder, another writer holds the project lock, the project lies on no local
        file system, or the process's temporary folder lies inside a project folder.

    """
    common.locks.require_outside(cache)
    folder = Path(os.path.realpath(project))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, HELD):
        loaded = store.load_project(folder)
        pdfs.file_pdfs(folder, loaded)
        pdf_paths = {name: path.relative_to(folder / common.paths.PDFS).as_posix() for name, path in pdfs.pdf_files(folder).items()}
        settings = loaded.settings
        if settings.name in {"", ".", ".."} or "/" in settings.name:
            msg = f"project name {settings.name!r} is no file name; the outputs are named after it"
            raise ValueError(msg)
        listed = [kind for kind in _ORDER if kind in settings.outputs or kind == "bib"]
        paths = {kind: own_target(folder, common.paths.OUTPUTS, f"{settings.name}.{kind}") for kind in listed}
        report = own_target(folder, REPORT.parent, REPORT.name)
        own_target(folder, common.paths.RECORDS, common.paths.BUILD_STATE.name)
        state = read_state(folder)
        built: dict[str, bytes] = {}
        page = workbook = deck = None
        dark = {kind: kind not in settings.light_outputs for kind in _ORDER}
        if "html" in paths:
            graph = graph_data.project_graph(loaded)
            geometry = graph_layout.compute_overview(graph)
            rendered = graph_page.render_page(
                graph, geometry, pdf_base=_PDF_BASE, pdf_paths=pdf_paths, dark=dark["html"], architecture=loaded.architecture
            )
            built["html"], page = rendered.html.encode("utf-8"), rendered.diagnostics
        if "xlsx" in paths:
            built["xlsx"], workbook = xlsx.build_xlsx(loaded, pdf_paths, dark=dark["xlsx"])
        if "pptx" in paths:
            template = _template(folder, settings.slide_templates.get("dark" if dark["pptx"] else "light"))
            built["pptx"], deck = slides.build_slides(loaded, folder, cache, pdf_paths, date=date, dark=dark["pptx"], template=template)
        built["bib"], diagnostics = bib.render(checks.shown_project(loaded).works, settings.language)
        checked = report_module.render_report(folder, loaded, now.strftime(_STAMP), bib=diagnostics, previous=state.works)
        kept = {path: moved for kind, path in paths.items() if (moved := publish(folder, state, path, built[kind], now)) is not None}
        common.files.replace_text(report, checked, temporary=folder / common.paths.SLOT)
        state.works = report_module.record_hashes(loaded)
        _write_state(folder, state)
    return BuildResult(tuple(paths.values()), report, kept, page, workbook, deck)
