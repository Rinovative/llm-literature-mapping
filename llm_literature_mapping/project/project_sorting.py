"""The one sorting of a project's works: topic clusters with their sub-themes, the sections of deck, workbook and PDF folders.

Responsibilities:
  - List the sections of a taxonomy (`sections`): each topic cluster, directly followed by its sub-themes (the entries of
    `topic_clusters.yaml` whose `parent` names it), with its numbers, deck heading, cell text and PDF folder
  - Return the section of a work by its `classification.cluster` (`section_of`)
  - Group and order the works as deck and workbook list them (`works_by_section`): the sections in their order, then
    the works without cluster; inside a group by tier order, citation label and key
  - Return the folder below `pdfs/` a work's PDF belongs in (`pdf_folder`): its section's folder, a subfolder per tier
    that is not core

Design principles:
  - Pure: no files, the same taxonomy, settings and works always give the same sections, order and folders
  - Clusters and sub-themes are numbered from 1 in the order of `topic_clusters.yaml`, sub-themes per cluster; folder
    numbers have two digits, so `02.10` sorts after `02.09`
  - Folder names come from the entries' `short` names and the tiers' keys and labels through `project_keys.folder_name`;
    the number prefix keeps two sections apart whose names agree

This module does NOT:
  - Move, list or read PDFs (`project_pdfs`) or check the parents of sub-themes (`project_store` does on load)
  - Order the rows of the workbook's other sheets (implementations, method tree, questions, aspects keep the file order)
"""

from dataclasses import dataclass
from pathlib import PurePosixPath

from . import project_keys as keys
from . import project_schema as schema
from . import project_store as store

_TEXT_JOIN = " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "  # between a cluster's and its sub-theme's label in a cell


@dataclass(frozen=True, slots=True)
class Section:
    """A topic cluster or sub-theme with its place in the sorting.

    Attributes
    ----------
    key : str
        The cluster's or sub-theme's key.
    root : str
        The key of its cluster; equal to `key` for a cluster.
    numbers : tuple[int, ...]
        `(2,)` for the second cluster, `(2, 3)` for that cluster's third sub-theme.
    title : str
        Deck heading: `2 <cluster label>`, `2.3 <cluster short> · <sub-theme label>`.
    text : str
        Cell text: `<cluster label>`, or for a sub-theme the cluster label and its own joined by `_TEXT_JOIN`.
    folder : PurePosixPath
        Folder below `pdfs/`: `02_<cluster short>`, `02_<cluster short>/02.03_<sub-theme short>` (folder names).

    """

    key: str
    root: str
    numbers: tuple[int, ...]
    title: str
    text: str
    folder: PurePosixPath


def sections(taxonomy: store.Taxonomy) -> tuple[Section, ...]:
    """Return each topic cluster, directly followed by its sub-themes, in the order of `topic_clusters.yaml`.

    Raises
    ------
    ValueError
        When a `short` name leaves no ASCII letter or digit for a folder name (`project_keys.folder_name`).

    """
    found: list[Section] = []
    clusters = [cluster for cluster in taxonomy.topic_clusters if cluster.parent is None]
    for number, cluster in enumerate(clusters, start=1):
        folder = PurePosixPath(f"{number:02d}_{keys.folder_name(cluster.short)}")
        found.append(Section(cluster.key, cluster.key, (number,), f"{number} {cluster.label}", cluster.label, folder))
        subthemes = [entry for entry in taxonomy.topic_clusters if entry.parent == cluster.key]
        for place, sub in enumerate(subthemes, start=1):
            title, text = f"{number}.{place} {cluster.short} · {sub.label}", f"{cluster.label}{_TEXT_JOIN}{sub.label}"
            subfolder = folder / f"{number:02d}.{place:02d}_{keys.folder_name(sub.short)}"
            found.append(Section(sub.key, cluster.key, (number, place), title, text, subfolder))
    return tuple(found)


def section_of(taxonomy: store.Taxonomy, work: schema.Work) -> Section | None:
    """Return the section of the work's `classification.cluster`, None without one.

    Raises
    ------
    KeyError
        When the cluster is no key of the taxonomy (a loaded project never holds one).

    """
    cluster = work.classification.cluster
    return None if cluster is None else {section.key: section for section in sections(taxonomy)}[cluster]


def works_by_section(project: store.Project) -> list[tuple[Section | None, list[schema.Work]]]:
    """Return the works by section in the order of `sections`, then the works without cluster under None; no empty group.

    Inside a group the works follow the tier order of the settings (a work without a tier of them last), then citation
    label, then key: the one order of the works in deck and workbook.
    """
    tiers = {tier.key: index for index, tier in enumerate(project.settings.tiers)}
    grouped: dict[str | None, list[schema.Work]] = {}
    for work in project.works.values():
        grouped.setdefault(work.classification.cluster, []).append(work)

    def order(work: schema.Work) -> tuple[int, str, str]:
        return tiers.get(work.classification.tier or "", len(tiers)), work.metadata.citation_label, work.key

    places: list[Section | None] = [*sections(project.taxonomy), None]
    return [(place, sorted(grouped[key], key=order)) for place in places if (key := None if place is None else place.key) in grouped]


def pdf_folder(project: store.Project, work: schema.Work) -> PurePosixPath:
    """Return the folder below `pdfs/` of the work's PDF; the empty path for a work without cluster.

    The section's folder (`section_of`); inside it, for a project with tiers and a work of a tier that is not core, the
    subfolder `<tier key>_<tier label>` (folder names). A work of a core tier or without tier lies in the section's folder.
    """
    section = section_of(project.taxonomy, work)
    if section is None:
        return PurePosixPath()
    tier = next((tier for tier in project.settings.tiers if tier.key == work.classification.tier), None)
    if tier is None or tier.core:
        return section.folder
    return section.folder / f"{keys.folder_name(tier.key)}_{keys.folder_name(tier.label)}"
