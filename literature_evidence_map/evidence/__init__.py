"""
Evidence of a literature project: the page texts of its PDFs and the verification of quotes against them.

Provides:
- text: page texts of a PDF, cached by the sha256 of the PDF bytes, and their recovery by OCR without a text layer
- figures: crops of a PDF's figures found from a caption chosen by physical page and quote, rendered deterministically
- layout: lines, fonts and word boxes of the text-layer pages of a PDF, mapped onto its exact page texts
- numbers: the numbers of a statement that none of its quotes holds
- ocr: page texts recognised by OCR (RapidOCR) on the rendered pages of a PDF without a text layer
- quotes: normalization and verification of a quote with its locator status (REFERENCE.md section 5)
"""

from . import evidence_figures as figures
from . import evidence_layout as layout
from . import evidence_numbers as numbers
from . import evidence_ocr as ocr
from . import evidence_quotes as quotes
from . import evidence_text as text

__all__ = ["figures", "layout", "numbers", "ocr", "quotes", "text"]
