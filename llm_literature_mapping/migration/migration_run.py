"""Migration of one legacy literature project into a new project folder (docs/PLAN.md section 4.8).

Responsibilities:
  - Validate the migration config: settings, legacy page, PDF root, graph columns and the optional workbook (with its
    tier and further physics labels), deck and catalogue sections with their column roles
  - Read the legacy sources, build the records from the page, merge the workbook, deck and catalogue readings and
    resolve last the alternatives the migration rules decide (`migration_rules.resolve`)
  - Write the project folder with its contradiction report and PDF source list, copy each listed legacy PDF into `pdfs/`
    under its PDF name (`project_store.copy_pdf`, verified against the record's sha256), prove it with `load_project` and
    publish it under a new path

Design principles:
  - `MigrationConfig` is the one validation of the config, read with `project_store.read_yaml` (a repeated key refuses
    it): relative paths resolve against the config file's folder and must then name an existing file (the PDF root an
    existing folder); deck labels and header names are non-blank and unique, compared exactly as their readers do
  - A workbook or deck that its reader cannot open as such a document is a ValueError naming the file
  - A folder is published only after `load_project` accepted it: it is written in a new sibling `<out>.partial-<random>`;
    `out` must not exist (a dangling symlink counts), is claimed with `mkdir` and replaced by the rename, which fails once
    anything was written into it; on every failure the partial folder stays for inspection
  - Durable on return: every file and folder of the partial folder, the PDF copies included, is fsynced before the
    rename (`common.files.sync_tree`), and the parent of `out` with every folder above it up to the mount after it
    (`common.files.sync_path`), so a crash never loses the published folder or finds it incomplete
  - `out` is resolved first (its parent, so a symlinked parent counts) and every write uses the resolved path, which must
    lie outside the resolved PDF root and every project folder (`common.locks.require_outside`); a PDF copy never
    replaces a file (`project_store.copy_pdf`), so two works that declare one PDF name refuse the write
  - Records are written through `project_store.write_record`, so the folder holds the deterministic dumps

This module does NOT:
  - Map or merge any field itself, change the legacy PDF root (it is only read), write anything under an existing path or
    decide the final storage place

Notes:
  Folder layout: `project.yaml`, `taxonomy/<seven files>.yaml`, `works/<key>.yaml`, `resources/<key>.yaml`,
  `pdfs/<PDF name>` (one copy per row of the PDF source list, so two works that share a legacy PDF each get their own),
  `reports/migration.md` (`migration_report.render_report`), `reports/pdf_sources.tsv` (`project_store.PDF_SOURCES`
  with work key, PDF name, legacy path relative to the PDF root and sha256; one row per work whose legacy PDF exists,
  each line by `project_store.pdf_sources_row`) and `reports/legacy_unmapped.json`
  (`MigratedProject.unmapped` in legacy order: the legacy values the data model has no field for, by legacy path).

"""

import json
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import fields
from pathlib import Path
from typing import Annotated, Self

import yaml
from openpyxl.utils.exceptions import InvalidFileException
from pptx.exc import PackageNotFoundError
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from llm_literature_mapping import common
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import migration_deck as deck
from . import migration_merge as merge
from . import migration_page as page
from . import migration_records as records
from . import migration_report as report
from . import migration_rules as rules
from . import migration_workbook as workbook

_UNREADABLE = (InvalidFileException, zipfile.BadZipFile, PackageNotFoundError)  # a reader's refusal of a file that is no such document


def _resolve(value: Path, info: ValidationInfo) -> Path:
    """Resolve a relative path against the `base` folder of the validation context, when one is given."""
    base = info.context.get("base") if isinstance(info.context, dict) else None
    return (base / value).resolve() if base is not None and not value.is_absolute() else value


def _existing(check: Callable[[Path], bool], what: str) -> AfterValidator:
    """Return a validator that refuses a path the check rejects (it follows `_resolve`)."""

    def validate(value: Path) -> Path:
        if not check(value):
            msg = f"{value} is not an existing {what}"
            raise ValueError(msg)
        return value

    return AfterValidator(validate)


def _filled(value: str) -> str:
    """Refuse a text that is blank after `strip()`, which no stripped deck or sheet text can match."""
    if not value.strip():
        msg = "must not be blank"
        raise ValueError(msg)
    return value


