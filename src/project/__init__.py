"""
Data model and store of a literature project (docs/PLAN.md sections 4.2 and 4.4).

Provides:
- keys: work keys and PDF names by the D6 rule
- schema: pydantic records of every project file (settings, taxonomy, works, resources) and `resolve_field`
- store: `load_project` with cross-file validation, `read_yaml`, `dump_record` and `write_record`
"""

from . import project_keys as keys
from . import project_schema as schema
from . import project_store as store

__all__ = ["keys", "schema", "store"]
