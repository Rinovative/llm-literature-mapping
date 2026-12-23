"""State of a literature project for the operating agent: what is filled and what is still open.

Responsibilities:
  - Load the project (`project_store.load_project`, whose refusal lists every error) unless the caller passes its own
    load (the build's one load), and its candidate ledger when one exists (`project_candidates.load`)
  - Count the shown works (`outputs_checks.shown_project`) with and without PDF, the excluded works and the shown resources;
    the evidence items of the shown works and resources by their status (`evidence_items`: the graph projection's
    items of those owners, `outputs_graph_data.project_graph`, plus every stored slide statement of the shown works,
    `outputs_checks.slide_statements`, the statuses of `outputs_checks.item_status`); every other work count and key
    list holds shown works only
  - List those evidence items once (`evidence_items`), which the check report also draws its open lists and quotes from
  - Name the works whose bibliography was not found (`outputs_checks.bibliography_found`), whose stored classification
    the project would refuse (`project_store.classification_problems`) and, only when the project's outputs name `pptx`,
    the core works without slide texts (`outputs_slides.has_texts`, the deck's own test)
  - Name what the project lacks (`project_hints`, one `Hint` per gap, in a fixed order): works without a building block,
    blocks without a work, method groups none of whose blocks (those of their subgroups included) a work uses, guiding
    questions no implementation is assigned to, clusters and sub-themes without a work, keywords no work carries,
    methods in use without a family, blocks and leaf clusters of more than `LARGE_GROUP` works, topic clusters with works
    but none of the first tier, a tier that repeats the area, works without a link to another work, a project without any
    code or weights link, and statements that name a number none of their quotes holds (`evidence.numbers`); a hint
    is absent when it has nothing to name
  - Count the candidates and those a work holds (`project_candidates.holders`), and the PDFs in `inbox/` and `records/fetched/`
    whose bytes no work's record holds (by sha256), the PDFs an import would still take; both read every work, an
    excluded one included, since it stays in the project; and the other files there, which an import skips
  - Count the shown works per tier, per cluster and sub-theme and per guiding question of the project, and their
    relations per role

Design principles:
  - Read only: no lock, no write; every rule is the one its owner applies, none is repeated here
  - Hints only: they refuse nothing and change no exit status, stored data or other output than `status` and the check
    report; every count and name covers the shown works alone

This module does NOT:
  - Read page texts, verify quotes, query an API or print anything (`cli_status` does)

"""

import hashlib
import os
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, get_args

from literature_evidence_map import common, evidence
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_sorting as sorting
from literature_evidence_map.project import project_store as store

from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_slides as slides

HintName = Literal[
    "works_without_block",
    "blocks_without_work",
    "groups_without_work",
    "questions_without_implementation",
    "clusters_without_work",
    "keywords_without_work",
    "methods_without_family",
    "blocks_over_limit",
    "clusters_over_limit",
    "clusters_without_first_tier",
    "tier_repeats_area",
    "works_without_link",
    "no_code_or_weights_links",
    "unquoted_numbers",
]
LARGE_GROUP = 30  # a building block or leaf cluster with more works than this is a hint
_WAITING = (common.paths.INBOX, common.paths.FETCHED)  # the folders an import reads by default
_TIER_AREA_WORKS, _TIER_AREA_PERCENT = 20, 90  # works with tier and area from which, and the share of them at their area's usual tier
_MIN_KINDS = 2  # areas and tiers that must occur for the tier to say something beyond the area
_LINK_WORKS = 20  # works from which a project without any code or weights link is a hint

type Counts = tuple[tuple[str, int], ...]  # name and number in the project's order; pairs, as two guiding questions may share a name


