"""Ranking of a project's open candidates by their links to its key works, the queries that found them and their text.

Responsibilities:
  - Rank the candidates of the ledger that no work holds and nothing excludes (`rank`) and count the others
  - Write the first of them with their abstracts to `records/reports/candidates.md` (`write_report`), replaced each time,
    for a caller that holds the project lock, and do the same as a run of its own under that lock (`run_candidates`)

Design principles:
  - Everything comes from the project and its ledger: no request and no stored state
  - The text signal needs judged candidates and learns anew with every call, so the ranking gets better round by round;
    until `_JUDGED` candidates are held and as many excluded, links and queries rank alone
  - The ranking supplements a targeted search and does not replace it: a relevant work without links, with one query and
    in other words than the works held stays far down

This module does NOT:
  - Search, record or exclude a candidate, or decide which one becomes a work (the operating agent does)

Notes:
  Signals:
    a key work is a core work of the project that is not excluded; a discovery names it by its OpenAlex id, so a key work
    without one counts nothing. `links` sums the key works that cite the candidate (route `reference`) or that it cites
    (route `citation`), each work once: 2 for the first tier of the project, 1 for any other, also in a project without
    tiers. `queries` is the number of different query texts that found it.
    `closeness` (`sources_rank_text`) says how much a candidate's title and abstract resemble those of the candidates a
    work holds rather than those of the excluded ones.
  Order:
    each signal gives a rank, 1 for the highest value, equal values sharing their mean rank; the first order is by
    `1/(60 + rank by links) + 1/(60 + rank by queries)`, the highest first. With the text signal the same sum of the
    ranks in this order and by closeness gives the final one. Equal places go by links, then by id.
    Measured on the hits of two projects, judged in rounds of 50, against links and queries alone: of 102 works chosen
    independently of this tool 59 against 50 after 500 hits read and 74 against 70 after 1000, of those without a link to
    a known one 16 against 11 of 24; of 240 works partly chosen by their links 153 against 165 after 500, 205 against
    196 after 2000.

"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import sources_rank_text as rank_text

REPORT = common.paths.REPORTS / "candidates.md"
DEFAULT_TOP = 100
NO_LINKS = "No open candidate has a link to a key work, so links count nothing yet: a snowball from the key works finds them."
NO_TEXT = "The texts do not count yet: from 10 taken and 10 excluded candidates on, the ranking also learns which titles and abstracts fit."
_JUDGED = 10  # held and excluded candidates each from which the text signal has something to learn from
_ABSTRACT_CHARS = 500
_DAMPING = 60  # of the reciprocal ranks: how little the first places of one signal outweigh its later ones
_HELD = "another writer of the project runs"


@dataclass(frozen=True, slots=True)
class Ranked:
    """An open candidate with its signals: the key works that cite it, those it cites, their weighted sum and the queries."""

    candidate: schema.Candidate
    cited_by: int
    cites: int
    links: int
    queries: int


@dataclass(frozen=True, slots=True)
class Ranking:
    """The open candidates in order, the counts of all, held and excluded ones, and whether a link to a key work and the text signal took part."""

    ranked: tuple[Ranked, ...]
    total: int
    held: int
    excluded: int  # and not held
    linked: bool
    learned: bool

    def counts(self) -> dict[str, int]:
        """Return the counts by name: every candidate is held, excluded or left."""
        return {"candidates": self.total, "held by a work": self.held, "excluded": self.excluded, "left": len(self.ranked)}


def _key_works(project: store.Project, excluded: frozenset[str]) -> dict[str, int]:
    """Return the weight of every key work by its OpenAlex id (module Notes: Signals)."""
    first = project.settings.tiers[0].key if project.settings.tiers else None
    weights: dict[str, int] = {}
    for key, work in project.works.items():
        name, kind = work.metadata.openalex_id, work.classification
        if name is not None and kind.core and key not in excluded:
            weights[name] = max(weights.get(name, 0), 2 if first is not None and kind.tier == first else 1)
    return weights


def _signals(candidate: schema.Candidate, weights: dict[str, int]) -> Ranked:
    """Return a candidate with its signals, a work or query that found it in several runs counted once."""
    parents = {
        route: {found.parent for found in candidate.discoveries if found.route == route and found.parent in weights}
        for route in ("reference", "citation")
    }
    links = sum(weights[parent] for parent in parents["reference"] | parents["citation"] if parent is not None)
    queries = {found.query for found in candidate.discoveries if found.route == "query"}
    return Ranked(candidate, len(parents["reference"]), len(parents["citation"]), links, len(queries))


def _ranks(values: Iterable[float]) -> dict[float, float]:
    """Return the rank of each value, 1 for the highest, equal values sharing the mean of their places."""
    ranks: dict[float, float] = {}
    before = 0
    for value, count in sorted(Counter(values).items(), reverse=True):
        ranks[value] = before + (count + 1) / 2
        before += count
    return ranks


def _joined(first: Sequence[float], second: Sequence[float]) -> list[float]:
    """Return per place the sum of the reciprocal damped ranks of two signals (module Notes)."""
    by_first, by_second = _ranks(first), _ranks(second)
    return [1 / (_DAMPING + by_first[one]) + 1 / (_DAMPING + by_second[other]) for one, other in zip(first, second, strict=True)]


def _closeness(left: Sequence[Ranked], held: Sequence[schema.Candidate], refused: Sequence[schema.Candidate]) -> list[float]:
    """Return the text signal of the open candidates, learned from the held and the refused ones."""
    shown = [*(item.candidate for item in left), *held, *refused]
    texts = [f"{candidate.title} {candidate.abstract or ''}" for candidate in shown]
    start = len(left) + len(held)
    return rank_text.closeness(texts, range(len(left), start), range(start, len(shown)))[: len(left)]


def rank(project: store.Project, ledger: candidates.Ledger) -> Ranking:
    """Return the open candidates of a project's ledger in their order (module Notes), with the counts of the others."""
    excluded = frozenset(exclusion.id for exclusion in project.exclusions)
    holders = candidates.holders(project.works)
    weights = _key_works(project, excluded)
    found = [(_signals(candidate, weights), holders.of(candidate)) for candidate in ledger.candidates.values()]
    free = [item for item, holder in found if holder is None]
    left = [item for item in free if item.candidate.id not in excluded]
    refused = [item.candidate for item, holder in found if excluded & {item.candidate.id, holder}]
    accepted = [item.candidate for item, holder in found if holder is not None and not excluded & {item.candidate.id, holder}]
    learned = min(len(accepted), len(refused)) >= _JUDGED
    scores = _joined([item.links for item in left], [item.queries for item in left])
    if learned:
        scores = _joined(scores, _closeness(left, accepted, refused))
    placed = sorted(zip(scores, left, strict=True), key=lambda pair: (-pair[0], -pair[1].links, pair[1].candidate.id))
    ranked = tuple(item for _, item in placed)
    return Ranking(ranked, len(found), len(found) - len(free), len(free) - len(left), any(item.links for item in left), learned)


