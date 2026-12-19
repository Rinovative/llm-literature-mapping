"""
Inputs the agent steps share (REFERENCE.md section 4).

Provides:
- inputs: PDF page texts, the page file an agent reads and the quote locator (`pdf_pages`, `render_pages`,
  `quote_locator`)
"""

from . import extraction_inputs as inputs

__all__ = ["inputs"]
