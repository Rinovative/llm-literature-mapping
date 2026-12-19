"""Recall of a chain of search runs against the works of a reference project, the D1 recall test (docs/PLAN.md 4.10).

Responsibilities:
  - Export the reference of a project (`export_reference`): per work its key, tier, normalised DOI, OpenAlex id, title
    and year, sorted by key, with the project's name and its core tiers; a work without a tier of `project.yaml` refuses
    the export with one error that lists every such work
  - Score a chain of search runs against a reference (`score`): follow the predecessor links from the last run back to
    its query run, verify the chain, and count the works the chain found per tier, pooled over the core tiers and per
    level, the found works the screening included, the pass rule of D1, every miss with its cause and the chain's
    candidates of the same title, and the counts of the chain's hits the ledger did not take (DOI collision, unusable)
  - Render the German report of a score (`render_markdown`) and its verdict line (`verdict`), which names these counts

Design principles:
  - Offline and read-only: `score` reads `project.yaml`, the ledger and the run records under the project lock
    (`common.locks.hold_project`, on a local file system, refused while a review apply is pending recovery), so no
    apply or search changes them while it reads, and writes nothing but that lock file when it is missing; the same
    files and reference give the same `Recall`
  - A closed matching rule: a work is found when a candidate the chain discovered has the work's OpenAlex id or its
    normalised DOI; a title is only a diagnostic and never counts
  - Fail closed: a bad run id, a missing, incomplete or foreign run record, a chain with a gap, swap or repeat, a round
    whose pinned predecessor record or screening evidence does not hold, a run whose result digest the ledger's
    discoveries of that run do not give, and a reference with repeated, unsorted or unnormalised entries or without a
    core work are refused with `ValueError`, a held lock with `common.locks.LockError`; `score` checks the core works
    again, as the lists of a validated reference stay mutable

This module does NOT:
  - Run or isolate the search, query an API for coverage, read the screening run folders, or write files
    (scripts/recall_test.py writes them)

Notes:
  Chain:
    the last run's `snowball.predecessor` names the run before it, back to the query run (no `snowball`); the last run
    must be complete, and each link must hold as a new round, a repeat or a resume checks it, by the one walk of the
    search (`sources_search.check_chain` over `sources_search.pinned_predecessor`): the predecessor's record is the one
    the round pinned by the sha256 of its bytes, that run's, one level below the round (so no gap, swap or repeat
    passes), with the pinned result digest. No screening run is pinned by two rounds. A round's screening evidence
    holds when every include it pinned is a decision of the ledger's candidate (`sources_search.decision_sha256`), an
    `include` under the pinned criteria digest, and every parent is one of these includes (`sources_search.unpinned`,
    the check a repeat or resume of the round makes).
    Every run's result digest must be the one `sources_search.result_sha256` gives over the ledger's discoveries of that
    run (`sources_search.check_result`, the set the search hashes when it completes the run), so only the hits the run
    recorded are scored and a discovery added or removed since refuses the chain. A query run alone is a chain of level
    0.
  Counts (`TierRecall`):
    `total` works, `identified` those with an OpenAlex id, `found[n]` those found at a level of at most n for n from 0
    (seeds and query hits) to the chain's last level; a work's level is the smallest chain level of the runs that
    discovered a candidate matching it, so a work found at level 0 counts at every level; `included` the found works
    with a matching candidate whose decision under the current criteria of `project.yaml` is `include`, so `found[n] -
    included` are the screening's losses (or found works not screened yet).
  Pass rule:
    `required` is the smallest integer at least 9/10 of the core total (exact fraction, 162 for 179); the chain passes
    when the core works found at its last level reach it.
  Hits the ledger did not take:
    `conflicts` is the sum over the chain's run records of the outcome `conflict` of `project_candidates.record`: hits
    the ledger did not take because another candidate holds their DOI or their candidate holds another one; `unusable`
    is the sum of the hits the search did not record (no `W…` id, no title, or a candidate the schema refuses;
    `sources_search`). Such a hit cannot be scored, so the recall can only be understated; the verdict stays as computed
    and its line names each count above 0 in one note. The isolated search project holds one chain only (docs/PLAN.md
    4.10), so no candidate of another chain collides.

"""

