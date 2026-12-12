"""
Root package of llm-literature-mapping.

Provides:
- common: shared file infrastructure (atomic publication of new and replaced files)
- layout: deterministic map layout of a literature graph (docs/PLAN.md section 4.7)
- outputs: rendered outputs of a literature project, today the revision of a legacy literature-network page
  (docs/PLAN.md section 4.11)
"""

from . import common, layout, outputs

__all__ = ["common", "layout", "outputs"]
