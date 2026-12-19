"""The review's checked rule as the outputs apply it: the current binding of each work's PDF and the item it cites.

Responsibilities:
  - Compute the current evidence binding of every work from the page texts of its filed PDF, and why a work has none
    (`current_bindings`), also from the cache alone without extracting a PDF (`extract=False`)
  - Decide whether an item of a work or resource is checked against the current binding of the work it cites
    (`cited_work`, `checked`), the one rule by which an output shows a text unmarked (D2)
  - Decide whether a work's bibliography is checked and name why not (`bibliography_problem`, `bibliography_problems`),
    the one rule by which an output shows a work's title unmarked and lists it in its build summary, and how it is
    verified (`bibliography_state`: by agent on the page images, by code on the page texts, or not), the three states an
    output shows, a title verified by agent with the one wording of every output (`AGENT_MARKERS`)
  - Name the one label every output shows for a work whose classification bundle is not checked
    (`CLASSIFICATION_LABELS`, decided by `checked` at the path `classification`), and why for each such work
    (`unchecked_classifications`), which the build summaries list beside the bibliographies

Design principles:
  - The page texts are read through the one route `extraction_inputs.pdf_pages`, so the binding belongs to the filed
    PDF whose sha256 the record names
  - Fail closed: a work without PDF record or sha256, with a missing file, a sha256 mismatch, a cache file the route
    refuses or a PDF that PDFium cannot read has no binding, so its items count as not checked; that one read names
    the concrete reason, which the build summaries show; a missing cache folder is refused
  - The cited work of an item: a work's own items its own key, a resource's `described_by` the work it names, a
    resource's `work_links[<id>]` that link's work, a resource's `product.setup` the work whose declared PDF its
    locator cites (`project_checks.cites_pdf`, the rule of the review's manifest); any other resource item has no binding
  - A read without extraction (`extract=False`) is read-only down to the page-text loader, which serves the cache entry
    alone and refuses a PDF without one, so no lookup ahead of it can be overtaken by a removed entry
  - The bibliography is one status: a bibliographic field of a work (`project_schema.BIBLIOGRAPHIC_PATHS`) counts as
    checked only while all four are checked against the work's current binding on one evidence
    (`project_checks.bibliography_basis`)

This module does NOT:
  - Write checks, verify quotes or render an output

"""

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker

from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

AGENT_MARKERS: Mapping[str, str] = MappingProxyType({"de": " [vom Agenten geprüft]", "en": " [verified by agent]"})  # after a title verified by agent
# the label of a work whose classification is not checked (`checked` at `classification`), outside every classification value
CLASSIFICATION_LABELS: Mapping[str, str] = MappingProxyType({"de": "Einordnung ungeprüft", "en": "Classification unchecked"})
_WORK_LINK = "work_links["
_SETUP = "product.setup"
_NO_WORKS: Mapping[str, schema.Work] = MappingProxyType({})


def current_bindings(
    project_dir: Path, project: store.Project, cache: Path, *, extract: bool = True
) -> tuple[Mapping[str, schema.EvidenceBinding], Mapping[str, str]]:
    """Return the current binding of each work whose filed PDF reads, and why each other work has none, by work key.

    Parameters
    ----------
    project_dir : Path
        Project folder; the PDFs lie in its `pdfs/`.
    project : store.Project
        The project loaded from that folder.
    cache : Path
        Existing page-text cache folder.
    extract : bool
        Whether a PDF without cached page texts is extracted and its texts published in the cache; False reads the cache
        only and gives such a work no binding, so its items count as not checked.

    Returns
    -------
    tuple[Mapping[str, schema.EvidenceBinding], Mapping[str, str]]
        Work key to the binding of its PDF's page texts, and work key to the reason of each work without one: no PDF
        declared, a PDF record without sha256, no cached page texts (with `extract` False), the refusal of
        `extraction_inputs.pdf_pages` (a missing file, a sha256 mismatch, a refused cache file) or a PDF that PDFium
        cannot read.

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist.

    """
    if not cache.is_dir():
        msg = f"cache folder {cache} does not exist"
        raise FileNotFoundError(msg)
    bindings: dict[str, schema.EvidenceBinding] = {}
    unbound: dict[str, str] = {}
    for key, work in project.works.items():
        if (pdf := work.metadata.pdf) is None or pdf.sha256 is None:
            unbound[key] = "no PDF declared" if pdf is None else f"the record of PDF {pdf.name} has no sha256"
            continue
        try:
            _, texts = inputs.pdf_pages(project_dir, work, cache, extract=extract)
        except (FileNotFoundError, ValueError) as error:  # a missing file or cache entry, a sha256 mismatch or a refused cache file: not checked
            unbound[key] = str(error)
            continue
        except pdfium.PdfiumError as error:  # PDFium cannot read the PDF: no page texts, not checked
            unbound[key] = f"PDF {pdf.name} cannot be read: {error}"
            continue
        bindings[key] = checks.binding(texts)
    return MappingProxyType(bindings), MappingProxyType(unbound)