import math
import re
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from llm_literature_mapping import common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import sources_search as search
from . import sources_typography as typography

REQUIRED_SHARE = Fraction(9, 10)  # D1: the share of the core works a run must find
_HELD = "a search, a review apply or another writer of the project runs"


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
        if not any(work.tier in self.core_tiers for work in self.works):  # 90 % of nothing would pass any run
            msg = f"the reference holds no work of a core tier {self.core_tiers}"
            raise ValueError(msg)
        if unnormalised := [work.key for work in self.works if work.doi is not None and work.doi != (schema.normalize_doi(work.doi) or None)]:
            msg = f"reference works with a DOI that is not normalised: {unnormalised}"
            raise ValueError(msg)
        return self


class TierRecall(_Record):
    """The counts of a group of reference works: `found[n]` those found at a level of at most n, `included` found and included."""

    total: int
    identified: int
    found: list[int]
    included: int


class Miss(_Record):
    """A reference work the run did not find, with the cause and the ids of the run's candidates of the same title."""

    key: schema.WorkKey
    tier: str
    cause: Literal["unidentified", "not_found"]
    title_candidates: list[schema.OpenAlexId]


class ChainRun(_Record):
    """A run of a scored chain: its id, level and result digest and, for a round, its screening run and apply journal digest."""

    run: str
    level: int
    result_sha256: schema.Sha256
    screening: str | None
    screening_apply_sha256: schema.Sha256 | None


class Recall(_Record):
    """The recall of a chain of search runs against a reference, per tier and pooled over the core tiers, with the D1 verdict."""

    chain: list[ChainRun]  # from the query run to the last round
    reference_project: str
    depth: int  # the chain's last level
    conflicts: int  # the chain's hits a DOI collision kept out of the ledger (module Notes)
    unusable: int  # the chain's hits the search did not record as unusable (module Notes)
    tiers: dict[str, TierRecall]
    core: TierRecall
    required: int
    passed: bool
    misses: list[Miss]


def _title(text: str) -> str:
    """Return the title as compared: cleaned, casefolded, whitespace collapsed."""
    return " ".join(typography.clean_title(text).casefold().split())


def _count(works: Sequence[ReferenceWork], found: Mapping[str, tuple[int, bool] | None], depth: int) -> TierRecall:
    """Return the counts of the works, the found ones cumulative per level 0 to depth."""
    matched = [found[work.key] for work in works]
    return TierRecall(
        total=len(works),
        identified=sum(work.openalex_id is not None for work in works),
        found=[sum(match is not None and match[0] <= limit for match in matched) for limit in range(depth + 1)],
        included=sum(match is not None and match[1] for match in matched),
    )


def _record(folder: Path, run: str) -> schema.SearchRun:
    """Return the complete run record of a run, refusing a bad id and a missing, foreign or incomplete record."""
    if not re.fullmatch(schema.SEARCH_RUN_PATTERN, run):
        msg = f"run id {run!r} does not match {schema.SEARCH_RUN_PATTERN}"
        raise ValueError(msg)
    path = folder / candidates.FOLDER / candidates.RUNS / run / search.RUN_FILE
    if not path.is_file():
        msg = f"run {run} has no run record {path}"
        raise ValueError(msg)
    record = schema.SearchRun.model_validate(store.read_yaml(path))
    if record.run != run:
        msg = f"run record {path} is of run {record.run!r}"
        raise ValueError(msg)
    if record.status != "complete" or record.result_sha256 is None:
        msg = f"run {run} is {record.status}; only a chain of complete runs has a recall"
        raise ValueError(msg)
    return record