@dataclass(frozen=True, slots=True)
class Hint:
    """A gap of the project: a stable name, the number of items it counts and the names behind them (none for a hint about the whole project)."""

    name: HintName
    count: int
    names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectStatus:
    """Counts of a valid project; the key tuples are in project order, `candidates` None without a ledger.

    `without_slide_texts` is None when the project's outputs do not name `pptx`, which is the only output that needs them.
    `other_files` names only the import folders with files that are no PDF. Each `per_...` is empty when the project has no
    such list: works per tier, per cluster and sub-theme (the main cluster; a cluster includes its sub-themes) and per
    guiding question (0 included), relations per role that occurs.
    """

    works: int
    with_pdf: int
    excluded: int
    resources: int
    evidence: Mapping[str, int]
    not_found: tuple[str, ...]
    refused_classifications: Mapping[str, tuple[str, ...]]
    without_slide_texts: tuple[str, ...] | None
    candidates: tuple[int, int] | None
    waiting: Mapping[str, int]
    other_files: Mapping[str, int]
    per_tier: Counts
    per_cluster: Counts
    per_question: Counts
    per_role: Counts
    hints: tuple[Hint, ...]

    @property
    def without_pdf(self) -> int:
        """The shown works without a filed PDF."""
        return self.works - self.with_pdf


def _waiting(folder: Path, held: set[str]) -> tuple[dict[str, int], dict[str, int]]:
    """Return per default import folder the PDFs (recursively, suffix `.pdf` in any case) whose sha256 no work holds, and its other files.

    The other files are those an import skips, only for a folder that holds some: hidden files (also below a hidden
    folder), `.part` files (a running download) and the fetch's receipts beside its PDFs are left out.
    """
    pdfs: dict[str, int] = {}
    others: dict[str, int] = {}
    for name in _WAITING:
        root, aside = folder / name, {".pdf", ".part", *([".yaml"] if name == common.paths.FETCHED else [])}
        files = [path for path in root.rglob("*") if path.is_file()] if root.is_dir() else []
        waiting = [path for path in files if path.suffix.lower() == ".pdf"]
        pdfs[name.as_posix()] = sum(hashlib.sha256(path.read_bytes()).hexdigest() not in held for path in waiting)
        shown = [path for path in files if not any(part.startswith(".") for part in path.relative_to(root).parts)]
        if count := sum(path.suffix.lower() not in aside for path in shown):
            others[name.as_posix()] = count
    return pdfs, others


def _per_cluster(taxonomy: store.Taxonomy, works: Collection[schema.Work]) -> Counts:
    """Return the works per cluster and sub-theme by their main cluster; a cluster holds those of its sub-themes too."""
    sections, main = sorting.sections(taxonomy), Counter(work.classification.cluster for work in works)
    return tuple((section.text, sum(main[part.key] for part in sections if section.key in {part.key, part.root})) for section in sections)


def _per_question(taxonomy: store.Taxonomy, works: Collection[schema.Work]) -> Counts:
    """Return per guiding question the works with an implementation assigned to it."""
    assigned = Counter(name for work in works for name in {entry.question for item in work.implementations for entry in item.assignments})
    return tuple((question.name, assigned[question.id]) for question in taxonomy.guiding_questions)


def evidence_items(project: store.Project) -> Sequence[tuple[str, str, str, str]]:
    """Return owner id, item path, text and status of every evidence item of the shown works and resources.

    The graph projection's items first (a resource's owner id is its node id, never a work key), then the stored slide
    statements of the shown works; the items of an excluded work or resource are left out.
    """
    works = checks.shown_project(project).works
    graph = graph_data.project_graph(project).evidence
    items = [(item.owner, item.path, item.text, item.status) for item in graph if item.owner in works or item.owner not in project.works]
    slides_of = ((key, work, path, statement) for key, work in works.items() for path, statement in checks.slide_statements(work))
    return items + [(key, path, statement.text, checks.item_status(work, path)) for key, work, path, statement in slides_of]


def _blocks_of(work: schema.Work) -> set[str]:
    """Return the ids of the building blocks a work uses: those its implementations are assigned to and those of its `uses_block` relations."""
    assigned = {assignment.block for implementation in work.implementations for assignment in implementation.assignments}
    return assigned | {relation.target for relation in work.relations if relation.role == "uses_block"}


