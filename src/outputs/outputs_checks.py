"""The review's checked rule as the outputs apply it: the current binding of each work's PDF and the item it cites.

Responsibilities:
  - Compute the current evidence binding of every work from the page texts of its filed PDF (`current_bindings`)
  - Decide whether an item of a work or resource is checked against the current binding of the work it cites
    (`checked`), the one rule by which an output shows a text unmarked (D2)

Design principles:
  - The page texts are read through the one route `extraction_inputs.pdf_pages`, so the binding belongs to the filed
    PDF whose sha256 the record names
  - Fail closed: a work without PDF record or sha256, with a missing file, a sha256 mismatch or a cache file the route
    refuses has no binding, so its items count as not checked; a missing cache folder is refused
  - The cited work of an item: a work's own items its own key, a resource's `described_by` the work it names, a
    resource's `work_links[<id>]` that link's work; any other resource item has no binding

This module does NOT:
  - Write checks, verify quotes or render an output

"""

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from src.extraction import extraction_inputs as inputs
from src.project import project_checks as checks
from src.project import project_schema as schema
from src.project import project_store as store

_WORK_LINK = "work_links["


def current_bindings(project_dir: Path, project: store.Project, cache: Path) -> Mapping[str, schema.EvidenceBinding]:
    """Return the current binding of each work whose filed PDF reads, by work key.

    Parameters
    ----------
    project_dir : Path
        Project folder; the PDFs lie in its `pdfs/`.
    project : store.Project
        The project loaded from that folder.
    cache : Path
        Existing page-text cache folder.

    Returns
    -------
    Mapping[str, schema.EvidenceBinding]
        Work key to the binding of its PDF's page texts; a work without PDF record or sha256, with a missing file, a
        sha256 mismatch or a refused cache file has no entry.

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist.

    """
    if not cache.is_dir():
        msg = f"cache folder {cache} does not exist"
        raise FileNotFoundError(msg)
    bindings: dict[str, schema.EvidenceBinding] = {}
    for key, work in project.works.items():
        if work.metadata.pdf is None or work.metadata.pdf.sha256 is None:
            continue
        try:
            _, texts = inputs.pdf_pages(project_dir, work, cache)
        except (FileNotFoundError, ValueError):  # a missing file, a sha256 mismatch or a refused cache file: not checked
            continue
        bindings[key] = checks.binding(texts)
    return MappingProxyType(bindings)


def checked(bindings: Mapping[str, schema.EvidenceBinding], owner: schema.Work | schema.Resource, path: str) -> bool:
    """Return whether the item at the path is checked against the current binding of the work it cites.

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record (`project_checks.is_checked`).

    """
    work: str | None = None
    if isinstance(owner, schema.Work):
        work = owner.key
    elif path == "described_by" and owner.described_by is not None:
        work = owner.described_by.work
    elif path.startswith(_WORK_LINK) and isinstance(link := schema.resolve_field(owner, path), schema.ResourceWorkLink):
        work = link.work
    return checks.is_checked(owner, path, bindings.get(work) if work is not None else None)
