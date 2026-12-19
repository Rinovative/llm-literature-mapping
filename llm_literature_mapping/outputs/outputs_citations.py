r"""Cited keys of a paper: the citation keys a LaTeX `.aux` or `.tex` file or a plain key list names, for `bib-subset`.

Responsibilities:
  - Read the keys of a `.aux`: BibTeX `\citation{a,b}` following `\@input{...}`, and biblatex
    `\abx@aux@cite{<section>}{key}` and its one-argument form
  - Read the keys of a `.tex`: `\cite`, `\citep`, `\citet`, `\parencite`, `\textcite`, `\autocite`, `\footcite` and
    `\nocite`, each with an optional star and up to two optional notes, skipping `%` comments and following
    `\input{...}` and `\include{...}` (also with space before the brace) and `\input name`
  - Read a list of keys separated by commas or whitespace (a file of any other suffix)
  - Refuse a wildcard (`\nocite{*}`, `\citation{*}`, `\abx@aux@nociteall`) before the caller writes anything

Design principles:
  - Keys keep their case and their order of first citation; repeats stay for the caller to drop
  - Literal commands only: custom macros, computed cites and multicite commands are read from the compiled `.aux` or
    a list
  - An included file resolves against the folder of the file named on the command line, as LaTeX resolves it against
    its working folder; an `\input` or `\include` name without suffix gets `.tex`; an unreadable one refuses
    (`OSError`)

This module does NOT:
  - Read a `.bib`, check that a key exists, follow verbatim environments or write anything

"""

import re
from pathlib import Path

_WILDCARD = "*"
_AUX = re.compile(r"\\citation\{([^}]*)\}|\\@input\{([^}]*)\}|\\abx@aux@cite(?:\{[^}]*\})?\{([^}]*)\}|(\\abx@aux@nociteall)")
_TEX = re.compile(
    r"\\(?:cite|citep|citet|parencite|textcite|autocite|footcite|nocite)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^}]*)\}"
    r"|\\(?:input|include)\s*\{([^}]*)\}|\\input\s+([^\s{}\\]+)"  # TeX's `\input name` ends at a space
)
_COMMENT = re.compile(r"(?<!\\)%.*")  # to the line end
_SEPARATORS = re.compile(r"[\s,]+")


def _split(text: str) -> list[str]:
    """Return the keys of a comma- or whitespace-separated list."""
    return [key for key in _SEPARATORS.split(text) if key]


def _aux(path: Path, base: Path) -> list[str]:
    """Return the keys of a `.aux` and the `.aux` files it inputs, a biblatex «cite all» as the wildcard."""
    keys: list[str] = []
    for cited, included, biblatex, everything in _AUX.findall(path.read_text(encoding="utf-8")):
        if included:
            keys += _aux(base / included, base)
        else:
            keys += [_WILDCARD] if everything else _split(cited or biblatex)
    return keys


def _tex(path: Path, base: Path) -> list[str]:
    """Return the keys the cite commands of a `.tex` and the files it inputs or includes name, outside comments."""
    keys: list[str] = []
    for cited, braced, bare in _TEX.findall(_COMMENT.sub("", path.read_text(encoding="utf-8"))):
        if included := braced or bare:
            keys += _tex(base / (included if Path(included).suffix else f"{included}.tex"), base)
        else:
            keys += _split(cited)
    return keys


def read_keys(path: Path) -> list[str]:
    """Return the keys a `.aux`, a `.tex` or a key list cites, in order of first citation, repeats included.

    Raises
    ------
    ValueError
        If the input cites every entry by a wildcard, or a file is no UTF-8 text.
    OSError
        If the file or a file it inputs or includes cannot be read.

    """
    readers = {".aux": _aux, ".tex": _tex}
    reader = readers.get(path.suffix)
    keys = reader(path, path.parent) if reader else _split(path.read_text(encoding="utf-8"))
    if _WILDCARD in keys:
        msg = f"{path} cites every entry by a wildcard; a subset needs the cited keys, so name them instead"
        raise ValueError(msg)
    return keys
