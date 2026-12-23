"""
Root package of literature-evidence-map.

Provides:
- common: shared file infrastructure (atomic publication of new and replaced files, `flock` locks of a project)
- evidence: PDF page text and quote verification (REFERENCE.md section 5)
- extraction: inputs the agent steps share: folder containment, PDF page texts, the page file and the quote locator
  (REFERENCE.md section 3)
- layout: deterministic map layout of a literature graph (`docs/development.md`)
- outputs: rendered outputs of a literature project: the literature-network page, the xlsx workbook, the deck and the
  `.bib` (REFERENCE.md section 6)
- project: data model, store and keys of a literature project (REFERENCE.md sections 2 and 4)
- sources: OpenAlex and Crossref lookups, search, fetch and the import of PDFs (REFERENCE.md section 3), and the recall
  scoring of the author's internal recall test
"""

from . import common, evidence, extraction, layout, outputs, project, sources

__all__ = ["common", "evidence", "extraction", "layout", "outputs", "project", "sources"]
