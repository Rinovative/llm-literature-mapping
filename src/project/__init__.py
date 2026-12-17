"""
Data model and store of a literature project (docs/PLAN.md sections 4.2 and 4.4).

Provides:
- checks: `binding` and `item_digest`, the evidence binding and digest of a checked item
- ids: `taken_ids` and `next_id`, the allocator of relation, application-evidence and resource-work-link ids
- keys: work keys and PDF names by the D6 rule
- rekey: `rekey_project`, a new copy of a project folder whose work keys and PDF names are derived again from the work data
- schema: pydantic records of every project file (settings, taxonomy, works, resources) and `resolve_field`
- store: `load_project` with cross-file validation, `read_yaml`, `dump_record` and `write_record`
"""

from . import project_checks as checks
from . import project_ids as ids
from . import project_keys as keys
from . import project_rekey as rekey
from . import project_schema as schema
from . import project_store as store

__all__ = ["checks", "ids", "keys", "rekey", "schema", "store"]