def _entry(place: int, item: Ranked) -> str:
    """Return the report's lines of a ranked candidate: what it is, its signals and the start of its abstract."""
    candidate = item.candidate
    facts = f"{candidate.year or 'no year'}, {candidate.type or 'no type'}"
    abstract = " ".join((candidate.abstract or "No abstract.").split())
    cut = abstract if len(abstract) <= _ABSTRACT_CHARS else f"{abstract[:_ABSTRACT_CHARS]} …"
    signals = f"cited by {item.cited_by} key works, cites {item.cites}, found by {item.queries} queries"
    return f"{place}. {candidate.id} «{candidate.title}» ({facts}): {signals}\n   {cut}"


def render_report(ranking: Ranking, top: int) -> str:
    """Return the Markdown of the ranking in English: the counts, then the first `top` candidates."""
    lines = ["# Ranked candidates", "", ", ".join(f"{name}: {count}" for name, count in ranking.counts().items())]
    lines += [] if ranking.linked else ["", NO_LINKS]
    lines += [] if ranking.learned else ["", NO_TEXT]
    lines += ["", f"## The first {min(top, len(ranking.ranked))} of {len(ranking.ranked)}", ""]
    lines += [_entry(place, item) for place, item in enumerate(ranking.ranked[:top], start=1)] or ["None."]
    return "\n".join([*lines, ""])


def write_report(folder: Path, project: store.Project, ledger: candidates.Ledger, top: int = DEFAULT_TOP) -> Ranking:
    """Rank the candidates, replace the report `REPORT` of the project folder and return the ranking.

    The caller holds the project lock (not checked) and passes the project and ledger as they are now.
    """
    ranking = rank(project, ledger)
    path = folder / REPORT
    common.files.ensure_folders(path.parent)
    common.files.replace_text(path, render_report(ranking, top), temporary=folder / common.paths.SLOT)
    return ranking


def run_candidates(folder: Path, top: int = DEFAULT_TOP) -> Ranking:
    """Load a project and its ledger under the project lock, write the report of the first `top` candidates and return the ranking.

    Raises
    ------
    ValueError
        If `top` is below 1, or the project or its ledger does not load.
    FileNotFoundError
        If the folder is no project folder.
    common.locks.LockError
        If the project lock is held (`common.locks.hold_project`) or the folder lies on no local file system.

    """
    if top < 1:
        msg = f"top {top}: at least one candidate is listed"
        raise ValueError(msg)
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        project = store.load_project(folder)
        return write_report(folder, project, candidates.load(folder, project.exclusions), top)
