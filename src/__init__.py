"""
Root package of llm-literature-mapping.

Provides:
- common: shared file infrastructure (atomic publication of new and replaced files)
- evidence: PDF page text and quote verification (docs/PLAN.md section 4.5)
- layout: deterministic map layout of a literature graph (docs/PLAN.md section 4.7)
- outputs: rendered outputs of a literature project, today the revision of a legacy literature-network page
  (docs/PLAN.md section 4.11)
- project: data model, store and keys of a literature project (docs/PLAN.md sections 4.2, 4.4 and D6)
"""

from . import common, evidence, layout, outputs, project

__all__ = ["common", "evidence", "layout", "outputs", "project"]
