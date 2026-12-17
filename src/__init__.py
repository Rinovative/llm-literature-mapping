"""
Root package of llm-literature-mapping.

Provides:
- common: shared file infrastructure (atomic publication of new and replaced files, `flock` locks of a project)
- evidence: PDF page text and quote verification (docs/PLAN.md section 4.5)
- extraction: agent steps in two halves, the quote back-fill of legacy statements and the judgement extraction of new
  works (docs/PLAN.md sections 4.3, 4.8)
- layout: deterministic map layout of a literature graph (docs/PLAN.md section 4.7)
- migration: migration of a legacy literature project into the data model with its report (docs/PLAN.md section 4.8)
- outputs: rendered outputs of a literature project: the revised legacy literature-network page with the project's
  records, and the xlsx workbook (docs/PLAN.md sections 4.6, 4.11)
- project: data model, store and keys of a literature project (docs/PLAN.md sections 4.2, 4.4 and D6)
- review: manifests, the gate and the materialization of the review of every item against the PDFs
- sources: OpenAlex and Crossref lookups and the identification of works (docs/PLAN.md section 4.3)
"""

from . import common, evidence, extraction, layout, migration, outputs, project, review, sources

__all__ = ["common", "evidence", "extraction", "layout", "migration", "outputs", "project", "review", "sources"]
