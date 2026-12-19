"""
Data model and store of a literature project (docs/PLAN.md sections 4.2 and 4.4).

Provides:
- architecture: the optional extension `architecture.json` with its lane diagram and figures (`Architecture`, `load`)
- bib_refresh: `refresh`, the `bib-refresh` command's update of every work's publication data from Crossref and OpenAlex
  under the project lock
- candidates: the candidate ledger `candidates/` (`load`, `record`, `exclude`): the works a search found, with their
  provenance, and the owner's exclusions
- checks: `quote_required` and `primary_locators`, the quote rule of an item of a work or resource
- init: `init_project`, the one template of a new project folder (settings, empty taxonomy, working folders)
- ids: `taken_ids` and `next_id`, the allocator of implementation, relation, application-evidence and resource-work-link ids
- keys: work keys and PDF names by the D6 rule and `Reservations`, the case-insensitive rule of the names they avoid
- rekey: `rekey_project`, the one-time copy of a project folder that derives the final work keys and PDF names of the
  works from their stored records and keeps the key and PDF name of a work without year or transliterable surname
- schema: pydantic records of every project file (settings, taxonomy, works, resources, candidates) and `resolve_field`
- store: `load_project` with cross-file validation, `validate_records`, `classification_problems`, `read_yaml`,
  `parse_yaml`, `dump_record` and `write_record`
- update: `store_files`, the `store` command's all-or-nothing update of works, sections and exclusions from the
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
from . import project_rekey as rekey
from . import project_schema as schema
from . import project_store as store
from . import project_update as update
from . import project_vocabulary as vocabulary

__all__ = ["architecture", "bib_refresh", "candidates", "checks", "ids", "init", "keys", "rekey", "schema", "store", "update", "vocabulary"]
