"""
Data model and store of a literature project (docs/PLAN.md sections 4.2 and 4.4).

Provides:
- checks: `binding`, `item_digest`, `quote_required`, `primary_locators` and `is_checked`, the evidence binding, digest,
  quote rule and validity of a checked item
- ids: `taken_ids` and `next_id`, the allocator of implementation, relation, application-evidence and resource-work-link ids
- keys: work keys and PDF names by the D6 rule and `Reservations`, the case-insensitive rule of the names they avoid
- rekey: `rekey_project`, the one-time copy of a project folder that derives the final work keys and PDF names of the
  works with a current checked bibliography and keeps every other work's key and PDF name, and `classify`, that naming
  eligibility of a work against its binding
- schema: pydantic records of every project file (settings, taxonomy, works, resources) and `resolve_field`
- store: `load_project` with cross-file validation, `validate_records`, `read_yaml`, `parse_yaml`, `dump_record` and
  `write_record`
"""

from . import project_checks as checks
from . import project_ids as ids
from . import project_keys as keys
from . import project_rekey as rekey
from . import project_schema as schema
from . import project_store as store

__all__ = ["checks", "ids", "keys", "rekey", "schema", "store"]
