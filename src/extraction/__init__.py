"""
Agent steps of a literature project, each in two halves: prepare the files an agent fills, ingest its answers (docs/PLAN.md section 4.3).

Provides:
- quotes: quote back-fill of the legacy statements of a work (`prepare_quotes`, `ingest_quotes`, `render_ingest_report`)
- works: extraction of the judgement fields of new works (`prepare_extraction`, `ingest_extraction`, `render_extraction_report`)
"""

from . import extraction_quotes as quotes
from . import extraction_works as works

__all__ = ["quotes", "works"]
