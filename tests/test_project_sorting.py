"""Tests of the one sorting of a project's works: sections of clusters and sub-themes, and the folder of a work's PDF.

Responsibilities:
  - Check the sections of two clusters, one with two sub-themes listed around it: numbers, deck titles, cell texts and
    folders, each cluster directly followed by its sub-themes in file order
  - Check the folder of a work's PDF per branch: cluster, sub-theme, a subfolder for a tier that is not core, a core
    tier directly in the section, a project without tiers and a work without cluster
  - Check the one order of the works: the sections in order without empty ones, then the works without cluster; inside
    a group the tier order of the settings (no tier last), then citation label, then key

Design principles:
  - Records are built in memory as a `project_store.Project`; the sorting reads no file

This module does NOT:
  - Move PDFs (test_project_pdfs) or check the parent rule of the store (test_project_store)
"""

from pathlib import PurePosixPath

import pytest

from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_sorting as sorting
from literature_evidence_map.project import project_store as store

CLUSTERS = (  # a sub-theme listed before its cluster still follows it
    schema.TopicCluster(key="flow-a", label="Wirbel", short="Wirbel", parent="flow"),
    schema.TopicCluster(key="noise", label="Rauschen und Streuung", short="Rauschen"),
    schema.TopicCluster(key="flow", label="Strömung", short="Strömung"),
    schema.TopicCluster(key="flow-b", label="Grenzschicht", short="Grenzschicht", parent="flow"),
)
TIERS = [
    schema.Tier(key="K", label="Kernliteratur", description="d", core=True),
    schema.Tier(key="V", label="Vergleichsliteratur", description="d", core=False),
]


def _project(*, tiers: bool = True) -> store.Project:
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=1, refers=1)
    settings = schema.ProjectSettings(
        schema_version=3, name="t", title="T", language="de", search_allowed=False, edge_type_weights=weights, tiers=TIERS if tiers else []
    )
    return store.Project(settings, store.Taxonomy((), CLUSTERS, (), (), (), (), ()), {}, {})


def _work(cluster: str | None, tier: str | None) -> schema.Work:
    classification = {"core": False, "cluster": cluster, "tier": tier}
    data = {"key": "2020_Work", "legacy_id": "W", "metadata": {"title": "W", "citation_label": "W (2020)"}, "display": {"title": "W"}}
    return schema.Work.model_validate(data | {"classification": classification})


def test_sections_number_each_cluster_and_then_its_sub_themes_with_titles_texts_and_folders() -> None:
    shown = [(item.key, item.root, item.numbers, item.title, item.text, item.folder.as_posix()) for item in sorting.sections(_project().taxonomy)]
    assert shown == [
        ("noise", "noise", (1,), "1 Rauschen und Streuung", "Rauschen und Streuung", "01_Rauschen"),
        ("flow", "flow", (2,), "2 Strömung", "Strömung", "02_Stroemung"),
        (
            "flow-a",
            "flow",
            (2, 1),
            "2.1 Strömung · Wirbel",
            "Strömung \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} Wirbel",
            "02_Stroemung/02.01_Wirbel",
        ),
        (
            "flow-b",
            "flow",
            (2, 2),
            "2.2 Strömung · Grenzschicht",
            "Strömung \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} Grenzschicht",
            "02_Stroemung/02.02_Grenzschicht",
        ),
    ]
    assert sorting.section_of(_project().taxonomy, _work("flow-b", None)) == sorting.sections(_project().taxonomy)[3]


@pytest.mark.parametrize(
    ("cluster", "tier", "tiers", "folder"),
    [
        ("noise", "K", True, "01_Rauschen"),  # a core tier lies directly in its section
        ("flow-a", "V", True, "02_Stroemung/02.01_Wirbel/V_Vergleichsliteratur"),  # a tier that is not core: its subfolder
        ("flow", None, True, "02_Stroemung"),  # no tier
        ("noise", "V", False, "01_Rauschen"),  # a project without tiers
        (None, "V", True, ""),  # no cluster: directly in pdfs/
    ],
)
def test_the_folder_of_a_pdf_follows_section_and_tier(cluster: str | None, tier: str | None, *, tiers: bool, folder: str) -> None:
    assert sorting.pdf_folder(_project(tiers=tiers), _work(cluster, tier)) == PurePosixPath(folder)


def test_the_works_follow_the_sections_then_no_cluster_and_inside_tier_citation_and_key() -> None:
    placed = {  # key: cluster, tier, citation label
        "2020_A": ("flow-a", "V", "A (2020)"),
        "2021_B": ("flow-a", "K", "Z (2021)"),  # a core tier before V despite its label
        "2022_C": ("noise", None, "B (2022)"),  # no tier: after the tiers of the settings
        "2023_D": ("noise", "K", "C (2023)"),
        "2024_E": (None, "K", "D (2024)"),
        "2019_F": ("noise", "K", "C (2023)"),  # the same label: the key decides
        "2018_G": ("noise", "K", "E (2018)"),  # same section and tier: the citation label, not the key, orders these
        "2026_H": ("noise", "K", "A (2026)"),
    }
    works = {}
    for key, (cluster, tier, label) in placed.items():
        work = _work(cluster, tier)
        works[key] = work.model_copy(update={"key": key, "metadata": work.metadata.model_copy(update={"citation_label": label})})
    groups = sorting.works_by_section(store.Project(_project().settings, _project().taxonomy, works, {}))
    shown = [(None if section is None else section.key, [work.key for work in group]) for section, group in groups]
    assert shown == [  # flow, flow-b empty
        ("noise", ["2026_H", "2019_F", "2023_D", "2018_G", "2022_C"]),
        ("flow-a", ["2021_B", "2020_A"]),
        (None, ["2024_E"]),
    ]
