"""
Migration of a legacy literature project into the project data model (docs/PLAN.md section 4.8).

Provides:
- page: `read_legacy_page`, the dataset and script constants of a legacy graph page
- workbook: `read_sheet`, the rows of a worksheet below its header with hyperlink targets and number formats
- deck: `read_deck_entries`, the conserved-quantity codes of publication tables and detail slides
- records: `build_project`, the records, issues and unmapped values of a legacy page
- merge: `merge_workbook`, `merge_deck` and `merge_catalogue`, the readings of the other legacy outputs
- rules: `resolve`, the fixed rules that resolve the readings no PDF review decides, each with an audit entry
- report: `render_report`, the contradiction report of a migrated project
- run: `load_config`, `migrate` and `write_project`, one migration from config to validated project folder
"""

from . import migration_deck as deck
from . import migration_merge as merge
from . import migration_page as page
from . import migration_records as records
from . import migration_report as report
from . import migration_rules as rules
from . import migration_run as run
from . import migration_workbook as workbook

__all__ = ["deck", "merge", "page", "records", "report", "rules", "run", "workbook"]