def _unused_groups(groups: Sequence[schema.MethodGroup], used: Collection[str]) -> list[str]:
    """Return the names of the method groups that neither themselves nor through their subgroups hold a block in use."""
    by_id = {group.id: group for group in groups}

    def holds(group: schema.MethodGroup) -> bool:  # ends: the store refuses a cycle of subgroups
        return any(block in used for block in group.members) or any(holds(by_id[child]) for child in group.children)

    return [group.name for group in groups if not holds(group)]


def _cluster_hints(project: store.Project, works: Sequence[schema.Work]) -> tuple[list[str], list[str], list[str]]:
    """Return the clusters without a work, the leaf clusters over `LARGE_GROUP` works with their number, and those without a work of the first tier.

    A cluster holds the works that name it as `cluster` or in `also_clusters`; a root holds those of its sub-themes too,
    and a leaf is a sub-theme or a cluster without sub-themes. The first list names sub-themes too; the last one names
    roots that hold works and is empty for a project without tiers.
    """
    clusters = project.taxonomy.topic_clusters
    held: dict[str, set[str]] = {cluster.key: set() for cluster in clusters}
    for work in works:
        for key in {work.classification.cluster, *work.classification.also_clusters}:
            if key in held:
                held[key].add(work.key)
    parents = {cluster.parent for cluster in clusters}
    leaves = [cluster for cluster in clusters if cluster.key not in parents]
    large = [f"{cluster.label} ({len(held[cluster.key])})" for cluster in leaves if len(held[cluster.key]) > LARGE_GROUP]
    members = {entry.key: {key for part in clusters if entry.key in {part.key, part.parent} for key in held[part.key]} for entry in clusters}
    empty = [cluster.label for cluster in clusters if not members[cluster.key]]
    if not project.settings.tiers:
        return empty, large, []
    first, tier_of = project.settings.tiers[0].key, {work.key: work.classification.tier for work in works}
    roots = [cluster for cluster in clusters if cluster.parent is None and members[cluster.key]]
    return empty, large, [root.label for root in roots if all(tier_of[key] != first for key in members[root.key])]


def _tier_repeats_area(works: Sequence[schema.Work]) -> Hint:
    """Return the hint that the tier says nothing beyond the area: the works at their area's most frequent tier, and that tier per area.

    It applies to at least `_TIER_AREA_WORKS` works with tier and area when two or more areas and two or more tiers
    occur among them and at least `_TIER_AREA_PERCENT` percent of them hold the most frequent tier of their area;
    otherwise the count is 0.
    """
    by_area: dict[str, Counter[str]] = {}
    for work in works:
        area, tier = work.classification.area, work.classification.tier
        if area and tier:
            by_area.setdefault(area, Counter())[tier] += 1
    total, tiers = sum(sum(counts.values()) for counts in by_area.values()), {tier for counts in by_area.values() for tier in counts}
    usual = {area: counts.most_common(1)[0] for area, counts in by_area.items()}  # the tier of most works and their number
    same = sum(number for _, number in usual.values())
    applies = total >= _TIER_AREA_WORKS and min(len(by_area), len(tiers)) >= _MIN_KINDS and same * 100 >= _TIER_AREA_PERCENT * total
    return Hint("tier_repeats_area", same, tuple(f"{area}: {tier}" for area, (tier, _) in usual.items())) if applies else Hint("tier_repeats_area", 0)


def _without_link(works: Sequence[schema.Work]) -> list[str]:
    """Return the keys of the works without a relation to another of the works, in either direction, those of core tiers first."""
    linked: set[str] = set()
    for work in works:
        for relation in work.relations:
            if relation.role != "uses_block" and relation.target != work.key:
                linked |= {work.key, relation.target}
    return [work.key for work in sorted(works, key=lambda work: not work.classification.core) if work.key not in linked]


def _unquoted_numbers(works: Sequence[schema.Work]) -> list[str]:
    """Return `<work key> <claim>: <numbers>` for each claim that names a number none of its quotes holds."""
    found: list[str] = []
    for work in works:
        for name in schema.Claims.model_fields:
            statement: schema.Statement | None = getattr(work.claims, name)
            if statement is None:
                continue
            quotes = [statement.locator.quote, *(locator.quote for locator in statement.supporting)]
            if numbers := evidence.numbers.missing_numbers(statement.text, quotes):
                found.append(f"{work.key} {name}: {', '.join(numbers)}")
    return found


