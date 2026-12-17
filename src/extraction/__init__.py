"""
Inputs the agent steps share (docs/PLAN.md section 4.3).

Provides:
- inputs: folder containment, PDF page texts, the page file an agent reads and the quote locator (`refuse_inside`,
  `pdf_pages`, `render_pages`, `quote_locator`)
"""

from . import extraction_inputs as inputs

__all__ = ["inputs"]
