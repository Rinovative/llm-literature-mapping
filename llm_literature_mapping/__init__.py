"""
Root package of llm-literature-mapping.

Provides:
- common: shared file infrastructure (atomic publication of new and replaced files, `flock` locks of a project)
- evidence: PDF page text and quote verification (REFERENCE.md section 6)
- extraction: inputs the agent steps share: folder containment, PDF page texts, the page file and the quote locator
  (REFERENCE.md section 4)
- layout: deterministic map layout of a literature graph (REFERENCE.md section 8)
- migration: migration of a legacy literature project into the data model with its report (REFERENCE.md section 10)
- outputs: rendered outputs of a literature project: the revised legacy literature-network page with the project's
  records, and the xlsx workbook (REFERENCE.md sections 7, 10)
- project: data model, store and keys of a literature project (REFERENCE.md sections 3, 5 and D6)
- sources: OpenAlex and Crossref lookups, search, fetch and the import of PDFs (REFERENCE.md section 4)
"""

from . import common, evidence, extraction, layout, migration, outputs, project, sources

__all__ = ["common", "evidence", "extraction", "layout", "migration", "outputs", "project", "sources"]
