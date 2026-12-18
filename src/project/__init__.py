"""
Data model and store of a literature project (docs/PLAN.md sections 4.2 and 4.4).

Provides:
- candidates: the candidate ledger `candidates/` (`load`, `record`, `decide`, `exclude`, `current`, `criteria_sha256`), where
  works a search found wait with their provenance and screening decisions until the import takes them
- checks: `binding`, `item_digest`, `quote_required`, `primary_locators`, `cites_pdf`, `is_checked` and
  `bibliography_basis`, the evidence binding, digest, quote rule, cited PDF and validity of a checked item, and the one
  evidence a work's four bibliographic checks are current on
- ids: `taken_ids` and `next_id`, the allocator of implementation, relation, application-evidence and resource-work-link ids
- keys: work keys and PDF names by the D6 rule and `Reservations`, the case-insensitive rule of the names they avoid
- rekey: `rekey_project`, the one-time copy of a project folder that derives the final work keys and PDF names of the
  works with a current checked bibliography and keeps every other work's key and PDF name, and `classify`, that naming
  eligibility of a work against its binding
- schema: pydantic records of every project file (settings, taxonomy, works, resources, candidates) and `resolve_field`
- store: `load_project` with cross-file validation, `validate_records`, `classification_problems`, `read_yaml`,
  `parse_yaml`, `dump_record` and `write_record`
- vocabulary: `install`, the one installation of an approved area and method vocabulary into a project, retiring the
  entries it no longer names
"""

from . import project_candidates as candidates
from . import project_checks as checks
from . import project_ids as ids
from . import project_keys as keys
from . import project_rekey as rekey
from . import project_schema as schema
from . import project_store as store
from . import project_vocabulary as vocabulary

__all__ = ["candidates", "checks", "ids", "keys", "rekey", "schema", "store", "vocabulary"]
