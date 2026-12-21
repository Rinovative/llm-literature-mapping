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
  - Publish each under the new name `<name>_<YYYY-MM-DD_HHMM>.<html|xlsx|pptx|bib>` in `outputs/` and the report as
    `records/reports/build-<YYYY-MM-DD_HHMM>.md` (both folders created when missing) through the project's write slot
    (`common.paths.SLOT`), and return the written paths with each output's summary
  - Give the new path of a file in a project's own folder (`new_target`) and the stamp format (`STAMP`), which
    `outputs_bib_subset` shares

Design principles:
  - A build never replaces a file: every name, the report's included, is checked before anything is built, so a second
    build in the same minute refuses and leaves the first files as they are; the files are written only after all are built
  - One implementation per output: this module only orchestrates the builders and owns no layout or marking; it alone
    reads the theme settings and passes each builder its theme explicitly

This module does NOT:
  - Choose the build time or the deck's date (the caller passes them), verify quotes or change a record

"""

import datetime as dt
import os
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from llm_literature_mapping import common
from llm_literature_mapping.project import project_pdfs as pdfs
from llm_literature_mapping.project import project_store as store

from . import outputs_bib as bib
from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout
from . import outputs_graph_page as graph_page
from . import outputs_report as report_module
from . import outputs_slides as slides
from . import outputs_xlsx as xlsx

STAMP = "%Y-%m-%d_%H%M"  # the build time in every file name a build or a subset writes
HELD = "another writer of the project runs"
_PDF_BASE = f"../{common.paths.PDFS.as_posix()}/"  # from `outputs/` to the project's PDFs (siblings of `outputs/`), as the workbook links them
_ORDER = ("html", "xlsx", "pptx", "bib")  # the `.bib` is written by every build


@dataclass(frozen=True, slots=True)
class BuildResult:
    """The written output files in output order (the `.bib` last), the written check report and the summary of each output (None when not listed)."""

    files: tuple[Path, ...]
    report: Path
    page: graph_page.PageDiagnostics | None
    xlsx: xlsx.XlsxSummary | None
    slides: slides.SlidesSummary | None


def new_target(folder: Path, subfolder: Path, file_name: str) -> Path:
    """Return the new path of `file_name` in the project's own `subfolder` (created); refuse an existing file or a path leaving the project."""
    target = folder / subfolder
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        msg = f"{target} is no real folder; a build writes only into the project's own folders"
        raise ValueError(msg)
    common.files.ensure_folders(target)
    path, owner = common.locks.resolve_new(target / file_name)  # an existing entry refuses
    if owner != folder:
        msg = f"{path} lies in {owner}, not in the project {folder} the build holds"
        raise common.locks.LockError(msg)
    return path


def _targets(folder: Path, name: str, outputs: Collection[str], stamp: str) -> dict[str, Path]:
    """Return the new path of each listed output and the `.bib` in `outputs/`, creating that folder; refuse any that exists or leaves the project."""
    if name in {"", ".", ".."} or "/" in name:
        msg = f"project name {name!r} is no file name; the outputs are named after it"
        raise ValueError(msg)
    return {kind: new_target(folder, common.paths.OUTPUTS, f"{name}_{stamp}.{kind}") for kind in _ORDER if kind in outputs or kind == "bib"}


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
    """Build the outputs a project lists and its `.bib` and write them as new files into its `outputs/` under the project lock.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; its real path is locked, loaded and written into.
    cache : Path
        Existing cache folder outside every project, whose `pages/` serves the deck's page texts.
    now : datetime.datetime
        The build time, which names the files (`<name>_<YYYY-MM-DD_HHMM>`).
    date : datetime.date
        The date the deck shows.

    Returns
    -------
    BuildResult
        The written files, the written check report and the summary of each built output.

    Raises
    ------
    ValueError
        If the project does not load, its name is no file name, `outputs/` is no real folder, the deck's slide template
        is no file inside the project, or a builder refuses.
    FileExistsError
        If a file of this build's names exists, before anything is built.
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
        stamp = now.strftime(STAMP)
        paths = _targets(folder, settings.name, settings.outputs, stamp)
        report = new_target(folder, common.paths.REPORTS, report_module.report_name(stamp))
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
        built["report"] = report_module.render_report(folder, loaded, stamp, bib=diagnostics).encode("utf-8")
        for kind, path in (*paths.items(), ("report", report)):
            common.files.write_new_bytes(path, built[kind], temporary=folder / common.paths.SLOT)
    return BuildResult(tuple(paths.values()), report, page, workbook, deck)
