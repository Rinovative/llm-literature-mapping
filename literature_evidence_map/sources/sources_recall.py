"""Recall of a search project against the works of a reference project, the scoring of the author's internal recall test.

Responsibilities:
  - Export the reference of a project (`export_reference`): per work its key, tier, normalised DOI, OpenAlex id, title
    and year, sorted by key, with the project's name and its core tiers; a work without a tier of `project.yaml` refuses
    the export with one error that lists every such work
  - Score a search project against a reference (`score`): count the reference works found per tier and pooled over the
    core tiers, the pass rule, and every miss with its cause and the project's candidates of the same title
  - Render the German report of a score (`render_markdown`) and its verdict line (`verdict`)

Design principles:
  - Offline and read-only: `score` reads the works and the candidate ledger of the search project under the project lock
    (`common.locks.hold_project`, on a local file system), so no search changes them while it reads, and writes nothing
    but that lock file when it is missing; the same files and reference give the same `Recall`
  - A closed matching rule: a work is found when a candidate or a work of the search project has the work's OpenAlex id
    or its normalised DOI; a title is only a diagnostic and never counts
  - Fail closed: a reference with repeated, unsorted or unnormalised entries or without a core work is refused with
    `ValueError`, a held lock with `common.locks.LockError`; `score` checks the core works again, as the lists of a
    validated reference stay mutable

This module does NOT:
  - Run or isolate the search, query an API for coverage, or write files (scripts/recall_test.py writes them)

Notes:
  The recall test measures how much of a known reference set a search finds; it is an internal tool of the author, not
  needed to use the tool (`docs/development.md`).
  Counts (`TierRecall`):
    `total` works, `identified` those with an OpenAlex id, `found` those a candidate or a work of the search project
    matches.
  Pass rule:
    `required` is the smallest integer at least 9/10 of the core total (exact fraction, 162 for 179); the search passes
    when the core works found reach it. The isolated search project (`scripts/recall_test.py`, Notes) holds the search to
    score only.

"""

import math
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_typography as typography

REQUIRED_SHARE = Fraction(9, 10)  # the share of the core works a search must find
_HELD = "a search or another writer of the project runs"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)  # as `project_schema` records


class ReferenceWork(_Record):
    """A work of the reference: key, tier, normalised DOI, OpenAlex id, title and year."""

    key: schema.WorkKey
    tier: str
    doi: str | None
    openalex_id: schema.OpenAlexId | None
    title: str
    year: int | None


class Reference(_Record):
    """The reference of a recall test: the project's name, its core tiers in `project.yaml` order and its works by key."""

    name: str
    core_tiers: list[str]
    works: list[ReferenceWork]

    @model_validator(mode="after")
    def _check_works(self) -> Self:
        """Refuse works not sorted by key or with a repeated key, a DOI that is not normalised, and no work of a core tier."""
        keys = [work.key for work in self.works]
        if keys != sorted(set(keys)):
            msg = "reference works must be sorted by key, each key once"
            raise ValueError(msg)
        if not any(work.tier in self.core_tiers for work in self.works):  # 90 % of nothing would pass any search
            msg = f"the reference holds no work of a core tier {self.core_tiers}"
            raise ValueError(msg)
        if unnormalised := [work.key for work in self.works if work.doi is not None and work.doi != (schema.normalize_doi(work.doi) or None)]:
            msg = f"reference works with a DOI that is not normalised: {unnormalised}"
            raise ValueError(msg)
        return self


class TierRecall(_Record):
    """The counts of a group of reference works: those with an OpenAlex id and those found."""

    total: int
    identified: int
    found: int


class Miss(_Record):
    """A reference work the search did not find, with the cause and the ids of the project's candidates of the same title."""

    key: schema.WorkKey
    tier: str
    cause: Literal["unidentified", "not_found"]
    title_candidates: list[schema.OpenAlexId]


class Recall(_Record):
    """The recall of a search project against a reference, per tier and pooled over the core tiers, with the verdict."""

    reference_project: str
    tiers: dict[str, TierRecall]
    core: TierRecall
    required: int
    passed: bool
    misses: list[Miss]


def _title(text: str) -> str:
    """Return the title as compared: cleaned, casefolded, whitespace collapsed."""
    return " ".join(typography.clean_title(text).casefold().split())


def _count(works: Sequence[ReferenceWork], found: Mapping[str, bool]) -> TierRecall:
    """Return the counts of the works."""
    return TierRecall(total=len(works), identified=sum(work.openalex_id is not None for work in works), found=sum(found[work.key] for work in works))