def _chain(folder: Path, last: str, ledger: candidates.Ledger) -> tuple[list[ChainRun], list[schema.SearchRun]]:
    """Return the chain that ends in the last run and its records, from its query run on, refusing one the module Notes (Chain) do not admit."""
    records = search.check_chain(folder, _record(folder, last), ledger)[::-1]  # from the query run on, each link one level down
    chain: list[ChainRun] = []
    for level, record in enumerate(records):
        pin = record.snowball
        if pin is not None and pin.screening in [run.screening for run in chain]:
            msg = f"the chain of run {last} follows screening run {pin.screening} twice"
            raise ValueError(msg)
        if pin is not None and (lost := search.unpinned(pin, ledger)):
            msg = f"round {record.run}: its screening evidence does not hold for {', '.join(lost)}"
            raise ValueError(msg)
        digest = record.result_sha256 or ""  # complete records only: `_record` and the pinned result digests
        screening = (pin.screening, pin.screening_apply_sha256) if pin is not None else (None, None)
        chain.append(ChainRun(run=record.run, level=level, result_sha256=digest, screening=screening[0], screening_apply_sha256=screening[1]))
    return chain, records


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
        raise ValueError("\n".join([f"reference {folder}: works without a tier of project.yaml {tiers}:", *unknown]))
    core = [tier.key for tier in project.settings.tiers if tier.core]
    return Reference(name=project.settings.name, core_tiers=core, works=sorted(works, key=lambda work: work.key))


def score(folder: Path, run: str, reference: Reference) -> Recall:
    """Score the chain of search runs that ends in a run against a reference, read under the project lock; no output is written.

    Parameters
    ----------
    folder : Path
        The search project's folder, with `project.yaml`, the candidate ledger and the run records of the chain; it must
        lie on a local file system, and its lock file is created when missing.
    run : str
        The id of the chain's last run; a query run alone is a chain of level 0.
    reference : Reference
        The reference `export_reference` returned or its file holds.

    Returns
    -------
    Recall
        The chain, per tier (core tiers first, then the others in reference order) and pooled over the core tiers the
        counts per level up to the chain's last level and the found works screening included, the required core count
        and the verdict, the misses sorted by key, and the chain's counts of hits the ledger did not take.

    Raises
    ------
    ValueError
        If a run id does not match `schema.SEARCH_RUN_PATTERN`, a run record of the chain is missing, invalid, of another
        run or not complete, the chain has a gap, swap or repeat, a round's pinned predecessor record or screening
        evidence does not hold or the ledger's discoveries of a run do not give its result digest (module Notes: Chain),
        `project.yaml` or the ledger is invalid, or the reference holds no work of a core tier.
    common.locks.LockError
        If the project lock is held, a review apply is pending recovery (`common.locks.hold_project`) or the folder lies
        on no local file system.

    """
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):  # one state of the ledger and the run records: no apply or search writes meanwhile
        ledger = candidates.load(folder)
        chain, records = _chain(folder, run, ledger)
        criteria = candidates.criteria_sha256(schema.ProjectSettings.model_validate(store.read_yaml(folder / "project.yaml")))
    levels = {link.run: link.level for link in chain}
    depth = chain[-1].level
    by_id: dict[str, tuple[int, bool]] = {}  # candidate id -> smallest chain level of its discoveries, included
    by_doi: dict[str, str] = {}  # DOI -> candidate id
    titles: dict[str, list[str]] = {}
    for candidate in ledger.candidates.values():
        own = [levels[discovery.run] for discovery in candidate.discoveries if discovery.run in levels]
        if not own:
            continue
        decision = candidates.current(candidate, criteria)
        by_id[candidate.id] = (min(own), decision is not None and decision.outcome == "include")
        if candidate.doi is not None:  # `candidates.load` refuses a DOI two candidates share
            by_doi[candidate.doi] = candidate.id
        titles.setdefault(_title(candidate.title), []).append(candidate.id)
    found: dict[str, tuple[int, bool] | None] = {}
    for work in reference.works:
        matched = [by_id[key] for key in {work.openalex_id, by_doi.get(work.doi or "")} if key is not None and key in by_id]
        found[work.key] = (min(level for level, _ in matched), any(included for _, included in matched)) if matched else None
    order = list(dict.fromkeys([*reference.core_tiers, *(work.tier for work in reference.works)]))
    tiers = {tier: _count([work for work in reference.works if work.tier == tier], found, depth) for tier in order}
    core = _count([work for work in reference.works if work.tier in reference.core_tiers], found, depth)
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
        if found[work.key] is None
    ]
    return Recall(
        chain=chain,
        reference_project=reference.name,
        depth=depth,
        conflicts=sum(record.counts.get("conflict", 0) for record in records),
        unusable=sum(record.counts.get("unusable", 0) for record in records),
        tiers=tiers,
        core=core,
        required=required,
        passed=core.found[depth] >= required,
        misses=misses,
    )