def bibliography_state(bindings: Mapping[str, schema.EvidenceBinding], work: schema.Work) -> Literal["agent", "code"] | None:
    """Return how the work's bibliography is verified against the current binding of its PDF: by agent, by code, or None (unverified)."""
    basis = checks.bibliography_basis(work, bindings.get(work.key))
    return None if basis is None else "agent" if isinstance(basis, schema.ImageBinding) else "code"


def bibliography_problem(bindings: Mapping[str, schema.EvidenceBinding], work: schema.Work) -> str | None:
    """Return why the work's bibliography is not checked against the current binding of its PDF, None when all four fields are.

    A work without current binding is not checked; `current_bindings` names the concrete reason.
    """
    binding = bindings.get(work.key)
    if binding is None:
        return "no current binding of its PDF"
    if bibliography_state(bindings, work) is not None:
        return None
    unchecked = sorted(path for path in schema.BIBLIOGRAPHIC_PATHS if not checks.is_checked(work, path, binding))
    return f"missing or stale checks of {', '.join(unchecked)}" if unchecked else checks.MIXED_EVIDENCE


def bibliography_problems(bindings: Mapping[str, schema.EvidenceBinding], unbound: Mapping[str, str], project: store.Project) -> Mapping[str, str]:
    """Return why the bibliography is not checked, by key of each such work in project order.

    `bindings` and `unbound` are the two results of one `current_bindings` call: a work without binding has the reason
    that read gave, any other work the missing or stale checks of `bibliography_problem`.
    """
    problems = ((key, unbound.get(key) or bibliography_problem(bindings, work)) for key, work in project.works.items())
    return MappingProxyType({key: problem for key, problem in problems if problem is not None})


def unchecked_classifications(
    bindings: Mapping[str, schema.EvidenceBinding], unbound: Mapping[str, str], project: store.Project
) -> Mapping[str, str]:
    """Return why the classification is not checked, by key of each such work in project order (the results of one `current_bindings`)."""
    unchecked = (key for key, work in project.works.items() if not checked(bindings, work, "classification"))
    return MappingProxyType({key: unbound.get(key, "missing or stale check of classification") for key in unchecked})


def cited_work(owner: schema.Work | schema.Resource, path: str, works: Mapping[str, schema.Work]) -> str | None:
    """Return the key of the work whose PDF the item at the path cites, None for a resource item that cites none.

    A resource's `product.setup` cites the first of the works, in their order, whose declared PDF its locator cites
    (`project_checks.cites_pdf`, the rule of the review's manifest); a catalogue setup cites none.

    Raises
    ------
    LookupError
        If a `work_links[<id>]` path names no link of the resource.

    """
    if isinstance(owner, schema.Work):
        return owner.key
    if path == "described_by" and owner.described_by is not None:
        return owner.described_by.work
    if path.startswith(_WORK_LINK) and isinstance(link := schema.resolve_field(owner, path), schema.ResourceWorkLink):
        return link.work
    if path == _SETUP and owner.product is not None and (setup := owner.product.setup) is not None:
        return next((key for key, work in works.items() if checks.cites_pdf(setup.locator, work)), None)
    return None


def checked(
    bindings: Mapping[str, schema.EvidenceBinding],
    owner: schema.Work | schema.Resource,
    path: str,
    *,
    works: Mapping[str, schema.Work] = _NO_WORKS,
) -> bool:
    """Return whether the item at the path is checked against the current binding of the work it cites (`cited_work`).

    A bibliographic field of a work counts as checked only while all four are (`bibliography_problem`). `works` are the
    project's works, among which a resource's `product.setup` finds the work it cites; without them a setup counts as
    not checked (the outputs that show no setup pass none).

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record (`project_checks.is_checked`).

    """
    if isinstance(owner, schema.Work) and path in schema.BIBLIOGRAPHIC_PATHS:
        return bibliography_problem(bindings, owner) is None
    work = cited_work(owner, path, works)
    return checks.is_checked(owner, path, bindings.get(work) if work is not None else None)
