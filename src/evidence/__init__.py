"""
Evidence of a literature project: the page texts of its PDFs and the verification of quotes against them.

Provides:
- text: page texts of a PDF, cached by the sha256 of the PDF bytes
- quotes: normalization and verification of a quote with its locator status (docs/PLAN.md section 4.5)
"""

from . import evidence_quotes as quotes
from . import evidence_text as text

__all__ = ["quotes", "text"]
