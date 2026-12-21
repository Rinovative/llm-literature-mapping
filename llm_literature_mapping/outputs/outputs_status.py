"""State of a literature project for the operating agent: what is filled and what is still open.

Responsibilities:
  - Load the project (`project_store.load_project`, whose refusal lists every error) unless the caller passes its own
    load (the build's one load), and its candidate ledger when one exists (`project_candidates.load`)
  - Count the shown works (`outputs_checks.shown_project`) with and without PDF, the excluded works and the resources;
    the evidence items of the shown works and the resources by their status (`evidence_items`: the graph projection's
    items of those owners, `outputs_graph_data.project_graph`, plus every stored slide statement of the shown works,
    `outputs_checks.slide_statements`, the statuses of `outputs_checks.item_status`); every other work count and key
    list holds shown works only
  - List those evidence items once (`evidence_items`), which the check report also draws its open lists and quotes from
  - Name the works whose bibliography was not found (`outputs_checks.bibliography_found`), whose stored classification
    the project would refuse (`project_store.classification_problems`) and the core works without slide texts
    (`outputs_slides.has_texts`, the deck's own test)
  - Count the candidates and those a work holds (`project_candidates.holder`), and the PDFs in `inbox/` and `records/fetched/`
    whose bytes no work's record holds (by sha256), the PDFs an import would still take; both read every work, an
    excluded one included, since it stays in the project

Design principles:
  - Read only: no lock, no write; every rule is the one its owner applies, none is repeated here

This module does NOT:
  - Read page texts, verify quotes, query an API or print anything (`cli_status` does)

"""

import hashlib
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import get_args

from llm_literature_mapping import common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_slides as slides

_WAITING = (common.paths.INBOX, common.paths.FETCHED)  # the folders an import reads by default


@dataclass(frozen=True, slots=True)
class ProjectStatus:
    """Counts of a valid project; the key tuples are in project order, `candidates` None without a ledger."""

    works: int
    with_pdf: int
    excluded: int
    resources: int
    evidence: Mapping[str, int]
    not_found: tuple[str, ...]
    refused_classifications: Mapping[str, tuple[str, ...]]
    without_slide_texts: tuple[str, ...]
    candidates: tuple[int, int] | None
    waiting: Mapping[str, int]

    @property
    def without_pdf(self) -> int:
        """The shown works without a filed PDF."""
        return self.works - self.with_pdf


def _waiting(folder: Path, held: set[str]) -> dict[str, int]:
    """Return per default import folder the PDFs (recursively, suffix `.pdf` in any case) whose sha256 no work holds."""
    counts: dict[str, int] = {}
    for name in _WAITING:
        files = [path for path in (folder / name).rglob("*") if path.suffix.lower() == ".pdf" and path.is_file()] if (folder / name).is_dir() else []
        counts[name.as_posix()] = sum(hashlib.sha256(path.read_bytes()).hexdigest() not in held for path in files)
    return counts


def evidence_items(project: store.Project) -> Sequence[tuple[str, str, str, str]]:
    """Return owner id, item path, text and status of every evidence item of the shown works and the resources.

    The graph projection's items first (a resource's owner id is its node id, never a work key), then the stored slide
    statements of the shown works; an excluded work's items are left out.
    """
    works = checks.shown_project(project).works
    graph = graph_data.project_graph(project).evidence
    items = [(item.owner, item.path, item.text, item.status) for item in graph if item.owner in works or item.owner not in project.works]
    slides_of = ((key, work, path, statement) for key, work in works.items() for path, statement in checks.slide_statements(work))
    return items + [(key, path, statement.text, checks.item_status(work, path)) for key, work, path, statement in slides_of]


def project_status(folder: Path, *, project: store.Project | None = None) -> ProjectStatus:
    """Return the state of a project folder.

    Parameters
    ----------
    folder : Path
        The project folder, whose candidate ledger, `inbox/` and `records/fetched/` are read.
    project : store.Project, optional
        The project as `store.load_project(folder)` returned it to the caller, so a build loads it once; loaded here
        when None.

    Raises
    ------
    ValueError
        If the project does not load or its candidate ledger is invalid; the message lists every violation.

    """
    project = store.load_project(folder) if project is None else project
    shown = checks.shown_project(project)
    works = shown.works.values()
    evidence = Counter(mark for *_, mark in evidence_items(project))
    refused = {
        work.key: tuple(problems)
        for work in works
        if (problems := store.classification_problems(work.classification, project.settings, project.taxonomy, stored=work.classification))
    }
    ledger = None
    if os.path.lexists(folder / common.paths.CANDIDATES):
        loaded = candidates.load(folder)
        ledger = (len(loaded.candidates), sum(candidates.holder(item, project.works) is not None for item in loaded.candidates.values()))
    pdfs = [work.metadata.pdf for work in works if work.metadata.pdf is not None]
    filed = {work.metadata.pdf.sha256 for work in project.works.values() if work.metadata.pdf and work.metadata.pdf.sha256}  # excluded too
    return ProjectStatus(
        works=len(works),
        with_pdf=len(pdfs),
        excluded=len(project.works) - len(works),
        resources=len(project.resources),
        evidence=MappingProxyType({status: evidence[status] for status in get_args(checks.Status)}),
        not_found=tuple(work.key for work in works if not checks.bibliography_found(work)),
        refused_classifications=MappingProxyType(refused),
        without_slide_texts=tuple(work.key for work in works if work.classification.core and not slides.has_texts(work)),
        candidates=ledger,
        waiting=MappingProxyType(_waiting(folder, filed)),
    )