def export_reference(folder: Path) -> Reference:
    """Return the reference of a project: its works sorted by key with tier, normalised DOI, OpenAlex id, title and year.

    Raises
    ------
    ValueError
        If the project does not load (`project_store.load_project`), or works hold no tier of `settings.tiers`; the
        message lists every such work.

    """
    project = store.load_project(folder)
    tiers = [tier.key for tier in project.settings.tiers]
    works: list[ReferenceWork] = []
    unknown: list[str] = []
    for key, work in project.works.items():
        tier, metadata = work.classification.tier, work.metadata
        if tier is None or tier not in tiers:
            unknown.append(f"- {key}: tier {tier!r}")
            continue
        doi = None if metadata.doi is None else schema.normalize_doi(metadata.doi) or None
        works.append(ReferenceWork(key=key, tier=tier, doi=doi, openalex_id=metadata.openalex_id, title=metadata.title, year=metadata.year))
    if unknown:
        raise ValueError("\n".join([f"reference {folder}: works without a tier of {common.paths.PROJECT_FILE} {tiers}:", *unknown]))
    core = [tier.key for tier in project.settings.tiers if tier.core]
    return Reference(name=project.settings.name, core_tiers=core, works=sorted(works, key=lambda work: work.key))


def score(folder: Path, reference: Reference) -> Recall:
    """Score the candidates and works of a search project against a reference, read under the project lock; no output is written.

    Parameters
    ----------
    folder : Path
        The search project's folder, with its works and candidate ledger; it must lie on a local file system, and its lock
        file is created when missing.
    reference : Reference
        The reference `export_reference` returned or its file holds.

    Returns
    -------
    Recall
        Per tier (core tiers first, then the others in reference order) and pooled over the core tiers the counts, the
        required core count and the verdict, and the misses sorted by key.

    Raises
    ------
    ValueError
        If `project.yaml`, a work or the ledger is invalid, or the reference holds no work of a core tier.
    common.locks.LockError
        If the project lock is held (`common.locks.hold_project`) or the folder lies on no local file system.

    """
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):  # one state of the project: no search writes meanwhile
        project = store.load_project(folder)
        ledger = candidates.load(folder, project.exclusions)
    works = [work.metadata for work in project.works.values()]
    ids = {*ledger.candidates, *(metadata.openalex_id for metadata in works if metadata.openalex_id)}
    dois = {candidate.doi for candidate in ledger.candidates.values() if candidate.doi}
    dois |= {schema.normalize_doi(metadata.doi) for metadata in works if metadata.doi}  # a work without id or DOI matches no reference work
    titles: dict[str, list[str]] = {}
    for candidate in ledger.candidates.values():
        titles.setdefault(_title(candidate.title), []).append(candidate.id)
    found = {work.key: work.openalex_id in ids or work.doi in dois for work in reference.works}
    order = list(dict.fromkeys([*reference.core_tiers, *(work.tier for work in reference.works)]))
    tiers = {tier: _count([work for work in reference.works if work.tier == tier], found) for tier in order}
    core = _count([work for work in reference.works if work.tier in reference.core_tiers], found)
    if not core.total:  # `Reference` refuses this when validated, but the lists of a validated reference stay mutable
        msg = f"the reference holds no work of a core tier {reference.core_tiers}"
        raise ValueError(msg)
    required = math.ceil(REQUIRED_SHARE * core.total)
    misses = [
        Miss(
            key=work.key,
            tier=work.tier,
            cause="unidentified" if work.openalex_id is None and work.doi is None else "not_found",
            title_candidates=titles.get(_title(work.title), []),
        )
        for work in reference.works
        if not found[work.key]
    ]
    return Recall(reference_project=reference.name, tiers=tiers, core=core, required=required, passed=core.found >= required, misses=misses)


def verdict(recall: Recall) -> str:
    """Return the German verdict line of a recall: passed or not, core works found and the required count."""
    word = "bestanden" if recall.passed else "nicht bestanden"
    return f"Recall-Test {word}: {recall.core.found} von {recall.core.total} Kernwerken gefunden, nötig {recall.required} (90 %)"


def render_markdown(recall: Recall) -> str:
    """Return the German report of a recall: the table per tier, the verdict and the misses."""
    groups = [*recall.tiers.items(), ("Kern (gepoolt)", recall.core)]
    rows = [f"| {name} | {counts.total} | {counts.identified} | {counts.found} |" for name, counts in groups]
    causes = {"unidentified": "ohne OpenAlex-ID und DOI", "not_found": "nicht gefunden"}
    misses = [
        f"- {miss.key} ({miss.tier}): {causes[miss.cause]}" + (f"; gleicher Titel: {', '.join(ids)}" if (ids := miss.title_candidates) else "")
        for miss in recall.misses
    ]
    return "\n".join(
        [
            f"# Recall der Suche gegen das Referenzprojekt {recall.reference_project}",
            "",
            "Gefunden: ein Kandidat oder ein Werk des Suchprojekts hat die OpenAlex-ID oder die DOI des Referenzwerks.",
            "",
            "| Gruppe | Werke | mit OpenAlex-ID | gefunden |",
            "|---|---:|---:|---:|",
            *rows,
            "",
            verdict(recall),
            "",
            "## Nicht gefundene Werke",
            "",
            *(misses or ["keine"]),
            "",
        ],
    )