_ConfigFile = Annotated[Path, AfterValidator(_resolve), _existing(Path.is_file, "file")]
_ConfigFolder = Annotated[Path, AfterValidator(_resolve), _existing(Path.is_dir, "folder")]
_Label = Annotated[str, AfterValidator(_filled)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _roles(columns: dict[str, str], header: list[str], roles: type[merge.WorkbookColumns | merge.CatalogueColumns]) -> dict[str, str]:
    """Refuse a repeated header name and column roles that differ from the dataclass fields or name a column the header lacks."""
    if repeated := sorted({name for name in header if header.count(name) > 1}):
        msg = f"header repeats names: {repeated}"
        raise ValueError(msg)
    expected = {item.name for item in fields(roles)}
    if set(columns) != expected:
        missing, unknown = sorted(expected - set(columns)), sorted(set(columns) - expected)
        msg = f"columns must name exactly the roles of {roles.__name__}; missing {missing}, unknown {unknown}"
        raise ValueError(msg)
    if absent := sorted(set(columns.values()) - set(header)):
        msg = f"columns name headers that are not in header: {absent}"
        raise ValueError(msg)
    return columns


class WorkbookSection(_Section):
    """The implementation sheet of the legacy workbook: header in column order, the column of each role, tier labels.

    `physics_labels` maps further physics labels of the sheet to taxonomy physics codes, an empty list dropping the
    label; `migration_merge.merge_workbook` refuses a taxonomy label, a code outside the taxonomy and two labels that are
    equal after whitespace collapse.
    """

    path: _ConfigFile
    sheet: str
    header: list[_Label]
    columns: dict[str, str]
    tiers: dict[str, str]
    physics_labels: dict[_Label, list[str]] = {}

    @model_validator(mode="after")
    def _check_roles(self) -> Self:
        _roles(self.columns, self.header, merge.WorkbookColumns)
        return self


class DeckSection(_Section):
    """The legacy deck: each matrix column key to its deck labels, the column's own label first."""

    path: _ConfigFile
    columns: dict[str, Annotated[list[_Label], Field(min_length=1)]]

    @model_validator(mode="after")
    def _check_labels(self) -> Self:
        """Refuse a label under several columns: the reader compares labels exactly, so one cell would fill each of them."""
        labels = [label for column in self.columns.values() for label in set(column)]
        if shared := sorted({label for label in labels if labels.count(label) > 1}):
            msg = f"deck.columns name a label under several columns: {shared}"
            raise ValueError(msg)
        return self


class CatalogueSection(_Section):
    """The product catalogue sheet: header in column order and the column of each role."""

    path: _ConfigFile
    sheet: str
    header: list[_Label]
    columns: dict[str, str]

    @model_validator(mode="after")
    def _check_roles(self) -> Self:
        _roles(self.columns, self.header, merge.CatalogueColumns)
        return self


class MigrationConfig(_Section):
    """The validated input of one migration."""

    settings: schema.ProjectSettings
    page: _ConfigFile
    pdf_root: _ConfigFolder
    graph_columns: dict[str, str]
    workbook: WorkbookSection | None = None
    deck: DeckSection | None = None
    catalogue: CatalogueSection | None = None

    @model_validator(mode="after")
    def _check_columns(self) -> Self:
        known = {column.key for column in self.settings.matrix.columns} if self.settings.matrix else set()
        named = set(self.graph_columns.values()) | (set(self.deck.columns) if self.deck else set())
        if unknown := sorted(named - known):
            msg = f"graph_columns or deck.columns name columns that settings.matrix does not have: {unknown}"
            raise ValueError(msg)
        targets = list(self.graph_columns.values())
        if shared := sorted({column for column in targets if targets.count(column) > 1}):
            msg = f"graph_columns map several conservation keys to one matrix column: {shared}"
            raise ValueError(msg)
        return self


def load_config(path: Path) -> MigrationConfig:
    """Read and validate a migration config; relative paths resolve against the config file's folder.

    Raises
    ------
    ValueError
        If the file is no valid YAML, repeats a key or the content violates `MigrationConfig` (pydantic's ValidationError is one).

    """
    try:
        data = store.read_yaml(path)
    except (ValueError, yaml.YAMLError) as error:
        msg = f"{path}: invalid YAML: {error}"
        raise ValueError(msg) from error
    return MigrationConfig.model_validate(data, context={"base": path.resolve().parent})


@contextmanager
def _opening(path: Path) -> Iterator[None]:
    """Turn a reader's refusal of a file that is no document of its kind into a ValueError naming the file."""
    try:
        yield
    except _UNREADABLE as error:
        msg = f"{path}: not a readable document: {error}"
        raise ValueError(msg) from error


def migrate(config: MigrationConfig) -> records.MigratedProject:
    """Read the legacy sources of the config, build the records from the page, merge the configured readings and apply the rules.

    Raises
    ------
    ValueError
        If a source violates its reader's contract or a workbook or deck cannot be opened as one (the message names the
        file), or `workbook.physics_labels` names a taxonomy label or a code outside the taxonomy or two labels that are
        equal after whitespace collapse.

    """
    project = records.build_project(page.read_legacy_page(config.page), config.settings, graph_columns=config.graph_columns, pdf_root=config.pdf_root)
    if (sheet := config.workbook) is not None:
        with _opening(sheet.path):
            rows = workbook.read_sheet(sheet.path, sheet.sheet, sheet.header)
        columns = merge.WorkbookColumns(**sheet.columns)
        project = merge.merge_workbook(project, rows, columns, sheet=sheet.sheet, tiers=sheet.tiers, physics_labels=sheet.physics_labels)
    if (slides := config.deck) is not None:
        with _opening(slides.path):
            entries = deck.read_deck_entries(slides.path, [tuple(labels) for labels in slides.columns.values()])
        project = merge.merge_deck(project, entries, slides.columns)
    if (catalogue := config.catalogue) is not None:
        with _opening(catalogue.path):
            rows = workbook.read_sheet(catalogue.path, catalogue.sheet, catalogue.header)
        project = merge.merge_catalogue(project, rows, merge.CatalogueColumns(**catalogue.columns), sheet=catalogue.sheet)
    return rules.resolve(project)


def _pdf_sources(project: records.MigratedProject, pdf_root: Path) -> str:
    """Return the TSV of the legacy PDF behind each work's PDF name, in the store's format (`project_store.pdf_sources_row`)."""
    rows = [store.PDF_SOURCES_HEADER]
    for key, path in project.pdf_sources.items():
        pdf = project.works[key].metadata.pdf
        rows.append((key, pdf.name if pdf else "", path.relative_to(pdf_root).as_posix(), (pdf.sha256 if pdf else None) or ""))
    return "".join(map(store.pdf_sources_row, rows))


def write_project(project: records.MigratedProject, out: Path, *, pdf_root: Path) -> None:
    """Write the migrated project as a new, validated project folder.

    Parameters
    ----------
    project : MigratedProject
        The migrated records and issues.
    out : Path
        New project folder outside the PDF root and every project; its parent is resolved first, only the resolved path
        is written, and the parent is created when missing.
    pdf_root : Path
        Folder the project's legacy PDF paths are written relative to (the config's `pdf_root`); it is only read.

    Raises
    ------
    FileExistsError
        If `out` exists (a dangling symlink included), before anything is written, or appears before the publication, or
        two listed works declare one PDF name (a PDF copy never replaces another).
    ValueError
        If a work in `project.pdf_sources` has no PDF record with a sha256 to verify its copy against or `out` lies inside
        the resolved PDF root (both before anything is written), a copied PDF's sha256 differs from its record's (the
        legacy PDF changed since `migrate`) or `load_project` refuses the written folder.
    common.locks.LockError
        If the resolved parent of `out` lies inside a project folder (`common.locks.require_outside`), before anything is
        written.
    OSError
        If anything was written into the claimed `out` before the rename.

    Notes
    -----
    On every failure after the checks of `out` the partial folder `<out>.partial-<random>` stays for inspection.

    """
    copies = {key: (pdf.name, pdf.sha256) for key in project.pdf_sources if (pdf := project.works[key].metadata.pdf) and pdf.sha256 is not None}
    if unverifiable := [key for key in project.pdf_sources if key not in copies]:
        msg = f"the PDF source list names works without a PDF record with a sha256 to verify the copy against: {unverifiable}"
        raise ValueError(msg)
    out = out.parent.resolve() / out.name  # every write below uses it, so a symlinked parent cannot lead into the PDF root
    if out.is_relative_to(root := pdf_root.resolve()):
        msg = f"{out} lies inside the legacy PDF root {root}, which the migration only reads"
        raise ValueError(msg)
    if out.exists(follow_symlinks=False):
        msg = f"{out} exists; the migration writes only a new folder"
        raise FileExistsError(msg)
    common.locks.require_outside(out.parent)  # a new project folder lies inside no project, whose lock the migration does not hold
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix=f"{out.name}.partial-", dir=out.parent))
    for name in ("taxonomy", "works", "resources", "reports", "pdfs"):
        (partial / name).mkdir()
    store.write_record(partial / "project.yaml", project.settings)
    for item in fields(store.Taxonomy):
        store.write_record(partial / "taxonomy" / f"{item.name}.yaml", getattr(project.taxonomy, item.name))
    for key, work in project.works.items():
        store.write_record(partial / "works" / f"{key}.yaml", work)
    for key, resource in project.resources.items():
        store.write_record(partial / "resources" / f"{key}.yaml", resource)
    common.files.write_new_text(partial / "reports" / "migration.md", report.render_report(project))
    common.files.write_new_text(partial / store.PDF_SOURCES, _pdf_sources(project, pdf_root))
    unmapped = json.dumps(dict(project.unmapped), ensure_ascii=False, indent=2) + "\n"
    common.files.write_new_text(partial / "reports" / "legacy_unmapped.json", unmapped)
    for key, (name, sha256) in copies.items():
        store.copy_pdf(project.pdf_sources[key], partial / "pdfs" / name, sha256)
    store.load_project(partial)
    common.files.sync_tree(partial)  # every file and folder durable before the rename publishes them
    try:
        out.mkdir()  # claims the name atomically; refuses any entry that appeared meanwhile, a dangling symlink included
    except FileExistsError as error:
        msg = f"{out} appeared during the migration; the validated folder stays at {partial}"
        raise FileExistsError(msg) from error
    partial.rename(out)  # replaces only the empty folder claimed above and fails once anything was written into it
    common.files.sync_path(out.parent)  # its entry and each folder created above it
