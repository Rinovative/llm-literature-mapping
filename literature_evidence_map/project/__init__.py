"""
Data model and store of a literature project (REFERENCE.md sections 2 and 4).

Provides:
- architecture: the optional extension `records/architecture.json` with its lane diagram and figures (`Architecture`, `load`)
- bib_refresh: `refresh`, the `bib-refresh` command's update of every work's publication data from Crossref and OpenAlex
  under the project lock
- candidates: the candidate ledger `records/candidates/` (`load`, `record`): the works a search found, with their
  provenance, and `holders`, the index of the works that hold them
- checks: `quote_required`, `primary_locators` and `supporting_locators`, the quote rule of an item of a work or resource
- init: `init_project`, the one template of a new project folder (settings, empty taxonomy, working folders)
- ids: `taken_ids` and `next_id`, the allocator of implementation, relation, application-evidence and resource-work-link ids
- keys: work keys and PDF names by the rule of REFERENCE.md section 2 and `Reservations`, the case-insensitive rule of the
  names they avoid; `folder_name`, the ASCII folder name of a label
- pdfs: `pdf_files`, the one lookup of the filed PDFs below `pdfs/` by name, `file_pdfs`, their move into the
  folders of the sorting, and `filing_problem`, the check of that move before a writer's first write
- schema: pydantic records of every project file (settings, taxonomy, works, resources, candidates, exclusions) and `resolve_field`
- sorting: `sections`, `section_of`, `pdf_folder` and `works_by_section`, the one sorting by topic cluster and sub-theme
  of deck, workbook, graph context and PDF folders
- store: `load_project` with cross-file validation, `validate_records`, `classification_problems`, `read_yaml`,
  `parse_yaml`, `dump_record` and `write_record`
- update: `store_files`, the `store` command's all-or-nothing update of works, resources and exclusions from the
  operating agent's update files, quotes located against the PDF page texts
- vocabulary: `install`, the one installation of an approved area and method vocabulary into a project, retiring the
  entries it no longer names
"""

from . import project_architecture as architecture
from . import project_bib_refresh as bib_refresh
from . import project_candidates as candidates
from . import project_checks as checks
from . import project_ids as ids
from . import project_init as init
from . import project_keys as keys
from . import project_pdfs as pdfs
from . import project_schema as schema
from . import project_sorting as sorting
from . import project_store as store
from . import project_update as update
from . import project_vocabulary as vocabulary

__all__ = [
    "architecture",
    "bib_refresh",
    "candidates",
    "checks",
    "ids",
    "init",
    "keys",
    "pdfs",
    "schema",
    "sorting",
    "store",
    "update",
    "vocabulary",
]
