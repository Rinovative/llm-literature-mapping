"""
Quote back-fill of legacy statements, an agent step in two halves: prepare the files an agent fills, ingest its answers (docs/PLAN.md section 4.3).

Provides:
- quotes: quote back-fill of the legacy statements of a work (`prepare_quotes`, `ingest_quotes`, `render_ingest_report`)
"""

from . import extraction_quotes as quotes

__all__ = ["quotes"]
