"""
Shared file infrastructure of the tool.

Provides:
- files: atomic publication of a text or bytes file, under a new path (`write_new_text`, `write_new_bytes`, never overwrite) or in
  place of a file (`replace_text`)
"""

from . import common_files as files

__all__ = ["files"]