def project_hints(project: store.Project) -> tuple[Hint, ...]:
    """Return what the shown works of the project lack (module responsibilities), in a fixed order, a hint with nothing to name left out."""
    shown = checks.shown_project(project)
    works, taxonomy = list(shown.works.values()), shown.taxonomy
    used = {work.key: _blocks_of(work) for work in works}
    per_block = Counter(block for blocks in used.values() for block in blocks)
    carried = {term for work in works for term in work.display.keywords}
    methods = {work.classification.method for work in works}
    empty_clusters, large_clusters, without_first_tier = _cluster_hints(shown, works)

    def named(name: HintName, names: Sequence[str]) -> Hint:
        return Hint(name, len(names), tuple(names))

    no_links = len(works) >= _LINK_WORKS and not any(work.links.code or work.links.weights for work in works)
    blocks = taxonomy.building_blocks
    found = [
        named("works_without_block", [key for key, used_blocks in used.items() if not used_blocks] if blocks else []),
        named("blocks_without_work", [block.name for block in blocks if not per_block[block.id]]),
        named("groups_without_work", _unused_groups(taxonomy.method_groups, per_block)),
        named("questions_without_implementation", [name for name, count in _per_question(taxonomy, works) if not count]),
        named("clusters_without_work", empty_clusters),
        named("keywords_without_work", list(dict.fromkeys(term for group in taxonomy.keywords for term in group.terms if term not in carried))),
        named(
            "methods_without_family",
            [entry.name for entry in taxonomy.methods if entry.name in methods and not entry.family] if taxonomy.method_families else [],
        ),
        named("blocks_over_limit", [f"{block.name} ({per_block[block.id]})" for block in blocks if per_block[block.id] > LARGE_GROUP]),
        named("clusters_over_limit", large_clusters),
        named("clusters_without_first_tier", without_first_tier),
        _tier_repeats_area(works),
        named("works_without_link", _without_link(works)),
        Hint("no_code_or_weights_links", len(works) if no_links else 0),
        named("unquoted_numbers", _unquoted_numbers(works)),
    ]
    return tuple(hint for hint in found if hint.count)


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
        loaded, holders = candidates.load(folder, project.exclusions), candidates.holders(project.works)
        ledger = (len(loaded.candidates), sum(holders.of(item) is not None for item in loaded.candidates.values()))
    pdfs = [work.metadata.pdf for work in works if work.metadata.pdf is not None]
    filed = {work.metadata.pdf.sha256 for work in project.works.values() if work.metadata.pdf and work.metadata.pdf.sha256}  # excluded too
    waiting, other_files = _waiting(folder, filed)
    tiers, roles = Counter(work.classification.tier for work in works), Counter(relation.role for work in works for relation in work.relations)
    return ProjectStatus(
        works=len(works),
        with_pdf=len(pdfs),
        excluded=len(project.works) - len(works),
        resources=len(shown.resources),
        evidence=MappingProxyType({status: evidence[status] for status in get_args(checks.Status)}),
        not_found=tuple(work.key for work in works if not checks.bibliography_found(work)),
        refused_classifications=MappingProxyType(refused),
        without_slide_texts=tuple(work.key for work in works if work.classification.core and not slides.has_texts(work))
        if "pptx" in project.settings.outputs
        else None,
        candidates=ledger,
        waiting=MappingProxyType(waiting),
        other_files=MappingProxyType(other_files),
        per_tier=tuple((tier.label, tiers[tier.key]) for tier in project.settings.tiers),
        per_cluster=_per_cluster(shown.taxonomy, works),
        per_question=_per_question(shown.taxonomy, works),
        per_role=tuple((role, roles[role]) for role in get_args(schema.RelationRole) if roles[role]),
        hints=project_hints(project),
    )