def verdict(recall: Recall) -> str:
    """Return the German verdict line of a recall: passed or not, core works found at the chain's last level and the required count.

    With hits of the chain the ledger did not take (DOI collision, unusable record) the line adds one note naming each
    count above 0, as the recall can then be too low.
    """
    word = "bestanden" if recall.passed else "nicht bestanden"
    lost = [f"{count} {cause}" for count, cause in ((recall.conflicts, "wegen DOI-Kollision"), (recall.unusable, "unbrauchbar")) if count]
    note = f"; nicht erfasste Treffer der Kette: {', '.join(lost)}; Recall daher womöglich zu niedrig" if lost else ""
    return (
        f"Recall-Test {word}: {recall.core.found[recall.depth]} von {recall.core.total} Kernwerken bis Stufe {recall.depth} "
        f"gefunden, nötig {recall.required} (90 %){note}"
    )


def render_markdown(recall: Recall) -> str:
    """Return the German report of a recall: the chain, the table per tier and level with the included works, the verdict and the misses."""
    limits = range(recall.depth + 1)
    rows = [
        f"| {name} | {counts.total} | {counts.identified} | " + " | ".join(str(count) for count in [*counts.found, counts.included]) + " |"
        for name, counts in [*recall.tiers.items(), ("Kern (gepoolt)", recall.core)]
    ]
    chain = [
        f"- Stufe {link.level}: Lauf {link.run}, Digest {link.result_sha256}"
        + (f"; nach Screening {link.screening}, Apply-Journal {link.screening_apply_sha256}" if link.screening else "")
        for link in recall.chain
    ]
    causes = {"unidentified": "ohne OpenAlex-ID und DOI", "not_found": "nicht gefunden"}
    misses = [
        f"- {miss.key} ({miss.tier}): {causes[miss.cause]}" + (f"; gleicher Titel: {', '.join(ids)}" if (ids := miss.title_candidates) else "")
        for miss in recall.misses
    ]
    return "\n".join(
        [
            f"# Recall der Suchkette bis Lauf {recall.chain[-1].run}",
            "",
            f"Referenzprojekt {recall.reference_project}, letzte Stufe {recall.depth}. Kette:",
            "",
            *chain,
            "",
            "Gefunden bis Stufe n: Stufe 0 sind Suchtreffer und Seeds, Stufe n zusätzlich die Schneeballrunden bis Stufe n.",
            "Eingeschlossen: gefundene Werke, deren Kandidat das Screening unter den aktuellen Kriterien eingeschlossen hat; die",
            "Differenz zu den gefundenen sind Screening-Verluste oder noch nicht gescreente Treffer.",
            "",
            "| Gruppe | Werke | mit OpenAlex-ID | " + " | ".join(f"bis Stufe {limit}" for limit in limits) + " | eingeschlossen |",
            "|---|---:|---:|" + "---:|" * (len(limits) + 1),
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
