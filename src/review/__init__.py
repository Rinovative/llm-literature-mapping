"""
Review of every item of a literature project by worker, checker and arbiter against the PDFs.

Provides:
- model: file models and result types (items, manifests, candidates, `Gated`, `Refused`, `candidate_ref`) and the one
  vocabulary of the agent steps
- manifest: `build_manifest`, the scope, items and readings of one work, and `build_screening_manifest`, the frozen
  input of one candidate in the screening pass
- gate: `gate` and `materialize`, the one judgement and application of a candidate
- stages: the file protocol of a review group (prepare and ingest of worker, checker, correction and arbiter), the
  transition table, stage records and `verify_chain`
- apply: `apply` and `recover`, the all-or-nothing, crash-safe application of a review run's accepted outcomes, and
  `version`, the PDF version a unit of the metadata pass decided
- run: `run`, the resumable runner of a review run (agent calls per stage, the run's identification proposals and report),
  and `read_proposals`, the strict reader of those proposals
"""

from . import review_apply as apply
from . import review_gate as gate
from . import review_manifest as manifest
from . import review_model as model
from . import review_run as run
from . import review_stages as stages

__all__ = ["apply", "gate", "manifest", "model", "run", "stages"]
