"""
Shared file infrastructure of the tool.

Provides:
- files: atomic publication of a text or bytes file, under a new path (`write_new_text`, `write_new_bytes`, never overwrite) or in
  place of a file (`replace_text`), and the deferral of SIGTERM and SIGINT around a block (`deferred_signals`)
- locks: `flock` locks of permanent lock files on a local file system (`hold`, `hold_project`, `require_local`,
  `PROJECT_LOCK`; a refusal raises `LockError`, a RuntimeError), the project's write slot (`SLOT`, `clear_slot`), the
  project folder a path lies in (`enclosing_project`, `resolve_new`) and the refusal of a folder inside any project
  (`require_outside`)
"""

from . import common_files as files
from . import common_locks as locks

__all__ = ["files", "locks"]
